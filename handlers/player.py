
import asyncio
import aiohttp

from pyrogram import filters
from pyrogram.types import Message

from core.bot import app


PREFIXES = ["/", "!", "."]
PLAYER_BOT_USERNAME = "OutlawXmusicBot"
PLAYER_APP_SHORT_NAME = "web"

VIDEO_URL = (
    "https://ik.imagekit.io/klirlaxnf/"
    "VID_20261020_163531.mp4?updatedAt=1792494518151"
)

BUTTON_STYLES = ["primary", "danger", "success"]

COLOR_TASKS = {}


def _player_url(chat_id: int) -> str:
    return (
        f"https://t.me/{PLAYER_BOT_USERNAME}/"
        f"{PLAYER_APP_SHORT_NAME}?startapp={chat_id}"
    )


def _rich_html(chat_id: int, style: str) -> str:
    return f"""
<figure>
    <video src="{VIDEO_URL}" tg-spoiler></video>
</figure>

<h2>🌐 Web App Player</h2>

<blockquote>
Click the button below to open your synchronized music player
and enjoy seamless music playback with your chat room! 🎶
</blockquote>

<tg-button-row align="center">
    <tg-button type="url"
        style="{style}"
        url="{_player_url(chat_id)}">
     ♫ 𝙊𝙋𝙀𝙉 𝙋𝙇𝘼𝙔𝙀𝙍
    </tg-button>
</tg-button-row>
"""


async def _api_request(session, method, payload):
    token = app.bot_token
    url = f"https://api.telegram.org/bot{token}/{method}"

    async with session.post(url, json=payload) as response:
        data = await response.json()

        if not data.get("ok"):
            raise RuntimeError(data.get("description", "Telegram API error"))

        return data["result"]


async def _animate_button(chat_id: int, message_id: int):
    try:
        async with aiohttp.ClientSession() as session:
            index = 0

            while True:
                await asyncio.sleep(4)

                index = (index + 1) % len(BUTTON_STYLES)
                style = BUTTON_STYLES[index]

                await _api_request(
                    session,
                    "editMessageText",
                    {
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "rich_message": {
                            "html": _rich_html(chat_id, style)
                        }
                    }
                )

    except asyncio.CancelledError:
        raise
    except Exception as e:
        print(f"[PLAYER ANIMATION] {e}")


@app.on_message(filters.command("player", prefixes=PREFIXES))
async def open_music_player(_, message: Message):

    chat_id = message.chat.id

    try:
        async with aiohttp.ClientSession() as session:
            result = await _api_request(
                session,
                "sendRichMessage",
                {
                    "chat_id": chat_id,
                    "rich_message": {
                        "html": _rich_html(chat_id, "primary")
                    }
                }
            )

        message_id = result["message_id"]

        # Prevent duplicate animation tasks for this message.
        task_key = (chat_id, message_id)

        COLOR_TASKS[task_key] = asyncio.create_task(
            _animate_button(chat_id, message_id)
        )

    except Exception as e:
        print(f"[PLAYER ERROR] {e}")
        await message.reply_text(
            f"❌ Player could not be opened.\n\n<code>{e}</code>"
        )
