# --------------------------------------------------------------------------------
# Outlaw Music - Rich Web App Player
# Spoiler video + Rich quote + animated in-message button
# Uses the project's existing utils.rich_ui helpers.
# --------------------------------------------------------------------------------

import asyncio
import logging

from pyrogram import filters
from pyrogram.types import (
    InputMediaVideo,
    InputRichMessage,
    InputRichMessageMedia,
    Message,
)

from core.bot import app
from utils.rich_ui import rich_button, rich_heading, rich_note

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

# One animation task per chat. A new /player command replaces the old task.
_PLAYER_TASKS = {}


def _player_url(chat_id: int) -> str:
    return (
        f"https://t.me/{PLAYER_BOT_USERNAME}/"
        f"{PLAYER_APP_SHORT_NAME}?startapp={chat_id}"
    )


def _build_rich_message(chat_id: int, button_style: str) -> InputRichMessage:
    """Build a Rich Message with a real video media binding.

    The HTML references the media by its message-local tg:// ID.
    InputMediaVideo carries the external URL and spoiler flag.
    """
    description = (
        "Click the button below to open your synchronized music player "
        "and enjoy seamless music playback with your chat room! 🎶"
    )

    html = (
        f'<video src="tg://video?id={VIDEO_MEDIA_ID}"></video>\n'
        f'{rich_heading("🌐 Web App Player", level=2)}\n'
        f'{rich_note(description)}\n'
        f'<tg-button-row align="center">'
        f'{rich_button("♫ 𝙊𝙋𝙀𝙉 𝙋𝙇𝘼𝙔𝙀𝙍", url=_player_url(chat_id), style=button_style)}'
        f'</tg-button-row>'
    )

    video = InputMediaVideo(
        media=VIDEO_URL,
        has_spoiler=True,
        supports_streaming=True,
    )

    return InputRichMessage(
        html=html,
        media=[
            InputRichMessageMedia(
                id=VIDEO_MEDIA_ID,
                media=video,
            )
        ],
    )


async def _send_rich_player(chat_id: int, button_style: str):
    """Send via Kurigram's native Rich Message method."""
    if not hasattr(app, "send_rich_message"):
        raise RuntimeError(
            "This installed Kurigram build does not expose "
            "send_rich_message(). Update Kurigram to a build with "
            "Telegram Bot API 10.2+ Rich Message support."
        )

    return await app.send_rich_message(
        chat_id=chat_id,
        rich_message=_build_rich_message(chat_id, button_style),
    )


async def _edit_rich_player(chat_id: int, message_id: int, button_style: str):
    """Edit the Rich Message while keeping its video media binding."""
    return await app.edit_message_text(
        chat_id=chat_id,
        message_id=message_id,
        rich_message=_build_rich_message(chat_id, button_style),
    )


async def _animate_button(chat_id: int, message_id: int):
    task = asyncio.current_task()
    style_index = 0

    try:
        while True:
            await asyncio.sleep(ANIMATION_INTERVAL)
            style_index = (style_index + 1) % len(BUTTON_STYLES)

            await _edit_rich_player(
                chat_id,
                message_id,
                BUTTON_STYLES[style_index],
            )

    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(
            "[PLAYER] Button animation stopped for chat %s, message %s",
            chat_id,
            message_id,
        )
    finally:
        if _PLAYER_TASKS.get(chat_id) is task:
            _PLAYER_TASKS.pop(chat_id, None)


@app.on_message(filters.command("player", prefixes=PREFIXES))
async def open_music_player(_, message: Message):
    chat_id = message.chat.id

    # Stop any previous animation in this chat before creating a new player.
    previous = _PLAYER_TASKS.get(chat_id)
    if previous and not previous.done():
        previous.cancel()
        try:
            await previous
        except asyncio.CancelledError:
            pass

    try:
        sent = await _send_rich_player(chat_id, "primary")
        if sent is None:
            raise RuntimeError("Telegram did not return the sent message.")

        _PLAYER_TASKS[chat_id] = asyncio.create_task(
            _animate_button(chat_id, sent.id)
        )

        logger.info(
            "[PLAYER] Rich player sent in chat %s (message %s)",
            chat_id,
            sent.id,
        )

    except Exception as exc:
        logger.exception("[PLAYER] Could not open player")
        await message.reply_text(
            "❌ <b>Player could not be opened.</b>\n\n"
            f"<code>{str(exc)[:1500]}</code>"
        )
