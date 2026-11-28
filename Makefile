CC ?= gcc
CPPFLAGS += -D_POSIX_C_SOURCE=200809L
CFLAGS ?= -O2 -g
CFLAGS += -std=c17 -Wall -Wextra -Wpedantic -pthread
LDLIBS += -lsqlite3 -lcrypto -lcurl -ljson-c -pthread
BUILD := build
SOURCES := src/server.c src/wire.c src/store.c src/translate.c
HEADERS := src/wire.h src/store.h src/translate.h

.PHONY: all test clean
all: $(BUILD)/lingoserver

$(BUILD)/lingoserver: $(SOURCES) $(HEADERS)
	mkdir -p $(BUILD)
	$(CC) $(CPPFLAGS) $(CFLAGS) $(LDFLAGS) $(SOURCES) -o $@ $(LDLIBS)

test: all
	python3 -m unittest discover -s tests -v

clean:
	rm -f $(BUILD)/lingoserver
