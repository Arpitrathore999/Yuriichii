
# --------------------------------------------------------------------------------
# Elara © 2026
# handlers/whisper.py — One-Time Receiver Whisper System
# Supports: @username AND user ID
# Inline message editing after receiver reads the whisper
# --------------------------------------------------------------------------------

import re
import secrets
import html
from typing import Dict

from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
)

from core.bot import app


# ================================================================================
# CONFIG
# ================================================================================

BOT_USERNAME = "ItzElaraBot"


# ================================================================================
# WHISPER STORAGE
# ================================================================================

# token -> whisper data
#
# Whisper remains stored until:
#   • Receiver reads it once
#   • Bot restarts
#
# Sender: Unlimited reads
# Receiver: One-time read

_WHISPERS: Dict[str, dict] = {}


# ================================================================================
# REGEX
# ================================================================================

_USERNAME_RE = re.compile(
    r"(?<!\w)@([A-Za-z0-9_]{5,32})(?!\w)"
)

_USER_ID_RE = re.compile(
    r"(?<!\d)(\d{5,15})(?!\d)"
)


# ================================================================================
# HELP KEYBOARD
# ================================================================================

def _help_keyboard():
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "↗️ How to send a whisper?",
                    callback_data="wpr:help",
                )
            ]
        ]
    )


# ================================================================================
# PARSER
# ================================================================================

def _find_recipient(query: str):
    """
    Return (secret_text, recipient_token, recipient_type).

    recipient_type:
        username
        user_id
        ""
    """

    # Priority 1: Username
    matches = list(_USERNAME_RE.finditer(query))

    if matches:
        last = matches[-1]

        recipient = last.group(1)

        secret = (
            query[:last.start()] +
            query[last.end():]
        ).strip()

        return secret, recipient, "username"

    # Priority 2: User ID
    id_matches = list(_USER_ID_RE.finditer(query))

    if id_matches:
        last = id_matches[-1]

        recipient = last.group(1)

        secret = (
            query[:last.start()] +
            query[last.end():]
        ).strip()

        return secret, recipient, "user_id"

    return query.strip(), "", ""


# ================================================================================
# INLINE QUERY
# ================================================================================

@app.on_inline_query()
async def whisper_inline(_, inline_query):

    query = (inline_query.query or "").strip()

    results = []

    # --------------------------------------------------------------------------
    # INSTRUCTIONS
    # --------------------------------------------------------------------------

    instructions = InlineQueryResultArticle(
        id=f"whisper-help-{inline_query.from_user.id}",

        title="📖 Instructions",

        description="How to send and read a Whisper",

        input_message_content=InputTextMessageContent(
            "<b>🤫 Whisper Instructions</b>\n\n"

            "<b>📤 How to send:</b>\n\n"

            "<b>1️⃣ By username:</b>\n"
            f"<code>@{BOT_USERNAME} your message @username</code>\n\n"

            "<b>2️⃣ By user ID:</b>\n"
            f"<code>@{BOT_USERNAME} your message 123456789</code>\n\n"

            "<b>👤 Sender:</b>\n"
            "You can read your Whisper unlimited times "
            "until the receiver opens it.\n\n"

            "<b>🔐 Receiver:</b>\n"
            "The receiver can read the Whisper only once.\n\n"

            "<b>🗑️ After reading:</b>\n"
            "The message updates automatically after reading.\n\n"

            "<b>⚠️ Important:</b>\n"
            "Only the sender and intended receiver can read "
            "the Whisper content.",

            parse_mode=ParseMode.HTML,
        ),

        reply_markup=_help_keyboard(),
    )

    results.append(instructions)

    # --------------------------------------------------------------------------
    # NO QUERY
    # --------------------------------------------------------------------------

    if not query:
        await inline_query.answer(
            results,
            cache_time=0,
            is_personal=True,
        )
        return

    # --------------------------------------------------------------------------
    # FIND RECIPIENT
    # --------------------------------------------------------------------------

    secret_text, recipient_token, recipient_type = (
        _find_recipient(query)
    )

    if not recipient_token or not secret_text:
        await inline_query.answer(
            results,
            cache_time=0,
            is_personal=True,
        )
        return

    # --------------------------------------------------------------------------
    # RESOLVE USER
    # --------------------------------------------------------------------------

    recipient = None

    try:
        if recipient_type == "username":
            recipient = await app.get_users(recipient_token)

        elif recipient_type == "user_id":
            recipient = await app.get_users(
                int(recipient_token)
            )

    except Exception as e:
        print(
            f"[Whisper lookup] {type(e).__name__}: {e}",
            flush=True,
        )

    if not recipient:
        await inline_query.answer(
            results,
            cache_time=0,
            is_personal=True,
        )
        return

    # Don't allow bots
    if recipient.is_bot:
        await inline_query.answer(
            results,
            cache_time=0,
            is_personal=True,
        )
        return

    # Don't allow sender to whisper themselves
    if recipient.id == inline_query.from_user.id:
        await inline_query.answer(
            results,
            cache_time=0,
            is_personal=True,
        )
        return

    # --------------------------------------------------------------------------
    # CREATE TOKEN
    # --------------------------------------------------------------------------

    token = secrets.token_urlsafe(18)

    recipient_name = (
        recipient.first_name
        or recipient.username
        or str(recipient.id)
    )

    _WHISPERS[token] = {
        "sender_id": inline_query.from_user.id,
        "recipient_id": recipient.id,
        "recipient_name": recipient_name,
        "text": secret_text,
    }

    # --------------------------------------------------------------------------
    # RECIPIENT LABEL
    # --------------------------------------------------------------------------

    recipient_label = (
        f"@{recipient.username}"
        if recipient.username
        else f"ID {recipient.id}"
    )

    # --------------------------------------------------------------------------
    # WHISPER RESULT
    # --------------------------------------------------------------------------

    whisper_result = InlineQueryResultArticle(
        id=token,

        title=f"Whisper for {recipient_name} ({recipient_label})",

        description=(
            "🔐 Receiver: one-time read • "
            "Sender: unlimited reads"
        ),

        input_message_content=InputTextMessageContent(
            f"🔒 <b>Whisper for "
            f"{html.escape(recipient_name)}.</b>\n"

            "Only they can read the content.\n\n"

            "<i>👁️ Receiver can read this only once.</i>",

            parse_mode=ParseMode.HTML,
        ),

        reply_markup=InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "👁️ Read content",
                        callback_data=f"wpr:{token}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "↗️ How to send a whisper?",
                        callback_data="wpr:help",
                    )
                ],
            ]
        ),
    )

    results.append(whisper_result)

    # --------------------------------------------------------------------------
    # ANSWER
    # --------------------------------------------------------------------------

    await inline_query.answer(
        results,
        cache_time=0,
        is_personal=True,
    )


# ================================================================================
# CALLBACK HANDLER
# ================================================================================

@app.on_callback_query(filters.regex(r"^wpr:"))
async def whisper_callback(_, callback_query):

    data = callback_query.data or ""

    # --------------------------------------------------------------------------
    # HELP
    # --------------------------------------------------------------------------

    if data == "wpr:help":

        await callback_query.answer(
            "🤫 Whisper\n\n"
            f"Send: @{BOT_USERNAME} your message @username\n"
            "Or use a numeric Telegram user ID.\n\n"
            "Sender: Unlimited reads.\n"
            "Receiver: One-time read.",
            show_alert=True,
        )

        return

    # --------------------------------------------------------------------------
    # GET TOKEN
    # --------------------------------------------------------------------------

    token = data[4:]

    whisper = _WHISPERS.get(token)

    if not whisper:

        await callback_query.answer(
            "⌛ This whisper has already expired.",
            show_alert=True,
        )

        return

    user_id = callback_query.from_user.id

    # --------------------------------------------------------------------------
    # SENDER — UNLIMITED READS
    # --------------------------------------------------------------------------

    if user_id == whisper["sender_id"]:

        await callback_query.answer(
            whisper["text"],
            show_alert=True,
        )

        return

    # --------------------------------------------------------------------------
    # WRONG USER
    # --------------------------------------------------------------------------

    if user_id != whisper["recipient_id"]:

        await callback_query.answer(
            "🔒 This whisper is private.\n"
            "Only the sender and intended receiver "
            "can read it.",
            show_alert=True,
        )

        return

    # --------------------------------------------------------------------------
    # RECEIVER — ONE TIME ONLY
    # --------------------------------------------------------------------------

    # Remove token before showing the secret.
    # This prevents the receiver from reading twice.

    _WHISPERS.pop(token, None)

    # Show secret to receiver

    await callback_query.answer(
        whisper["text"],
        show_alert=True,
    )

    # --------------------------------------------------------------------------
    # UPDATE ORIGINAL WHISPER MESSAGE
    # --------------------------------------------------------------------------

    reader_name = (
        callback_query.from_user.first_name
        or "Nobody"
    )

    safe_reader_name = html.escape(reader_name)

    read_text = (
        "✅ Tʜɪꜱ Wʜɪꜱᴘᴇʀ Hᴀꜱ Bᴇᴇɴ Rᴇᴀᴅ Bʏ "
        f"<b>{safe_reader_name}</b>"
    )

    # Only How to send button remains

    help_keyboard = _help_keyboard()

    try:

        # IMPORTANT:
        # Inline messages use inline_message_id.
        # They generally don't have callback_query.message.

        if callback_query.inline_message_id:

            await app.edit_inline_text(
                inline_message_id=callback_query.inline_message_id,
                text=read_text,
                parse_mode=ParseMode.HTML,
                reply_markup=help_keyboard,
            )

        # Normal bot message fallback

        elif callback_query.message:

            await callback_query.message.edit_text(
                read_text,
                parse_mode=ParseMode.HTML,
                reply_markup=help_keyboard,
            )

        else:

            print(
                "[Whisper] No editable message reference found.",
                flush=True,
            )

    except Exception as e:

        print(
            f"[Whisper Update Error] "
            f"{type(e).__name__}: {e}",
            flush=True,
        )
