#ifndef TRANSLATE_H
#define TRANSLATE_H

#define TRANS_INPUT_MAX 5700
#define TRANS_OUTPUT_MAX 16384
#define TRANS_CHUNK 3072

int translate_configured(const char *key_file);
int translate_request(int fd, const char *key_file, const char *source,
                      const char *target, const char *encoded);
#endif
