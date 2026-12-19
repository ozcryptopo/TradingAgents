#!/usr/bin/env bash
# Pull the latest code, back up, rebuild and restart the dashboard.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE=(docker compose -f "$REPO_DIR/deploy/docker-compose.web.yml" --env-file "$REPO_DIR/deploy/.env.web")

echo "==> Backing up first"
"$REPO_DIR/deploy/backup.sh"
echo "==> Pulling latest code"
git -C "$REPO_DIR" pull --ff-only
echo "==> Rebuilding and restarting"
"${COMPOSE[@]}" up -d --build
docker image prune -f >/dev/null
echo "==> Updated."
