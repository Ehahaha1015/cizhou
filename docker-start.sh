#!/usr/bin/env bash
set -euo pipefail

bash run-platform serve &
backend=$!
bash run-platform web &
gateway=$!

cleanup() {
    kill -TERM "$backend" "$gateway" 2>/dev/null || true
    wait "$backend" "$gateway" 2>/dev/null || true
}

trap cleanup EXIT
trap 'exit 0' INT TERM

# An exit from either long-running process ends the container.
wait -n "$backend" "$gateway"
exit 1
