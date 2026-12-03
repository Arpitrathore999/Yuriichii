
import random
import re
from pathlib import Path

from pyrogram import filters
from pyrogram.enums import ParseMode

from core.bot import app
from utils.helpers import get_reply_target
from modules.social.actions import action, get_gif_file_id, mention as _mention
from modules.social.settings import DEFAULT_CAPTIONS


COMMANDS = [
    "hug", "kiss", "bite", "slap", "punch", "cuddle",
    "pat", "highfive", "flirt", "love", "crush", "couple"
]


def _plain(text):
    return re.sub(r"<[^>]+>", "", str(text or "")).strip()


async def _send_media(message, media_path, caption, reply_markup=None):
    ext = Path(str(media_path)).suffix.lower()

    if ext in {".gif", ".webm"}:
        await message.reply_animation(
            animation=str(media_path),
            caption=caption,
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup
        )
    elif ext == ".mp4":
        await message.reply_video(
            video=str(media_path),
            caption=caption,
            parse_mode=ParseMode.HTML,
            supports_streaming=True,
            reply_markup=reply_markup
        )
    elif ext in {".jpg", ".jpeg", ".png", ".webp"}:
        await message.reply_photo(
            photo=str(media_path),
            caption=caption,
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup
        )
    else:
        await message.reply_document(
            document=str(media_path),
            caption=caption,
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup
        )


async def _get_random_members(client, chat_id, exclude_ids=(), limit=100):
    excluded = {int(x) for x in exclude_ids if x}
    members = []

    try:
        async for member in client.get_chat_members(chat_id, limit=limit):
            user = member.user

            if not user or user.is_bot or user.id in excluded:
                continue

            members.append(user)

    except Exception as e:
        print(f"[SOCIAL MEMBERS ERROR] {type(e).__name__}: {e}", flush=True)

    return members


def _special_caption(command, a, b):
    pool = DEFAULT_CAPTIONS.get(command) or ["{a} ❤️ {b}"]
    template = random.choice(pool)
    return template.format(a=a, b=b, pct=random.randint(1, 100))


async def _send_social_random_media(message, command, caption, reply_markup=None):
    try:
        media = await get_gif_file_id(command)
    except Exception as e:
        print(f"[SOCIAL MEDIA ERROR] {type(e).__name__}: {e}", flush=True)
        media = None

    if media:
        try:
            await _send_media(message, media, caption, reply_markup)
            return
        except Exception as e:
            print(f"[SOCIAL SEND ERROR] {type(e).__name__}: {e}", flush=True)

            try:
                await _send_media(message, media, _plain(caption), reply_markup)
                return
            except Exception:
                pass

    try:
        await message.reply(
            caption,
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup
        )
    except Exception:
        await message.reply(_plain(caption), reply_markup=reply_markup)


@app.on_message(filters.command(COMMANDS, prefixes=["/", ".", "!", "#"]))
async def social(_, message):
    command = (
        message.command[0].lower().lstrip("/!.#")
        if message.command else ""
    )

    if command not in COMMANDS:
        return

    # Crush
    if command == "crush":
        target = get_reply_target(message)

        if not target:
            return await message.reply(
                "❌ Reply to the user's message whose crush you want to find."
            )

        excluded = {
            target.id,
            message.from_user.id if message.from_user else 0
        }

        candidates = await _get_random_members(
            message._client, message.chat.id, excluded
        )

        if not candidates:
            return await message.reply("❌ Not enough members. 😭")

        crush = random.choice(candidates)
        caption = _special_caption(
            "crush", _mention(target), _mention(crush)
        )

        return await _send_social_random_media(message, "crush", caption)

    # Couple
    if command == "couple":
        candidates = await _get_random_members(
            message._client, message.chat.id
        )

        if len(candidates) < 2:
            return await message.reply("❌ Need at least 2 members. 💞")

        x, y = random.sample(candidates, 2)
        caption = _special_caption(
            "couple", _mention(x), _mention(y)
        )

        return await _send_social_random_media(message, "couple", caption)

    # Resolve target
    target = get_reply_target(message)

    if target is None and len(message.command or []) >= 2:
        username = str(message.command[1]).lstrip("@").strip()

        if username:
            try:
                target = await app.get_users(username)
            except Exception:
                target = None

    if target is None:
        return await message.reply(
            f"Rᴇᴘʟʏ ᴛᴏ ꜱᴏᴍᴇᴏɴᴇ'ꜱ ᴍᴇꜱꜱᴀɢᴇ ᴛᴏ {command} ᴛʜᴇᴍ 💗"
        )

    if getattr(target, "is_bot", False):
        return await message.reply(
            f"Yᴏᴜ ᴄᴀɴ'ᴛ {command} ᴀ ʙᴏᴛ! 🤖❌"
        )

    if message.from_user and target.id == message.from_user.id:
        return await message.reply(
            "❌ Yᴏᴜ ᴄᴀɴ'ᴛ ᴜꜱᴇ ᴛʜɪꜱ ᴄᴏᴍᴍᴀɴᴅ ᴏɴ ʏᴏᴜʀꜱᴇʟꜰ."
        )

    # Action
    try:
        text = await action(message, command, target)

    except Exception as e:
        print(
            f"[SOCIAL ACTION ERROR] {type(e).__name__}: {e}",
            flush=True
        )

        text = (
            f"❤️ {getattr(message.from_user, 'first_name', 'Someone')} "
            f"interacted with {getattr(target, 'first_name', 'someone')}!"
        )

    await _send_social_random_media(message, command, text)
