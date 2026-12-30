# PHANTOM CALL

Telegram bot control panel using Telegram webhooks and FastAPI on Render.

## Current capabilities

- Telegram commands: /start, /myid, /help, /status, /cancel
- Inline menu for call requests, request history, and service status
- E.164 number-format validation
- Health endpoint at /health
- Required Telegram numeric-ID allowlist via ALLOWED_USER_IDS; bot access fails closed when it is empty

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

The FastAPI server listens on PORT (default 10000). Telegram webhook is `/telegram`; health endpoint is `/health`. On Render, `RENDER_EXTERNAL_URL` is supplied by the platform and used to register the webhook.

## Render

1. Create a Render Web Service from this repository.
2. Runtime: Python; Build command: `pip install -r requirements.txt`.
3. Start command: `python phantom.py`.
4. Add secret environment variable `BOT_TOKEN`.
5. Deploy once, message the bot with `/myid` to obtain your numeric Telegram ID, then set `ALLOWED_USER_IDS` to that ID in Render and redeploy. Until configured, only `/myid` works.
6. Health check path: `/health`.

A Render Free Web Service sleeps after 15 minutes without inbound traffic and takes about a minute to wake. Telegram webhook requests can wake it, but the first update after idle may be delayed and delivery/retries are not an always-on guarantee. Render free services are not recommended for production. Request history in this starter build is in memory and is lost on restart. See Render's current free-instance documentation.

## Security

- Access to the bot is denied by default until `ALLOWED_USER_IDS` contains your Telegram numeric user ID. The `/myid` command is available before allowlisting to display that ID.

- Never put BOT_TOKEN or provider credentials in Git.
- If a token is exposed, revoke it with BotFather and create a replacement.
- Use only caller IDs approved by your provider.
- Obtain the recipient's consent and follow applicable telecom rules.
