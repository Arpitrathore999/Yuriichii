# --------------------------------------------------------------------------------
# Elara © 2026
# handlers/quote.py — Quote sticker / image generator
# Commands: /q, /q img, /q N, /q -N, /q r, /q c, /qhelp
# No database or persistent storage is used.
# --------------------------------------------------------------------------------

from __future__ import annotations

import os
import re
import tempfile

from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import Message

from core.bot import app
from core.media_sticker import is_motion, video_sticker
from core.quotly import (
    build_message_dict,
    crop_to_strip,
    flatten_png,
    generate_quote_png,
    png_to_webp,
)

PREFIXES = ["/", "!", "."]
_NUM_RE = re.compile(r"^-?\d+$")
MAX_EXTRA_MESSAGES = 10


def _parse_args(raw: list[str]):
    count = 0
    as_image = False
    show_reply = False
    crop = False

    for argument in raw:
        value = argument.lower()
        if _NUM_RE.fullmatch(value):
            try:
                count = max(-MAX_EXTRA_MESSAGES, min(MAX_EXTRA_MESSAGES, int(value)))
            except ValueError:
                pass
        elif value in ("img", "png", "image"):
            as_image = True
        elif value in ("r", "reply"):
            show_reply = True
        elif value in ("c", "crop"):
            crop = True

    return count, as_image, show_reply, crop


async def _collect_range(message: Message, count: int) -> list[Message]:
    """Return the replied-to message plus up to N older/newer messages.

    Bots are not allowed to call get_chat_history, so neighbours are fetched
    by message id with get_messages (works for bots in groups).
    """
    replied = message.reply_to_message
    if not replied:
        return []

    targets = [replied]
    if count == 0:
        return targets

    chat_id = message.chat.id
    if count < 0:
        ids = [i for i in range(replied.id - abs(count), replied.id) if i > 0]
    else:
        ids = [i for i in range(replied.id + 1, replied.id + count + 1) if i != message.id]
    if not ids:
        return targets

    try:
        fetched = await app.get_messages(chat_id, ids)
        if not isinstance(fetched, list):
            fetched = [fetched]
        extra = [m for m in fetched
                 if m and not getattr(m, "empty", False) and not getattr(m, "service", None)
                 and m.id != message.id]
        extra.sort(key=lambda m: m.id)
        targets = extra + targets if count < 0 else targets + extra
    except Exception as exc:
        print(f"[QUOTE history] {type(exc).__name__}: {exc}", flush=True)

    return targets


def _help_text() -> str:
    return (
        "📱 <b>ǫᴜᴏᴛᴇ ɢᴇɴᴇʀᴀᴛᴏʀ</b>\n\n"
        "<b>📌 ʙᴀsɪᴄ:</b>\n"
        "• <b>ᴘʀɪᴠᴀᴛᴇ:</b> ꜰᴏʀᴡᴀʀᴅ ᴀ ᴍᴇssᴀɢᴇ → ɢᴇᴛ ᴀ sᴛɪᴄᴋᴇʀ\n"
        "• <b>ɢʀᴏᴜᴘ:</b> ʀᴇᴘʟʏ <code>/q</code> ᴛᴏ ᴀɴʏ ᴍᴇssᴀɢᴇ\n\n"
        "<b>📚 ᴍᴜʟᴛɪᴘʟᴇ ᴍᴇssᴀɢᴇs:</b>\n"
        "• <code>/q 3</code> — ʀᴇᴘʟɪᴇᴅ + 3 ɴᴇᴡᴇʀ ᴍᴇssᴀɢᴇs\n"
        "• <code>/q -3</code> — ʀᴇᴘʟɪᴇᴅ + 3 ᴏʟᴅᴇʀ ᴍᴇssᴀɢᴇs\n\n"
        "<b>🖼 ꜰᴏʀᴍᴀᴛ:</b>\n"
        "• <code>/q img</code> — ᴘɴɢ ɪɴsᴛᴇᴀᴅ ᴏꜰ sᴛɪᴄᴋᴇʀ\n\n"
        "<b>🎯 ᴇxᴛʀᴀs:</b>\n"
        "• <code>/q c</code> — ᴄᴇɴᴛᴇʀ ᴄʀᴏᴘ\n"
        "• <code>/q r</code> — ɪɴᴄʟᴜᴅᴇ ᴛʜᴇ ʀᴇᴘʟɪᴇᴅ ᴍᴇssᴀɢᴇ ᴄᴏɴᴛᴇxᴛ\n\n"
        "<i>💡 ᴄᴏᴍʙɪɴᴇ ꜰʟᴀɢs: <code>/q 3 img</code>, <code>/q r img</code></i>"
    )


async def _delete_status(status) -> None:
    if status:
        try:
            await status.delete()
        except Exception:
            pass


async def _send_quote(message: Message, png: bytes, *, as_image: bool = False) -> None:
    """Send generated quote and always clean up temporary files."""
    if as_image:
        temp = tempfile.NamedTemporaryFile(delete=False, suffix=".png")
        try:
            temp.write(flatten_png(png))
            temp.close()
            await message.reply_photo(photo=temp.name)
        finally:
            try:
                temp.close()
            except Exception:
                pass
            try:
                os.remove(temp.name)
            except OSError:
                pass
        return

    webp = png_to_webp(png)
    if webp:
        temp = tempfile.NamedTemporaryFile(delete=False, suffix=".webp")
        try:
            temp.write(webp)
            temp.close()
            await message.reply_sticker(sticker=temp.name)
            return
        finally:
            try:
                temp.close()
            except Exception:
                pass
            try:
                os.remove(temp.name)
            except OSError:
                pass

    # Pillow/WebP conversion can fail on a minimal host; PNG still works as photo.
    await _send_quote(message, png, as_image=True)


@app.on_message(filters.command(["qhelp", "quotehelp"], prefixes=PREFIXES))
async def qhelp_cmd(_, message: Message):
    await message.reply(_help_text(), parse_mode=ParseMode.HTML)


@app.on_message(
    filters.command("q", prefixes=PREFIXES) & (filters.group | filters.private)
)
async def quote_cmd(_, message: Message):
    if not message.from_user:
        return

    if not message.reply_to_message:
        return await message.reply(_help_text(), parse_mode=ParseMode.HTML)

    if is_motion(message.reply_to_message):  # video / GIF -> video sticker
        path = await video_sticker(message.reply_to_message)
        if not path:
            return await message.reply("❌ <b>ᴄᴏᴜʟᴅ ɴᴏᴛ ᴄᴏɴᴠᴇʀᴛ ᴛʜɪꜱ ᴠɪᴅᴇᴏ.</b>", parse_mode=ParseMode.HTML)
        try:
            return await message.reply_sticker(path)
        finally:
            os.remove(path)

    raw_args = [str(value) for value in (message.command or [])[1:]]
    count, as_image, show_reply, crop = _parse_args(raw_args)
    targets = await _collect_range(message, count)
    if not targets:
        return

    payload = []
    for target in targets:
        try:
            payload.append(await build_message_dict(target, include_reply=show_reply))
        except Exception as exc:
            print(f"[QUOTE build] {type(exc).__name__}: {exc}", flush=True)

    if not payload:
        return await message.reply(
            "❌ <b>ꜰᴀɪʟᴇᴅ ᴛᴏ ʙᴜɪʟᴅ ǫᴜᴏᴛᴇ.</b>",
            parse_mode=ParseMode.HTML,
        )

    try:
        status = await message.reply(
            "🎨 <b>ɢᴇɴᴇʀᴀᴛɪɴɢ ǫᴜᴏᴛᴇ...</b>",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        status = None

    try:
        png = await generate_quote_png(payload)
        if not png:
            return await message.reply(
                "❌ <b>ǫᴜᴏᴛᴇ ʀᴇɴᴅᴇʀ ꜰᴀɪʟᴇᴅ. ᴛʀʏ ᴀɢᴀɪɴ.</b>",
                parse_mode=ParseMode.HTML,
            )

        if crop:
            png = crop_to_strip(png)
        await _send_quote(message, png, as_image=as_image)
    except Exception as exc:
        print(f"[QUOTE command] {type(exc).__name__}: {exc}", flush=True)
        await message.reply(
            "❌ <b>ǫᴜᴏᴛᴇ ɢᴇɴᴇʀᴀᴛɪᴏɴ ғᴀɪʟᴇᴅ.</b> ᴘʟᴇᴀsᴇ ᴛʀʏ ᴀɢᴀɪɴ.",
            parse_mode=ParseMode.HTML,
        )
    finally:
        await _delete_status(status)


@app.on_message(filters.private & filters.forwarded)
async def quote_forward_cmd(_, message: Message):
    if message.text and message.text.startswith(tuple(PREFIXES)):
        return
    if message.from_user and message.from_user.is_bot:
        return

    try:
        payload = [await build_message_dict(message, include_reply=False)]
        png = await generate_quote_png(payload)
        if png:
            await _send_quote(message, png, as_image=False)
    except Exception as exc:
        print(f"[QUOTE forwarded] {type(exc).__name__}: {exc}", flush=True)
