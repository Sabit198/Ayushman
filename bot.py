import asyncio
import html
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from urllib.parse import quote
from aiohttp import web
import aiohttp
from telegram import (
    Bot,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

BOT_TOKEN = os.getenv("BOT_TOKEN", "9125997476:AAGwzyiKluNcMEX0-N024HepDU4yJHIegBk")
BOT_USERNAME = os.getenv("BOT_USERNAME", "IDNEX_Pro_Bot")
ADMIN_ID = int(os.getenv("ADMIN_ID", "8269316828"))
CHANNEL_TITLE = os.getenv("CHANNEL_TITLE", "𝐂𝐘𝐁𝚬𝐑 𝐒𝐘𝚴𝐃𝚰𝐂𝚨𝐓𝚬")
CHANNEL_INVITE_URL = os.getenv("CHANNEL_INVITE_URL", "https://t.me/+ZpS2vyRDRrAxNGRl")
CHANNEL_CHAT_ID = int(os.getenv("CHANNEL_CHAT_ID", "-1003376910382"))
API_BASE_URL = os.getenv("API_BASE_URL", "https://api.taiseclab.com/ayushman.php")
PHOTO_ORIGIN = os.getenv("PHOTO_ORIGIN", "https://api.taiseclab.com")
DB_PATH = os.getenv("DB_PATH", "bot_data.sqlite3")
PORT = int(os.getenv("PORT", "10000"))
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip()
DAILY_FREE_SEARCHES = 2
REFER_REWARD_SEARCHES = 2

STATES = [
    "ANDAMAN AND NICOBAR ISLANDS",
    "ANDHRA PRADESH",
    "ARUNACHAL PRADESH",
    "ASSAM",
    "BIHAR",
    "CHANDIGARH",
    "CHHATTISGARH",
    "DELHI",
    "GOA",
    "GUJARAT",
    "HARYANA",
    "HIMACHAL PRADESH",
    "JAMMU AND KASHMIR",
    "JHARKHAND",
    "KARNATAKA",
    "KERALA",
    "LADAKH",
    "LAKSHADWEEP",
    "MADHYA PRADESH",
    "MAHARASHTRA",
    "MANIPUR",
    "MEGHALAYA",
    "MIZORAM",
    "NAGALAND",
    "ODISHA",
    "PUDUCHERRY",
    "PUNJAB",
    "RAJASTHAN",
    "SIKKIM",
    "TAMIL NADU",
    "TELANGANA",
    "THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU",
    "TRIPURA",
    "UTTAR PRADESH",
    "UTTARAKHAND",
    "WEST BENGAL",
]


def utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = get_db()
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                extra_credits INTEGER NOT NULL DEFAULT 0,
                daily_used INTEGER NOT NULL DEFAULT 0,
                last_reset TEXT NOT NULL,
                referred_by INTEGER,
                referral_count INTEGER NOT NULL DEFAULT 0
            )
            """
        )
    conn.close()


def ensure_user(user_id: int, referrer_id: int | None = None) -> sqlite3.Row:
    today = utc_today()
    conn = get_db()
    with conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            valid_ref = None
            if referrer_id is not None and referrer_id != user_id:
                ref_row = conn.execute("SELECT user_id FROM users WHERE user_id = ?", (referrer_id,)).fetchone()
                if ref_row is not None:
                    valid_ref = referrer_id
            conn.execute(
                "INSERT INTO users (user_id, extra_credits, daily_used, last_reset, referred_by, referral_count) VALUES (?, 0, 0, ?, ?, 0)",
                (user_id, today, valid_ref),
            )
            if valid_ref is not None:
                conn.execute(
                    "UPDATE users SET extra_credits = extra_credits + ?, referral_count = referral_count + 1 WHERE user_id = ?",
                    (REFER_REWARD_SEARCHES, valid_ref),
                )
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        elif row["last_reset"] != today:
            conn.execute(
                "UPDATE users SET daily_used = 0, last_reset = ? WHERE user_id = ?",
                (today, user_id),
            )
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return row


def get_remaining_searches(user_id: int) -> int:
    row = ensure_user(user_id)
    free_left = max(0, DAILY_FREE_SEARCHES - int(row["daily_used"]))
    return free_left + int(row["extra_credits"])


def consume_search(user_id: int) -> bool:
    row = ensure_user(user_id)
    daily_used = int(row["daily_used"])
    extra_credits = int(row["extra_credits"])
    conn = get_db()
    with conn:
        if daily_used < DAILY_FREE_SEARCHES:
            conn.execute(
                "UPDATE users SET daily_used = daily_used + 1 WHERE user_id = ?",
                (user_id,),
            )
            conn.close()
            return True
        if extra_credits > 0:
            conn.execute(
                "UPDATE users SET extra_credits = extra_credits - 1 WHERE user_id = ?",
                (user_id,),
            )
            conn.close()
            return True
    conn.close()
    return False


def add_user_credits(user_id: int, quantity: int) -> int:
    ensure_user(user_id)
    conn = get_db()
    with conn:
        conn.execute(
            "UPDATE users SET extra_credits = extra_credits + ? WHERE user_id = ?",
            (quantity, user_id),
        )
        row = conn.execute("SELECT extra_credits FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return int(row["extra_credits"]) if row else 0


async def check_channel_membership(bot: Bot, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_CHAT_ID, user_id=user_id)
        return member.status in ("member", "administrator", "creator", "restricted")
    except TelegramError:
        return False


def verify_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(text=CHANNEL_TITLE, url=CHANNEL_INVITE_URL)],
            [InlineKeyboardButton(text="Verify", callback_data="verify_join")],
        ]
    )


def mode_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(text="AADHAR to photo", callback_data="mode:aadhar")],
            [InlineKeyboardButton(text="ration to photo", callback_data="mode:ration")],
        ]
    )


def states_keyboard(mode: str) -> InlineKeyboardMarkup:
    rows = []
    for i in range(0, len(STATES), 2):
        row = []
        s1 = STATES[i]
        row.append(InlineKeyboardButton(text=f"[ {s1} ]", callback_data=f"state:{mode}:{i}"))
        if i + 1 < len(STATES):
            s2 = STATES[i + 1]
            row.append(InlineKeyboardButton(text=f"[ {s2} ]", callback_data=f"state:{mode}:{i + 1}"))
        rows.append(row)
    return InlineKeyboardMarkup(rows)


def build_photo_url(photo_path: str | None) -> str | None:
    if not photo_path or not isinstance(photo_path, str):
        return None
    cleaned = photo_path.strip()
    if cleaned.startswith("http://") or cleaned.startswith("https://"):
        return cleaned
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    return PHOTO_ORIGIN.rstrip("/") + cleaned


async def fetch_api_records(mode: str, state: str, identifier: str) -> tuple[int, object]:
    param_name = "aadhar" if mode == "aadhar" else "ration"
    url = f"{API_BASE_URL}?state={quote(state)}&{param_name}={quote(identifier)}"
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url) as resp:
            status = resp.status
            text = await resp.text()
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = {"status": "error", "error": text}
            return status, data


def normalize_records(data: object) -> list[dict]:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        if isinstance(data.get("beneficiaryCards"), list):
            return [item for item in data["beneficiaryCards"] if isinstance(item, dict)]
        if "beneficiaryName" in data or "photo" in data:
            return [data]
    return []


def expire_message_text(user_id: int) -> str:
    ref_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
    return (
        "Daily free searches expired. Wait for tomorrow to get 2 free search or buy credit.\n"
        "For buy credit DM 𝚸𝚶𝚱𝚨 @HYDRAxPOKA\n"
        f"Refer link: {ref_link}"
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    user_id = update.effective_user.id
    referrer_id = None
    if context.args:
        arg = context.args[0].strip()
        if arg.startswith("ref_"):
            try:
                referrer_id = int(arg[4:])
            except ValueError:
                referrer_id = None
    ensure_user(user_id, referrer_id=referrer_id)

    joined = await check_channel_membership(context.bot, user_id)
    if not joined:
        await update.message.reply_text(
            f"Join {CHANNEL_TITLE} first, then press Verify.",
            reply_markup=verify_keyboard(),
        )
        return

    ref_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
    remaining = get_remaining_searches(user_id)
    await update.message.reply_text(
        f"Verified. Remaining searches: {remaining}\nRefer link: {ref_link}",
        reply_markup=mode_keyboard(),
    )


async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    if update.effective_user.id != ADMIN_ID:
        return
    if len(context.args) < 2:
        await update.message.reply_text("Usage: /add <id> <quantity>")
        return
    try:
        target_id = int(context.args[0])
        quantity = int(context.args[1])
    except ValueError:
        await update.message.reply_text("Invalid id or quantity.")
        return
    total_extra = add_user_credits(target_id, quantity)
    await update.message.reply_text(f"Added {quantity} searches to {target_id}. Extra credits: {total_extra}")


async def cb_verify(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user:
        return
    user_id = query.from_user.id
    ensure_user(user_id)
    joined = await check_channel_membership(context.bot, user_id)
    if not joined:
        await query.answer("Join the channel first.", show_alert=True)
        return
    await query.answer("Verified.")
    ref_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
    remaining = get_remaining_searches(user_id)
    await query.edit_message_text(
        f"Verified. Remaining searches: {remaining}\nRefer link: {ref_link}",
        reply_markup=mode_keyboard(),
    )


async def cb_mode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    user_id = query.from_user.id
    joined = await check_channel_membership(context.bot, user_id)
    if not joined:
        await query.answer("Join the channel first.", show_alert=True)
        await query.edit_message_text(
            f"Join {CHANNEL_TITLE} first, then press Verify.",
            reply_markup=verify_keyboard(),
        )
        return
    mode = query.data.split(":", 1)[1]
    context.user_data["mode"] = mode
    await query.answer()
    await query.edit_message_text(
        f"Selected: {mode.upper()}. Choose state:",
        reply_markup=states_keyboard(mode),
    )


async def cb_state(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    user_id = query.from_user.id
    joined = await check_channel_membership(context.bot, user_id)
    if not joined:
        await query.answer("Join the channel first.", show_alert=True)
        await query.edit_message_text(
            f"Join {CHANNEL_TITLE} first, then press Verify.",
            reply_markup=verify_keyboard(),
        )
        return
    parts = query.data.split(":")
    if len(parts) != 3:
        return
    mode = parts[1]
    idx = int(parts[2])
    state_name = STATES[idx]
    context.user_data["mode"] = mode
    context.user_data["state"] = state_name
    context.user_data["awaiting_id"] = True
    await query.answer()
    label = "Aadhar number" if mode == "aadhar" else "Ration card number"
    await query.edit_message_text(f"State: {state_name}\nEnter {label}:")


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message or not update.message.text:
        return
    user_id = update.effective_user.id
    if not context.user_data.get("awaiting_id"):
        return

    joined = await check_channel_membership(context.bot, user_id)
    if not joined:
        await update.message.reply_text(
            f"Join {CHANNEL_TITLE} first, then press Verify.",
            reply_markup=verify_keyboard(),
        )
        return

    if get_remaining_searches(user_id) <= 0:
        await update.message.reply_text(expire_message_text(user_id))
        return

    mode = context.user_data.get("mode", "aadhar")
    state_name = context.user_data.get("state", "WEST BENGAL")
    identifier = update.message.text.strip()
    context.user_data["awaiting_id"] = False

    if not consume_search(user_id):
        await update.message.reply_text(expire_message_text(user_id))
        return

    status, data = await fetch_api_records(mode, state_name, identifier)
    records = normalize_records(data)

    if status != 200 or not records:
        payload = json.dumps(data, indent=2, ensure_ascii=False)
        escaped = html.escape(payload)
        await update.message.reply_text(
            f"<pre><code>{escaped}</code></pre>",
            parse_mode=ParseMode.HTML,
        )
        return

    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for record in records:
            payload = json.dumps(record, indent=2, ensure_ascii=False)
            escaped = html.escape(payload)
            caption = f"<pre><code>{escaped}</code></pre>"
            photo_url = build_photo_url(record.get("photo"))
            sent_photo = False

            if photo_url:
                try:
                    async with session.get(photo_url) as p_resp:
                        if p_resp.status == 200:
                            img_bytes = await p_resp.read()
                            if img_bytes:
                                with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                                    tmp.write(img_bytes)
                                    tmp_path = tmp.name
                                try:
                                    with open(tmp_path, "rb") as fh:
                                        if len(caption) <= 1024:
                                            await update.message.reply_photo(
                                                photo=fh,
                                                caption=caption,
                                                parse_mode=ParseMode.HTML,
                                            )
                                        else:
                                            await update.message.reply_photo(photo=fh)
                                            await update.message.reply_text(
                                                caption,
                                                parse_mode=ParseMode.HTML,
                                            )
                                    sent_photo = True
                                finally:
                                    if os.path.exists(tmp_path):
                                        os.remove(tmp_path)
                except Exception:
                    sent_photo = False

            if not sent_photo:
                await update.message.reply_text(caption, parse_mode=ParseMode.HTML)


async def run_server() -> None:
    init_db()
    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("add", cmd_add))
    application.add_handler(CallbackQueryHandler(cb_verify, pattern="^verify_join$"))
    application.add_handler(CallbackQueryHandler(cb_mode, pattern="^mode:"))
    application.add_handler(CallbackQueryHandler(cb_state, pattern="^state:"))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    await application.initialize()
    await application.start()

    async def health_handler(request: web.Request) -> web.Response:
        return web.Response(text="OK")

    async def webhook_handler(request: web.Request) -> web.Response:
        payload = await request.json()
        update = Update.de_json(payload, application.bot)
        await application.process_update(update)
        return web.Response(text="OK")

    app = web.Application()
    app.router.add_get("/", health_handler)
    app.router.add_get("/health", health_handler)
    app.router.add_post("/webhook", webhook_handler)

    if WEBHOOK_URL:
        await application.bot.set_webhook(url=WEBHOOK_URL.rstrip("/") + "/webhook")
    else:
        await application.bot.delete_webhook(drop_pending_updates=False)
        asyncio.create_task(application.updater.start_polling())

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

    stop_event = asyncio.Event()
    try:
        await stop_event.wait()
    finally:
        if application.updater and application.updater.running:
            await application.updater.stop()
        await application.stop()
        await application.shutdown()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(run_server())
