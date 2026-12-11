"""Process-local integration for esptool 5.3 and USB descriptor ports."""
import sys

from usbfd_serial import register
from usbfd_serial.protocol_usbfd import Serial


def main():
    import esptool
    from esptool.loader import ESPLoader
    from esptool.reset import ResetStrategy
    if esptool.__version__ != "5.3.0":
        raise SystemExit("esptool-usbfd requires esptool 5.3.0")
    register()
    # esptool's Unix reset methods assume that every local port is a tty.
    # A USB descriptor has an explicit modem-line operation instead.
    original_lines = ResetStrategy._setDTRandRTS
    original_hupcl = ResetStrategy._setHUPCL
    original_identity = ESPLoader.get_usb_vid_pid

    def lines(self, dtr=False, rts=False):
        if isinstance(self.port, Serial):
            return self.port.set_lines(dtr, rts)
        return original_lines(self, dtr, rts)

    def hupcl(self, enabled):
        if isinstance(self.port, Serial):
            return False
        return original_hupcl(self, enabled)

    def identity(self):
        if isinstance(self._port, Serial):
            return self._port.vid, self._port.pid
        return original_identity(self)

    ResetStrategy._setDTRandRTS = lines
    ResetStrategy._setHUPCL = hupcl
    ESPLoader.get_usb_vid_pid = identity
    try:
        esptool._main()
    finally:
        ResetStrategy._setDTRandRTS = original_lines
        ResetStrategy._setHUPCL = original_hupcl
        ESPLoader.get_usb_vid_pid = original_identity


if __name__ == "__main__":
    main()
