#include "wire.h"
#include <errno.h>
#include <poll.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>

static long long monotonic_ms(void)
{
    struct timespec time;
    clock_gettime(CLOCK_MONOTONIC, &time);
    return (long long)time.tv_sec * 1000 + time.tv_nsec / 1000000;
}

int wire_read(Wire *wire, char line[LINE_MAX_BYTES + 1])
{
    size_t length = 0;
    const long long deadline = monotonic_ms() + 120000;
    for (;;) {
        if (wire->offset == wire->used) {
            long long remaining = deadline - monotonic_ms();
            if (remaining <= 0)
                return -1;
            struct pollfd descriptor = { .fd = wire->fd, .events = POLLIN };
            int ready = poll(&descriptor, 1, (int)remaining);
            if (ready < 0 && errno == EINTR)
                continue;
            if (ready <= 0)
                return -1;
            ssize_t received = recv(wire->fd, wire->buffer, sizeof wire->buffer, 0);
            if (received < 0 && errno == EINTR)
                continue;
            if (received <= 0)
                return received == 0 && length == 0 ? 0 : -1;
            wire->used = (size_t)received;
            wire->offset = 0;
        }
        unsigned char byte = wire->buffer[wire->offset++];
        if (byte == '\n') {
            line[length] = '\0';
            return 1;
        }
        if (length == LINE_MAX_BYTES || byte == 0 || byte == '\r')
            return -2;
        line[length++] = (char)byte;
    }
}

int wire_send(int fd, const char *format, ...)
{
    char buffer[LINE_MAX_BYTES + 2];
    va_list args;
    va_start(args, format);
    int length = vsnprintf(buffer, sizeof buffer, format, args);
    va_end(args);
    if (length < 0 || (size_t)length >= sizeof buffer)
        return -1;

    size_t position = 0;
    while (position < (size_t)length) {
        ssize_t written = send(fd, buffer + position, (size_t)length - position,
                               MSG_NOSIGNAL);
        if (written < 0 && errno == EINTR)
            continue;
        if (written <= 0)
            return -1;
        position += (size_t)written;
    }
    return 0;
}

static int validate_text(const char *value, size_t max_bytes, int multiline)
{
    const unsigned char *p = (const unsigned char *)value;
    size_t length = strlen(value);
    if (!length || length > max_bytes)
        return 0;
    if (multiline ? strspn(value, " \r\n\t") == length :
                    p[0] == ' ' || p[length - 1] == ' ')
        return 0;
    while (*p) {
        unsigned int code = *p++;
        unsigned int minimum = 0;
        int continuation = 0;
        if (code >= 0xc2 && code <= 0xdf) {
            code &= 0x1f;
            minimum = 0x80;
            continuation = 1;
        } else if (code >= 0xe0 && code <= 0xef) {
            code &= 0x0f;
            minimum = 0x800;
            continuation = 2;
        } else if (code >= 0xf0 && code <= 0xf4) {
            code &= 7;
            minimum = 0x10000;
            continuation = 3;
        } else if (code >= 0x80) {
            return 0;
        }
        while (continuation-- > 0) {
            if ((*p & 0xc0) != 0x80)
                return 0;
            code = (code << 6) | (*p++ & 0x3f);
        }
        if (multiline && (code == '\t' || code == '\n' || (code == '\r' && *p == '\n')))
            continue;
        if (code < minimum || code < 32 || (code >= 127 && code <= 159) ||
            (code >= 0xd800 && code <= 0xdfff) || code > 0x10ffff)
            return 0;
    }
    return 1;
}

int valid_text(const char *value, size_t max_bytes)
{
    return validate_text(value, max_bytes, 0);
}

int valid_multiline(const char *value, size_t max_bytes)
{
    return validate_text(value, max_bytes, 1);
}

int hex_decode(const char *text, unsigned char *out, size_t count)
{
    const char *digits = "0123456789abcdef";
    if (strlen(text) != count * 2)
        return 0;
    for (size_t index = 0; index < count; index++) {
        const char *high = strchr(digits, text[2 * index]);
        const char *low = strchr(digits, text[2 * index + 1]);
        if (!high || !low)
            return 0;
        out[index] = (unsigned char)(((high - digits) << 4) | (low - digits));
    }
    return 1;
}
