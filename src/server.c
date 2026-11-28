#include "store.h"
#include "translate.h"
#include "wire.h"
#include <arpa/inet.h>
#include <errno.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#define CLIENT_MAX 16
#define PROFILE_HEX 32
#define SALT_BYTES 16
#define HASH_BYTES 32
#define KDF_ROUNDS 600000

typedef struct {
    const char *database;
    const char *deepseek_key_file;
    unsigned char salt[SALT_BYTES], hash[HASH_BYTES];
    int admin_enabled;
} Config;

typedef struct {
    int fd;
    int admin, attempts;
    char profile[PROFILE_HEX + 1];
    sqlite3 *db;
    const Config *config;
} Client;

static pthread_mutex_t slots_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t slots_changed = PTHREAD_COND_INITIALIZER;
static int slots[CLIENT_MAX];
static int signal_pipe[2];
static volatile sig_atomic_t stopping;

static void stop(int sig)
{
    (void)sig;
    int saved = errno;
    if (!stopping) {
        stopping = 1;
        ssize_t written = write(signal_pipe[1], "x", 1);
        (void)written;
    }
    errno = saved;
}

static int error(int fd, const char *kind, const char *message)
{
    return wire_send(fd, "ERR\t%s\t%s\n", kind, message);
}

static int number(const char *s, int maximum)
{
    int result = 0;
    for (; *s >= '0' && *s <= '9'; s++) {
        result = result * 10 + (*s - '0');
        if (result > maximum)
            return 0;
    }
    return *s ? 0 : result;
}

static int entry_row(int fd, const Entry *entry)
{
    return wire_send(fd, "ROW\t%s\t%s\t%s\t%s\n", entry->direction, entry->term,
                     entry->definition, entry->example);
}

static int login(Client *client, const char *password)
{
    const Config *config = client->config;
    unsigned char digest[HASH_BYTES];
    if (!config->admin_enabled)
        return error(client->fd, "DISABLED", "未配置管理员");
    if (client->attempts >= 3)
        return error(client->fd, "LOCKED", "登录次数已用完，请重连");
    client->admin = 0;
    client->attempts++;
    int derived = PKCS5_PBKDF2_HMAC(password, (int)strlen(password),
        config->salt, SALT_BYTES, KDF_ROUNDS, EVP_sha256(), HASH_BYTES, digest);
    int matched = derived && CRYPTO_memcmp(digest, config->hash, HASH_BYTES) == 0;
    OPENSSL_cleanse(digest, sizeof digest);
    if (!matched)
        return error(client->fd, "AUTH", "管理员口令错误");
    client->admin = 1;
    client->attempts = 0;
    return wire_send(client->fd, "OK\tADMIN\n");
}

/* Successful commands and recoverable errors keep the session open. */
static int dispatch(Client *client, char **fields, int count)
{
    int fd = client->fd;
    char *verb = fields[0];
    if (strcmp(verb, "HELLO") == 0 && count == 2) {
        unsigned char profile[PROFILE_HEX / 2];
        if (client->profile[0] || !hex_decode(fields[1], profile, sizeof profile))
            return error(fd, "INPUT", "无效或重复的档案标识");
        strcpy(client->profile, fields[1]);
        return wire_send(fd, "OK\tHELLO\t1\n");
    }
    if (!client->profile[0])
        return error(fd, "HELLO", "请先发送 HELLO");
    if (strcmp(verb, "AI_STATUS") == 0 && count == 1)
        return wire_send(fd, "OK\tAI_STATUS\t%d\n",
                         translate_configured(client->config->deepseek_key_file));
    if (strcmp(verb, "TRANSLATE") == 0 && count == 4)
        return translate_request(fd, client->config->deepseek_key_file,
                                 fields[1], fields[2], fields[3]);
    if (strcmp(verb, "LOGIN") == 0 && count == 2 && valid_text(fields[1], 128))
        return login(client, fields[1]);
    if (strcmp(verb, "LOGOUT") == 0 && count == 1) {
        client->admin = 0;
        return wire_send(fd, "OK\tGUEST\n");
    }
    if (strcmp(verb, "STATS") == 0 && count == 1) {
        int counts[4] = {0};
        if (store_counts(client->db, counts))
            return error(fd, "DB", "数据库暂不可用");
        return wire_send(fd, "OK\tSTATS\t%d\t%d\t%d\t%d\n",
                         counts[0], counts[1], counts[2], counts[3]);
    }
    if (strcmp(verb, "HISTORY") == 0 && count == 2) {
        int limit = number(fields[1], ROWS_MAX);
        if (!limit)
            return error(fd, "INPUT", "历史条数须为 1 至 100");
        History rows[ROWS_MAX];
        int length = store_history(client->db, client->profile, limit, rows);
        if (length < 0)
            return error(fd, "DB", "数据库暂不可用");
        if (wire_send(fd, "OK\tHISTORY\t%d\n", length))
            return -1;
        for (int i = 0; i < length; i++)
            if (wire_send(fd, "ROW\t%s\t%s\t%s\t%d\n", rows[i].time,
                          rows[i].direction, rows[i].term, rows[i].hit))
                return -1;
        return 0;
    }

    if (count < 3 || !valid_direction(fields[1]) || !valid_text(fields[2], TERM_MAX))
        return error(fd, "INPUT", "命令参数无效");
    const char *direction = fields[1], *term = fields[2];
    if (strcmp(verb, "LOOKUP") == 0 && count == 3) {
        Entry entry;
        int found = store_lookup(client->db, client->profile, direction, term, &entry);
        if (found < 0)
            return error(fd, "DB", "查词与历史写入未完成");
        if (wire_send(fd, "OK\tLOOKUP\t%d\n", found))
            return -1;
        return found ? entry_row(fd, &entry) : 0;
    }
    if (strcmp(verb, "PREFIX") == 0 && count == 4) {
        int limit = number(fields[3], 20);
        if (!limit)
            return error(fd, "INPUT", "联想条数须为 1 至 20");
        Entry rows[20];
        int length = store_prefix(client->db, direction, term, limit, rows);
        if (length < 0)
            return error(fd, "DB", "数据库暂不可用");
        if (wire_send(fd, "OK\tPREFIX\t%d\n", length))
            return -1;
        for (int i = 0; i < length; i++)
            if (entry_row(fd, &rows[i]))
                return -1;
        return 0;
    }
    int writing = strcmp(verb, "PUT") == 0 || strcmp(verb, "DELETE") == 0;
    if (writing && !client->admin)
        return error(fd, "FORBIDDEN", "请先登录管理员");
    if (strcmp(verb, "PUT") == 0 && count == 5 &&
        valid_text(fields[3], DEFINITION_MAX) &&
        (!fields[4][0] || valid_text(fields[4], EXAMPLE_MAX))) {
        Entry entry;
        strcpy(entry.direction, direction);
        strcpy(entry.term, term);
        strcpy(entry.definition, fields[3]);
        strcpy(entry.example, fields[4]);
        if (store_put(client->db, &entry))
            return error(fd, "DB", "词条写入失败");
        return wire_send(fd, "OK\tSAVED\n");
    }
    if (strcmp(verb, "DELETE") == 0 && count == 3) {
        int deleted = store_delete(client->db, direction, term);
        if (deleted < 0)
            return error(fd, "DB", "词条删除失败");
        return wire_send(fd, "OK\tDELETED\t%d\n", deleted);
    }
    return error(fd, "INPUT", "未知命令或字段不符合要求");
}

static void *handle_client(void *argument)
{
    Client *client = argument;
    const int fd = client->fd;
    Wire wire = {.fd = fd};
    char line[LINE_MAX_BYTES + 1];
    if (store_open(&client->db, client->config->database)) {
        error(fd, "DB", "数据库暂不可用");
    } else {
        int outcome;
        while ((outcome = wire_read(&wire, line)) == 1) {
            if (strcmp(line, "QUIT") == 0) {
                wire_send(fd, "OK\tBYE\n");
                break;
            }
            char *fields[6] = {line};
            int count = 1;
            for (char *p = line; *p && count < 6; p++)
                if (*p == '\t') {
                    *p = '\0';
                    fields[count++] = p + 1;
                }
            int sent = dispatch(client, fields, count);
            OPENSSL_cleanse(line, sizeof line);
            if (sent)
                break;
        }
        if (outcome == -2)
            error(fd, "FRAME", "请求行过长或包含非法字节");
    }
    OPENSSL_cleanse(&wire, sizeof wire);
    OPENSSL_cleanse(line, sizeof line);
    sqlite3_close(client->db);
    pthread_mutex_lock(&slots_lock);
    for (int i = 0; i < CLIENT_MAX; i++)
        if (slots[i] == fd)
            slots[i] = -1;
    close(fd);
    pthread_cond_signal(&slots_changed);
    pthread_mutex_unlock(&slots_lock);
    free(client);
    return NULL;
}

static void accept_client(int fd, const Config *config, pthread_attr_t *attributes)
{
    struct timeval timeout = { .tv_sec = 10 };
    if (setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout) < 0) {
        close(fd);
        return;
    }
    pthread_mutex_lock(&slots_lock);
    int position = 0;
    while (position < CLIENT_MAX && slots[position] >= 0)
        position++;
    if (position < CLIENT_MAX)
        slots[position] = fd;
    pthread_mutex_unlock(&slots_lock);
    if (position == CLIENT_MAX) {
        error(fd, "BUSY", "连接数已满，请稍后重试");
        close(fd);
        return;
    }
    Client *client = calloc(1, sizeof *client);
    pthread_t thread;
    if (client) {
        client->fd = fd;
        client->config = config;
        sigset_t signals, previous;
        sigemptyset(&signals);
        sigaddset(&signals, SIGINT);
        sigaddset(&signals, SIGTERM);
        pthread_sigmask(SIG_BLOCK, &signals, &previous);
        int created = pthread_create(&thread, attributes, handle_client, client);
        pthread_sigmask(SIG_SETMASK, &previous, NULL);
        if (created == 0)
            return;
    }
    free(client);
    error(fd, "BUSY", "无法创建工作线程");
    pthread_mutex_lock(&slots_lock);
    slots[position] = -1;
    close(fd);
    pthread_mutex_unlock(&slots_lock);
}

static int read_admin(Config *config, const char *path)
{
    FILE *file = fopen(path, "r");
    if (!file)
        return errno == ENOENT ? 0 : -1;
    char line[128];
    int present = fgets(line, sizeof line, file) != NULL;
    int extra = fgetc(file);
    fclose(file);
    if (!present || extra != EOF)
        return -1;
    line[strcspn(line, "\r\n")] = 0;
    char *separator = strchr(line, ':');
    if (!separator)
        return -1;
    *separator++ = '\0';
    config->admin_enabled = hex_decode(line, config->salt, SALT_BYTES) &&
                            hex_decode(separator, config->hash, HASH_BYTES);
    OPENSSL_cleanse(line, sizeof line);
    return config->admin_enabled ? 0 : -1;
}

int main(int argc, char **argv)
{
    if (argc != 5 && argc != 6) {
        fprintf(stderr, "Usage: %s PORT DATABASE SEED ADMIN_CONFIG [OPEN_LEXICON]\n", argv[0]);
        return EXIT_FAILURE;
    }
    int port = number(argv[1], 65535);
    if (!port) {
        fputs("Invalid TCP port\n", stderr);
        return EXIT_FAILURE;
    }
    Config config = { .database = argv[2], .deepseek_key_file = getenv("LINGO_DEEPSEEK_KEY_FILE") };
    if (read_admin(&config, argv[4])) {
        fputs("Invalid administrator configuration\n", stderr);
        return EXIT_FAILURE;
    }
    if (store_init(config.database, argv[3], argc == 6 ? argv[5] : NULL))
        return EXIT_FAILURE;

    int listener = socket(AF_INET, SOCK_STREAM, 0);
    if (listener < 0) {
        perror("socket");
        return EXIT_FAILURE;
    }
    int reuse = 1;
    struct sockaddr_in address = { .sin_family = AF_INET, .sin_port = htons(port),
                                   .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    if (setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof reuse) ||
        bind(listener, (struct sockaddr *)&address, sizeof address) ||
        listen(listener, 32) || pipe(signal_pipe)) {
        perror("listen");
        close(listener);
        return EXIT_FAILURE;
    }

    struct sigaction action = { .sa_handler = stop };
    sigemptyset(&action.sa_mask);
    sigaddset(&action.sa_mask, SIGINT);
    sigaddset(&action.sa_mask, SIGTERM);
    sigaction(SIGINT, &action, NULL);
    sigaction(SIGTERM, &action, NULL);
    for (int i = 0; i < CLIENT_MAX; i++)
        slots[i] = -1;
    pthread_attr_t attributes;
    pthread_attr_init(&attributes);
    pthread_attr_setdetachstate(&attributes, PTHREAD_CREATE_DETACHED);
    printf("READY 127.0.0.1:%d (max %d clients, admin %s)\n", port, CLIENT_MAX,
           config.admin_enabled ? "enabled" : "disabled");
    fflush(stdout);

    struct pollfd descriptors[] = {
        { .fd = listener, .events = POLLIN },
        { .fd = signal_pipe[0], .events = POLLIN }
    };
    while (!stopping) {
        int ready = poll(descriptors, 2, -1);
        if (ready < 0 && errno == EINTR)
            continue;
        if (ready < 0 || descriptors[1].revents)
            break;
        if (!(descriptors[0].revents & POLLIN))
            break;
        int fd = accept(listener, NULL, NULL);
        if (fd >= 0)
            accept_client(fd, &config, &attributes);
        else if (errno != EINTR) {
            perror("accept");
            break;
        }
    }

    close(listener);
    pthread_mutex_lock(&slots_lock);
    int active;
    do {
        active = 0;
        for (int i = 0; i < CLIENT_MAX; i++)
            if (slots[i] >= 0) {
                shutdown(slots[i], SHUT_RDWR);
                active++;
            }
        if (active)
            pthread_cond_wait(&slots_changed, &slots_lock);
    } while (active);
    pthread_mutex_unlock(&slots_lock);
    pthread_attr_destroy(&attributes);
    close(signal_pipe[0]);
    close(signal_pipe[1]);
    OPENSSL_cleanse(&config, sizeof config);
    puts("STOPPED");
    return EXIT_SUCCESS;
}
