import asyncio
from pyrogram import filters, enums
from pyrogram.enums import ParseMode
from pyrogram.types import Message
from core.bot import app
from database.mongo import db
import config

PREFIXES = ["/", "!", "."]
OWNER_ID = int(getattr(config, "OWNER_ID", 0) or 0)

def _banned_col():
    return db["bot_banned_groups"] if db is not None else None

# ══════════════════════════════════════════════════════════════════════════════
#  /leavegc <chat_id>
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("leavegc", prefixes=PREFIXES))
async def cmd_leavegc(_, message: Message):
    if message.from_user.id != OWNER_ID:
        return
        
    args = message.command[1:]
    if not args:
        return await message.reply("⚠️ <b>Usage:</b> <code>/leavegc &lt;chat_id&gt;</code>", parse_mode=ParseMode.HTML)
        
    try:
        chat_id = int(args[0])
    except ValueError:
        return await message.reply("❌ Invalid Chat ID.")
        
    try:
        await app.leave_chat(chat_id)
        await message.reply(f"✅ <b>Bot has successfully left the group:</b> <code>{chat_id}</code>", parse_mode=ParseMode.HTML)
    except Exception as e:
        await message.reply(f"❌ <b>Failed to leave:</b> <code>{type(e).__name__}: {e}</code>", parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════════════
#  /bangc <chat_id>
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("bangc", prefixes=PREFIXES))
async def cmd_bangc(_, message: Message):
    if message.from_user.id != OWNER_ID:
        return
        
    args = message.command[1:]
    if not args:
        return await message.reply("⚠️ <b>Usage:</b> <code>/bangc &lt;chat_id&gt;</code>", parse_mode=ParseMode.HTML)
        
    try:
        chat_id = int(args[0])
    except ValueError:
        return await message.reply("❌ Invalid Chat ID.")
        
    col = _banned_col()
    if col is not None:
        # GC ko database me ban save karo
        await col.update_one(
            {"_id": chat_id},
            {"$set": {"banned": True}},
            upsert=True
        )
        
    try:
        await app.leave_chat(chat_id)
        await message.reply(
            f"<blockquote>🚫 <b>Group Banned & Left!</b>\n\n"
            f"🆔 <b>ID:</b> <code>{chat_id}</code>\n"
            f"<i>The bot will now auto-leave if added here again.</i></blockquote>", 
            parse_mode=ParseMode.HTML
        )
    except Exception as e:
        await message.reply(f"🚫 <b>Group Banned in Database.</b>\n(Note: Failed to leave physically: {type(e).__name__})", parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════════════
#  AUTO-LEAVE GUARD (Banned GC Protection)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.new_chat_members, group=-50)
async def guard_banned_groups(_, message: Message):
    # Agar bot ko kisi group me add kiya jata hai
    if not message.new_chat_members:
        return
        
    try:
        me = await app.get_me()
    except Exception:
        return
        
    bot_added = any(m.id == me.id for m in message.new_chat_members)
    if not bot_added:
        return
        
    col = _banned_col()
    if col is None:
        return
        
    # Check karo ki group banned list me hai ya nahi
    banned = await col.find_one({"_id": int(message.chat.id), "banned": True})
    
    if banned:
        try:
            await app.send_message(
                message.chat.id,
                "🚫 <b>This group is banned by the Bot Owner.</b>\n<i>Leaving immediately...</i>",
                parse_mode=ParseMode.HTML
            )
            await asyncio.sleep(1)
            await app.leave_chat(message.chat.id)
        except Exception:
            pass
