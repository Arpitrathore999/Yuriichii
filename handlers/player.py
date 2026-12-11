# --------------------------------------------------------------------------------
# Elara Music Player integration
# Opens the existing Sylphira Music Telegram Mini App in the current chat room.
# --------------------------------------------------------------------------------

from pyrogram import filters
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from core.bot import app

PREFIXES = ["/", "!", "."]
PLAYER_BOT_USERNAME = "Testing_ro_Gobot"
PLAYER_APP_SHORT_NAME = "web"


def _player_url(chat_id: int) -> str:
    # This is the Mini App direct-link format used by the player project.
    return (
        f"https://t.me/{PLAYER_BOT_USERNAME}/"
        f"{PLAYER_APP_SHORT_NAME}?startapp={chat_id}"
    )


@app.on_message(filters.command("player", prefixes=PREFIXES))
async def open_music_player(_, message: Message):
    chat_id = message.chat.id
    keyboard = InlineKeyboardMarkup(
        [[
            InlineKeyboardButton(
                "🎵 ᴏᴘᴇɴ ᴍᴜꜱɪᴄ ᴘʟᴀʏᴇʀ",
                url=_player_url(chat_id),
            )
        ]]
    )

    await message.reply_text(
        "<b>🎧 Sylphira Music Player</b>\n\n"
        "Tap below to open the synchronized music room for this chat.",
        reply_markup=keyboard,
        disable_web_page_preview=True,
    )
