#!/usr/bin/env bash
# Automated MongoDB + Encrypted Storage Backup for OncoCircle AI
set -euo pipefail

BACKUP_ROOT="${1:-./backups}"
KEEP_DAYS="${KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d_%H%M%S)"
DEST="${BACKUP_ROOT}/${STAMP}"
mkdir -p "$DEST"

echo "[1/3] Dumping MongoDB database..."
docker exec lan-messenger-mongo mongodump --db lan_messenger --archive=/tmp/mongo.archive.gz --gzip
docker cp lan-messenger-mongo:/tmp/mongo.archive.gz "${DEST}/mongo.archive.gz"
docker exec lan-messenger-mongo rm -f /tmp/mongo.archive.gz

echo "[2/3] Archiving encrypted ./storage vault..."
if [ -d "./storage" ]; then
  tar -czf "${DEST}/encrypted_storage.tar.gz" ./storage
fi

echo "[3/3] Pruning backups older than ${KEEP_DAYS} days..."
find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP_DAYS" -exec rm -rf {} +

echo "Backup complete: $DEST"
