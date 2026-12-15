#!/bin/bash
# Pack the local-only Nissan Z ESM archive (docs/esm, ~2.2 GB / ~30k files) into one tarball,
# checksum it, and copy it to the PVE host (~63 GB free on pve-root).
# Usage: scripts/backup_esm.sh
set -euo pipefail
STAMP=$(date -u +%F)
SRC=/home/user/projects/nissan-z-openpilot/docs
OUT=/home/user/nissan-z-esm-$STAMP.tar.gz
DEST_HOST=${DEST_HOST:-pve}
DEST_DIR=${DEST_DIR:-/home/user/backups}

echo "== tar $SRC/esm -> $OUT"
tar -C "$SRC" -czf "$OUT" esm
(cd /home/user && sha256sum "$(basename "$OUT")") > "$OUT.sha256"
ls -lh "$OUT"
cat "$OUT.sha256"

echo "== copy to $DEST_HOST:$DEST_DIR"
ssh "$DEST_HOST" "mkdir -p $DEST_DIR"
scp -q "$OUT" "$OUT.sha256" "$DEST_HOST:$DEST_DIR/"

echo "== verify"
LOCAL=$(sha256sum "$OUT" | awk '{print $1}')
REMOTE=$(ssh "$DEST_HOST" "sha256sum $DEST_DIR/$(basename "$OUT")" | awk '{print $1}')
echo "local : $LOCAL"
echo "remote: $REMOTE"
[ "$LOCAL" = "$REMOTE" ] && echo "OK — backup verified on $DEST_HOST" || { echo "MISMATCH"; exit 1; }

echo
echo "NOTE: this is a same-box copy (PVE LVM is the same physical host as LXC-hermes)."
echo "For offsite, upload $OUT to Cloudflare R2 (enable R2 in the dashboard first) or Backblaze B2."
