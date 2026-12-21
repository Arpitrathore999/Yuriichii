# --------------------------------------------------------------------------------
#  Elara © 2026
#  handlers/ai_media.py — photo understanding, voice notes, /image, /voice
# --------------------------------------------------------------------------------

import asyncio
import io
import re
import time

from pyrogram import filters
from pyrogram.enums import ChatAction

from core.bot import app
from database.users import ensure_user
from handlers.ai import PREFIXES, _check_spam, _get_me, _handle_block
from modules.ai import gemini
from modules.ai.companion import chat, chat_image
from modules.ai.imagegen import generate_image
from modules.ai.reply import send_ai_reply
from modules.ai.voice import text_to_voice

MAX_VOICE_SECONDS = 90
MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_COOLDOWN = 20      # seconds per user (protects the free quota)
VOICE_COOLDOWN = 10

_last_use: dict[tuple[str, int], float] = {}
_image_slots = asyncio.Semaphore(2)


def _cooldown_left(kind: str, user_id: int, seconds: int) -> int:
    now = time.time()
    left = seconds - (now - _last_use.get((kind, user_id), 0))
    if left > 0:
        return int(left) + 1
    _last_use[(kind, user_id)] = now
    return 0


def _arg(message) -> str:
    parts = (message.text or "").split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


async def _bytes_of(message) -> bytes:
    bio = await message.download(in_memory=True)
    return bio.getvalue() if hasattr(bio, "getvalue") else bytes(bio)


def _name(message) -> str | None:
    return message.from_user.first_name if message.from_user else None


# ══════════════════════════════════════════════════════════════════════════════
#  PHOTOS
# ══════════════════════════════════════════════════════════════════════════════

async def reply_about_photo(message, photo_msg, caption: str):
    """Look at photo_msg's photo and answer `message` about it (used by DM, group and reply-to-photo)."""
    if photo_msg.photo.file_size and photo_msg.photo.file_size > MAX_IMAGE_BYTES:
        return await message.reply("😭 That photo is too big, please send a smaller one.")
    await message.reply_chat_action(ChatAction.TYPING)
    try:
        raw = await _bytes_of(photo_msg)
        answer = await chat_image(message.from_user.id, caption, raw, "image/jpeg", name=_name(message))
        await send_ai_reply(message, answer)
    except Exception as e:
        print(f"[AI photo] {type(e).__name__}: {e}", flush=True)


@app.on_message(filters.private & filters.photo & filters.incoming)
async def private_photo(_, message):
    if not message.from_user:
        return
    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        return await _handle_block(message, reason, remaining)
    await ensure_user(message.from_user)
    await reply_about_photo(message, message, message.caption or "")


@app.on_message(filters.group & filters.photo & filters.incoming)
async def group_photo(_, message):
    if not message.from_user:
        return
    me = await _get_me()
    if me is None:
        return
    cap = (message.caption or "").strip()
    if cap and cap[0] in PREFIXES:
        return
    triggered = re.search(r"\belara+\b", cap, re.I)
    mentioned = me.username and re.search(rf"@{re.escape(me.username)}\b", cap, re.I)
    replied = (
        message.reply_to_message
        and message.reply_to_message.from_user
        and message.reply_to_message.from_user.id == me.id
    )
    if not (triggered or mentioned or replied):
        return
    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        return await _handle_block(message, reason, remaining)
    prompt = cap
    if me.username:
        prompt = re.sub(rf"@{re.escape(me.username)}\s*", "", prompt, count=1, flags=re.I)
    await ensure_user(message.from_user)
    await reply_about_photo(message, message, prompt.strip())


# ══════════════════════════════════════════════════════════════════════════════
#  VOICE NOTES  (speech → text → Elara → voice reply)
# ══════════════════════════════════════════════════════════════════════════════

async def _handle_voice(message):
    media = message.voice or message.audio
    if media.duration and media.duration > MAX_VOICE_SECONDS:
        return await message.reply("😭 That voice note is too long, please send a shorter one (up to 90 sec).")
    if not gemini.available():
        return await message.reply("⚠️ GEMINI_API_KEY is not configured.")
    await message.reply_chat_action(ChatAction.RECORD_AUDIO)
    try:
        raw = await _bytes_of(message)
        mime = "audio/ogg" if message.voice else (getattr(media, "mime_type", None) or "audio/ogg")
        heard = (await gemini.transcribe(raw, mime)).strip()
    except Exception as e:
        print(f"[AI transcribe] {type(e).__name__}: {e}", flush=True)
        return await message.reply("😭 I couldn't understand that voice note, can you send it again?")
    if not heard or "NO_SPEECH" in heard:
        return await message.reply("I couldn't hear anything 👀 say it again?")
    answer = await chat(message.from_user.id, heard, name=_name(message))
    await send_ai_reply(message, answer, force_voice=True)


@app.on_message(filters.private & (filters.voice | filters.audio) & filters.incoming)
async def private_voice(_, message):
    if not message.from_user:
        return
    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        return await _handle_block(message, reason, remaining)
    await ensure_user(message.from_user)
    try:
        await _handle_voice(message)
    except Exception as e:
        print(f"[AI voice private] {type(e).__name__}: {e}", flush=True)


@app.on_message(filters.group & (filters.voice | filters.audio) & filters.incoming)
async def group_voice(_, message):
    """In groups Elara only answers voice notes that reply to her."""
    if not message.from_user:
        return
    me = await _get_me()
    r = message.reply_to_message
    if me is None or not (r and r.from_user and r.from_user.id == me.id):
        return
    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        return await _handle_block(message, reason, remaining)
    await ensure_user(message.from_user)
    try:
        await _handle_voice(message)
    except Exception as e:
        print(f"[AI voice group] {type(e).__name__}: {e}", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  COMMANDS
# ══════════════════════════════════════════════════════════════════════════════

@app.on_message(filters.command("image", prefixes=PREFIXES))
async def image_cmd(_, message):
    if not message.from_user:
        return
    prompt = _arg(message)
    if not prompt and message.reply_to_message:
        prompt = (message.reply_to_message.text or message.reply_to_message.caption or "").strip()
    if not prompt:
        return await message.reply("🎨 Use: <code>/image a cute cat in space</code>", parse_mode="HTML")
    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        return await _handle_block(message, reason, remaining)
    wait = _cooldown_left("image", message.from_user.id, IMAGE_COOLDOWN)
    if wait:
        return await message.reply(f"⏳ Please wait {wait}s, you just generated an image.")

    prompt = prompt[:500]
    status = await message.reply("🎨 Creating your image...")
    try:
        async with _image_slots:
            await message.reply_chat_action(ChatAction.UPLOAD_PHOTO)
            img = await generate_image(prompt)
        bio = io.BytesIO(img)
        bio.name = "elara.png"
        await message.reply_photo(bio, caption=f"🎨 <i>{prompt[:200]}</i>", parse_mode="HTML")
        await status.delete()
    except Exception as e:
        print(f"[AI image] {type(e).__name__}: {e}", flush=True)
        await status.edit_text("😭 Couldn't create the image, please try again in a bit.")


@app.on_message(filters.command("voice", prefixes=PREFIXES))
async def voice_cmd(_, message):
    """/voice <text>  (or reply to a message with /voice) → text to voice note."""
    if not message.from_user:
        return
    text = _arg(message)
    if not text and message.reply_to_message:
        text = (message.reply_to_message.text or message.reply_to_message.caption or "").strip()
    if not text:
        return await message.reply(
            "🎙 Use: <code>/voice hello</code> or reply to a message with <code>/voice</code>",
            parse_mode="HTML",
        )
    if not gemini.available():
        return await message.reply("⚠️ GEMINI_API_KEY is not configured.")
    allowed, reason, remaining = _check_spam(message.from_user.id)
    if not allowed:
        return await _handle_block(message, reason, remaining)
    wait = _cooldown_left("voice", message.from_user.id, VOICE_COOLDOWN)
    if wait:
        return await message.reply(f"⏳ Please wait {wait}s.")
    try:
        await message.reply_chat_action(ChatAction.RECORD_AUDIO)
        bio, kind = await text_to_voice(text)
        if kind == "voice":
            await message.reply_voice(bio)
        else:
            await message.reply_audio(bio, title="Elara", performer="Elara")
    except Exception as e:
        print(f"[AI voice cmd] {type(e).__name__}: {e}", flush=True)
        await message.reply("😭 Couldn't create the voice note, please try again later.")
