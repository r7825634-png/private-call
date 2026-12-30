"""PHANTOM CALL — Telegram webhook bot hosted on Render."""
from __future__ import annotations

import hmac
import logging
import os
import secrets
import unicodedata
from contextlib import asynccontextmanager
from typing import Final

import phonenumbers
from babel import Locale
from fastapi import FastAPI, Header, HTTPException, Request
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from webcall import create_web_call, router as webcall_router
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
PUBLIC_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip() or secrets.token_urlsafe(32)

MAX_HISTORY: Final[int] = 20
CALL_HISTORY: list[dict[str, str | int | bool]] = []
telegram_app: Application | None = None
ARABIC_LOCALE = Locale.parse("ar")


def is_authorized(user_id: int | None) -> bool:
    """Fail closed: configure ALLOWED_USER_IDS before using the bot."""
    return bool(ALLOWED_USER_IDS) and user_id is not None and user_id in ALLOWED_USER_IDS


def parse_international_number(raw: str) -> tuple[str, str, str]:
    """Return normalized E.164, ISO region, and localized country name."""
    # Telegram/mobile keyboards may include bidi marks, zero-width characters,
    # Arabic-Indic digits, or decorative separators in copied phone numbers.
    normalized = unicodedata.normalize("NFKC", raw or "")
    cleaned = "".join(
        char for char in normalized
        if unicodedata.category(char) != "Cf" and not char.isspace()
    )
    has_plus = cleaned.startswith("+")
    digits: list[str] = []
    for char in cleaned:
        if unicodedata.category(char) == "Cf" or char.isspace():
            continue
        try:
            digits.append(str(unicodedata.digit(char)))
        except (TypeError, ValueError):
            if char in "+-().":
                continue
            raise ValueError("استخدم الأرقام فقط مع + ورمز الدولة، دون نص إضافي.")
    candidate = "+" + "".join(digits) if has_plus else "".join(digits)
    if not candidate.startswith("+"):
        raise ValueError("يجب أن يبدأ الرقم بعلامة + ورمز الدولة.")
    try:
        parsed = phonenumbers.parse(candidate, None)
    except phonenumbers.NumberParseException as exc:
        raise ValueError("تعذّر قراءة الرقم. تحقق من رمز الدولة والرقم.") from exc
    if not phonenumbers.is_valid_number(parsed):
        raise ValueError("الرقم غير صالح وفق خطة الترقيم الدولية. راجع الرقم ورمز الدولة.")
    region = phonenumbers.region_code_for_number(parsed)
    if not region or region == "001":
        region = phonenumbers.region_code_for_country_code(parsed.country_code)
    if not region or region == "001":
        raise ValueError("تعذّر تحديد الدولة من هذا الرقم.")
    country = ARABIC_LOCALE.territories.get(region, region)
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164), region, country


def flag_for_region(region: str) -> str:
    return "".join(chr(0x1F1E6 + ord(char) - ord("A")) for char in region.upper())


def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("🌐 إنشاء مكالمة صوتية عبر الإنترنت", callback_data="webcall")],
            [InlineKeyboardButton("📞 طلب مكالمة هاتفية", callback_data="call")],
            [InlineKeyboardButton("🕶️ تبديل إخفاء رقم المتصل", callback_data="privacy")],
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

    context.user_data.setdefault("hide_caller_id", True)
    await update.effective_message.reply_text(
        "👻 <b>PHANTOM CALL</b>\n\n"
        "لوحة طلبات الاتصال. يتعرّف البوت على الدولة تلقائياً من رمز الرقم الدولي "
        "ويتحقق من تنسيقه.\n\n"
        f"🕶️ تفضيل إخفاء رقم المتصل: {'مفعّل' if context.user_data['hide_caller_id'] else 'متوقف'}. "
        "تطبيقه فعلياً يعتمد على دعم مزود الاتصالات وشبكة الوجهة.\n\n"
        "المكالمات الصوتية عبر الويب متاحة تجريبياً عبر زر إنشاء مكالمة، ويجب على الطرف الآخر فتح الرابط وقبولها. الاتصال الهاتفي العادي عبر أرقام الجوال غير مفعّل.",
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(),
    )


async def webcall_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    if not user or not message or not is_authorized(user.id):
        if message:
            await message.reply_text("غير مصرح لك باستخدام هذه الخدمة.")
        return
    try:
        owner_url, guest_url = create_web_call(user.id, PUBLIC_URL)
    except ValueError as exc:
        await message.reply_text(f"تعذر إنشاء المكالمة: {exc}")
        return
    await message.reply_text(
        "🌐 غرفة PHANTOM CALL جاهزة. افتح رابط المتصل وأرسل رابط المدعو إلى الطرف الآخر. "
        "يبدأ الصوت بعد قبول الطرف الآخر. صلاحية الرابط 15 دقيقة.\\n\\n"
        f"رابط المتصل:\\n{owner_url}\\n\\nرابط المدعو:\\n{guest_url}",
        disable_web_page_preview=True,
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "/start — فتح لوحة التحكم\n"
        "/myid — معرفة معرّف Telegram\n"
        "/cancel — إلغاء إدخال الرقم\n"
        "/webcall — إنشاء غرفة مكالمة صوتية\n"
        "/status — حالة الخدمة"
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "🟢 البوت يعمل عبر Telegram webhook.\n"
        "🟢 مكالمات الويب: نسخة تجريبية عبر WebRTC وتتطلب قبول الطرف الآخر.\n"
        "🟡 الاتصال بأرقام الهاتف العادية: غير مهيأ.\n"
        "🕶️ تفضيل إخفاء رقم المتصل: محفوظ محلياً في جلسة البوت؛ "
        "لم يُطبّق على مكالمة فعلية لأن المزود غير مربوط."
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
            "أرسل الرقم بالصيغة الدولية، مثال: +967712345678\n"
            "سأحدد الدولة تلقائياً وأعرضها قبل تسجيل الطلب.\n"
            "أرسل /cancel للإلغاء."
        )
    elif query.data == "webcall":
        try:
            owner_url, guest_url = create_web_call(user.id, PUBLIC_URL)
        except ValueError as exc:
            await query.message.reply_text(f"تعذر إنشاء المكالمة: {exc}")
            return
        await query.message.reply_text(
            "🌐 <b>تم إنشاء غرفة PHANTOM CALL</b>\n\n"
            "1) افتح رابط المتصل من هاتفك.\n"
            "2) أرسل رابط المدعو إلى الشخص الذي تريد التحدث معه.\n"
            "3) يبدأ الصوت بعد أن يفتح الرابط ويضغط قبول.\n\n"
            "⏳ صلاحية الرابط: 15 دقيقة.\n"
            "⚠️ لا تشارك رابط المتصل؛ فهو مخصص لك. "
            "يحتاج الطرفان إلى إنترنت ومتصفح حديث وسماح الميكروفون.\n\n"
            f"🔹 رابط المتصل:\n{owner_url}\n\n"
            f"🔹 رابط المدعو:\n{guest_url}",
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    elif query.data == "privacy":
        context.user_data.setdefault("hide_caller_id", True)
        context.user_data["hide_caller_id"] = not context.user_data["hide_caller_id"]
        setting = "مفعّل 🕶️" if context.user_data["hide_caller_id"] else "متوقف — سيُستخدم رقم صادر معتمد"
        await query.message.reply_text(
            f"تفضيل إخفاء رقم المتصل الآن: {setting}.\n"
            "هذا يحفظ اختيارك فقط؛ لا يخفي الرقم فعلياً قبل ربط مزود يدعم "
            "حجب هوية المتصل رسمياً، وقد ترفض بعض الشبكات المكالمات المجهولة."
        )
    elif query.data == "history":
        owned = [entry for entry in CALL_HISTORY if entry["telegram_user_id"] == user.id]
        if not owned:
            await query.message.reply_text("لا توجد طلبات في هذه الجلسة.")
        else:
            lines = [
                f"• {entry['number']} — {entry['country']} — {entry['status']}"
                for entry in owned[-MAX_HISTORY:]
            ]
            await query.message.reply_text("آخر الطلبات:\n" + "\n".join(lines))
    elif query.data == "status":
        await query.message.reply_text(
            "🟢 Telegram webhook: يعمل\n"
            "🟡 PSTN/SIP gateway: غير مهيأة\n"
            "🕶️ إخفاء الرقم: تفضيل محفوظ، غير مطبق على مكالمة فعلية."
        )


async def receive_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    if not user or not message or not context.user_data.get("waiting_number"):
        return
    if not is_authorized(user.id):
        await message.reply_text("غير مصرح لك باستخدام هذه الخدمة.")
        return

    try:
        number, region, country = parse_international_number(message.text or "")
    except ValueError as exc:
        await message.reply_text(f"⚠️ {exc}\nمثال: +967712345678")
        return

    context.user_data.pop("waiting_number", None)
    hide_caller_id = bool(context.user_data.setdefault("hide_caller_id", True))
    CALL_HISTORY.append(
        {
            "telegram_user_id": user.id,
            "number": number,
            "country": country,
            "region": region,
            "hide_caller_id": hide_caller_id,
            "status": "received_not_dialed",
        }
    )
    del CALL_HISTORY[:-MAX_HISTORY * 100]

    privacy_text = "مطلوب إخفاء الرقم" if hide_caller_id else "إظهار رقم معتمد"
    await message.reply_text(
        f"✅ تم التحقق من الرقم: <code>{number}</code>\n"
        f"🌍 الدولة: {flag_for_region(region)} {country} (+{phonenumbers.country_code_for_region(region)})\n"
        f"🕶️ تفضيل الهوية: {privacy_text}\n\n"
        "لم يتم إجراء مكالمة. بوابة الاتصالات غير مهيأة؛ وسيُطبّق إخفاء الهوية "
        "فقط إذا كان مزود VoIP والشبكة يدعمانه رسمياً.",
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
    app.add_handler(CommandHandler("webcall", webcall_command))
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
api.include_router(webcall_router)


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
