#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec "${LOXSKODA_PYTHON:-$ROOT/venv/bin/python}" "$ROOT/scripts/stats.py" "$@"
