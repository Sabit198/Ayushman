import asyncio
import html
import json
import os
import re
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


def get_user_stats(user_id: int) -> sqlite3.Row:
    return ensure_user(user_id)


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
            [InlineKeyboardButton(text=f"Join {CHANNEL_TITLE}", url=CHANNEL_INVITE_URL)],
            [InlineKeyboardButton(text="Verify Membership", callback_data="verify_join")],
        ]
    )


def mode_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(text="AADHAR to photo", callback_data="mode:aadhar")],
            [InlineKeyboardButton(text="ration to photo", callback_data="mode:ration")],
            [InlineKeyboardButton(text="My Account & Credits", callback_data="account_info")],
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
    rows.append([InlineKeyboardButton(text="Back to Modes", callback_data="back_modes")])
    return InlineKeyboardMarkup(rows)


def build_photo_url(photo_path: str | None) -> str | None:
    if not photo_path or not isinstance(photo_path, str):
        return None
    cleaned = photo_path.strip()
    if not cleaned:
        return None
    if cleaned.startswith("http://") or cleaned.startswith("https://"):
        return cleaned
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    return PHOTO_ORIGIN.rstrip("/") + cleaned


def extract_json_payload(text: str) -> object:
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    match = re.search(r"(\[.*\]|\{.*\})", stripped, re.DOTALL)
    if match:
        candidate = match.group(1)
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    return {"status": "error", "error": stripped}


async def fetch_api_records(mode: str, state: str, identifier: str) -> tuple[int, object]:
    param_name = "aadhar" if mode == "aadhar" else "ration"
    cleaned_id = re.sub(r"\s+", "", identifier)
    url = f"{API_BASE_URL}?state={quote(state)}&{param_name}={quote(cleaned_id)}"
    timeout = aiohttp.ClientTimeout(total=120, connect=20, sock_read=100)
    connector = aiohttp.TCPConnector(ssl=False, limit=10)
    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124.0.0.0 Mobile Safari/537.36",
        "Accept": "application/json, text/plain, */*",
    }
    async with aiohttp.ClientSession(timeout=timeout, connector=connector, headers=headers) as session:
        async with session.get(url) as resp:
            status = resp.status
            text = await resp.text()
            data = extract_json_payload(text)
            return status, data


def normalize_records(data: object) -> list[dict]:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("beneficiaryCards", "records", "data", "results"):
            if isinstance(data.get(key), list):
                return [item for item in data[key] if isinstance(item, dict)]
        if any(k in data for k in ("beneficiaryName", "photo", "pmjaycardNumber", "abhaID", "rationCardNumber")):
            return [data]
    return []


def clean_address(address: object) -> str:
    if not address:
        return "N/A"
    text = str(address)
    text = re.sub(r"\bnull\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+,", ",", text)
    text = re.sub(r",\s*,+", ", ", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" ,")
    return text or "N/A"


def welcome_message_text(user_id: int, first_name: str) -> str:
    stats = get_user_stats(user_id)
    remaining = get_remaining_searches(user_id)
    ref_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
    safe_name = html.escape(first_name or "User")
    return (
        f"Welcome to <b>{html.escape(BOT_USERNAME)}</b>, {safe_name}!\n"
        f"Here you can search beneficiary records with photo downloads using:\n"
        f"• AADHAR to photo (lookup by Aadhaar number)\n"
        f"• ration to photo (lookup by Ration card number — returns every member as a separate photo + JSON message)\n\n"
        f"Your Account Status:\n"
        f"• User ID: {user_id}\n"
        f"• Remaining Searches: {remaining}\n"
        f"• Daily Free Used: {int(stats['daily_used'])}/{DAILY_FREE_SEARCHES}\n"
        f"• Extra Credits: {int(stats['extra_credits'])}\n"
        f"• Referrals Completed: {int(stats['referral_count'])}\n\n"
        f"Earn More Credits:\n"
        f"Share your referral link to get +{REFER_REWARD_SEARCHES} bonus searches per friend:\n"
        f"{ref_link}\n"
        f"For paid credits DM: 𝚸𝚶𝚱𝚨 @HYDRAxPOKA\n\n"
        f"Choose an option below to begin:"
    )


def format_record_message(
    record: dict,
    index: int,
    total: int,
    mode: str,
    state: str,
    photo_downloaded: bool,
) -> tuple[str, str]:
    cleaned_record = dict(record)
    cleaned_record["address"] = clean_address(record.get("address"))
    json_pretty = json.dumps(cleaned_record, indent=2, ensure_ascii=False)
    escaped_json = html.escape(json_pretty)

    name = html.escape(str(record.get("beneficiaryName") or "N/A"))
    ration = html.escape(str(record.get("rationCardNumber") or "N/A"))
    pmjay = html.escape(str(record.get("pmjaycardNumber") or "N/A"))
    scheme = html.escape(str(record.get("scheme") or "PMJAY"))
    mode_label = "AADHAR to photo" if mode == "aadhar" else "ration to photo"
    photo_state = "Downloaded & Attached" if photo_downloaded else "Unavailable"

    short_caption = (
        f"Record {index} of {total} — {name}\n"
        f"Mode: {mode_label} | State: {html.escape(state)} | Scheme: {scheme}\n"
        f"Ration: {ration} | PMJAY: {pmjay}\n"
        f"Photo: {photo_state}"
    )

    full_json_msg = (
        f"<b>Record {index} of {total} JSON Response</b>\n"
        f"<pre><code>{escaped_json}</code></pre>"
    )

    return short_caption, full_json_msg


def expire_message_text(user_id: int) -> str:
    ref_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
    return (
        "Daily free searches expired.\n"
        f"Wait for tomorrow to get {DAILY_FREE_SEARCHES} free searches, refer friends for +{REFER_REWARD_SEARCHES} credits, or buy extra credits.\n"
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
            f"Welcome to {BOT_USERNAME}.\nJoin {CHANNEL_TITLE} first, then press Verify Membership.",
            reply_markup=verify_keyboard(),
        )
        return

    await update.message.reply_text(
        welcome_message_text(user_id, update.effective_user.first_name or "User"),
        parse_mode=ParseMode.HTML,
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
    await update.message.reply_text(
        f"Added {quantity} searches to {target_id}. Extra credits: {total_extra}"
    )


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
    await query.edit_message_text(
        welcome_message_text(user_id, query.from_user.first_name or "User"),
        parse_mode=ParseMode.HTML,
        reply_markup=mode_keyboard(),
    )


async def cb_account(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user:
        return
    user_id = query.from_user.id
    await query.answer()
    await query.edit_message_text(
        welcome_message_text(user_id, query.from_user.first_name or "User"),
        parse_mode=ParseMode.HTML,
        reply_markup=mode_keyboard(),
    )


async def cb_back_modes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user:
        return
    context.user_data["awaiting_id"] = False
    await query.answer()
    await query.edit_message_text(
        welcome_message_text(query.from_user.id, query.from_user.first_name or "User"),
        parse_mode=ParseMode.HTML,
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
            f"Join {CHANNEL_TITLE} first, then press Verify Membership.",
            reply_markup=verify_keyboard(),
        )
        return
    mode = query.data.split(":", 1)[1]
    context.user_data["mode"] = mode
    await query.answer()
    title = "AADHAR to photo" if mode == "aadhar" else "ration to photo"
    await query.edit_message_text(
        f"Selected: {title}. Choose state:",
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
            f"Join {CHANNEL_TITLE} first, then press Verify Membership.",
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


async def download_photo_bytes(session: aiohttp.ClientSession, photo_url: str) -> bytes | None:
    try:
        async with session.get(photo_url) as resp:
            if resp.status == 200:
                data = await resp.read()
                if data:
                    return data
    except Exception:
        return None
    return None


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message or not update.message.text:
        return
    user_id = update.effective_user.id
    if not context.user_data.get("awaiting_id"):
        return

    joined = await check_channel_membership(context.bot, user_id)
    if not joined:
        await update.message.reply_text(
            f"Join {CHANNEL_TITLE} first, then press Verify Membership.",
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

    status_msg = await update.message.reply_text(
        f"Searching {state_name} ({'AADHAR to photo' if mode == 'aadhar' else 'ration to photo'})..."
    )

    try:
        status, data = await fetch_api_records(mode, state_name, identifier)
    except Exception as exc:
        add_user_credits(user_id, 1)
        await status_msg.edit_text(f"API timeout or connection error: {html.escape(str(exc))}\nYour credit was refunded.")
        return

    records = normalize_records(data)

    if status != 200 or not records:
        payload = json.dumps(data, indent=2, ensure_ascii=False)
        escaped = html.escape(payload[:3700])
        await status_msg.edit_text(
            f"<b>No records found (HTTP {status})</b>\n<pre><code>{escaped}</code></pre>",
            parse_mode=ParseMode.HTML,
        )
        return

    total = len(records)
    await status_msg.edit_text(f"Found {total} record(s). Downloading photos and sending JSON responses...")

    timeout = aiohttp.ClientTimeout(total=60)
    connector = aiohttp.TCPConnector(ssl=False)
    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124.0.0.0 Mobile Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    async with aiohttp.ClientSession(timeout=timeout, connector=connector, headers=headers) as session:
        for idx, record in enumerate(records, start=1):
            photo_url = build_photo_url(record.get("photo"))
            img_bytes = await download_photo_bytes(session, photo_url) if photo_url else None
            photo_downloaded = False

            if img_bytes:
                ext = str(record.get("photoFormat") or "jpg").strip().lower()
                if ext not in ("jpg", "jpeg", "png", "webp"):
                    ext = "jpg"
                tmp_path = None
                try:
                    with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as tmp:
                        tmp.write(img_bytes)
                        tmp_path = tmp.name
                    short_caption, full_json_msg = format_record_message(
                        record, idx, total, mode, state_name, True
                    )
                    with open(tmp_path, "rb") as fh:
                        await update.message.reply_photo(
                            photo=fh,
                            caption=short_caption,
                        )
                    await update.message.reply_text(
                        full_json_msg,
                        parse_mode=ParseMode.HTML,
                    )
                    photo_downloaded = True
                except Exception:
                    photo_downloaded = False
                finally:
                    if tmp_path and os.path.exists(tmp_path):
                        os.remove(tmp_path)

            if not photo_downloaded:
                _, full_json_msg = format_record_message(
                    record, idx, total, mode, state_name, False
                )
                await update.message.reply_text(
                    full_json_msg,
                    parse_mode=ParseMode.HTML,
                )

            await asyncio.sleep(0.25)

    remaining = get_remaining_searches(user_id)
    ref_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
    await update.message.reply_text(
        f"Done. Sent {total} record(s).\nRemaining searches: {remaining}\nRefer link: {ref_link}",
        reply_markup=mode_keyboard(),
    )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                f"Bot error: {html.escape(str(context.error))}"
            )
        except Exception:
            pass


async def run_server() -> None:
    init_db()
    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("add", cmd_add))
    application.add_handler(CallbackQueryHandler(cb_verify, pattern="^verify_join$"))
    application.add_handler(CallbackQueryHandler(cb_account, pattern="^account_info$"))
    application.add_handler(CallbackQueryHandler(cb_back_modes, pattern="^back_modes$"))
    application.add_handler(CallbackQueryHandler(cb_mode, pattern="^mode:"))
    application.add_handler(CallbackQueryHandler(cb_state, pattern="^state:"))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    application.add_error_handler(error_handler)

    await application.initialize()
    await application.start()

    async def health_handler(request: web.Request) -> web.Response:
        return web.Response(text="OK")

    async def webhook_handler(request: web.Request) -> web.Response:
        payload = await request.json()
        update = Update.de_json(payload, application.bot)
        asyncio.create_task(application.process_update(update))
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
