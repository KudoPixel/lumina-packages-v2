# USB serial transport

Lumina provides libusbserial, a native C library for serial communication through an already-open USB device descriptor. The library uses libusb and does not depend on a platform application framework or a firmware protocol.

## Package interfaces

- libusb: upstream USB transport.
- libusbserial: native serial transport and C headers, pkg-config module libusbserial.
- pyserial-usbfd: explicit pySerial URL handler.
- esptool-usbfd: esptool 5.3.0 CLI with the descriptor transport and modem-line reset integration.

## Host contract

The host grants access to a USB device, opens it and passes a valid device descriptor into the process that will use it. On Android the descriptor is obtained from UsbDeviceConnection.getFileDescriptor(). The descriptor number alone cannot cross a process boundary; transfer it through an inherited descriptor or an operating-system descriptor passing mechanism. The original descriptor must remain valid for any subsequent reopen. The library duplicates it with close-on-exec and closes only its own copy. No kernel driver detachment or USB permission changes are performed. Release any host claims before opening the transport.

The C API is declared in usbserial.h. Open with usbserial_open(fd, -1, &port), or pass the USB interface number to select a port. Close with usbserial_close(port). The caller serializes operations on a handle. A read may be short, and zero indicates a timeout or no available data. A write may be short. Errors are negative libusb error codes; usbserial_error_name provides a diagnostic name.

The first ABI supports 8N1, baud rates within the adapter's supported range, and DTR/RTS. It supports CDC ACM control/data interfaces, Silicon Labs 10c4:ea60, WCH 1a86:7523/5523/7522, and FTDI FT232BM and FT232R 0403:6001 (device revisions 0400 and 0600, respectively). Other device identities, ambiguous port selections, and unsupported serial settings fail explicitly. No kernel tty device is created. Reads and writes are synchronous; completion of a USB write is not a guarantee that the UART has drained. Input discard is bounded; there is no host-side asynchronous output queue. USB re-enumeration requires the host to provide a new descriptor.

## Python

Install pyserial-usbfd. Register the URL handler before opening a port:

    import usbfd_serial
    import serial

    usbfd_serial.register()
    with serial.serial_for_url("usbfd://42", baudrate=115200, timeout=1) as port:
        port.write(b"hello")
        print(port.read(5))

The optional suffix selects a USB interface: usbfd://42/1. The FD number in these examples is a placeholder for an actual open descriptor in the same process.

## Espressif integration

Install esptool-usbfd to obtain the transport and existing esptool package. Invoke the esptool-usbfd executable with the usual esptool command-line arguments and an explicit usbfd:// port. For example, use the read-only chip-id command to verify communication:

    esptool-usbfd --port usbfd://42 chip-id

The launcher registers the URL handler and adapts esptool 5.3.0's tty-specific reset and device identification hooks only for this transport. Other ports continue to use upstream behavior. Hardware flow control, break, modem status reads, kernel tty compatibility and automatic reopening of a re-enumerated USB device are outside the first ABI. Boards requiring these features may need additional support. The native driver identities and serial reset behavior require hardware qualification before production use.

## References

- libusb API and Android integration: https://libusb.sourceforge.io/api-1.0/group__libusb__dev.html and https://github.com/libusb/libusb/tree/v1.0.30/android
- Android USB host API: https://developer.android.com/reference/android/hardware/usb/UsbDeviceConnection
- pySerial URL handlers: https://pyserial.readthedocs.io/en/latest/url_handlers.html
- Espressif reset and transport implementation: https://github.com/espressif/esptool/tree/v5.3.0/esptool
- FTDI FT232BM datasheet: https://www.ftdichip.cn/Support/Documents/DataSheets/ICs/DS_FT232BM.pdf
- FTDI AN232B-05 baud rate configuration: https://ftdichip.com/wp-content/uploads/2020/08/AN232B-05_BaudRates.pdf
- USB adapter protocol references: Linux USB serial drivers cp210x.c, ch341.c and ftdi_sio.c at https://github.com/torvalds/linux/tree/master/drivers/usb/serial
