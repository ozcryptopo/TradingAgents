#!/usr/bin/env bash
# One-command setup of the hosted dashboard on a fresh Ubuntu 24.04 server.
#
#   git clone <your repository URL> /opt/ta-web && cd /opt/ta-web
#   sudo ./deploy/install.sh --domain reports.example.com --admin-email you@example.com \
#        [--brand-name "Acme Research"] [--acme-email you@example.com] [--skip-firewall]
#
# On a server that already runs other things: Docker that is already installed
# is reused, and the firewall is left alone if other services are listening
# (or with --skip-firewall). Ports 80 and 443 must be free.
#
# Point the domain's DNS A record at this server BEFORE running, so HTTPS works.
# Safe to run again: it keeps an existing deploy/.env.web and accounts.
set -euo pipefail

DOMAIN=""
ADMIN_EMAIL=""
ACME_EMAIL=""
BRAND_NAME=""
SKIP_FIREWALL=0

usage() { sed -n '2,14p' "$0"; exit 1; }
while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain) DOMAIN="${2:-}"; shift 2 ;;
    --admin-email) ADMIN_EMAIL="${2:-}"; shift 2 ;;
    --acme-email) ACME_EMAIL="${2:-}"; shift 2 ;;
    --brand-name) BRAND_NAME="${2:-}"; shift 2 ;;
    --skip-firewall) SKIP_FIREWALL=1; shift ;;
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

echo "==> Checking ports 80 and 443"
WEB_PORTS="$(ss -tlnpH | grep -E ':(80|443) ' || true)"
if [[ -n "$WEB_PORTS" ]]; then
  # Allowed only when it is this dashboard's own Caddy (a re-run of the installer).
  OURS="$(docker compose -f "$REPO_DIR/deploy/docker-compose.web.yml" --env-file "$ENV_FILE" ps -q caddy 2>/dev/null || true)"
  if [[ -z "$OURS" ]]; then
    echo "Something else is already using port 80 or 443:"
    echo "$WEB_PORTS"
    echo "Stop it, or use a different server, then run this again."
    exit 1
  fi
fi

echo "==> Installing system packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q ufw unattended-upgrades sqlite3 openssl
if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
  echo "    Docker with Compose is already installed: reusing it."
else
  apt-get install -y -q docker.io docker-compose-v2
fi
systemctl enable --now docker

echo "==> Turning on automatic security updates"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF

# Public TCP ports other than SSH, HTTP and HTTPS mean this server runs other
# things; enabling a deny-by-default firewall would cut them off.
OTHER_PORTS="$(ss -tlnH | awk '{print $4}' | grep -vE '^(127\.|\[::1\]|localhost)' \
  | sed -E 's/.*:([0-9]+)$/\1/' | grep -vxE '22|80|443' | sort -un | tr '\n' ' ')"
if [[ $SKIP_FIREWALL -eq 1 ]]; then
  echo "==> Firewall: skipped (--skip-firewall). Make sure ports 80 and 443 are open."
elif [[ "$(ufw status)" == *"Status: active"* ]]; then
  echo "==> Firewall already active: adding HTTP and HTTPS rules"
  ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw allow 443/udp >/dev/null
elif [[ -n "$OTHER_PORTS" ]]; then
  echo "==> Firewall: NOT enabled, because other services listen on ports: $OTHER_PORTS"
  echo "    Make sure ports 80 and 443 are reachable from the internet."
else
  echo "==> Firewall: allowing SSH, HTTP and HTTPS only"
  ufw allow OpenSSH >/dev/null
  ufw allow 80/tcp >/dev/null
  ufw allow 443/tcp >/dev/null
  ufw allow 443/udp >/dev/null
  ufw --force enable >/dev/null
fi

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
