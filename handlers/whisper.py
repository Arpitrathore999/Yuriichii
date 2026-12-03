# --------------------------------------------------------------------------------
#  Elara © 2026
#  handlers/whisper.py — One-Time Receiver Whisper System
# --------------------------------------------------------------------------------

import re
import secrets
from typing import Dict

from pyrogram import filters
from pyrogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
)

from core.bot import app

BOT_USERNAME = "ItzElaraBot"

# Store: token -> whisper data
_WHISPERS: Dict[str, dict] = {}

# Regex patterns
_USERNAME_RE = re.compile(r"(?<!\w)@([A-Za-z0-9_]{5,32})(?!\w)")
_USER_ID_RE = re.compile(r"(?<!\d)(\d{5,15})(?!\d)")


def _find_recipient(query: str):
    """Return (secret_text, recipient_token, recipient_type)."""
    # 1. @username
    matches = list(_USERNAME_RE.finditer(query))
    if matches:
        last = matches[-1]
        return (query[:last.start()] + query[last.end():]).strip(), last.group(1), "username"

    # 2. User ID
    id_matches = list(_USER_ID_RE.finditer(query))
    if id_matches:
        last = id_matches[-1]
        return (query[:last.start()] + query[last.end():]).strip(), last.group(1), "user_id"

    return query.strip(), "", ""


@app.on_inline_query()
async def whisper_inline(_, inline_query):
    query = (inline_query.query or "").strip()
    results = []

    # 📖 Instructions Result
    instructions = InlineQueryResultArticle(
        id=f"whisper-help-{inline_query.from_user.id}",
        title="📖 Instructions",
        description="How to send and read a Whisper",
        input_message_content=InputTextMessageContent(
            "<b>🤫 Whisper Instructions</b>\n\n"
            "<b>📤 How to send:</b>\n"
            "1️⃣ By username:\n"
            f"<code>@{BOT_USERNAME} your message @username</code>\n\n"
            "2️⃣ By user ID:\n"
            f"<code>@{BOT_USERNAME} your message 123456789</code>\n\n"
            "<b>👤 Sender:</b> You can read your Whisper unlimited times.\n"
            "<b>🔐 Receiver:</b> Can read it only <b>once</b>.\n"
            "<b>🗑️ After reading:</b> The Whisper message is updated."
        ),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("↗️ How to send a whisper?", callback_data="wpr:help")]
        ]),
    )
    results.append(instructions)

    if not query:
        await inline_query.answer(results, cache_time=0, is_personal=True)
        return

    # Parse recipient
    secret_text, recipient_token, recipient_type = _find_recipient(query)
    if not recipient_token or not secret_text:
        await inline_query.answer(results, cache_time=0, is_personal=True)
        return

    # Resolve user
    recipient = None
    try:
        if recipient_type == "username":
            recipient = await app.get_users(recipient_token)
        elif recipient_type == "user_id":
            recipient = await app.get_users(int(recipient_token))
    except Exception:
        pass

    if not recipient or recipient.is_bot:
        await inline_query.answer(results, cache_time=0, is_personal=True)
        return

    token = secrets.token_urlsafe(18)
    recipient_name = recipient.first_name or recipient.username or str(recipient.id)

    _WHISPERS[token] = {
        "sender_id": inline_query.from_user.id,
        "recipient_id": recipient.id,
        "recipient_name": recipient_name,
        "text": secret_text,
    }

    recipient_label = f"@{recipient.username}" if recipient.username else f"ID {recipient.id}"

    # 🔥 Whisper Result
    whisper_result = InlineQueryResultArticle(
        id=token,
        title=f"Whisper for {recipient_name} ({recipient_label})",
        description="🔐 Receiver: one-time read • Sender: unlimited reads",
        input_message_content=InputTextMessageContent(
            f"🔒 <b>Whisper for {recipient_name}.</b>\n"
            "Only they can read the content.\n\n"
            "<i>👁️ Receiver can read this only once.</i>"
        ),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("👁️ Read content", callback_data=f"wpr:{token}")],
            [InlineKeyboardButton("↗️ How to send a whisper?", callback_data="wpr:help")]
        ]),
    )
    results.append(whisper_result)

    await inline_query.answer(results, cache_time=0, is_personal=True)


@app.on_callback_query(filters.regex(r"^wpr:"))
async def whisper_callback(_, callback_query):
    data = callback_query.data or ""

    if data == "wpr:help":
        await callback_query.answer(
            "🤫 Whisper\n\n"
            f"Send: @{BOT_USERNAME} message @username\n"
            f"Send: @{BOT_USERNAME} message 123456789\n\n"
            "👤 Sender: Unlimited reads.\n"
            "🔐 Receiver: One-time read only.\n"
            "🗑️ Message is updated after reading.",
            show_alert=True,
        )
        return

    token = data[4:]
    whisper = _WHISPERS.get(token)

    if not whisper:
        await callback_query.answer("⌛ This whisper has already expired or been read.", show_alert=True)
        return

    user_id = callback_query.from_user.id

    # 👤 SENDER — Unlimited reads (with pop-up)
    if user_id == whisper["sender_id"]:
        await callback_query.answer(whisper["text"], show_alert=True)
        return

    # ❌ WRONG USER
    if user_id != whisper["recipient_id"]:
        await callback_query.answer("🔒 This whisper is private.\nOnly the sender and intended recipient can read it.", show_alert=True)
        return

    # ✅ RECEIVER — ONE TIME READ
    _WHISPERS.pop(token, None)  # Memory se hata do (dobara na padh sake)
    
    # Popup me secret text dikhao
    await callback_query.answer(whisper["text"], show_alert=True)

    # 🔥 Msg Edit Karke Update Karo
    reader_name = callback_query.from_user.first_name or callback_query.from_user.username or f"User {user_id}"
    
    new_text = f"✅ <b>Tʜɪꜱ Wʜɪꜱᴘᴇʀ Hᴀꜱ Bᴇᴇɴ Rᴇᴀᴅ Bʏ {reader_name}.</b>"
    
    # Button hata do (sirf help button bachega)
    new_markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("↗️ How to send a whisper?", callback_data="wpr:help")]
    ])

    try:
        if callback_query.message:
            await callback_query.message.edit_text(
                text=new_text,
                reply_markup=new_markup,
                parse_mode="HTML"
            )
    except Exception as e:
        print(f"[Whisper edit] {type(e).__name__}: {e}", flush=True)
