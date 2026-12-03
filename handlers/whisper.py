
import re
import html
import secrets
import logging
import asyncio

from typing import Dict, Optional

from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import (
    InlineQueryResultArticle,
    InputTextMessageContent,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

from core.bot import app


logger = logging.getLogger(__name__)

BOT_USERNAME = "ItzElaraBot"

# In-memory whisper storage
_WHISPERS: Dict[str, dict] = {}

# Prevent two simultaneous reads of the same whisper
_WHISPER_LOCK = asyncio.Lock()


# --------------------------------------------------
# RECIPIENT PARSER
# --------------------------------------------------

def _find_recipient(query: str):
    """
    Supports:
      Your secret message @username
      Your secret message 123456789

    The last matching username or numeric ID is used.
    """

    matches = list(
        re.finditer(
            r"@([A-Za-z0-9_]{5,32})|(?<!\d)(\d{5,15})(?!\d)",
            query
        )
    )

    if not matches:
        return None, None

    match = matches[-1]

    if match.group(1):
        recipient_token = match.group(1)
    else:
        recipient_token = match.group(2)

    secret_text = (
        query[:match.start()] + query[match.end():]
    ).strip()

    if not secret_text:
        return recipient_token, None

    return recipient_token, secret_text


# --------------------------------------------------
# HELP ARTICLE
# --------------------------------------------------

def _help_article():
    return InlineQueryResultArticle(
        id="whisper_help",
        title="↗️ How to send a whisper?",
        description="Learn how to send a private one-time whisper.",
        input_message_content=InputTextMessageContent(
            "🤫 **How to send a whisper?**\n\n"
            "1. Open any Telegram chat.\n"
            "2. Type `@ItzElaraBot` followed by your secret message.\n"
            "3. Add the receiver's @username or User ID.\n"
            "4. Select the whisper result and send it.\n\n"
            "🔐 Only the intended receiver can open it.\n"
            "💌 The receiver can read it only once."
        )
    )


# --------------------------------------------------
# INLINE QUERY HANDLER
# --------------------------------------------------

@app.on_inline_query()
async def whisper_inline(client, inline_query):

    query = (inline_query.query or "").strip()

    results = [_help_article()]

    recipient_token, secret_text = _find_recipient(query)

    if not recipient_token or not secret_text:
        await inline_query.answer(
            results,
            cache_time=0,
            is_personal=True
        )
        return

    # Resolve recipient
    try:
        if recipient_token.isdigit():
            recipient = await app.get_users(int(recipient_token))
        else:
            recipient = await app.get_users(recipient_token)

    except Exception:
        await inline_query.answer(
            results,
            cache_time=0,
            is_personal=True
        )
        return

    if recipient.is_bot:
        await inline_query.answer(
            results,
            cache_time=0,
            is_personal=True
        )
        return

    # Generate unique whisper token
    token = secrets.token_urlsafe(18)

    recipient_name = html.escape(
        recipient.first_name or "User"
    )

    # Clickable recipient name
    clickable_recipient = (
        f'<a href="tg://user?id={recipient.id}">'
        f'{recipient_name}</a>'
    )

    # Save whisper
    _WHISPERS[token] = {
        "sender_id": inline_query.from_user.id,
        "recipient_id": recipient.id,
        "recipient_name": recipient.first_name or "User",
        "text": secret_text,
    }

    # Initial message
    recipient_name = html.escape(
    recipient.first_name or "User"
)

clickable_recipient = (
    f'<a href="tg://user?id={recipient.id}">'
    f'{recipient_name}</a>'
)

whisper_message = (
    f"🤫 ᴘꜱꜱᴛ... {clickable_recipient}, "
    "ᴛʜɪꜱ ɪꜱ ᴊᴜꜱᴛ ꜰᴏʀ ʏᴏᴜ!\n"
    "🔐 ᴋᴇᴇᴘ ɪᴛ ᴘʀɪᴠᴀᴛᴇ. 💌"
)

    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "👁️ Read content",
                    callback_data=f"wpr:read:{token}"
                )
            ],
            [
                InlineKeyboardButton(
                    "↗️ How to send a whisper?",
                    callback_data="wpr:help"
                )
            ],
        ]
    )

    results.append(
        InlineQueryResultArticle(
            id=token,
            title=f"🤫 Whisper for {recipient.first_name or 'User'}",
            description="Send a private one-time whisper.",
            input_message_content=InputTextMessageContent(
                whisper_message,
                parse_mode=ParseMode.HTML
            ),
            reply_markup=keyboard
        )
    )

    await inline_query.answer(
        results,
        cache_time=0,
        is_personal=True
    )


# --------------------------------------------------
# CALLBACK QUERY HANDLER
# --------------------------------------------------

@app.on_callback_query(filters.regex(r"^wpr:"))
async def whisper_callback(client, callback_query):

    data = callback_query.data or ""

    # Help button
    if data == "wpr:help":
        await callback_query.answer(
            "🤫 Use @ItzElaraBot in any chat.\n\n"
            "Write your secret message and add the receiver's "
            "@username or User ID.\n\n"
            "💌 Select the whisper result and send it.",
            show_alert=True
        )
        return

    # Read button
    if not data.startswith("wpr:read:"):
        return

    token = data.split(":", 2)[2]
    user_id = callback_query.from_user.id

    # Protect one-time reading
    async with _WHISPER_LOCK:

        whisper = _WHISPERS.get(token)

        if not whisper:
            await callback_query.answer(
                "❌ This whisper has already been opened or expired.",
                show_alert=True
            )
            return

        # Sender can read until receiver opens it
        if user_id == whisper["sender_id"]:
            await callback_query.answer(
                whisper["text"],
                show_alert=True
            )
            return

        # Only intended receiver can read
        if user_id != whisper["recipient_id"]:
            await callback_query.answer(
                "🔒 This whisper is not meant for you!",
                show_alert=True
            )
            return

        # Deliver secret first
        await callback_query.answer(
            whisper["text"],
            show_alert=True
        )

        # Consume whisper after receiver reads it
        _WHISPERS.pop(token, None)

    # --------------------------------------------------
    # UPDATE ORIGINAL INLINE MESSAGE
    # --------------------------------------------------

    reader = callback_query.from_user

    reader_name = html.escape(
        reader.first_name or "Unknown"
    )

    # Clickable reader name + letter emoji
    read_text = (
        "✅ ᴡʜɪꜱᴘᴇʀ ꜱᴜᴄᴄᴇꜱꜱꜰᴜʟʟʏ ᴏᴘᴇɴᴇᴅ ʙʏ\n"
        f'<a href="tg://user?id={reader.id}">'
        f'{reader_name}</a> 💌'
    )

    # Keep only the help button
    help_keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "↗️ How to send a whisper?",
                    callback_data="wpr:help"
                )
            ]
        ]
    )

    try:
        # Inline messages use inline_message_id
        if callback_query.inline_message_id:

            await app.edit_inline_text(
                inline_message_id=callback_query.inline_message_id,
                text=read_text,
                parse_mode=ParseMode.HTML,
                reply_markup=help_keyboard,
                disable_web_page_preview=True
            )

        # Fallback for normal messages
        elif callback_query.message:

            await callback_query.message.edit_text(
                text=read_text,
                parse_mode=ParseMode.HTML,
                reply_markup=help_keyboard,
                disable_web_page_preview=True
            )

    except Exception as e:
        logger.exception(
            "Failed to update opened whisper message: %s",
            e
        )
