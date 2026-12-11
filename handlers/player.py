
# --------------------------------------------------------------------------------
# Outlaw Music - Rich Web App Player
# Spoiler Video | Rich Quote | Animated In-Message Button
# --------------------------------------------------------------------------------

import os
import asyncio
import aiohttp

from pyrogram import filters
from pyrogram.types import Message

from core.bot import app


# --------------------------------------------------------------------------------
# CONFIGURATION
# --------------------------------------------------------------------------------

PREFIXES = ["/", "!", "."]

PLAYER_BOT_USERNAME = "OutlawXmusicBot"
PLAYER_APP_SHORT_NAME = "web"

VIDEO_URL = (
    "https://ik.imagekit.io/klirlaxnf/"
    "VID_20261020_163531.mp4?updatedAt=1792494518151"
)

BUTTON_STYLES = [
    "primary",  # Blue
    "danger",   # Red
    "success",  # Green
]

ANIMATION_INTERVAL = 4

COLOR_TASKS = {}


# --------------------------------------------------------------------------------
# BOT TOKEN
# --------------------------------------------------------------------------------

def get_bot_token():

    token = (
        getattr(app, "bot_token", None)
        or os.getenv("BOT_TOKEN")
    )

    if not token:
        raise RuntimeError(
            "BOT_TOKEN not found in environment variables."
        )

    return token


# --------------------------------------------------------------------------------
# PLAYER URL
# --------------------------------------------------------------------------------

def player_url(chat_id: int) -> str:

    return (
        f"https://t.me/{PLAYER_BOT_USERNAME}/"
        f"{PLAYER_APP_SHORT_NAME}?startapp={chat_id}"
    )


# --------------------------------------------------------------------------------
# RICH MESSAGE HTML
# --------------------------------------------------------------------------------

def build_rich_message(chat_id: int, style: str) -> dict:

    html = f"""
<figure>
    <video src="{VIDEO_URL}" tg-spoiler></video>
</figure>

<h2>🌐 Web App Player</h2>

<blockquote>
Click the button below to open your synchronized music player
and enjoy seamless music playback with your chat room! 🎶
</blockquote>

<tg-button-row align="center">
    <tg-button
        type="url"
        style="{style}"
        url="{player_url(chat_id)}">
        ♫ 𝙊𝙋𝙀𝙉 𝙋𝙇𝘼𝙔𝙀𝙍
    </tg-button>
</tg-button-row>
"""

    return {
        "html": html
    }


# --------------------------------------------------------------------------------
# TELEGRAM API REQUEST
# --------------------------------------------------------------------------------

async def telegram_request(
    session,
    method: str,
    payload: dict
):

    token = get_bot_token()

    api_url = (
        f"https://api.telegram.org/"
        f"bot{token}/{method}"
    )

    async with session.post(
        api_url,
        json=payload
    ) as response:

        try:
            result = await response.json(
                content_type=None
            )

        except Exception:
            raise RuntimeError(
                f"Invalid Telegram API response: HTTP {response.status}"
            )

        if not result.get("ok"):

            raise RuntimeError(
                result.get(
                    "description",
                    "Unknown Telegram API error"
                )
            )

        return result["result"]


# --------------------------------------------------------------------------------
# BUTTON COLOR ANIMATION
# --------------------------------------------------------------------------------

async def animate_player_button(
    chat_id: int,
    message_id: int
):

    current_task = asyncio.current_task()

    try:

        timeout = aiohttp.ClientTimeout(total=40)

        async with aiohttp.ClientSession(
            timeout=timeout
        ) as session:

            index = 0

            while True:

                await asyncio.sleep(
                    ANIMATION_INTERVAL
                )

                index = (
                    index + 1
                ) % len(BUTTON_STYLES)

                style = BUTTON_STYLES[index]

                await telegram_request(
                    session,
                    "editMessageText",
                    {
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "rich_message": build_rich_message(
                            chat_id,
                            style
                        )
                    }
                )

                print(
                    f"[PLAYER] Chat {chat_id} "
                    f"| Button color: {style}"
                )

    except asyncio.CancelledError:

        raise

    except Exception as error:

        print(
            f"[PLAYER ANIMATION ERROR] "
            f"Chat: {chat_id} | {error}"
        )

    finally:

        if COLOR_TASKS.get(chat_id) is current_task:

            COLOR_TASKS.pop(
                chat_id,
                None
            )


# --------------------------------------------------------------------------------
# /PLAYER COMMAND
# --------------------------------------------------------------------------------

@app.on_message(
    filters.command(
        "player",
        prefixes=PREFIXES
    )
)
async def open_music_player(
    _,
    message: Message
):

    chat_id = message.chat.id

    try:

        timeout = aiohttp.ClientTimeout(total=60)

        async with aiohttp.ClientSession(
            timeout=timeout
        ) as session:

            result = await telegram_request(
                session,
                "sendRichMessage",
                {
                    "chat_id": chat_id,
                    "rich_message": build_rich_message(
                        chat_id,
                        "primary"
                    )
                }
            )

        message_id = result["message_id"]

        # Cancel previous animation in this chat.

        old_task = COLOR_TASKS.get(chat_id)

        if old_task and not old_task.done():

            old_task.cancel()

            try:
                await old_task

            except asyncio.CancelledError:
                pass

        # Start new button animation.

        COLOR_TASKS[chat_id] = asyncio.create_task(
            animate_player_button(
                chat_id,
                message_id
            )
        )

        print(
            f"[PLAYER] Successfully opened "
            f"| Chat: {chat_id} "
            f"| Message: {message_id}"
        )

    except Exception as error:

        print(
            f"[PLAYER ERROR] {error}"
        )

        await message.reply_text(
            "❌ <b>Player could not be opened.</b>\n\n"
            f"<code>{str(error)}</code>"
        )


# --------------------------------------------------------------------------------
# END OF PLAYER MODULE
# --------------------------------------------------------------------------------
