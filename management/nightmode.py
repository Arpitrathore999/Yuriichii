# --------------------------------------------------------------------------------
#  management/nightmode.py - Night Mode: lock a group between two times every day.
#
#    /nightmode 23:00 06:00     set the timing (IST). 11pm 6am also works
#    /nightmode                 show the current setting
#    /nightmode off             turn it off
#
#  At start time:
#    bot has "Ban users" right  -> the group's member permissions are switched off,
#                                  and the old ones are put back at end time
#    else "Delete messages"     -> every non-admin message is deleted
#    else                       -> nothing happens
# --------------------------------------------------------------------------------
import asyncio
import logging
import re
import time
from datetime import datetime, timedelta, timezone

from pyrogram import StopPropagation, filters
from pyrogram.enums import ChatMemberStatus, ChatType, ParseMode
from pyrogram.types import ChatPermissions

from core.bot import app
from database.mongo import db

logger = logging.getLogger(__name__)

PREFIXES = ["/", "!", "."]
IST = timezone(timedelta(hours=5, minutes=30))
CHECK_EVERY = 30
PERMS = ("can_send_messages", "can_send_audios", "can_send_documents", "can_send_photos",
         "can_send_videos", "can_send_video_notes", "can_send_voice_notes", "can_send_polls",
         "can_send_other_messages", "can_add_web_page_previews", "can_react_to_messages",
         "can_edit_tag", "can_change_info", "can_invite_users", "can_pin_messages", "can_manage_topics")

GROUPS = {}          # chat_id -> settings (cache of the night_mode collection)
_ADMINS = {}         # chat_id -> (expires, set of admin ids)
_LOCK = asyncio.Lock()


def _col():
    return db["night_mode"] if db is not None else None


def parse_time(text):
    """'23:00', '23', '11pm', '11:30pm' -> 'HH:MM', else None."""
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", text.strip().lower())
    if not m:
        return None
    hour, minute, half = int(m[1]), int(m[2] or 0), m[3]
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def in_window(start, end, now):
    """All 'HH:MM'. The window may cross midnight."""
    return start <= now < end if start < end else now >= start or now < end


def _now():
    return datetime.now(IST).strftime("%H:%M")


async def _save(doc):
    GROUPS[doc["chat_id"]] = doc
    col = _col()
    if col is not None:
        await col.update_one({"chat_id": doc["chat_id"]}, {"$set": doc}, upsert=True)


async def _say(chat_id, text):
    try:
        await app.send_message(chat_id, text, parse_mode=ParseMode.HTML)
    except Exception as e:
        logger.warning("[NIGHT send] %s: %s", type(e).__name__, e)


def closed_text(start, end):
    hour, minute = map(int, end.split(":"))
    clock = f"{hour % 12 or 12}:{minute:02d} {'ᴀᴍ' if hour < 12 else 'ᴘᴍ'}"
    if start < end:                                   # same-day window
        when = "ᴛᴏᴅᴀʏ"
    else:
        when = "ᴛᴏᴍᴏʀʀᴏᴡ ᴍᴏʀɴɪɴɢ" if hour < 12 else "ᴛᴏᴍᴏʀʀᴏᴡ"
    return ("🔒 <b>Gᴄ ɪs ɴᴏᴡ ᴄʟᴏsᴇᴅ!</b>\n\n"
            "ᴡᴇ'ʀᴇ ᴄʟᴏsɪɴɢ ᴛʜᴇ ɢʀᴏᴜᴘ ғᴏʀ ᴛʜᴇ ɴɪɢʜᴛ. 🌙\n\n"
            f"ᴛʜᴇ ɢᴄ ᴡɪʟʟ ʙᴇ ᴜɴʟᴏᴄᴋᴇᴅ {when} ᴀᴛ {clock} IST.\n\n"
            "ᴜɴᴛɪʟ ᴛʜᴇɴ, ᴛᴀᴋᴇ ʀᴇsᴛ ᴀɴᴅ ʜᴀᴠᴇ ᴀ ɢᴏᴏᴅ ɴɪɢʜᴛ. ✨\n\n"
            "— Tᴇᴀᴍ Sᴜᴘᴘᴏʀᴛ Gᴄ")


async def _announce_closed(doc):
    """Send the closing notice and pin it. Without the pin right it is only sent."""
    try:
        sent = await app.send_message(doc["chat_id"], closed_text(doc["start"], doc["end"]),
                                      parse_mode=ParseMode.HTML)
    except Exception as e:
        logger.warning("[NIGHT send] %s: %s", type(e).__name__, e)
        return
    try:
        await app.pin_chat_message(doc["chat_id"], sent.id, disable_notification=True)
    except Exception as e:
        logger.warning("[NIGHT pin] %s: %s", type(e).__name__, e)
        return
    doc["pin_id"] = sent.id
    await _save(doc)


async def _unpin_closed(doc):
    if not doc.get("pin_id"):
        return
    try:
        await app.unpin_chat_message(doc["chat_id"], doc["pin_id"])
    except Exception as e:
        logger.warning("[NIGHT unpin] %s: %s", type(e).__name__, e)
    doc["pin_id"] = None
    await _save(doc)


async def _set_perms(chat_id, perms):
    try:
        await app.set_chat_permissions(chat_id, perms)
        return True
    except Exception as e:
        if "NOT_MODIFIED" in str(e).upper():
            return True
        logger.warning("[NIGHT perms] %s: %s", type(e).__name__, e)
        return False


async def _start_night(doc):
    chat_id = doc["chat_id"]
    saved = None
    try:
        current = (await app.get_chat(chat_id)).permissions
        if current is not None:
            saved = {k: bool(getattr(current, k)) for k in PERMS if getattr(current, k, None) is not None}
    except Exception as e:
        logger.warning("[NIGHT read] %s: %s", type(e).__name__, e)
    locked = False
    if saved is not None:
        # store the old permissions first, so a restart can never lose them
        doc.update(active=True, saved=saved, locked=False)
        await _save(doc)
        locked = await _set_perms(chat_id, ChatPermissions(**{k: False for k in PERMS if k in saved}))
    doc.update(active=True, locked=locked)
    await _save(doc)
    await _announce_closed(doc)


async def _end_night(doc, announce=True):
    if doc.get("locked"):
        saved = doc.get("saved") or {"can_send_messages": True}
        if not await _set_perms(doc["chat_id"], ChatPermissions(**saved)):
            return False            # keep it marked active and try again later
    doc.update(active=False, locked=False)
    await _save(doc)
    await _unpin_closed(doc)
    if announce:
        await _say(doc["chat_id"], "☀️ <b>Nɪɢʜᴛ Mᴏᴅᴇ Oꜰꜰ</b>\n\n🔓 Gʀᴏᴜᴘ ɪꜱ ᴏᴘᴇɴ. Good morning!")
    return True


async def _apply(doc):
    async with _LOCK:
        want = doc.get("enabled") and in_window(doc["start"], doc["end"], _now())
        if want and not doc.get("active"):
            await _start_night(doc)
        elif not want and doc.get("active"):
            await _end_night(doc)


async def _scheduler():
    await asyncio.sleep(15)          # let the bot finish starting
    loaded = False
    while True:
        try:
            if not loaded and _col() is not None:
                async for doc in _col().find({}):
                    doc.pop("_id", None)
                    GROUPS.setdefault(doc["chat_id"], doc)
                loaded = True
            for doc in list(GROUPS.values()):
                try:
                    await _apply(doc)
                except Exception as e:
                    logger.warning("[NIGHT %s] %s: %s", doc.get("chat_id"), type(e).__name__, e)
        except Exception as e:
            logger.warning("[NIGHT loop] %s: %s", type(e).__name__, e)
        await asyncio.sleep(CHECK_EVERY)


async def _is_admin(message):
    chat_id = message.chat.id
    if message.sender_chat:                       # anonymous admin posts as the group
        return message.sender_chat.id == chat_id
    if not message.from_user:
        return False
    expires, ids = _ADMINS.get(chat_id, (0, set()))
    if time.time() > expires:
        try:
            member = await app.get_chat_member(chat_id, message.from_user.id)
        except Exception:
            return False
        return member.status in (ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR)
    return message.from_user.id in ids


async def _can_set(message):
    if message.sender_chat:
        return message.sender_chat.id == message.chat.id
    if not message.from_user:
        return False
    try:
        member = await app.get_chat_member(message.chat.id, message.from_user.id)
    except Exception:
        return False
    if member.status == ChatMemberStatus.OWNER:
        return True
    rights = getattr(member, "privileges", None)
    return bool(member.status == ChatMemberStatus.ADMINISTRATOR and rights
                and (rights.can_restrict_members or rights.can_change_info))


@app.on_message(filters.command("nightmode", prefixes=PREFIXES))
async def nightmode_command(_, message):
    async def reply(text):
        await message.reply(text, parse_mode=ParseMode.HTML)

    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return await reply("❌ <b>This command works only in groups.</b>")
    if not await _can_set(message):
        return await reply("❌ <b>Only admins can set Night Mode.</b>")
    if _col() is None:
        return await reply("❌ <b>Database is unavailable.</b>")

    chat_id = message.chat.id
    doc = GROUPS.get(chat_id) or await _col().find_one({"chat_id": chat_id}, {"_id": 0})
    args = (message.command or [])[1:]
    usage = "<code>/nightmode 23:00 06:00</code>\n<code>/nightmode off</code>"

    if not args:
        if not doc or not doc.get("enabled"):
            return await reply(f"🌙 <b>Night Mode is off.</b>\n\nSet it like this:\n{usage}")
        return await reply(f"🌙 <b>Night Mode is on</b>\n<code>{doc['start']}</code> → "
                           f"<code>{doc['end']}</code> IST\n\n{usage}")

    if args[0].lower() == "off":
        if doc:
            async with _LOCK:
                doc["enabled"] = False
                if doc.get("active") and not await _end_night(doc, announce=False):
                    await _save(doc)
                    return await reply("⚠️ <b>Could not reopen the group.</b> Give me the Ban users right, "
                                       "I will retry.")
                await _save(doc)
        return await reply("☀️ <b>Night Mode turned off.</b>")

    times = [parse_time(a) for a in args]
    if len(times) != 2 or None in times or times[0] == times[1]:
        return await reply(f"❌ <b>Wrong format.</b>\n\n{usage}")

    doc = dict(doc or {}, chat_id=chat_id, start=times[0], end=times[1], enabled=True)
    doc.setdefault("active", False)
    await _save(doc)
    await reply(f"✅ <b>Night Mode set:</b> <code>{times[0]}</code> → <code>{times[1]}</code> IST, every day.\n\n"
                "<i>Give me Ban users right to close the group, or Delete messages right to remove messages.</i>")
    await _apply(doc)


# runs before the other handlers, so a deleted message is not processed any further
@app.on_message(filters.group & ~filters.service, group=-90)
async def night_guard(_, message):
    doc = GROUPS.get(message.chat.id)
    if not doc or not doc.get("enabled") or not doc.get("active"):
        return
    if not in_window(doc["start"], doc["end"], _now()):
        return
    if getattr(message, "automatic_forward", False) or await _is_admin(message):
        return
    try:
        await message.delete()
    except Exception:
        return                       # no delete right: leave the message alone
    raise StopPropagation


try:
    asyncio.get_running_loop().create_task(_scheduler())
except RuntimeError:
    pass
