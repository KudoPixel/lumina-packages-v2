"""pySerial URL handler for the libusbserial transport."""
import ctypes as C
from pathlib import Path
import re
import time
from serial import SerialBase, SerialException, SerialTimeoutException
from serial.serialutil import PortNotOpenError

_lib = None


def library():
    global _lib
    if _lib is None:
        prefix = Path(__file__).resolve().parents[4]
        lib = C.CDLL(str(prefix / "lib/libusbserial.so.1"), use_errno=True)
        signatures = {
            "open": ([C.c_int, C.c_int, C.POINTER(C.c_void_p)], C.c_int),
            "close": ([C.c_void_p], None),
            "identity": ([C.c_void_p, C.POINTER(C.c_uint16), C.POINTER(C.c_uint16)], C.c_int),
            "set_baudrate": ([C.c_void_p, C.c_uint], C.c_int),
            "set_lines": ([C.c_void_p, C.c_int, C.c_int], C.c_int),
            "read": ([C.c_void_p, C.c_void_p, C.c_int, C.c_uint], C.c_int),
            "write": ([C.c_void_p, C.c_void_p, C.c_int, C.c_uint], C.c_int),
            "discard_input": ([C.c_void_p], C.c_int),
            "error_name": ([C.c_int], C.c_char_p),
        }
        for name, (args, result) in signatures.items():
            fn = getattr(lib, "usbserial_" + name)
            fn.argtypes, fn.restype = args, result
        _lib = lib
    return _lib


def check(result):
    if result < 0:
        raise SerialException(library().usbserial_error_name(result).decode("ascii"))
    return result


class Serial(SerialBase):
    """A synchronous 8N1 port; use usbfd://FD or usbfd://FD/INTERFACE."""

    def __init__(self, *args, **kwargs):
        self._handle = C.c_void_p()
        self._buffer = bytearray()
        self.vid = self.pid = None
        super().__init__(*args, **kwargs)

    def _require_open(self):
        if not self.is_open:
            raise PortNotOpenError()

    def open(self):
        if self.is_open:
            raise SerialException("Port is already open")
        match = re.fullmatch(r"usbfd://([0-9]+)(?:/([0-9]+))?", self.port or "")
        if not match:
            raise SerialException("Expected usbfd://FD[/INTERFACE]")
        fd = int(match[1])
        iface = int(match[2]) if match[2] is not None else -1
        if fd > 2147483647 or iface > 255:
            raise SerialException("Invalid USB descriptor or interface")
        check(library().usbserial_open(fd, iface, C.byref(self._handle)))
        self.is_open = True
        try:
            vid, pid = C.c_uint16(), C.c_uint16()
            check(library().usbserial_identity(self._handle, C.byref(vid), C.byref(pid)))
            self.vid, self.pid = vid.value, pid.value
            self._reconfigure_port()
            self.set_lines(self.dtr, self.rts)
        except BaseException:
            self.close()
            raise

    def close(self):
        if self._handle:
            library().usbserial_close(self._handle)
            self._handle = C.c_void_p()
        self.is_open = False
        self._buffer.clear()

    def _reconfigure_port(self):
        if (self.bytesize != 8 or self.parity != "N" or self.stopbits != 1
                or self.xonxoff or self.rtscts or self.dsrdtr):
            raise SerialException("USB descriptor transport supports 8N1 without flow control")
        check(library().usbserial_set_baudrate(self._handle, self.baudrate))

    def set_lines(self, dtr, rts):
        self._require_open()
        check(library().usbserial_set_lines(self._handle, bool(dtr), bool(rts)))
        self._dtr_state, self._rts_state = bool(dtr), bool(rts)

    def _update_dtr_state(self):
        self.set_lines(self.dtr, self.rts)

    def _update_rts_state(self):
        self.set_lines(self.dtr, self.rts)

    def _update_break_state(self):
        if self.break_condition:
            raise SerialException("Break is not supported")

    def _receive(self, timeout_ms):
        buf = C.create_string_buffer(4096)
        n = check(library().usbserial_read(self._handle, buf, len(buf), timeout_ms))
        self._buffer.extend(buf.raw[:n])
        return n

    @property
    def in_waiting(self):
        self._require_open()
        if not self._buffer:
            self._receive(1)
        return len(self._buffer)

    @property
    def out_waiting(self):
        self._require_open()
        return 0

    def read(self, size=1):
        self._require_open()
        if size < 0:
            raise ValueError("Negative read size")
        deadline = None if self.timeout is None else time.monotonic() + self.timeout
        while len(self._buffer) < size:
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                if self.timeout == 0 and not self._buffer:
                    self._receive(1)
                break
            self._receive(100 if remaining is None else max(1, min(100, int(remaining * 1000))))
        result = bytes(self._buffer[:size])
        del self._buffer[:size]
        return result

    def write(self, data):
        self._require_open()
        data = bytes(data)
        deadline = None if self.write_timeout is None else time.monotonic() + self.write_timeout
        sent = 0
        while sent < len(data):
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0 and sent:
                if self.write_timeout == 0:
                    return sent
                raise SerialTimeoutException("USB write timeout")
            chunk = data[sent:sent + 16384]
            timeout = 100 if remaining is None else max(1, min(100, int(remaining * 1000)))
            n = library().usbserial_write(self._handle, chunk, len(chunk), timeout)
            if n == -7 or n == 0:
                if self.write_timeout == 0:
                    return sent
                if deadline is not None and time.monotonic() >= deadline:
                    raise SerialTimeoutException("USB write timeout")
                continue
            sent += check(n)
        return sent

    def reset_input_buffer(self):
        self._require_open()
        self._buffer.clear()
        check(library().usbserial_discard_input(self._handle))

    def reset_output_buffer(self):
        self._require_open()  # synchronous USB transfers, no host-side queue

    def flush(self):
        self._require_open()  # USB writes complete before write() returns
