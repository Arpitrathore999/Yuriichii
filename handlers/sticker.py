"""Sticker pack collection and random sticker replies for Elara."""

import logging
import random
import re
from datetime import datetime, timezone

import config
from pyrogram import filters
from pyrogram.enums import ChatType
from database.mongo import db
from core.bot import app

logger = logging.getLogger(__name__)

PACK_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?t\.me/addstickers/([A-Za-z0-9_]+)",
    re.IGNORECASE,
)


def _sticker_collection():
    """Return the persistent sticker-pack collection, if MongoDB is configured."""
    return db["sticker_packs"] if db is not None else None


def _extract_pack_name(text: str):
    text = (text or "").strip()
    match = PACK_URL_RE.search(text)
    if match:
        return match.group(1)

    # Also accept the sticker-set short name without the URL.
    if re.fullmatch(r"[A-Za-z0-9_]{1,64}", text):
        return text

    return None


@app.on_message(
    filters.command("addsticker") & filters.user(config.OWNER_ID)
)
async def add_sticker_pack(client, message):
    """Add or refresh a Telegram sticker pack using its t.me/addstickers link."""
    collection = _sticker_collection()
    if collection is None:
        await message.reply_text(
            "❌ MongoDB is not configured. Sticker packs cannot be saved."
        )
        return

    parts = (message.text or message.caption or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.reply_text(
            "Usage:\n/addsticker https://t.me/addstickers/PackName"
        )
        return

    pack_name = _extract_pack_name(parts[1])
    if not pack_name:
        await message.reply_text(
            "❌ Invalid sticker-pack link.\n\n"
            "Send it like this:\n"
            "/addsticker https://t.me/addstickers/PackName"
        )
        return

    status = await message.reply_text("⏳ Fetching sticker pack...")

    try:
        sticker_set = await client.get_sticker_set(pack_name)
        stickers = list(getattr(sticker_set, "stickers", []) or [])
        file_ids = [
            sticker.file_id
            for sticker in stickers
            if getattr(sticker, "file_id", None)
        ]

        if not file_ids:
            await status.edit_text("❌ This sticker pack has no usable stickers.")
            return

        await collection.update_one(
            {"_id": pack_name},
            {
                "$set": {
                    "title": getattr(sticker_set, "title", pack_name),
                    "stickers": file_ids,
                    "sticker_count": len(file_ids),
                    "added_by": int(message.from_user.id),
                    "updated_at": datetime.now(timezone.utc),
                },
                "$setOnInsert": {
                    "created_at": datetime.now(timezone.utc),
                },
            },
            upsert=True,
        )

        total_packs = await collection.count_documents(
            {"stickers.0": {"$exists": True}}
        )
        total_stickers = 0
        cursor = collection.find(
            {"stickers.0": {"$exists": True}},
            {"sticker_count": 1},
        )
        async for pack in cursor:
            total_stickers += int(pack.get("sticker_count", 0))

        await status.edit_text(
            "✅ **Sticker pack added!**\n\n"
            f"📦 Pack: `{html_escape(getattr(sticker_set, 'title', pack_name))}`\n"
            f"🎭 Stickers in this pack: `{len(file_ids)}`\n"
            f"📚 Total packs: `{total_packs}`\n"
            f"✨ Total stickers: `{total_stickers}`"
        )

    except Exception as exc:
        logger.exception("Failed to add sticker pack %s", pack_name)
        error = str(exc).replace("<", "&lt;").replace(">", "&gt;")
        await status.edit_text(
            "❌ Couldn't add this sticker pack.\n"
            f"<code>{error[:500]}</code>",
            parse_mode="html",
        )


def html_escape(value):
    """Escape text for Telegram HTML parse mode."""
    import html
    return html.escape(str(value or ""))


async def _get_random_sticker():
    collection = _sticker_collection()
    if collection is None:
        return None

    packs = []
    cursor = collection.find(
        {"stickers.0": {"$exists": True}},
        {"stickers": 1},
    )
    async for pack in cursor:
        packs.extend(pack.get("stickers") or [])

    return random.choice(packs) if packs else None


def _caption_mentions_elara(message) -> bool:
    caption = (getattr(message, "caption", None) or "").lower()
    username = (getattr(config, "BOT_USERNAME", "ItzElaraBot") or "ItzElaraBot")
    username = username.lstrip("@").lower()
    return f"@{username}" in caption


@app.on_message(filters.sticker & filters.incoming)
async def sticker_reply(client, message):
    """Reply with a random saved sticker when Elara is addressed."""
    chat = message.chat
    should_reply = False

    # In private chat, a sticker sent directly to Elara is an interaction.
    if chat and chat.type == ChatType.PRIVATE:
        should_reply = True

    # In groups, require a reply to Elara or an explicit @mention in caption.
    elif chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        replied = getattr(message, "reply_to_message", None)
        if replied and getattr(replied, "from_user", None):
            try:
                me = await client.get_me()
                should_reply = replied.from_user.id == me.id
            except Exception:
                logger.exception("Could not identify Elara's replied-to message")

        if not should_reply and _caption_mentions_elara(message):
            should_reply = True

    if not should_reply:
        return

    sticker_file_id = await _get_random_sticker()
    if not sticker_file_id:
        return

    try:
        await message.reply_sticker(sticker_file_id)
    except Exception:
        logger.exception("Failed to send a random sticker reply")
