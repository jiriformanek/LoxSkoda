#!/bin/sh
# Deploy a local checkout or extracted archive to a service directory on the NAS.
set -eu
SOURCE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
DEST=${1:?Usage: deploy.sh /volume1/services/loxskoda}
case "$DEST" in /volume[0-9]*/*) ;; *) echo 'Use an absolute Synology volume directory'; exit 2;; esac
mkdir -p "$DEST"
DEST=$(CDPATH= cd -- "$DEST" && pwd)
if [ "$SOURCE" = "$DEST" ]; then echo 'Source and destination must differ'; exit 2; fi
if [ -x "$DEST/scripts/service.sh" ]; then "$DEST/scripts/service.sh" stop; fi
# Explicit allowlist keeps credentials, workbooks, and local environments out of deployments.
for entry in loxskoda static scripts config.example.json requirements.txt requirements.lock skoda_service.py README.md LICENSE.original; do
    if [ -e "$SOURCE/$entry" ]; then cp -R "$SOURCE/$entry" "$DEST/"; fi
done
chmod +x "$DEST"/scripts/*.sh
if [ ! -f "$DEST/config.json" ]; then
    (umask 077; cp "$DEST/config.example.json" "$DEST/config.json")
fi
PYTHON=${PYTHON:-python3.9} "$DEST/scripts/setup.sh"
echo "Edit $DEST/config.json, then run $DEST/scripts/service.sh start"
