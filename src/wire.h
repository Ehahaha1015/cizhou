#ifndef WIRE_H
#define WIRE_H
#include <stddef.h>
#define LINE_MAX_BYTES 8192

typedef struct {
    int fd;
    unsigned char buffer[4096];
    size_t offset, used;
} Wire;

/* 1 line, 0 EOF, -1 transport error, -2 invalid or oversized line. */
int wire_read(Wire *wire, char line[LINE_MAX_BYTES + 1]);
int wire_send(int fd, const char *format, ...);
int valid_text(const char *value, size_t max_bytes);
int valid_multiline(const char *value, size_t max_bytes);
int hex_decode(const char *text, unsigned char *out, size_t count);
#endif
