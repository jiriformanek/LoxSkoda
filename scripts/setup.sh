#!/bin/sh
# Install into a service-owned directory; Python must already exist on the NAS.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PYTHON=${PYTHON:-python3.9}
VENV_DIR=${VENV_DIR:-$ROOT/venv}
"$PYTHON" -c 'import sys; assert sys.version_info[:2] == (3, 9), "Python 3.9 is required"'
"$PYTHON" -m venv "$VENV_DIR"
if [ -d "$ROOT/wheels" ]; then
    "$VENV_DIR/bin/python" -m pip install --no-index --find-links "$ROOT/wheels" -r "$ROOT/requirements.lock"
else
    # Pydantic v1 supports a pure Python build, avoiding a compiler on DSM.
    SKIP_CYTHON=1 "$VENV_DIR/bin/python" -m pip install --no-binary=pydantic -r "$ROOT/requirements.lock"
fi
printf 'Runtime ready: %s\n' "$VENV_DIR/bin/python"
