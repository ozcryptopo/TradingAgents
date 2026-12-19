# Hosted dashboard: operator guide

This is the guide for **you**, the person running the service. It covers the
three ways to sell it, installing a server, white-labeling, managing clients,
updates and backups. The guide you send to clients is
[CLIENT_SETUP_GUIDE.md](CLIENT_SETUP_GUIDE.md).

## What clients get

A private website (for example `https://reports.yourbrand.com`) where they:

- sign in with their own account,
- type a ticker (stocks, ETFs, crypto such as `BTC-USD`) and get a full
  multi-agent AI research report in 5–20 minutes,
- keep a watchlist of up to 10 tickers that runs automatically every day,
- optionally get an email when each report is ready.

Each client uses **their own AI provider API key**, so they pay the AI costs
directly. They can use **OpenRouter** (one key for hundreds of models, the easiest
choice for most clients) or go direct to OpenAI, Anthropic, Google, DeepSeek, xAI
or Mistral. Keys are encrypted on the server, and each analysis runs in a separate
process that only sees that client's key and always talks to that provider's
official address.

With OpenRouter, clients type two model IDs from
[openrouter.ai/models](https://openrouter.ai/models): a stronger "deep-thinking"
model and a cheaper "fast" model. The fast model makes most of the calls, so a
cheap one there keeps report costs down. The settings page suggests the newest
models from the main AI companies.

## Packages and pricing

| Package | What it is | Price | Server paid by |
|---|---|---|---|
| Setup | Install TradingAgents on the client's own computer | $40–120 one time | — |
| Shared hosting | An account on your shared server | $25–40/month | You (about $2–6/client) |
| **Private server** | Their own server, their own domain | $150–300 setup + **$49.87/month** management | **Client** |
| Custom app | Private server, white-labeled with their brand | $300–600 build + $50–75/month | Client |

For private servers, the **client opens the cloud account in their own name** and
adds you as a team member (see the client guide). If they stop paying, you remove
yourself and are never left with their server bill.

Always keep "for research and education only, not financial advice" in your
listings. The dashboard shows it on every page.

> **Fiverr rule:** Fiverr forbids taking payment outside Fiverr from clients you
> met there. Bill monthly management for Fiverr clients through Fiverr (recurring
> or repeat orders), not your own checkout.

## Server size

| Clients on one server | Suggested server | Approx. cost |
|---|---|---|
| Private server (1 client) | 2 GB RAM, 1–2 vCPU | $6–12/month |
| Shared, up to ~25 clients | 4 GB RAM, 2 vCPU | $12–24/month |
| Shared, 25–75 clients | 8 GB RAM, 4 vCPU (set `TA_WEB_MAX_CONCURRENT_RUNS=4`) | $24–48/month |

The AI work happens at the client's AI provider, so the server mostly waits.
Each analysis that runs at once needs about 0.5–1 GB of RAM.

## Installing a server (shared or private)

Works on a fresh **Ubuntu 24.04** server from any provider (DigitalOcean,
Hetzner, Vultr, Linode, AWS Lightsail and so on).

1. **Point the domain at the server.** In the domain's DNS settings, add an
   `A` record for the name you want (for example `reports`) with the server's
   IP address. Wait until `ping reports.yourbrand.com` shows that IP.
2. **Sign in to the server** with SSH and run:

   ```bash
   sudo apt-get update && sudo apt-get install -y git
   sudo git clone <your repository URL> /opt/ta-web
   cd /opt/ta-web
   sudo ./deploy/install.sh --domain reports.yourbrand.com \
        --admin-email you@example.com --brand-name "Your Brand Research"
   ```

   If your repository is private, clone it with a read-only deploy key or token.
3. The installer prints a **temporary admin password**. Open
   `https://reports.yourbrand.com`, sign in, and change it under **Password**.

The installer:

- installs Docker, turns on automatic security updates, and sets the firewall
  to allow only SSH, HTTP and HTTPS,
- generates a secret key in `deploy/.env.web` (readable by root only),
- starts the dashboard behind Caddy, which gets and renews the HTTPS
  certificate automatically,
- schedules a nightly backup at 03:15 server time, keeping 14 days.

Running it again is safe: it keeps the existing settings and accounts.

## White-labeling

Edit `deploy/.env.web` on the server, then run `sudo deploy/ta-web restart`:

| Setting | Example |
|---|---|
| `TA_WEB_BRAND_NAME` | `Acme Research` |
| `TA_WEB_BRAND_TAGLINE` | `AI equity research for Acme members` |
| `TA_WEB_BRAND_LOGO_URL` | `https://acme.com/logo.png` (about 32 px tall) |
| `TA_WEB_BRAND_PRIMARY_COLOR` | `#e4572e` (buttons and links) |
| `TA_WEB_BRAND_ACCENT_COLOR` | `#1b1b3a` (top bar) |
| `TA_WEB_BRAND_SUPPORT_EMAIL` | `help@acme.com` |
| `TA_WEB_BRAND_COMPANY_NAME` | `Acme Ltd` (footer copyright) |

Reports are shown in the client's brand. The open-source license (Apache 2.0)
allows this, as long as the `LICENSE` file stays with the software. The
dashboard keeps a small **Open-source credits** page linked in the footer that
says it is built on TradingAgents and is not affiliated with its authors. Leave
that page in place, and don't use "TradingAgents" or "Tauric" in the brand name.

## Managing clients

In the dashboard, admins see a **Clients** page to add accounts, reset passwords
and disable accounts. Each new account gets a one-time temporary password to send
the client privately.

The same from the server's command line:

```bash
sudo deploy/ta-web create-user client@example.com --generate
sudo deploy/ta-web reset-password client@example.com --generate
sudo deploy/ta-web list-users
sudo deploy/ta-web logs        # live server log
sudo deploy/ta-web restart
```

Disabling an account (for non-payment, say) signs the client out and stops their
daily reports. Their data stays until you re-enable it.

## Email notifications (optional)

Fill in the `TA_WEB_SMTP_*` settings in `deploy/.env.web` with any email
provider's SMTP details (Postmark, SendGrid, Mailgun, Gmail with an app
password, and so on), then restart. Clients then see an "Email me when a report
is ready" option under Settings.

## Updating

```bash
sudo /opt/ta-web/deploy/update.sh
```

This backs up first, pulls the latest code, rebuilds and restarts. Analyses that
are running during a restart are marked failed, and the client can rerun them.

## Backups and restore

Backups go to `/opt/ta-web/deploy/backups/` nightly (database, reports, and a copy
of `.env.web`). Copy them off the server regularly, for example with your cloud
provider's snapshot feature or `scp`. **Keep `.env.web` safe: without its
`TA_WEB_SECRET_KEY`, saved client API keys cannot be decrypted** (clients would
have to re-enter them).

Back up now: `sudo deploy/backup.sh`

Restore a backup (replace the timestamp with the one you want):

```bash
cd /opt/ta-web
C="docker compose -f deploy/docker-compose.web.yml --env-file deploy/.env.web"
$C stop web
$C run --rm --no-deps --user root -v "$PWD/deploy/backups:/backups:ro" web sh -c '
  cd /data && rm -f dashboard.sqlite3-wal dashboard.sqlite3-shm &&
  tar -xzf /backups/ta-web-20270101-031500.tar.gz &&
  mv backup.sqlite3 dashboard.sqlite3 && chown -R 10001:10001 /data'
$C start web
```

## Monthly management checklist (about an hour per private server)

- Run `sudo deploy/update.sh`.
- Check `sudo deploy/ta-web logs` for repeated errors.
- Check disk space with `df -h` (reports are small, but logs and images add up).
- Confirm last night's backup exists in `deploy/backups/` and copy one off the server.
- Ask the client whether their reports are arriving.

## Running locally (for testing or demos)

```bash
pip install -e ".[web]"
export TA_WEB_SECRET_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(48))")
export TA_WEB_SECURE_COOKIES=false      # only for http://localhost
tradingagents-web create-user you@example.com --admin --generate
tradingagents-web serve                 # http://127.0.0.1:8000
```
