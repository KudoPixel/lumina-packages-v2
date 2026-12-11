/* SPDX-License-Identifier: MIT */
#ifndef LUMINA_USBSERIAL_H
#define LUMINA_USBSERIAL_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct usbserial usbserial;

/* Interface -1 selects the unique supported port. The caller retains fd.
 * The library duplicates it and releases only its own copy.
 * Operations on a handle must be serialized by its caller.
 * Returns 0 or a negative libusb error code. */
int usbserial_open(int fd, int interface_number, usbserial **out);
void usbserial_close(usbserial *port);
int usbserial_identity(usbserial *port, uint16_t *vid, uint16_t *pid);

/* Version 1 supports 8 data bits, no parity, 1 stop bit, no flow control.
 * Baud rates outside the adapter's range return an error. */
int usbserial_set_baudrate(usbserial *port, unsigned baud);
int usbserial_set_lines(usbserial *port, int dtr, int rts);

/* Return bytes transferred or a negative libusb error. Read returns 0
 * on timeout. A zero timeout is a bounded 1 ms poll, not an infinite wait.
 * Short reads/writes are valid; the caller handles remaining bytes. */
int usbserial_read(usbserial *port, void *data, int size, unsigned timeout_ms);
int usbserial_write(usbserial *port, const void *data, int size, unsigned timeout_ms);
int usbserial_discard_input(usbserial *port);
const char *usbserial_error_name(int error);

#ifdef __cplusplus
}
#endif
#endif
