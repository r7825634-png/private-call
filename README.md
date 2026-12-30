# PHANTOM CALL

Telegram bot control panel with a lightweight HTTP health endpoint for Render.

## Current capabilities

- Telegram commands: /start, /help, /status, /cancel
- Inline menu for call requests, request history, and service status
- E.164 number-format validation
- Health endpoint at /health
- Optional Telegram numeric-ID allowlist via ALLOWED_USER_IDS

## Telephony status

The repository currently does **not** place PSTN calls. A real call requires a SIP/VoIP provider account, destination coverage, provider-approved outbound caller ID, and provider credentials. Caller ID spoofing is not supported. A number supplied by a user is not automatically an authorized caller ID.

## Local run

Python 3.11+:

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export BOT_TOKEN="YOUR_BOTFATHER_TOKEN"
python phantom.py
```

The health endpoint listens on PORT (default 10000).

## Render

1. Create a Render Web Service from this repository.
2. Runtime: Python; Build command: `pip install -r requirements.txt`.
3. Start command: `python phantom.py`.
4. Add secret environment variable `BOT_TOKEN`.
5. Set `ALLOWED_USER_IDS` to your Telegram numeric user ID for a private deployment.
6. Health check path: `/health`.

A Render Free Web Service can sleep after 15 minutes without inbound traffic and may take about a minute to wake. Polling bots may therefore have delayed updates after idle periods. Free service filesystems are ephemeral; request history in this starter build is in memory and is lost on restart. See Render's current free-instance documentation.

## Security

- Never put BOT_TOKEN or provider credentials in Git.
- If a token is exposed, revoke it with BotFather and create a replacement.
- Use only caller IDs approved by your provider.
- Obtain the recipient's consent and follow applicable telecom rules.
