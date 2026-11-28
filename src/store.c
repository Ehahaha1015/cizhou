#include "store.h"
#include "wire.h"
#include <stdio.h>
#include <string.h>

const char *const directions[4] = { "zh-en", "zh-zh", "en-zh", "en-en" };

int valid_direction(const char *direction)
{
    for (int index = 0; index < 4; index++)
        if (strcmp(direction, directions[index]) == 0)
            return 1;
    return 0;
}

static int execute(sqlite3 *db, const char *sql)
{
    return sqlite3_exec(db, sql, NULL, NULL, NULL) == SQLITE_OK ? 0 : -1;
}

int store_open(sqlite3 **db, const char *path)
{
    if (sqlite3_open_v2(path, db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE,
                        NULL) != SQLITE_OK)
        return -1;
    return sqlite3_busy_timeout(*db, 5000) == SQLITE_OK ? 0 : -1;
}

static sqlite3_stmt *prepare(sqlite3 *db, const char *sql)
{
    sqlite3_stmt *statement = NULL;
    if (sqlite3_prepare_v2(db, sql, -1, &statement, NULL) != SQLITE_OK)
        return NULL;
    return statement;
}

static void bind_text(sqlite3_stmt *statement, int column, const char *value)
{
    sqlite3_bind_text(statement, column, value, -1, SQLITE_TRANSIENT);
}

static int change(sqlite3_stmt *statement)
{
    int result = sqlite3_step(statement);
    sqlite3_finalize(statement);
    return result == SQLITE_DONE ? 0 : -1;
}

static int put(sqlite3 *db, const Entry *entry, int seed)
{
    const char *sql = seed ?
        "INSERT INTO entry VALUES (?1,?2,?3,?4) ON CONFLICT(dir,term) DO NOTHING" :
        "INSERT INTO entry VALUES (?1,?2,?3,?4) ON CONFLICT(dir,term) DO UPDATE "
        "SET term=excluded.term, definition=excluded.definition, example=excluded.example";
    sqlite3_stmt *statement = prepare(db, sql);
    if (!statement)
        return -1;
    bind_text(statement, 1, entry->direction);
    bind_text(statement, 2, entry->term);
    bind_text(statement, 3, entry->definition);
    bind_text(statement, 4, entry->example);
    return change(statement);
}

static int seed_entries(sqlite3 *db, const char *seed_path, const char *marker)
{
    sqlite3_stmt *check = prepare(db, "SELECT 1 FROM meta WHERE key=?1");
    if (!check)
        return -1;
    bind_text(check, 1, marker);
    int status = sqlite3_step(check);
    sqlite3_finalize(check);
    if (status == SQLITE_ROW)
        return 0;
    FILE *file = status == SQLITE_DONE ? fopen(seed_path, "r") : NULL;
    if (!file)
        return -1;

    int result = -1;
    char line[TERM_MAX + DEFINITION_MAX + EXAMPLE_MAX + 32];
    unsigned int inserted = 0;
    while (fgets(line, sizeof line, file)) {
        char *newline = strpbrk(line, "\r\n");
        if (!newline && !feof(file))
            goto done;
        if (newline)
            *newline = '\0';
        if (line[0] == '#' || !line[0])
            continue;
        char *term = strchr(line, '\t');
        char *definition = term ? strchr(term + 1, '\t') : NULL;
        char *example = definition ? strchr(definition + 1, '\t') : NULL;
        if (!example)
            goto done;
        *term++ = *definition++ = *example++ = '\0';
        if (!valid_direction(line) || !valid_text(term, TERM_MAX) ||
            !valid_text(definition, DEFINITION_MAX) ||
            (*example && !valid_text(example, EXAMPLE_MAX)))
            goto done;
        Entry entry;
        strcpy(entry.direction, line);
        strcpy(entry.term, term);
        strcpy(entry.definition, definition);
        strcpy(entry.example, example);
        if (put(db, &entry, 1))
            goto done;
        inserted++;
    }
    if (!ferror(file) && inserted) {
        sqlite3_stmt *record = prepare(db, "INSERT INTO meta VALUES (?1)");
        if (record) {
            bind_text(record, 1, marker);
            result = change(record);
        }
    }

done:
    fclose(file);
    if (result)
        fprintf(stderr, "Could not import dictionary seed: %s\n", seed_path);
    return result;
}

int store_init(const char *path, const char *seed_path, const char *lexicon_path)
{
    static const char *schema =
        "CREATE TABLE IF NOT EXISTS entry ("
        "dir TEXT NOT NULL CHECK(dir IN ('zh-en','zh-zh','en-zh','en-en')), "
        "term TEXT COLLATE NOCASE NOT NULL, definition TEXT NOT NULL, "
        "example TEXT NOT NULL, PRIMARY KEY(dir,term));"
        "CREATE TABLE IF NOT EXISTS history ("
        "id INTEGER PRIMARY KEY, profile TEXT NOT NULL, "
        "created TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')), "
        "dir TEXT NOT NULL, term TEXT NOT NULL, hit INTEGER NOT NULL CHECK(hit IN (0,1)));"
        "CREATE INDEX IF NOT EXISTS history_profile ON history(profile,id DESC);"
        "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY);";
    sqlite3 *db = NULL;
    int result = -1;
    if (!store_open(&db, path) && !execute(db, "PRAGMA journal_mode=WAL") &&
        !execute(db, "BEGIN IMMEDIATE") && !execute(db, schema) &&
        !seed_entries(db, seed_path, "seed-v1") &&
        (!lexicon_path || !seed_entries(db, lexicon_path, "open-lexicons-v1")))
        result = execute(db, "COMMIT");

    if (result && db) {
        fprintf(stderr, "Database initialization failed (%s), check %s\n",
                sqlite3_errmsg(db), seed_path);
        execute(db, "ROLLBACK");
    }
    sqlite3_close(db);
    return result;
}

static void read_entry(sqlite3_stmt *statement, Entry *entry)
{
    snprintf(entry->direction, sizeof entry->direction, "%s", sqlite3_column_text(statement, 0));
    snprintf(entry->term, sizeof entry->term, "%s", sqlite3_column_text(statement, 1));
    snprintf(entry->definition, sizeof entry->definition, "%s", sqlite3_column_text(statement, 2));
    snprintf(entry->example, sizeof entry->example, "%s", sqlite3_column_text(statement, 3));
}

int store_lookup(sqlite3 *db, const char *profile, const char *direction,
                 const char *term, Entry *entry)
{
    if (execute(db, "BEGIN IMMEDIATE"))
        return -1;
    sqlite3_stmt *query = prepare(db, "SELECT * FROM entry WHERE dir=?1 AND term=?2");
    if (!query)
        goto failed;
    bind_text(query, 1, direction);
    bind_text(query, 2, term);
    int status = sqlite3_step(query);
    if (status == SQLITE_ROW)
        read_entry(query, entry);
    sqlite3_finalize(query);
    if (status != SQLITE_ROW && status != SQLITE_DONE)
        goto failed;
    int found = status == SQLITE_ROW;

    sqlite3_stmt *insert = prepare(db, "INSERT INTO history(profile,dir,term,hit) VALUES(?1,?2,?3,?4)");
    if (!insert)
        goto failed;
    bind_text(insert, 1, profile);
    bind_text(insert, 2, direction);
    bind_text(insert, 3, term);
    sqlite3_bind_int(insert, 4, found);
    if (change(insert))
        goto failed;

    sqlite3_stmt *trim = prepare(db, "DELETE FROM history WHERE profile=?1 AND id <= "
        "(SELECT id FROM history WHERE profile=?1 ORDER BY id DESC LIMIT 1 OFFSET ?2)");
    if (!trim)
        goto failed;
    bind_text(trim, 1, profile);
    sqlite3_bind_int(trim, 2, HISTORY_KEEP);
    if (change(trim) || execute(db, "COMMIT"))
        goto failed;
    return found;

failed:
    execute(db, "ROLLBACK");
    return -1;
}

int store_prefix(sqlite3 *db, const char *direction, const char *prefix, int limit, Entry *rows)
{
    sqlite3_stmt *statement = prepare(db, "SELECT * FROM entry WHERE dir=?1 "
        "AND term LIKE ?2 ESCAPE '\\' ORDER BY term COLLATE NOCASE LIMIT ?3");
    if (!statement)
        return -1;
    char pattern[TERM_MAX * 2 + 2];
    size_t length = 0;
    for (; *prefix; prefix++) {
        if (*prefix == '%' || *prefix == '_' || *prefix == '\\')
            pattern[length++] = '\\';
        pattern[length++] = *prefix;
    }
    pattern[length++] = '%';
    pattern[length] = '\0';
    bind_text(statement, 1, direction);
    bind_text(statement, 2, pattern);
    sqlite3_bind_int(statement, 3, limit);
    int count = 0, status;
    while ((status = sqlite3_step(statement)) == SQLITE_ROW)
        read_entry(statement, &rows[count++]);
    sqlite3_finalize(statement);
    return status == SQLITE_DONE ? count : -1;
}

int store_history(sqlite3 *db, const char *profile, int limit, History *rows)
{
    sqlite3_stmt *statement = prepare(db, "SELECT created,dir,term,hit FROM history "
        "WHERE profile=?1 ORDER BY id DESC LIMIT ?2");
    if (!statement)
        return -1;
    bind_text(statement, 1, profile);
    sqlite3_bind_int(statement, 2, limit);
    int count = 0, status;
    while ((status = sqlite3_step(statement)) == SQLITE_ROW) {
        History *row = &rows[count++];
        snprintf(row->time, sizeof row->time, "%s", sqlite3_column_text(statement, 0));
        snprintf(row->direction, sizeof row->direction, "%s", sqlite3_column_text(statement, 1));
        snprintf(row->term, sizeof row->term, "%s", sqlite3_column_text(statement, 2));
        row->hit = sqlite3_column_int(statement, 3);
    }
    sqlite3_finalize(statement);
    return status == SQLITE_DONE ? count : -1;
}

int store_counts(sqlite3 *db, int counts[4])
{
    sqlite3_stmt *statement = prepare(db, "SELECT dir,COUNT(*) FROM entry GROUP BY dir");
    if (!statement)
        return -1;
    int status;
    while ((status = sqlite3_step(statement)) == SQLITE_ROW)
        for (int index = 0; index < 4; index++)
            if (strcmp(directions[index], (const char *)sqlite3_column_text(statement, 0)) == 0)
                counts[index] = sqlite3_column_int(statement, 1);
    sqlite3_finalize(statement);
    return status == SQLITE_DONE ? 0 : -1;
}

int store_put(sqlite3 *db, const Entry *entry)
{
    return put(db, entry, 0);
}

int store_delete(sqlite3 *db, const char *direction, const char *term)
{
    sqlite3_stmt *statement = prepare(db, "DELETE FROM entry WHERE dir=?1 AND term=?2");
    if (!statement)
        return -1;
    bind_text(statement, 1, direction);
    bind_text(statement, 2, term);
    return change(statement) ? -1 : sqlite3_changes(db);
}
