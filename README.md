# PHANTOM CALL

Telegram bot control panel using Telegram webhooks and FastAPI on Render.

## Current capabilities

- Telegram commands: /start, /myid, /help, /status, /cancel
- Inline menu for call requests, request history, service status, and caller-ID privacy preference
- Automatic country detection from international calling code
- International phone-number validation and E.164 normalization using libphonenumber
- Health endpoint at /health
- Experimental consent-based WebRTC audio rooms created from Telegram using /webcall or the 🌐 button
- Short-lived owner and guest links (15 minutes); the guest must open the link, grant microphone permission, and accept the call
- Required Telegram numeric-ID allowlist via ALLOWED_USER_IDS; bot access fails closed when it is empty

## Web audio calls (experimental)

The /webcall command creates a temporary audio room and returns two private links: one for the owner and one to share with the invited participant. Both people must open their respective links in a modern browser over HTTPS. The participant must explicitly accept and grant microphone access. The page is styled for mobile browsers, including Samsung Internet and Chrome, but it does not open or control Samsung's native phone dialer.

This is browser-to-browser WebRTC audio, not a phone-number call. It does not ring a device that has not opened the invitation link. The initial prototype uses a public STUN server and may fail on restrictive NATs or networks; a production deployment may need a TURN relay. Room state is held in process memory, so rooms are lost on a service restart or redeploy. The 15-minute link lifetime is enforced when creating/opening a room; do not treat this prototype as production-hardened.

## Telephony status and caller-ID privacy

The repository currently does **not** place PSTN calls. The bot validates the destination and records a request only. The default caller-ID preference is hidden, but this is a preference only and is not applied to any real call until a SIP/VoIP provider is configured and confirms support for legally permitted caller-ID restriction on the destination route. Some carriers reject anonymous calls.

A real call requires a provider account, destination coverage, provider-approved calling configuration, and credentials stored only as Render environment variables. Caller-ID spoofing or bypassing carrier restrictions is not supported. A number supplied by a user is not automatically an authorized caller ID.

## Local run

Python 3.11+:

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export BOT_TOKEN="YOUR_BOTFATHER_TOKEN"
python phantom.py
```

The FastAPI server listens on PORT (default 10000). Telegram webhook is /telegram; health endpoint is /health. On Render, RENDER_EXTERNAL_URL is supplied by the platform and used to register the webhook.

## Render

1. Create a Render Web Service from this repository.
2. Runtime: Python; Build command: `pip install -r requirements.txt`.
3. Start command: `python phantom.py`.
4. Add secret environment variable `BOT_TOKEN`.
5. Deploy once, message the bot with `/myid` to obtain your numeric Telegram ID, then set `ALLOWED_USER_IDS` to that ID in Render and redeploy. Until configured, only /myid works.
6. Health check path: `/health`.

A Render Free Web Service sleeps after 15 minutes without inbound traffic and takes about a minute to wake. Telegram webhook requests can wake it, but the first update after idle may be delayed and delivery/retries are not an always-on guarantee. Render free services are not recommended for production. Request history in this starter build is in memory and is lost on restart. See Render's current free-instance documentation.

## Security

- Access to the bot is denied by default until `ALLOWED_USER_IDS` contains your Telegram numeric user ID. The /myid command is available before allowlisting to display that ID.
- Never put BOT_TOKEN or provider credentials in Git.
- If a token is exposed, revoke it with BotFather and create a replacement.
- Use only provider-approved calling configurations.
- Obtain the recipient's consent and follow applicable telecom rules.
