"""Telegram eslatma boti — 'Ho'p, rahmat' demaguningizcha eslatib turadi."""

import asyncio
import contextlib
from datetime import datetime, timedelta, timezone
import html
import logging

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode
from telegram.error import Forbidden, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import Config, load_config
from database import Database, Reminder
from parser import is_ack_message, parse_reminder_input

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

BTN_LIST = "📋 Eslatmalarim"
BTN_INTERVAL = "⏱ Takrorlash oralig'i"
BTN_HELP = "❓ Yordam"

MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [
        [KeyboardButton(BTN_LIST), KeyboardButton(BTN_INTERVAL)],
        [KeyboardButton(BTN_HELP)],
    ],
    resize_keyboard=True,
)


def _format_local_dt(dt_utc: datetime, tz) -> str:
    return dt_utc.astimezone(tz).strftime("%d.%m.%Y %H:%M")


def _format_interval_uz(seconds: int) -> str:
    if seconds % 60 == 0 and seconds >= 60:
        minutes = seconds // 60
        return f"{minutes} daqiqa"
    return f"{seconds} soniya"


def _is_user_allowed(update: Update, config: Config) -> bool:
    if not config.allowed_user_ids:
        return True
    user = update.effective_user
    return user is not None and user.id in config.allowed_user_ids


def _get_deps(context: ContextTypes.DEFAULT_TYPE) -> tuple[Config, Database]:
    return context.bot_data["config"], context.bot_data["db"]


async def _send_help(update: Update, config: Config) -> None:
    text = (
        "👋 <b>Assalomu alaykum! Men sizning ish eslatuvchi botingizman.</b>\n\n"
        "Menga istalgan ko'rinishda vaqt va ishni yozing — o'sha vaqtda sizga eslataman. "
        "Siz <b>\"Ho'p, rahmat\"</b> deb javob bermaguningizcha (yoki tugmani bosmaguningizcha) "
        "qayta-qayta xabar yuborib turaman!\n\n"
        "📝 <b>Misollar:</b>\n"
        "• <code>15:30 da hisobot topshirish</code>\n"
        "• <code>Menga soat 18:00 da mijozga qo'ng'iroq qilishni eslat</code>\n"
        "• <code>ertaga 09:00 majlis bor</code>\n"
        "• <code>20 minutdan keyin choy ichish</code>\n"
        "• <code>25.12 10:00 shartnoma imzolash</code>\n\n"
        "⚙️ <b>Buyruqlar:</b>\n"
        "• /royxat — faol eslatmalarni ko'rish\n"
        "• /interval — qayta eslatish oralig'ini o'zgartirish\n"
        "• /bekor &lt;id&gt; — eslatmani bekor qilish\n"
        "• /yordam — qo'llanmani ko'rish"
    )
    if update.message:
        await update.message.reply_text(
            text, parse_mode=ParseMode.HTML, reply_markup=MAIN_KEYBOARD
        )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config, _ = _get_deps(context)
    if not _is_user_allowed(update, config):
        return
    await _send_help(update, config)


async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config, db = _get_deps(context)
    if not _is_user_allowed(update, config) or not update.effective_user or not update.message:
        return

    reminders = db.list_active_reminders(update.effective_user.id)
    if not reminders:
        await update.message.reply_text(
            "📭 Hozircha faol eslatmalar yo'q.\nYangi eslatma qo'shish uchun vaqt va ishni yozing (masalan: <code>16:30 da qo'ng'iroq qilish</code>).",
            parse_mode=ParseMode.HTML,
            reply_markup=MAIN_KEYBOARD,
        )
        return

    lines = ["📋 <b>Faol eslatmalaringiz:</b>\n"]
    buttons: list[list[InlineKeyboardButton]] = []
    for rem in reminders:
        status_icon = "🔔 Jiringlayapti" if rem.status == "ringing" else "⏳ Kutilmoqda"
        local_time = _format_local_dt(rem.remind_at, config.timezone)
        safe_text = html.escape(rem.text)
        lines.append(
            f"<b>#{rem.id}</b> | {local_time} | {status_icon}\n"
            f"   📌 {safe_text}\n"
        )
        if rem.status == "ringing":
            buttons.append(
                [
                    InlineKeyboardButton(
                        f"✅ Ho'p, rahmat (#{rem.id})", callback_data=f"ack:{rem.id}"
                    )
                ]
            )
        else:
            buttons.append(
                [
                    InlineKeyboardButton(
                        f"❌ Bekor qilish (#{rem.id})", callback_data=f"cancel:{rem.id}"
                    )
                ]
            )

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def cmd_interval(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config, db = _get_deps(context)
    if not _is_user_allowed(update, config) or not update.effective_user or not update.message:
        return

    user_id = update.effective_user.id
    if context.args:
        try:
            seconds = int(context.args[0])
        except ValueError:
            await update.message.reply_text(
                "❗️ Soniya ko'rinishida butun son kiriting. Masalan: <code>/interval 30</code>",
                parse_mode=ParseMode.HTML,
            )
            return
        if seconds < 10 or seconds > 3600:
            await update.message.reply_text(
                "❗️ Oraliq 10 soniyadan 3600 soniyagacha (1 soat) bo'lishi kerak."
            )
            return
        db.set_user_interval(user_id, seconds)
        await update.message.reply_text(
            f"✅ Yangi eslatmalar uchun takrorlash oralig'i <b>{_format_interval_uz(seconds)}</b> qilib belgilandi.",
            parse_mode=ParseMode.HTML,
        )
        return

    current = db.get_user_interval(user_id, config.repeat_interval_seconds)
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("15 soniya", callback_data="interval:15"),
                InlineKeyboardButton("30 soniya", callback_data="interval:30"),
                InlineKeyboardButton("1 daqiqa", callback_data="interval:60"),
            ],
            [
                InlineKeyboardButton("2 daqiqa", callback_data="interval:120"),
                InlineKeyboardButton("5 daqiqa", callback_data="interval:300"),
            ],
        ]
    )
    await update.message.reply_text(
        f"⏱ Hozirgi takrorlash oralig'i: <b>{_format_interval_uz(current)}</b>.\n"
        "\"Ho'p, rahmat\" demaguningizcha shu oraliqda xabar kelib turadi. O'zgartirish uchun tanlang:",
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config, db = _get_deps(context)
    if not _is_user_allowed(update, config) or not update.effective_user or not update.message:
        return

    if not context.args:
        await update.message.reply_text(
            "Bekor qilish uchun eslatma raqamini yozing. Masalan: <code>/bekor 3</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    try:
        reminder_id = int(context.args[0].lstrip("#"))
    except ValueError:
        await update.message.reply_text("❗️ Eslatma raqami butun son bo'lishi kerak.")
        return

    cancelled = db.cancel_reminder(reminder_id, update.effective_user.id)
    if not cancelled:
        await update.message.reply_text("❌ Bunday faol eslatma topilmadi.")
        return

    await update.message.reply_text(
        f"🗑 <b>#{cancelled.id}</b> raqamli eslatma bekor qilindi: {html.escape(cancelled.text)}",
        parse_mode=ParseMode.HTML,
    )


async def _create_and_confirm_reminder(
    update: Update,
    config: Config,
    db: Database,
    remind_at_local: datetime,
    task_text: str,
) -> None:
    if not update.effective_user or not update.effective_chat or not update.message:
        return

    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    interval = db.get_user_interval(user_id, config.repeat_interval_seconds)

    rem = db.add_reminder(
        user_id=user_id,
        chat_id=chat_id,
        text=task_text,
        remind_at=remind_at_local.astimezone(timezone.utc),
        repeat_seconds=interval,
    )
    local_str = _format_local_dt(rem.remind_at, config.timezone)
    safe_task = html.escape(rem.text)
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("❌ Bekor qilish", callback_data=f"cancel:{rem.id}")]]
    )
    await update.message.reply_text(
        f"✅ <b>Eslatma saqlandi (#{rem.id})</b>\n\n"
        f"📌 Ish: <b>{safe_task}</b>\n"
        f"🕒 Vaqt: <b>{local_str}</b>\n"
        f"🔁 Takrorlash: har <b>{_format_interval_uz(interval)}</b>da (\"Ho'p, rahmat\" deguningizcha)",
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config, db = _get_deps(context)
    if not _is_user_allowed(update, config) or not update.effective_user or not update.message:
        return

    text = (update.message.text or "").strip()
    if not text:
        return

    if text == BTN_LIST:
        await cmd_list(update, context)
        return
    if text == BTN_INTERVAL:
        await cmd_interval(update, context)
        return
    if text == BTN_HELP:
        await _send_help(update, config)
        return

    user_id = update.effective_user.id

    # 1. Agar oldin faqat vaqtni yozgan bo'lsa, endi ish matnini qabul qilamiz
    pending_iso = context.user_data.pop("awaiting_task_for_time", None)
    if pending_iso and not is_ack_message(text):
        remind_at_local = datetime.fromisoformat(pending_iso)
        await _create_and_confirm_reminder(update, config, db, remind_at_local, text)
        return

    # 2. "Ho'p, rahmat" yoki shunga o'xshash tasdiq xabari keldimi?
    if db.has_ringing_reminders(user_id) and is_ack_message(text):
        acked = db.acknowledge_all_ringing(user_id)
        if acked:
            items = "\n".join(f"• {html.escape(r.text)}" for r in acked)
            await update.message.reply_text(
                f"✅ <b>Ho'p, rahmat! Eslatma to'xtatildi:</b>\n{items}",
                parse_mode=ParseMode.HTML,
                reply_markup=MAIN_KEYBOARD,
            )
            return

    if is_ack_message(text, require_strong_ack=True):
        await update.message.reply_text(
            "😊 Hozir jiringlab turgan faol eslatma yo'q.",
            reply_markup=MAIN_KEYBOARD,
        )
        return

    # 3. Yangi eslatmani tahlil qilish
    now_local = datetime.now(config.timezone)
    parsed = parse_reminder_input(text, now_local)
    if parsed is None:
        await update.message.reply_text(
            "🤔 Vaqtni tushuna olmadim.\n"
            "Iltimos, vaqt va ishni birga yozing. Masalan:\n"
            "• <code>15:30 da hisobot yuborish</code>\n"
            "• <code>ertaga 09:00 uchrashuv</code>\n"
            "• <code>20 minutdan keyin qo'ng'iroq qilish</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=MAIN_KEYBOARD,
        )
        return

    if not parsed.task_text:
        context.user_data["awaiting_task_for_time"] = parsed.remind_at.isoformat()
        await update.message.reply_text(
            f"🕒 Vaqt belgilandi: <b>{parsed.remind_at.strftime('%d.%m.%Y %H:%M')}</b>.\n"
            "Endi nimani eslatishim kerakligini yozing:",
            parse_mode=ParseMode.HTML,
        )
        return

    await _create_and_confirm_reminder(
        update, config, db, parsed.remind_at, parsed.task_text
    )


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config, db = _get_deps(context)
    query = update.callback_query
    if not query or not update.effective_user:
        return

    if not _is_user_allowed(update, config):
        await query.answer("Ruxsat berilmagan.", show_alert=True)
        return

    await query.answer()
    data = query.data or ""
    user_id = update.effective_user.id

    if data.startswith("ack:"):
        reminder_id = int(data.split(":", 1)[1])
        acked = db.acknowledge_reminder(reminder_id, user_id)
        if not acked:
            await query.edit_message_reply_markup(reply_markup=None)
            await query.message.reply_text("Bu eslatma allaqachon yakunlangan.")
            return
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text(
            f"✅ <b>Ho'p, rahmat qabul qilindi!</b>\n"
            f"Eslatma to'xtatildi: <b>{html.escape(acked.text)}</b>",
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("cancel:"):
        reminder_id = int(data.split(":", 1)[1])
        cancelled = db.cancel_reminder(reminder_id, user_id)
        await query.edit_message_reply_markup(reply_markup=None)
        if not cancelled:
            await query.message.reply_text("Bu eslatma topilmadi yoki allaqachon tugagan.")
            return
        await query.message.reply_text(
            f"🗑 Bekor qilindi: <b>{html.escape(cancelled.text)}</b>",
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("interval:"):
        seconds = int(data.split(":", 1)[1])
        db.set_user_interval(user_id, seconds)
        await query.edit_message_text(
            f"✅ Takrorlash oralig'i <b>{_format_interval_uz(seconds)}</b> qilib saqlandi.",
            parse_mode=ParseMode.HTML,
        )


def _build_reminder_message(rem: Reminder, config: Config) -> str:
    safe_text = html.escape(rem.text)
    local_time = _format_local_dt(rem.remind_at, config.timezone)
    if rem.ping_count == 0:
        return (
            "🔔 <b>ESLATMA!</b>\n\n"
            "Sizning shunday ishingiz bor edi:\n"
            f"📌 <b>{safe_text}</b>\n"
            f"🕒 Vaqti: {local_time}\n\n"
            "💬 <i>\"Ho'p, rahmat\" deb yozmaguningizcha yoki tugmani bosmaguningizcha "
            f"har {_format_interval_uz(rem.repeat_seconds)}da eslatib turaman.</i>"
        )
    return (
        f"⏰ <b>QAYTA ESLATMA (#{rem.ping_count + 1})!</b>\n\n"
        "Unutmang, sizning ishingiz bor edi:\n"
        f"📌 <b>{safe_text}</b>\n\n"
        "💬 <i>To'xtatish uchun \"Ho'p, rahmat\" deb yozing yoki tugmani bosing.</i>"
    )


async def reminder_worker(application: Application) -> None:
    """Har 5 soniyada vaqti kelgan eslatmalarni tekshiradi va yuboradi."""
    config: Config = application.bot_data["config"]
    db: Database = application.bot_data["db"]

    while True:
        try:
            now_utc = datetime.now(timezone.utc)
            due_list = db.get_due_reminders(now_utc)
            for rem in due_list:
                keyboard = InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton(
                                "✅ Ho'p, rahmat", callback_data=f"ack:{rem.id}"
                            )
                        ]
                    ]
                )
                try:
                    await application.bot.send_message(
                        chat_id=rem.chat_id,
                        text=_build_reminder_message(rem, config),
                        parse_mode=ParseMode.HTML,
                        reply_markup=keyboard,
                    )
                    next_ping = datetime.now(timezone.utc) + timedelta(
                        seconds=rem.repeat_seconds
                    )
                    db.mark_pinged(rem.id, next_ping)
                except Forbidden:
                    logger.warning(
                        "Foydalanuvchi (%s) botni bloklagan, #%s bekor qilindi.",
                        rem.user_id,
                        rem.id,
                    )
                    db.cancel_reminder(rem.id, rem.user_id)
                except TelegramError as exc:
                    logger.error(
                        "Xabar yuborishda xato (#%s): %s", rem.id, exc
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Eslatma workerida kutilmagan xato yuz berdi")

        await asyncio.sleep(5)


async def _health_handler(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    """Render va UptimeRobot uchun yengil HTTP 200 OK javob beradi."""
    with contextlib.suppress(Exception):
        await asyncio.wait_for(reader.read(1024), timeout=2.0)
    body = b"OK"
    response = (
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"Content-Length: 2\r\n"
        b"Connection: close\r\n\r\n" + body
    )
    with contextlib.suppress(Exception):
        writer.write(response)
        await writer.drain()
        writer.close()
        await writer.wait_closed()


async def post_init(application: Application) -> None:
    config: Config = application.bot_data["config"]
    application.bot_data["worker_task"] = asyncio.create_task(
        reminder_worker(application)
    )
    if config.port is not None:
        server = await asyncio.start_server(_health_handler, "0.0.0.0", config.port)
        application.bot_data["http_server"] = server
        logger.info("HTTP health server %s-portda ishga tushdi.", config.port)
    logger.info("Eslatma workeri ishga tushdi.")


async def post_shutdown(application: Application) -> None:
    server = application.bot_data.get("http_server")
    if server:
        server.close()
        with contextlib.suppress(Exception):
            await server.wait_closed()
    task = application.bot_data.get("worker_task")
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def main() -> None:
    config = load_config()
    db = Database(config.db_path, database_url=config.database_url)

    app = (
        Application.builder()
        .token(config.bot_token)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    app.bot_data["config"] = config
    app.bot_data["db"] = db

    app.add_handler(CommandHandler(["start", "help", "yordam"], cmd_start))
    app.add_handler(CommandHandler(["list", "royxat"], cmd_list))
    app.add_handler(CommandHandler("interval", cmd_interval))
    app.add_handler(CommandHandler(["cancel", "bekor"], cmd_cancel))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("Bot ishga tushmoqda...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
