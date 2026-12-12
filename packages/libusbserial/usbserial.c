/* SPDX-License-Identifier: MIT */
#include "usbserial.h"
#include <libusb-1.0/libusb.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdlib.h>
#include <string.h>

enum driver { CDC, CP210X, CH34X, FTDI };
enum { BUFFER_SIZE = 4096, CONTROL_TIMEOUT = 1000 };
struct usbserial {
    libusb_context *ctx;
    libusb_device_handle *dev;
    int fd, control, data, alt, control_claimed, data_claimed;
    uint16_t vid, pid, packet;
    uint8_t in, out, version;
    enum driver driver;
    int enabled;
    unsigned char pending[BUFFER_SIZE];
    int offset, length;
};

static int control(usbserial *p, uint8_t type, uint8_t req,
                   uint16_t value, uint16_t index, unsigned char *buf, uint16_t len)
{
    int n = libusb_control_transfer(p->dev, type, req, value, index, buf, len,
                                   CONTROL_TIMEOUT);
    if (n < 0) return n;
    return n == len ? 0 : LIBUSB_ERROR_IO;
}

static int vendor(usbserial *p, uint8_t req, uint16_t value, uint16_t index)
{
    return control(p, 0x40, req, value, index, NULL, 0);
}

static int cp(usbserial *p, uint8_t req, uint16_t value,
              unsigned char *buf, uint16_t len)
{
    return control(p, 0x41, req, value, (uint16_t)p->control, buf, len);
}

static void put32(unsigned char *b, unsigned v)
{
    for (unsigned i = 0; i < 4; ++i) b[i] = (unsigned char)(v >> (i * 8));
}

static int endpoints(const struct libusb_interface_descriptor *d,
                     uint8_t *in, uint8_t *out, uint16_t *packet)
{
    *in = *out = 0;
    *packet = 0;
    for (unsigned i = 0; i < d->bNumEndpoints; ++i) {
        const struct libusb_endpoint_descriptor *e = &d->endpoint[i];
        if ((e->bmAttributes & 3) != LIBUSB_TRANSFER_TYPE_BULK) continue;
        if (e->bEndpointAddress & LIBUSB_ENDPOINT_IN) {
            if (*in) return 0;
            *in = e->bEndpointAddress;
            *packet = e->wMaxPacketSize & 0x7ff;
        } else {
            if (*out) return 0;
            *out = e->bEndpointAddress;
        }
    }
    return *in && *out && *packet && *packet <= BUFFER_SIZE
        && BUFFER_SIZE % *packet == 0;
}

static int cdc_slave(const struct libusb_interface_descriptor *d)
{
    const unsigned char *x = d->extra;
    int left = d->extra_length;
    while (left >= 3 && x[0] >= 3 && x[0] <= left) {
        if (x[1] == 0x24 && x[2] == 6 && x[0] == 5 &&
            x[3] == d->bInterfaceNumber)
            return x[4];
        left -= x[0];
        x += x[0];
    }
    return -1;
}

static int identify(usbserial *p, int requested)
{
    struct libusb_device_descriptor dd;
    struct libusb_config_descriptor *cfg = NULL;
    libusb_device *dev = libusb_get_device(p->dev);
    int r = libusb_get_device_descriptor(dev, &dd);
    if (r < 0) return r;
    p->vid = dd.idVendor;
    p->pid = dd.idProduct;
    int known = 1;
    if (p->vid == 0x10c4 && p->pid == 0xea60) p->driver = CP210X;
    else if (p->vid == 0x1a86 && (p->pid == 0x7523 || p->pid == 0x5523 ||
                                  p->pid == 0x7522)) p->driver = CH34X;
    else if (p->vid == 0x0403 && p->pid == 0x6001 &&
             (dd.bcdDevice == 0x0400 || dd.bcdDevice == 0x0600))
        p->driver = FTDI;
    else { p->driver = CDC; known = 0; }
    r = libusb_get_active_config_descriptor(dev, &cfg);
    if (r < 0) return r;
    int matches = 0;
    for (unsigned i = 0; i < cfg->bNumInterfaces; ++i) {
        const struct libusb_interface *iface = &cfg->interface[i];
        for (int a = 0; a < iface->num_altsetting; ++a) {
            const struct libusb_interface_descriptor *d = &iface->altsetting[a];
            if (requested >= 0 && d->bInterfaceNumber != requested) continue;
            if (d->bAlternateSetting != 0) continue;
            if (known) {
                uint8_t in, out; uint16_t packet;
                if (d->bInterfaceClass != 0xff || !endpoints(d, &in, &out, &packet)) continue;
                p->control = p->data = d->bInterfaceNumber;
                p->alt = 0; p->in = in; p->out = out; p->packet = packet;
                ++matches;
                continue;
            }
            if (d->bInterfaceClass != 2 || d->bInterfaceSubClass != 2) continue;
            int slave = cdc_slave(d);
            /* A single adjacent CDC data interface is the fallback when the
             * union descriptor is absent (common on integrated USB UARTs). */
            if (slave < 0) slave = d->bInterfaceNumber + 1;
            for (unsigned j = 0; j < cfg->bNumInterfaces; ++j) {
                const struct libusb_interface *data = &cfg->interface[j];
                for (int b = 0; b < data->num_altsetting; ++b) {
                    const struct libusb_interface_descriptor *s = &data->altsetting[b];
                    uint8_t in, out; uint16_t packet;
                    if (s->bInterfaceNumber != slave || s->bInterfaceClass != 0x0a ||
                        !endpoints(s, &in, &out, &packet)) continue;
                    p->control = d->bInterfaceNumber;
                    p->data = s->bInterfaceNumber; p->alt = s->bAlternateSetting;
                    p->in = in; p->out = out; p->packet = packet;
                    ++matches;
                }
            }
        }
    }
    libusb_free_config_descriptor(cfg);
    return matches == 1 ? 0 : matches ? LIBUSB_ERROR_INVALID_PARAM : LIBUSB_ERROR_NOT_SUPPORTED;
}

int usbserial_set_lines(usbserial *p, int dtr, int rts)
{
    if (!p) return LIBUSB_ERROR_INVALID_PARAM;
    unsigned bits = (dtr ? 1u : 0u) | (rts ? 2u : 0u);
    switch (p->driver) {
    case CDC: return control(p, 0x21, 0x22, (uint16_t)bits, p->control, NULL, 0);
    case CP210X: return cp(p, 7, (uint16_t)(0x300 | bits), NULL, 0);
    case CH34X:
        return vendor(p, 0xa4, (uint16_t)~((dtr ? 0x20 : 0) | (rts ? 0x40 : 0)), 0);
    case FTDI: return vendor(p, 1, (uint16_t)(0x300 | bits), 0);
    }
    return LIBUSB_ERROR_NOT_SUPPORTED;
}

static int ch_baud(usbserial *p, unsigned baud)
{
    /* Choose the closest representable divisor, preferring the slower clock
     * on ties. Restrict to the common asynchronous UART range. */
    unsigned best_error = ~0u, best = 0;
    for (unsigned ps = 0; ps < 4; ++ps) {
        for (unsigned fast = 0; fast < 2; ++fast) {
            unsigned clock = 48000000u >> (12 - 3 * ps - fast);
            unsigned div = (clock + baud / 2) / baud;
            if (div < (fast ? 9u : 2u) || div > 256u) continue;
            unsigned actual = clock / div;
            unsigned error = actual > baud ? actual - baud : baud - actual;
            if (error < best_error) {
                best_error = error;
                best = ((256u - div) << 8) | (fast << 2) | ps;
            }
        }
    }
    if (best_error > baud / 30) return LIBUSB_ERROR_INVALID_PARAM;
    if (p->version > 0x27) best |= 0x80;
    int r = vendor(p, 0x9a, 0x1312, (uint16_t)best);
    if (r < 0 || p->version < 0x30) return r;
    return vendor(p, 0x9a, 0x2518, 0xc3);
}

int usbserial_set_baudrate(usbserial *p, unsigned baud)
{
    if (!p || baud < 300 || baud > 3000000) return LIBUSB_ERROR_INVALID_PARAM;
    unsigned char b[7] = {0, 0, 0, 0, 0, 0, 8};
    put32(b, baud);
    switch (p->driver) {
    case CDC: return control(p, 0x21, 0x20, 0, p->control, b, 7);
    case CP210X: return cp(p, 0x1e, 0, b, 4);
    case CH34X: return ch_baud(p, baud);
    case FTDI: {
        static const unsigned fraction[8] = {0,3,2,4,1,5,6,7};
        unsigned eighths = (24000000u + baud / 2) / baud;
        unsigned divisor = (eighths >> 3) | (fraction[eighths & 7] << 14);
        if (divisor == 1) divisor = 0;
        else if (divisor == 0x4001) divisor = 1;
        return vendor(p, 3, (uint16_t)divisor, (uint16_t)(divisor >> 16));
    }
    }
    return LIBUSB_ERROR_NOT_SUPPORTED;
}

static int initialize(usbserial *p)
{
    int r = 0;
    if (p->driver == CP210X) {
        r = cp(p, 0, 1, NULL, 0);
        if (r < 0) return r;
        p->enabled = 1;
        r = cp(p, 3, 0x0800, NULL, 0);
        if (r < 0) return r;
        unsigned char flow[16] = {1,0,0,0,0x40};
        r = cp(p, 0x13, 0, flow, sizeof(flow));
    } else if (p->driver == CH34X) {
        unsigned char version[2];
        r = control(p, 0xc0, 0x5f, 0, 0, version, sizeof(version));
        if (r < 0) return r;
        p->version = version[0];
        r = vendor(p, 0xa1, 0, 0);
    } else if (p->driver == FTDI) {
        /* FT232BM and FT232R use channel zero for single-port requests. */
        r = vendor(p, 0, 0, 0);
        if (r < 0) return r;
        r = vendor(p, 4, 8, 0);
        if (r < 0) return r;
        r = vendor(p, 2, 0, 0);
        if (r < 0) return r;
        r = vendor(p, 9, 2, 0);
    }
    if (r < 0) return r;
    r = usbserial_set_baudrate(p, 115200);
    if (r < 0) return r;
    return usbserial_set_lines(p, 0, 0);
}

int usbserial_open(int fd, int iface, usbserial **out)
{
    if (!out || fd < 0 || iface < -1 || iface > 255) return LIBUSB_ERROR_INVALID_PARAM;
    *out = NULL;
    usbserial *p = calloc(1, sizeof(*p));
    if (!p) return LIBUSB_ERROR_NO_MEM;
    p->fd = fcntl(fd, F_DUPFD_CLOEXEC, 0);
    int r = LIBUSB_ERROR_ACCESS;
    if (p->fd < 0) goto fail;
    struct libusb_init_option option = {.option = LIBUSB_OPTION_NO_DEVICE_DISCOVERY, .value.ival = 1};
    r = libusb_init_context(&p->ctx, &option, 1);
    if (r < 0) goto fail;
    r = libusb_wrap_sys_device(p->ctx, (intptr_t)p->fd, &p->dev);
    if (r < 0) goto fail;
    r = identify(p, iface);
    if (r < 0) goto fail;
    r = libusb_claim_interface(p->dev, p->control);
    if (r < 0) goto fail;
    p->control_claimed = 1;
    if (p->data != p->control) {
        r = libusb_claim_interface(p->dev, p->data);
        if (r < 0) goto fail;
        p->data_claimed = 1;
    }
    if (p->alt) {
        r = libusb_set_interface_alt_setting(p->dev, p->data, p->alt);
        if (r < 0) goto fail;
    }
    r = initialize(p);
    if (r < 0) goto fail;
    *out = p;
    return 0;
fail:
    usbserial_close(p);
    return r;
}

void usbserial_close(usbserial *p)
{
    if (!p) return;
    if (p->dev) {
        if (p->enabled) (void)cp(p, 0, 0, NULL, 0);
        if (p->data_claimed) (void)libusb_release_interface(p->dev, p->data);
        if (p->control_claimed) (void)libusb_release_interface(p->dev, p->control);
        libusb_close(p->dev);
    }
    if (p->ctx) libusb_exit(p->ctx);
    if (p->fd >= 0) close(p->fd);
    free(p);
}

int usbserial_identity(usbserial *p, uint16_t *vid, uint16_t *pid)
{
    if (!p || !vid || !pid) return LIBUSB_ERROR_INVALID_PARAM;
    *vid = p->vid; *pid = p->pid; return 0;
}

int usbserial_read(usbserial *p, void *data, int size, unsigned timeout)
{
    if (!p || size < 0 || (!data && size)) return LIBUSB_ERROR_INVALID_PARAM;
    if (!size) return 0;
    if (p->offset == p->length) {
        int got = 0;
        p->offset = p->length = 0;
        int r = libusb_bulk_transfer(p->dev, p->in, p->pending, BUFFER_SIZE,
                                     &got, timeout ? timeout : 1);
        if (r < 0 && r != LIBUSB_ERROR_TIMEOUT) return r;
        if (p->driver == FTDI) {
            /* Every FTDI USB packet begins with two modem/line status bytes. */
            int dest = 0;
            for (int i = 0; i < got; i += p->packet) {
                int n = got - i;
                if (n > p->packet) n = p->packet;
                if (n > 2) {
                    memmove(p->pending + dest, p->pending + i + 2, (size_t)n - 2);
                    dest += n - 2;
                }
            }
            got = dest;
        }
        p->length = got;
    }
    int n = p->length - p->offset;
    if (n > size) n = size;
    memcpy(data, p->pending + p->offset, (size_t)n);
    p->offset += n;
    return n;
}

int usbserial_write(usbserial *p, const void *data, int size, unsigned timeout)
{
    if (!p || size < 0 || (!data && size)) return LIBUSB_ERROR_INVALID_PARAM;
    if (!size) return 0;
    int sent = 0;
    int r = libusb_bulk_transfer(p->dev, p->out, (unsigned char *)data,
                                 size, &sent, timeout ? timeout : 1);
    return r < 0 && !(r == LIBUSB_ERROR_TIMEOUT && sent) ? r : sent;
}

int usbserial_discard_input(usbserial *p)
{
    if (!p) return LIBUSB_ERROR_INVALID_PARAM;
    p->offset = p->length = 0;
    int r = 0;
    if (p->driver == CP210X) r = cp(p, 0x12, 0x0a, NULL, 0);
    else if (p->driver == FTDI) r = vendor(p, 0, 1, 0);
    if (r < 0) return r;
    unsigned char buffer[BUFFER_SIZE];
    for (int i = 0; i < 64; ++i) {
        r = usbserial_read(p, buffer, sizeof(buffer), 1);
        if (r <= 0) return r;
    }
    return LIBUSB_ERROR_BUSY;
}

const char *usbserial_error_name(int error) { return libusb_error_name(error); }
