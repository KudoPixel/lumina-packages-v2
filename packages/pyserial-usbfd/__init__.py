"""Register the USB descriptor URL transport explicitly."""
def register():
    import serial
    if __name__ not in serial.protocol_handler_packages:
        serial.protocol_handler_packages.append(__name__)
