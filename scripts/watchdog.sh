#!/bin/sh
# Optional DSM Task Scheduler job, every minute, under the service account.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if ! "$ROOT/scripts/service.sh" status >/dev/null 2>&1; then
    exec "$ROOT/scripts/service.sh" start
fi
