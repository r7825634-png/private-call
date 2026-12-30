"""PHANTOM CALL — Telegram bot + lightweight HTTP health endpoint.

Python 3.11+
Runtime: Render Web Service
This version provides a Telegram control panel and a safe call-request workflow.
PSTN calls are intentionally not initiated until a verified SIP/telephony provider
and an authorized outbound caller ID are configured.
"""
from __future__ import annotations

import logging
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Final

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("phantom_call")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ALLOWED_USER_IDS = {
    int(item.strip())
    for item in os.getenv("ALLOWED_USER_IDS", "").split(",")
    if item.strip().isdigit()
}
PORT = int(os.getenv("PORT", "10000"))
CALLER_ID = os.getenv("OUTBOUND_CALLER_ID", "").strip()

E164_RE: Final[re.Pattern[str]] = re.compile(r"^\+[1-9]\d{7,14}$")
MAX_HISTORY: Final[int] = 20

# In-memory only: Render free instances can restart and have an ephemeral filesystem.
CALL_HISTORY: list[dict[str, str | int]] = []


def is_authorized(user_id: int | None) -> bool:
    """Fail closed: configure ALLOWED_USER_IDS before using the bot."""
    return bool(ALLOWED_USER_IDS) and user_id is not None and user_id in ALLOWED_USER_IDS


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the caller Telegram ID for allowlist setup."""
    user = update.effective_user
    if user and update.effective_message:
        await update.effective_message.reply_text(
            f"معرّف Telegram الخاص بك: {user.id}\\n"
            "أضف هذا الرقم إلى ALLOWED_USER_IDS في Render ثم أعد تشغيل الخدمة."
        )


def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("📞 طلب مكالمة", callback_data="call")],
            [InlineKeyboardButton("🧾 سجل الطلبات", callback_data="history")],
            [InlineKeyboardButton("ℹ️ حالة الخدمة", callback_data="status")],
        ]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not is_authorized(user.id if user else None):
        if update.effective_message:
            await update.effective_message.reply_text("غير مصرح لك باستخدام هذه الخدمة.")
        return

    await update.effective_message.reply_text(
        "👻 <b>PHANTOM CALL</b>\n\n"
        "لوحة طلبات الاتصال عبر الإنترنت.\n"
        "يمكنك تسجيل رقم بصيغة دولية ومراجعة حالة جاهزية الخدمة.\n\n"
        "ملاحظة: الاتصال الهاتفي الفعلي غير مفعّل حتى إعداد مزود SIP موثّق "
        "ورقم صادر معتمد.",
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(),
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "/start — فتح لوحة التحكم\n"
        "/cancel — إلغاء إدخال الرقم\n"
        "/status — حالة الخدمة"
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "🟢 البوت يعمل.\n"
        "🟡 بوابة المكالمات الهاتفية: غير مهيأة.\n"
        "رقم المتصل: "
        + ("تم ضبط متغيره، ويحتاج تحقق المزود." if CALLER_ID else "غير مضبوط.")
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("waiting_number", None)
    await update.effective_message.reply_text("تم إلغاء إدخال الرقم.")


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    user = query.from_user
    if not is_authorized(user.id):
        await query.edit_message_text("غير مصرح لك باستخدام هذه الخدمة.")
        return

    if query.data == "call":
        context.user_data["waiting_number"] = True
        await query.message.reply_text(
            "أرسل الرقم بالصيغة الدولية، مثال: +967XXXXXXXXX\n"
            "أرسل /cancel للإلغاء."
        )
    elif query.data == "history":
        owned = [entry for entry in CALL_HISTORY if entry["telegram_user_id"] == user.id]
        if not owned:
            await query.message.reply_text("لا توجد طلبات في هذه الجلسة.")
        else:
            lines = [
                f"• {entry['number']} — {entry['status']}"
                for entry in owned[-MAX_HISTORY:]
            ]
            await query.message.reply_text("آخر الطلبات:\n" + "\n".join(lines))
    elif query.data == "status":
        await status_command_from_query(query)


async def status_command_from_query(query) -> None:
    await query.message.reply_text(
        "🟢 Telegram bot: يعمل\n"
        "🟡 PSTN/SIP gateway: غير مهيأة\n"
        "لن يتم إجراء مكالمة قبل ضبط مزود موثّق ومعرّف متصل معتمد."
    )


async def receive_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    if not user or not message or not context.user_data.get("waiting_number"):
        return
    if not is_authorized(user.id):
        await message.reply_text("غير مصرح لك باستخدام هذه الخدمة.")
        return

    number = (message.text or "").strip().replace(" ", "").replace("-", "")
    if not E164_RE.fullmatch(number):
        await message.reply_text(
            "صيغة الرقم غير صحيحة. استخدم E.164 مثل +967XXXXXXXXX."
        )
        return

    context.user_data.pop("waiting_number", None)
    CALL_HISTORY.append(
        {
            "telegram_user_id": user.id,
            "number": number,
            "status": "received_not_dialed",
        }
    )
    del CALL_HISTORY[:-MAX_HISTORY * 100]

    await message.reply_text(
        f"✅ تم تسجيل طلب الرقم <code>{number}</code>.\n\n"
        "لم يتم الاتصال بعد: بوابة الاتصالات غير مهيأة. "
        "يلزم مزود VoIP يدعم بلد الوجهة ورقم متصل معتمداً.",
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(),
    )


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path not in ("/", "/health", "/healthz"):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"not found")
            return
        body = b'{"ok":true,"service":"phantom-call","telephony":"not_configured"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:
        logger.info("HTTP %s - %s", self.address_string(), fmt % args)


def start_health_server() -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), HealthHandler)
    thread = Thread(target=server.serve_forever, name="health-server", daemon=True)
    thread.start()
    logger.info("Health endpoint listening on port %s", PORT)
    return server


async def post_init(application: Application) -> None:
    logger.info("Telegram application initialized")


def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is required")

    health_server = start_health_server()
    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )
    application.add_handler(CommandHandler("myid", myid))
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("status", status_command))
    application.add_handler(CommandHandler("cancel", cancel))
    application.add_handler(CallbackQueryHandler(on_button))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)
    )

    try:
        logger.info("Starting PHANTOM CALL Telegram polling")
        application.run_polling(
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=False,
        )
    finally:
        health_server.shutdown()
        health_server.server_close()


if __name__ == "__main__":
    main()
