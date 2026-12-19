#!/usr/bin/env bash
# Back up the dashboard database and reports to deploy/backups/, keeping 14 days.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$REPO_DIR/deploy/.env.web"
COMPOSE=(docker compose -f "$REPO_DIR/deploy/docker-compose.web.yml" --env-file "$ENV_FILE")
DEST="$REPO_DIR/deploy/backups"
STAMP="$(date -u +%Y%m%d-%H%M%S)"
mkdir -p "$DEST" && chmod 700 "$DEST"

# A consistent copy of the live database, made inside the container.
"${COMPOSE[@]}" exec -T web python -c "
import sqlite3
src = sqlite3.connect('/data/dashboard.sqlite3')
dst = sqlite3.connect('/data/backup.sqlite3')
src.backup(dst); dst.close(); src.close()
"
"${COMPOSE[@]}" exec -T web tar -czf - -C /data backup.sqlite3 runs > "$DEST/ta-web-$STAMP.tar.gz"
"${COMPOSE[@]}" exec -T web rm -f /data/backup.sqlite3
cp "$ENV_FILE" "$DEST/env-$STAMP.web"
chmod 600 "$DEST"/*

find "$DEST" -type f -mtime +14 -delete
echo "$(date -u +%FT%TZ) backup written: $DEST/ta-web-$STAMP.tar.gz"
