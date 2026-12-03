# --------------------------------------------------------------------------------
#  Elara © 2026
#  handlers/id.py — 🌐 ID INFO (Rich UI, Replies, Username & Mentions)
# --------------------------------------------------------------------------------

from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import Message

from core.bot import app
from utils.rich_ui import (
    rich_esc,
    rich_heading,
    rich_kv_table,
    rich_send,
)

PREFIXES = ["/", "!", "."]


def _bold(text: str) -> str:
    return f"<b>{text}</b>"


@app.on_message(filters.command("id", prefixes=PREFIXES))
async def id_handler(_, message: Message):
    if not message.from_user and not message.sender_chat:
        return

    # ── Build base rows ──
    rows = [
        (_bold("ᴍᴇssᴀɢᴇ ɪᴅ"), f"<code>{message.id}</code>"),
    ]
    
    if message.from_user:
        rows.append((_bold("ʏᴏᴜʀ ɪᴅ"), f"<code>{message.from_user.id}</code>"))
    elif message.sender_chat:
        rows.append((_bold("sᴇɴᴅᴇʀ ᴄʜᴀᴛ ɪᴅ"), f"<code>{message.sender_chat.id}</code>"))

    rows.append((_bold("ᴄʜᴀᴛ ɪᴅ"), f"<code>{message.chat.id}</code>"))

    target_user = None

    # 1. Check if /id has arguments (username or text mention)
    if len(message.command) > 1:
        arg = message.command[1]
        try:
            # Pyrogram get_users automatically handles both "@username" and user ID
            target_user = await app.get_users(arg)
        except Exception:
            # If username is invalid or not found
            target_user = "invalid"

    # 2. Check if it's a reply
    elif message.reply_to_message:
        reply = message.reply_to_message
        rows.append((_bold("ʀᴇᴘʟɪᴇᴅ ᴍsɢ ɪᴅ"), f"<code>{reply.id}</code>"))
        
        if reply.from_user:
            target_user = reply.from_user
        elif reply.sender_chat:
            rows.append((_bold("ʀᴇᴘʟɪᴇᴅ ᴄʜᴀᴛ"), f"<code>{reply.sender_chat.id}</code>"))

    # 3. Check for hidden text mentions in the message entities (e.g. clicking a name)
    elif message.entities:
        for entity in message.entities:
            if entity.type == "text_mention" and entity.user:
                target_user = entity.user
                break

    # ── Append target user info if found ──
    if target_user == "invalid":
        rows.append((_bold("ᴇʀʀᴏʀ"), "<i>User not found or invalid username.</i>"))
    elif target_user:
        name = target_user.first_name or "Unknown"
        username = f"@{target_user.username}" if target_user.username else "None"
        
        rows.append((_bold("ᴛᴀʀɢᴇᴛ ᴜsᴇʀ"), f"{rich_esc(name)}"))
        rows.append((_bold("ᴛᴀʀɢᴇᴛ ᴜsᴇʀɴᴀᴍᴇ"), f"<code>{username}</code>"))
        rows.append((_bold("ᴛᴀʀɢᴇᴛ ɪᴅ"), f"<code>{target_user.id}</code>"))

    # ── Build final text ──
    text = (
        rich_heading("🌐 ɪᴅ ɪɴꜰᴏ", level=3)
        + "\n"
        + rich_kv_table(rows)
    )

    try:
        await rich_send(
            app,
            message.chat.id,
            text,
            reply_to_message_id=message.id,
        )
    except Exception as e:
        print(f"[ID HANDLER] Failed to send ID info: {e}", flush=True)
