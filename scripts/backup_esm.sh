#!/bin/bash
# Backup the Nissan Z docs project (ESM archive + web front end + scripts) as one tarball:
#   1. tar.gz of the project (docs/, web/, bench/, port/, scripts/, top-level scripts; no .git/.secrets)
#   2. sha256
#   3. copy to PVE host   -> pve:/home/user/backups/
#   4. upload to Backblaze B2 (bucket-scoped key; bucket from ~/.hermes/secrets/b2_bucket) via rclone
#   5. verify: sha256 on PVE, and stream-hash the B2 object and compare
# Usage: scripts/backup_esm.sh
set -euo pipefail
STAMP=$(date -u +%F)
PROJ=/home/user/projects/nissan-z-openpilot
OUT=/home/user/nissan-z-docs-site-$STAMP.tar.gz
DEST_HOST=${DEST_HOST:-pve}
DEST_DIR=${DEST_DIR:-/home/user/backups}
RCLONE=~/.local/bin/rclone
RCLONE_CONF=~/.hermes/secrets/rclone-b2.conf
BUCKET_FILE=~/.hermes/secrets/b2_bucket

echo "== tar $PROJ -> $OUT"
tar -C "$PROJ" --exclude=.git --exclude=.secrets --exclude=__pycache__ --exclude='*.pyc' --exclude='*.log' \
    -czf "$OUT" README.md research.md docs web bench port scripts \
    crawl.py download_esm.py asset_dl.py esm_index.py make_text.py
( cd /home/user && sha256sum "$(basename "$OUT")" ) > "$OUT.sha256"
ls -lh "$OUT"; cat "$OUT.sha256"

echo "== copy to $DEST_HOST:$DEST_DIR"
ssh "$DEST_HOST" "mkdir -p $DEST_DIR"
scp -q "$OUT" "$OUT.sha256" "$DEST_HOST:$DEST_DIR/"
L=$(sha256sum "$OUT" | awk '{print $1}')
R=$(ssh "$DEST_HOST" "sha256sum $DEST_DIR/$(basename "$OUT")" | awk '{print $1}')
echo "pve sha256: $R"; [ "$L" = "$R" ] && echo "PVE OK" || { echo "PVE MISMATCH"; exit 1; }

if [ -f "$RCLONE_CONF" ] && [ -f "$BUCKET_FILE" ]; then
  BUCKET=$(cat "$BUCKET_FILE")
  echo "== upload to B2 bucket $BUCKET"
  "$RCLONE" --config "$RCLONE_CONF" copy "$OUT" "nissanz:$BUCKET"
  "$RCLONE" --config "$RCLONE_CONF" copy "$OUT.sha256" "nissanz:$BUCKET"
  echo "== verify B2 object sha256 (stream)"
  B2=$( "$RCLONE" --config "$RCLONE_CONF" cat "nissanz:$BUCKET/$(basename "$OUT")" | sha256sum | awk '{print $1}' )
  echo "b2  sha256: $B2"
  [ "$L" = "$B2" ] && echo "B2 OK" || { echo "B2 MISMATCH"; exit 1; }
  "$RCLONE" --config "$RCLONE_CONF" lsl "nissanz:$BUCKET"
else
  echo "NOTE: no rclone config/bucket file -> B2 step skipped (offsite pending)."
fi
