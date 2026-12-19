#!/usr/bin/env bash
# One-command setup of the hosted dashboard on a fresh Ubuntu 24.04 server.
#
#   git clone <your repository URL> /opt/ta-web && cd /opt/ta-web
#   sudo ./deploy/install.sh --domain reports.example.com --admin-email you@example.com \
#        [--brand-name "Acme Research"] [--acme-email you@example.com]
#
# Point the domain's DNS A record at this server BEFORE running, so HTTPS works.
# Safe to run again: it keeps an existing deploy/.env.web and accounts.
set -euo pipefail

DOMAIN=""
ADMIN_EMAIL=""
ACME_EMAIL=""
BRAND_NAME=""

usage() { sed -n '2,10p' "$0"; exit 1; }
while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain) DOMAIN="${2:-}"; shift 2 ;;
    --admin-email) ADMIN_EMAIL="${2:-}"; shift 2 ;;
    --acme-email) ACME_EMAIL="${2:-}"; shift 2 ;;
    --brand-name) BRAND_NAME="${2:-}"; shift 2 ;;
    -h|--help) usage ;;
    *) echo "Unknown option: $1"; usage ;;
  esac
done

[[ $EUID -eq 0 ]] || { echo "Run with sudo."; exit 1; }
[[ -n "$DOMAIN" && -n "$ADMIN_EMAIL" ]] || usage
[[ "$DOMAIN" =~ ^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] || { echo "Invalid domain: $DOMAIN"; exit 1; }
[[ "$ADMIN_EMAIL" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]] || { echo "Invalid email: $ADMIN_EMAIL"; exit 1; }
ACME_EMAIL="${ACME_EMAIL:-$ADMIN_EMAIL}"

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$REPO_DIR/deploy/.env.web"
COMPOSE=(docker compose -f "$REPO_DIR/deploy/docker-compose.web.yml" --env-file "$ENV_FILE")

echo "==> Installing system packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q docker.io docker-compose-v2 ufw unattended-upgrades sqlite3 openssl
systemctl enable --now docker

echo "==> Turning on automatic security updates"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF

echo "==> Firewall: allowing SSH, HTTP and HTTPS only"
ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw allow 443/udp >/dev/null
ufw --force enable >/dev/null

set_env() {  # set_env KEY VALUE: replace or append a line in the env file
  local key="$1" value="$2"
  if grep -q "^${key}=" "$ENV_FILE"; then
    local escaped
    escaped=$(printf '%s' "$value" | sed -e 's/[\/&|]/\\&/g')
    sed -i "s|^${key}=.*|${key}=${escaped}|" "$ENV_FILE"
  else
    printf '%s=%s\n' "$key" "$value" >> "$ENV_FILE"
  fi
}

if [[ ! -f "$ENV_FILE" ]]; then
  echo "==> Creating deploy/.env.web"
  cp "$REPO_DIR/deploy/.env.web.example" "$ENV_FILE"
  set_env TA_WEB_SECRET_KEY "$(openssl rand -base64 48 | tr -d '\n/+=' )"
  set_env DOMAIN "$DOMAIN"
  set_env ACME_EMAIL "$ACME_EMAIL"
  set_env TA_WEB_BASE_URL "https://$DOMAIN"
  [[ -n "$BRAND_NAME" ]] && set_env TA_WEB_BRAND_NAME "$BRAND_NAME"
else
  echo "==> Keeping existing deploy/.env.web"
fi
chmod 600 "$ENV_FILE"

echo "==> Building and starting (first build takes a few minutes)"
"${COMPOSE[@]}" up -d --build

echo "==> Waiting for the dashboard to start"
for _ in $(seq 1 30); do
  if "${COMPOSE[@]}" exec -T web python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)" 2>/dev/null; then
    break
  fi
  sleep 2
done

echo "==> Admin account"
USERS="$("${COMPOSE[@]}" exec -T web tradingagents-web list-users)"
if grep -qi " $ADMIN_EMAIL\$" <<<"$USERS"; then
  echo "    $ADMIN_EMAIL already exists (use deploy/ta-web reset-password to change it)."
else
  "${COMPOSE[@]}" exec -T web tradingagents-web create-user "$ADMIN_EMAIL" --admin --generate
fi

echo "==> Scheduling nightly backups (03:15, keeps 14 days)"
cat > /etc/cron.d/ta-web-backup <<CRON
15 3 * * * root $REPO_DIR/deploy/backup.sh >> /var/log/ta-web-backup.log 2>&1
CRON
chmod 644 /etc/cron.d/ta-web-backup

cat <<DONE

Done. Open https://$DOMAIN and sign in as $ADMIN_EMAIL with the temporary
password above, then change it under "Password".

  Add clients:     in the dashboard under "Clients", or: sudo deploy/ta-web create-user client@example.com --generate
  Update the app:  sudo deploy/update.sh
  Back up now:     sudo deploy/backup.sh
  View logs:       sudo deploy/ta-web logs
DONE
