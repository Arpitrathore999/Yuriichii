# Outlaw Music - Rich Web App Player
# Video is uploaded to Telegram first; Rich Messages cannot use a raw HTTP URL
# as the media payload. The temporary upload message is deleted after its file_id
# has been captured.

import asyncio
import logging
import os
import tempfile

import aiohttp
from pyrogram import filters
from pyrogram.types import InputMediaVideo, InputRichMessage, InputRichMessageMedia, Message

from core.bot import app
from utils.rich_ui import rich_button, rich_heading

logger = logging.getLogger(__name__)

PREFIXES = ["/", "!", "."]
PLAYER_BOT_USERNAME = "OutlawXmusicBot"
PLAYER_APP_SHORT_NAME = "web"
VIDEO_URL = (
    "https://ik.imagekit.io/klirlaxnf/"
    "VID_20261020_163531.mp4?updatedAt=1792494518151"
)
VIDEO_MEDIA_ID = "outlaw_player_video"
BUTTON_STYLES = ("primary", "danger", "success")
ANIMATION_INTERVAL = 4
MAX_VIDEO_BYTES = 50 * 1024 * 1024

_PLAYER_TASKS = {}
_VIDEO_FILE_ID = None
_VIDEO_LOCK = asyncio.Lock()


def _player_url(chat_id: int) -> str:
    return f"https://t.me/{PLAYER_BOT_USERNAME}/{PLAYER_APP_SHORT_NAME}?startapp={chat_id}"


async def _download_video() -> str:
    """Download the source MP4 to a temporary file for Telegram upload."""
    fd, path = tempfile.mkstemp(prefix="outlaw_player_", suffix=".mp4")
    os.close(fd)
    total = 0
    try:
        timeout = aiohttp.ClientTimeout(total=180, connect=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(VIDEO_URL) as response:
                response.raise_for_status()
                length = response.headers.get("Content-Length")
                if length and int(length) > MAX_VIDEO_BYTES:
                    raise RuntimeError("Player video is larger than the 50 MB upload limit.")
                with open(path, "wb") as output:
                    async for chunk in response.content.iter_chunked(1024 * 256):
                        total += len(chunk)
                        if total > MAX_VIDEO_BYTES:
                            raise RuntimeError("Player video is larger than the 50 MB upload limit.")
                        output.write(chunk)
        if not total:
            raise RuntimeError("The player video URL returned an empty file.")
        return path
    except Exception:
        try:
            os.remove(path)
        except OSError:
            pass
        raise


async def _get_video_file_id(chat_id: int) -> str:
    """Upload once and cache Telegram's file_id for Rich Message reuse."""
    global _VIDEO_FILE_ID
    if _VIDEO_FILE_ID:
        return _VIDEO_FILE_ID

    async with _VIDEO_LOCK:
        if _VIDEO_FILE_ID:
            return _VIDEO_FILE_ID

        path = await _download_video()
        temporary_message = None
        try:
            temporary_message = await app.send_video(
                chat_id=chat_id,
                video=path,
                supports_streaming=True,
                has_spoiler=True,
                caption="Uploading player preview…",
            )
            video = getattr(temporary_message, "video", None)
            file_id = getattr(video, "file_id", None)
            if not file_id:
                raise RuntimeError("Telegram uploaded the video but returned no video file_id.")
            _VIDEO_FILE_ID = file_id
            return file_id
        finally:
            if temporary_message:
                try:
                    await temporary_message.delete()
                except Exception:
                    logger.warning("[PLAYER] Could not delete temporary video upload message", exc_info=True)
            try:
                os.remove(path)
            except OSError:
                pass


def _build_rich_message(chat_id: int, file_id: str, button_style: str) -> InputRichMessage:
    description = (
        "Click the button below to open your synchronized music player "
        "and enjoy seamless music playback with your chat room! 🎶"
    )
    html = (
        # Keep the title at the very top. Everything below it is grouped
        # inside one Telegram block quote, as requested.
        f'{rich_heading("🌐 Web App Player", level=2)}\n'
        f'<blockquote>'
        f'<video src="tg://video?id={VIDEO_MEDIA_ID}"></video>\n'
        f'{description}\n'
        f'<tg-button-row align="center">'
        f'{rich_button("♫ 𝙊𝙋𝙀𝙉 𝙋𝙇𝘼𝙔𝙀𝙍", url=_player_url(chat_id), style=button_style)}'
        f'</tg-button-row>'
        f'</blockquote>'
    )
    return InputRichMessage(
        html=html,
        media=[
            InputRichMessageMedia(
                id=VIDEO_MEDIA_ID,
                media=InputMediaVideo(
                    media=file_id,
                    has_spoiler=True,
                    supports_streaming=True,
                ),
            )
        ],
    )


async def _send_rich_player(chat_id: int, file_id: str, button_style: str):
    if not hasattr(app, "send_rich_message"):
        raise RuntimeError("Your installed Kurigram version does not support send_rich_message().")
    return await app.send_rich_message(
        chat_id=chat_id,
        rich_message=_build_rich_message(chat_id, file_id, button_style),
    )


async def _edit_rich_player(chat_id: int, message_id: int, file_id: str, button_style: str):
    return await app.edit_message_text(
        chat_id=chat_id,
        message_id=message_id,
        rich_message=_build_rich_message(chat_id, file_id, button_style),
    )


async def _animate_button(chat_id: int, message_id: int, file_id: str):
    task = asyncio.current_task()
    style_index = 0
    try:
        while True:
            await asyncio.sleep(ANIMATION_INTERVAL)
            style_index = (style_index + 1) % len(BUTTON_STYLES)
            await _edit_rich_player(chat_id, message_id, file_id, BUTTON_STYLES[style_index])
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("[PLAYER] Button animation stopped for chat %s, message %s", chat_id, message_id)
    finally:
        if _PLAYER_TASKS.get(chat_id) is task:
            _PLAYER_TASKS.pop(chat_id, None)


@app.on_message(filters.command("player", prefixes=PREFIXES))
async def open_music_player(_, message: Message):
    chat_id = message.chat.id
    previous = _PLAYER_TASKS.get(chat_id)
    if previous and not previous.done():
        previous.cancel()
        try:
            await previous
        except asyncio.CancelledError:
            pass

    try:
        file_id = await _get_video_file_id(chat_id)
        sent = await _send_rich_player(chat_id, file_id, "primary")
        _PLAYER_TASKS[chat_id] = asyncio.create_task(_animate_button(chat_id, sent.id, file_id))
        logger.info("[PLAYER] Rich player sent in chat %s (message %s)", chat_id, sent.id)
    except Exception as exc:
        logger.exception("[PLAYER] Could not open player")
        await message.reply_text(
            "❌ <b>Player could not be opened.</b>\n\n"
            f"<code>{str(exc)[:1500]}</code>"
        )
