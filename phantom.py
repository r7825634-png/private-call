"""PHANTOM CALL — Telegram webhook bot hosted on Render."""
from __future__ import annotations

import hmac
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from typing import Final

from fastapi import FastAPI, Header, HTTPException, Request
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

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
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
PUBLIC_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip() or secrets.token_urlsafe(32)

E164_RE: Final[re.Pattern[str]] = re.compile(r"^\+[1-9]\d{7,14}$")
MAX_HISTORY: Final[int] = 20
CALL_HISTORY: list[dict[str, str | int]] = []
telegram_app: Application | None = None


def is_authorized(user_id: int | None) -> bool:
    """Fail closed: configure ALLOWED_USER_IDS before using the bot."""
    return bool(ALLOWED_USER_IDS) and user_id is not None and user_id in ALLOWED_USER_IDS


def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("📞 طلب مكالمة", callback_data="call")],
            [InlineKeyboardButton("🧾 سجل الطلبات", callback_data="history")],
            [InlineKeyboardButton("ℹ️ حالة الخدمة", callback_data="status")],
        ]
    )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if user and update.effective_message:
        await update.effective_message.reply_text(
            f"معرّف Telegram الخاص بك: {user.id}\n"
            "أضف هذا الرقم إلى ALLOWED_USER_IDS في Render ثم أعد تشغيل الخدمة."
        )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not is_authorized(user.id if user else None):
        if update.effective_message:
            await update.effective_message.reply_text(
                "غير مصرح لك حالياً. أرسل /myid لمعرفة معرّفك ثم أضفه إلى إعدادات المالك."
            )
        return

    await update.effective_message.reply_text(
        "👻 <b>PHANTOM CALL</b>\n\n"
        "لوحة طلبات الاتصال عبر الإنترنت.\n"
        "يمكنك تسجيل رقم بصيغة دولية ومراجعة حالة الخدمة.\n\n"
        "الاتصال الهاتفي الفعلي غير مفعّل حتى إعداد مزود SIP موثّق "
        "ورقم صادر معتمد.",
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(),
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "/start — فتح لوحة التحكم\n"
        "/myid — معرفة معرّف Telegram\n"
        "/cancel — إلغاء إدخال الرقم\n"
        "/status — حالة الخدمة"
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "🟢 البوت يعمل عبر Telegram webhook.\n"
        "🟡 بوابة المكالمات الهاتفية: غير مهيأة.\n"
        "رقم المتصل: "
        + ("تم ضبط متغيره، ويحتاج اعتماد المزود." if CALLER_ID else "غير مضبوط.")
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("waiting_number", None)
    await update.effective_message.reply_text("تم إلغاء إدخال الرقم.")


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user

    if not is_authorized(user.id):
        await query.message.reply_text("غير مصرح لك باستخدام هذه الخدمة.")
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
        await query.message.reply_text(
            "🟢 Telegram webhook: يعمل\n"
            "🟡 PSTN/SIP gateway: غير مهيأة\n"
            "لا يتم الاتصال قبل إعداد مزود موثّق ومعرّف متصل معتمد."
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
        "لم يتم الاتصال: بوابة الاتصالات غير مهيأة. "
        "يلزم مزود VoIP يدعم بلد الوجهة ورقم متصل معتمداً.",
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(),
    )


def build_telegram_app() -> Application:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is required")
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("myid", myid))
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("status", status_command))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text))
    return app


@asynccontextmanager
async def lifespan(api: FastAPI):
    global telegram_app
    if not PUBLIC_URL:
        raise RuntimeError("RENDER_EXTERNAL_URL is required for Telegram webhook mode")
    telegram_app = build_telegram_app()
    await telegram_app.initialize()
    await telegram_app.start()
    await telegram_app.bot.set_webhook(
        url=f"{PUBLIC_URL}/telegram",
        secret_token=WEBHOOK_SECRET,
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
    )
    logger.info("PHANTOM CALL webhook configured at %s/telegram", PUBLIC_URL)
    try:
        yield
    finally:
        # Keep the webhook registered during shutdown/redeploy.
        # An old Render instance must not delete the webhook set by the new instance.
        await telegram_app.stop()
        await telegram_app.shutdown()
        telegram_app = None


api = FastAPI(title="PHANTOM CALL", lifespan=lifespan)


@api.get("/")
@api.get("/health")
@api.get("/healthz")
async def health() -> dict[str, str | bool]:
    return {"ok": True, "service": "phantom-call", "telephony": "not_configured"}


@api.post("/telegram")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    if not hmac.compare_digest(x_telegram_bot_api_secret_token or "", WEBHOOK_SECRET):
        raise HTTPException(status_code=403, detail="invalid webhook secret")
    if telegram_app is None:
        raise HTTPException(status_code=503, detail="bot is starting")
    payload = await request.json()
    update = Update.de_json(payload, telegram_app.bot)
    await telegram_app.process_update(update)
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(api, host="0.0.0.0", port=PORT)
