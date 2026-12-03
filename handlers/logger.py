# --------------------------------------------------------------------------------
#  Elara © 2026
#  handlers/logger.py — Handles bot being added/removed to/from groups
# --------------------------------------------------------------------------------

from pyrogram import filters
from pyrogram.types import Message

from core.bot import app
from core.logger import log_group_join, log_group_leave

# Cache me id to avoid multiple API calls
_ME_CACHE = {}

async def _get_me():
    if "me" not in _ME_CACHE:
        try:
            _ME_CACHE["me"] = await app.get_me()
        except Exception:
            return None
    return _ME_CACHE["me"]


@app.on_message(filters.new_chat_members, group=-10)
async def on_bot_added(_, message: Message):
    """Trigger when bot is added to a group."""
    if not message.new_chat_members:
        return

    me = await _get_me()
    if not me:
        return

    # Check if bot itself was added
    bot_was_added = any(
        m.id == me.id for m in message.new_chat_members if m
    )

    if not bot_was_added:
        return

    # Note: We don't pass 'is_new' here. The core logger handles that 
    # automatically by checking the database (was_active flag).
    await log_group_join(
        message.chat,
        added_by=message.from_user,
    )


@app.on_message(filters.left_chat_member, group=-10)
async def on_bot_removed(_, message: Message):
    """Trigger when bot is removed from a group."""
    if not message.left_chat_member:
        return

    me = await _get_me()
    if not me:
        return

    # Check if the bot was the one removed
    if message.left_chat_member.id != me.id:
        return

    try:
        await log_group_leave(message.chat)
    except Exception as e:
        print(f"[LOGGER HANDLER] Failed to log leave for {message.chat.id}: {e}", flush=True)
