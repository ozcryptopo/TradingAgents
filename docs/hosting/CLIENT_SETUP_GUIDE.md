# Setting up your private research server

Thanks for choosing a private server. Your reports run on a server that belongs
to you, with your own web address. This takes about 15 minutes. You'll create
three things and send us two details.

## What it costs

- **Server:** about $6–12 per month, paid by you directly to the cloud provider.
- **Management:** $49.87 per month to us, covering setup support, updates,
  backups and fixes.
- **AI usage:** paid by you directly to your AI provider (often a few cents to
  about a dollar per report, depending on the model).

## 1. Create a cloud account in your own name

We recommend **DigitalOcean** (simplest) or **Hetzner** (cheapest). Sign up with
your email and add a payment method. The server is yours, and you can cancel any
time.

## 2. Give us access to your account

So we can set up and maintain the server without your password:

- **DigitalOcean:** Settings → Team → **Invite member**, enter our email, and pick
  the **Member** role.
- **Hetzner:** open your project → **Security → Members** → **Invite member**,
  enter our email, and pick the **Member** role.

You can remove our access at any time from the same page.

## 3. Choose your web address

Pick the address your reports will live at, such as `reports.yourname.com`.

- **You already own a domain:** tell us which one. We'll give you one DNS record to
  add (an "A record"), or you can give us access to your DNS settings.
- **You don't have a domain:** buy one from any registrar (Cloudflare, Namecheap,
  Porkbun and so on, about $10–15 per year) **in your own name**, then tell us
  what it is.

## 4. Get an AI provider API key

Reports use AI from a provider you choose. **We recommend
[OpenRouter](https://openrouter.ai)**: one account and one key give you access to
models from OpenAI, Anthropic (Claude), Google, DeepSeek and many more, so you can
switch models any time. Create an account, add a few dollars of credit, and create
an API key. You can set a spending limit on the key.

You can also use a key directly from **OpenAI**, **Anthropic (Claude)**,
**Google (Gemini)**, **DeepSeek**, **xAI (Grok)** or **Mistral**.

**Don't send us your API key.** Once your server is ready, you paste it into
**Settings** on your own dashboard. It's stored encrypted and used only for your
reports.

## 5. Send us

1. Confirmation that you've invited us to your cloud account.
2. The web address you want (step 3).

We'll reply with your sign-in link and a temporary password, usually within one
business day.

## After setup

- Sign in, change your password under **Password**, and paste your API key under
  **Settings**.
- Type a ticker (like `NVDA`, `AAPL` or `BTC-USD`) on **Reports** and click
  **Run analysis**. A report takes about 5–20 minutes.
- Add up to 10 tickers to your **watchlist** and turn on daily reports to get them
  automatically every day.

## Important

Reports are AI-generated research for education only. **They are not financial
advice**, can be wrong, and shouldn't be your only reason to buy or sell anything.
