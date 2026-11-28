#ifndef STORE_H
#define STORE_H
#include <sqlite3.h>

#define TERM_MAX 120
#define DEFINITION_MAX 6000
#define EXAMPLE_MAX 400
#define ROWS_MAX 100
#define HISTORY_KEEP 1000

typedef struct {
    char direction[6];
    char term[TERM_MAX + 1];
    char definition[DEFINITION_MAX + 1];
    char example[EXAMPLE_MAX + 1];
} Entry;

typedef struct {
    char time[25];
    char direction[6];
    char term[TERM_MAX + 1];
    int hit;
} History;

extern const char *const directions[4];
int valid_direction(const char *direction);
int store_open(sqlite3 **db, const char *path);
int store_init(const char *path, const char *seed_path, const char *lexicon_path);
int store_lookup(sqlite3 *db, const char *profile, const char *direction,
                 const char *term, Entry *entry);
int store_prefix(sqlite3 *db, const char *direction, const char *prefix,
                 int limit, Entry *rows);
int store_history(sqlite3 *db, const char *profile, int limit, History *rows);
int store_counts(sqlite3 *db, int counts[4]);
int store_put(sqlite3 *db, const Entry *entry);
int store_delete(sqlite3 *db, const char *direction, const char *term);
#endif
