"""Telegram handlers for the isolated economy system. (Premium UI + Elara Special)"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from html import escape

from pyrogram import filters, StopPropagation
from pyrogram.enums import ChatMemberStatus, ChatType, ParseMode
from pyrogram.errors import RPCError
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from core.bot import app
from core.premium import is_premium
from database.mongo import db
from core.database import (
    ensure_user,
    get_user,
    get_coin_rank,
    get_kill_rank,
    top_rich,
    top_killers,
)
from core.economy import (
    check_user,
    claim_daily,
    deposit_wallet,
    kill_user,
    net_after_tax,
    protect_user,
    rob_user,
    tax_for,
    transfer,
    withdraw_wallet,
    ELARA_BOT_ID,
    AUTO_REVIVE_HOURS,
    MIN_BALANCE,
)

PREFIXES = ["/", ".", "!"]
OWNER_ID = int(getattr(__import__("config"), "OWNER_ID", 0) or 0)

REVIVE_FEE = 500
SET_EMOJI_FEE = 0


# ─── Helpers ──────────────────────────────────────────────────────────────────
def _esc(v):
    return escape(str(v or ""))


def _mention(user_id, name):
    return f'<a href="tg://user?id={int(user_id)}">{_esc(name or "User")}</a>'


def _name(user):
    return (
        getattr(user, "first_name", None)
        or getattr(user, "username", None)
        or str(getattr(user, "id", "User"))
    )


def _reply_target(message):
    reply = message.reply_to_message
    if reply and reply.from_user:
        return reply.from_user
    return None


async def _ensure_from_message(message):
    if message.from_user:
        await ensure_user(message.from_user)


async def _resolve_private_target(message, token):
    try:
        if token.lstrip("-").isdigit():
            return await app.get_users(int(token))
        return await app.get_users(token.lstrip("@"))
    except Exception:
        return None


async def _is_owner(message):
    return bool(message.from_user and int(message.from_user.id) == OWNER_ID)


def _format_remaining(seconds: int) -> str:
    """Format seconds → '23ʜ 45ᴍ 12ꜱ'."""
    if seconds <= 0:
        return "—"
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    parts = []
    if h:
        parts.append(f"{h}ʜ")
    if m:
        parts.append(f"{m}ᴍ")
    if s or not parts:
        parts.append(f"{s}ꜱ")
    return " ".join(parts)


# ─── Economy Close/Open per GC ────────────────────────────────────────────────
async def _is_economy_enabled(chat_id):
    if db is None:
        return True
    doc = await db["economy_settings"].find_one({"chat_id": int(chat_id)})
    if not doc:
        return True
    return bool(doc.get("enabled", True))


async def _set_economy(chat_id, enabled):
    if db is None:
        return False
    await db["economy_settings"].update_one(
        {"chat_id": int(chat_id)},
        {"$set": {"chat_id": int(chat_id), "enabled": bool(enabled)}},
        upsert=True,
    )
    return True


@app.on_message(filters.command("close", prefixes=PREFIXES) & filters.group)
async def economy_close(_, message):
    if not message.from_user:
        return
    try:
        member = await app.get_chat_member(message.chat.id, message.from_user.id)
        if member.status not in (ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR):
            if int(message.from_user.id) != OWNER_ID:
                return await message.reply("❌ <b>ᴀᴅᴍɪɴ ᴏɴʟʏ.</b>")
    except Exception:
        return await message.reply("❌ <b>ᴘᴇʀᴍɪꜱꜱɪᴏɴ ᴄʜᴇᴄᴋ ꜰᴀɪʟᴇᴅ.</b>")

    ok = await _set_economy(message.chat.id, False)
    if not ok:
        return await message.reply("❌ <b>ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.</b>")

    await message.reply(
        "🔒 <b>ᴇᴄᴏɴᴏᴍʏ ᴄʟᴏꜱᴇᴅ</b>\n\n"
        "<i>ᴀʟʟ ᴇᴄᴏɴᴏᴍʏ ᴄᴏᴍᴍᴀɴᴅꜱ ᴀʀᴇ ɴᴏᴡ ᴅɪꜱᴀʙʟᴇᴅ ɪɴ ᴛʜɪꜱ ɢʀᴏᴜᴘ.</i>\n\n"
        "🔄 <b>ꜰᴏʀ ʀᴇᴏᴘᴇɴɪɴɢ :</b> <code>/open</code>",
        parse_mode=ParseMode.HTML,
    )


@app.on_message(filters.command("open", prefixes=PREFIXES) & filters.group)
async def economy_open(_, message):
    if not message.from_user:
        return
    try:
        member = await app.get_chat_member(message.chat.id, message.from_user.id)
        if member.status not in (ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR):
            if int(message.from_user.id) != OWNER_ID:
                return await message.reply("❌ <b>ᴀᴅᴍɪɴ ᴏɴʟʏ.</b>")
    except Exception:
        return await message.reply("❌ <b>ᴘᴇʀᴍɪꜱꜱɪᴏɴ ᴄʜᴇᴄᴋ ꜰᴀɪʟᴇᴅ.</b>")

    ok = await _set_economy(message.chat.id, True)
    if not ok:
        return await message.reply("❌ <b>ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.</b>")

    await message.reply(
        "🔓 <b>ᴇᴄᴏɴᴏᴍʏ ᴏᴘᴇɴᴇᴅ</b>\n\n"
        "<i>ᴀʟʟ ᴇᴄᴏɴᴏᴍʏ ᴄᴏᴍᴍᴀɴᴅꜱ ᴀʀᴇ ɴᴏᴡ ᴇɴᴀʙʟᴇᴅ ɪɴ ᴛʜɪꜱ ɢʀᴏᴜᴘ.</i>",
        parse_mode=ParseMode.HTML,
    )


# ─── Global Economy Guard ─────────────────────────────────────────────────────
ECONOMY_COMMANDS = {
    "bal", "balance", "daily", "kill", "revive", "rob",
    "wallet", "give", "protect", "check", "setemoji",
    "toprich", "topkillers", "detail",
}


@app.on_message(filters.group, group=-50)
async def _economy_guard(_, message):
    if not message.text and not message.caption:
        return
    text = (message.text or message.caption or "").strip()
    if not text or text[0] not in PREFIXES:
        return

    # ✅ FIX: Handle bare prefix (e.g. "/", "!", ".") without IndexError
    parts = text[1:].split()
    if not parts:
        return
    cmd = parts[0].split("@")[0].lower()
    if not cmd:
        return
    if cmd not in ECONOMY_COMMANDS:
        return

    if message.from_user and int(message.from_user.id) == OWNER_ID:
        return
    if not await _is_economy_enabled(message.chat.id):
        try:
            await message.reply(
                "🔒 <b>ᴇᴄᴏɴᴏᴍʏ ᴄʟᴏꜱᴇᴅ</b>\n\n"
                "<i>ᴀʟʟ ᴇᴄᴏɴᴏᴍʏ ᴄᴏᴍᴍᴀɴᴅꜱ ᴀʀᴇ ɴᴏᴡ ᴅɪꜱᴀʙʟᴇᴅ ɪɴ ᴛʜɪꜱ ɢʀᴏᴜᴘ.</i>\n\n"
                "🔄 <b>ꜰᴏʀ ʀᴇᴏᴘᴇɴɪɴɢ :</b> <code>/open</code>",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass
        raise StopPropagation


# ─── Profile ──────────────────────────────────────────────────────────────────
async def _profile_text(user):
    await ensure_user(user)
    doc = await get_user(user.id)
    coin_rank = await get_coin_rank(user.id)
    kill_rank = await get_kill_rank(user.id)

    level = int(doc.get("level", 1))
    xp = int(doc.get("xp", 0))
    required = level * 1000

    status = str(doc.get("status", "alive"))
    status_icon = "🟢 ᴀʟɪᴠᴇ" if status == "alive" else "☠️ ᴅᴇᴀᴅ"

    # ✅ Auto-revive hint
    revive_note = ""
    if status == "dead":
        dead_since = doc.get("dead_since")
        if dead_since:
            if isinstance(dead_since, datetime) and dead_since.tzinfo is None:
                dead_since = dead_since.replace(tzinfo=timezone.utc)
            elapsed = datetime.now(timezone.utc) - dead_since
            remaining = timedelta(hours=AUTO_REVIVE_HOURS) - elapsed
            if remaining.total_seconds() > 0:
                hrs = int(remaining.total_seconds() // 3600)
                mins = int((remaining.total_seconds() % 3600) // 60)
                revive_note = f" <i>(auto-revive in {hrs}ʜ {mins}ᴍ)</i>"
            else:
                revive_note = " <i>(reviving soon)</i>"

    emoji = doc.get("custom_emoji") or "👤"

    return (
        f"{emoji} <b>{_esc(_name(user))}</b>\n\n"
        f"<blockquote>"
        f"💰 <b>ᴇᴅᴏʟʟᴇʀꜱ</b> — <code>{int(doc.get('coins', 0))}</code> $\n"
        f"🏆 <b>ɢʟᴏʙᴀʟ ʀᴀɴᴋ</b> — <code>#{coin_rank or '—'}</code>\n"
        f"🔓 <b>ꜱᴛᴀᴛᴜꜱ</b> — {status_icon}{revive_note}\n"
        f"⚔️ <b>ᴋɪʟʟꜱ</b> — <code>{int(doc.get('kills', 0))}</code> (#{kill_rank or '—'})\n"
        f"💠 <b>ʟᴇᴠᴇʟ</b> — <code>{level}</code> • <code>{xp}/{required}</code> xᴘ"
        f"</blockquote>\n"
        f"<blockquote><i>ᴜꜱᴇ <code>/setemoji</code> ᴛᴏ ᴄᴜꜱᴛᴏᴍɪᴢᴇ ʏᴏᴜʀ ᴇᴍᴏᴊɪ.</i></blockquote>"
    )


# ─── Balance ──────────────────────────────────────────────────────────────────
@app.on_message(filters.command(["bal", "balance"], prefixes=PREFIXES))
async def economy_balance(_, message):
    await _ensure_from_message(message)

    target = message.from_user
    if message.reply_to_message and message.reply_to_message.from_user:
        target = message.reply_to_message.from_user
    elif len(message.command or []) > 1:
        return await message.reply(
            "❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/bal</code> ᴏʀ ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴜꜱᴇʀ.",
            parse_mode=ParseMode.HTML,
        )

    if not target:
        return await message.reply("❌ <b>ɪɴᴠᴀʟɪᴅ ᴜꜱᴇʀ.</b>")

    if target.is_bot:
        if int(target.id) == ELARA_BOT_ID:
            await ensure_user(target)
            await message.reply(await _profile_text(target), parse_mode=ParseMode.HTML)
            return
        return await message.reply(
            "🤖 <b>ᴛʜɪꜱ ᴜꜱᴇʀ ɪꜱ ᴀ ʙᴏᴛ.</b>\n"
            "<i>ʙᴏᴛꜱ ᴅᴏɴ'ᴛ ʜᴀᴠᴇ ᴇᴄᴏɴᴏᴍʏ ᴀᴄᴄᴏᴜɴᴛꜱ.</i>",
            parse_mode=ParseMode.HTML,
        )

    # ✅ ensure_user (naya ho toh 300 se start)
    await ensure_user(target)

    # Low-balance recovery: start a 6-hour timer, then set balance to 300.
    # Never refill immediately after robbing/spending.
    if db is not None:
        try:
            col = db["users"]
            now = datetime.now(timezone.utc)
            u = await col.find_one(
                {"_id": int(target.id)},
                {"coins": 1, "low_balance_since": 1},
            )
            if u:
                coins = int(u.get("coins", 0))
                low_since = u.get("low_balance_since")
                if coins >= MIN_BALANCE:
                    if low_since is not None:
                        await col.update_one(
                            {"_id": int(target.id)},
                            {"$set": {"low_balance_since": None}},
                        )
                elif low_since is None:
                    await col.update_one(
                        {"_id": int(target.id), "low_balance_since": None},
                        {"$set": {"low_balance_since": now}},
                    )
                else:
                    if low_since.tzinfo is None:
                        low_since = low_since.replace(tzinfo=timezone.utc)
                    if (now - low_since).total_seconds() >= 6 * 60 * 60:
                        await col.update_one(
                            {"_id": int(target.id), "coins": {"$lt": MIN_BALANCE}},
                            {"$set": {
                                "coins": MIN_BALANCE,
                                "low_balance_since": None,
                                "updated_at": now,
                            }},
                        )
        except Exception as e:
            print(f"[LOW BALANCE RECOVERY ERROR] {type(e).__name__}: {e}", flush=True)

    await message.reply(await _profile_text(target), parse_mode=ParseMode.HTML)


# ─── Daily ────────────────────────────────────────────────────────────────────
@app.on_message(filters.command("daily", prefixes=PREFIXES))
async def economy_daily(_, message):
    if message.chat.type != ChatType.PRIVATE:
        return await message.reply("❌ <b>ᴅᴀɪʟʏ ᴏɴʟʏ ɪɴ ᴘʀɪᴠᴀᴛᴇ ᴄʜᴀᴛ.</b>")
    await _ensure_from_message(message)
    result = await claim_daily(message.from_user.id)
    if not result["ok"]:
        if result["reason"] == "already_claimed":
            return await message.reply(
                "🎁 <b>ᴀʟʀᴇᴀᴅʏ ᴄʟᴀɪᴍᴇᴅ ᴛᴏᴅᴀʏ.</b>\n<i>ᴄᴏᴍᴇ ʙᴀᴄᴋ ᴀꜰᴛᴇʀ ᴍɪᴅɴɪɢʜᴛ.</i>",
                parse_mode=ParseMode.HTML,
            )
        return await message.reply("❌ <b>ᴇᴄᴏɴᴏᴍʏ ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.</b>")
    await message.reply(
        "🎁 <b>ᴅᴀɪʟʏ ʀᴇᴡᴀʀᴅ ᴄʟᴀɪᴍᴇᴅ</b>\n\n"
        f"<blockquote>"
        f"💰 <b>ʀᴇᴡᴀʀᴅ</b> — <code>+{result['reward']}</code> $\n"
        f"💳 <b>ʙᴀʟᴀɴᴄᴇ</b> — <code>{result['balance']}</code> $"
        f"</blockquote>",
        parse_mode=ParseMode.HTML,
    )


# ─── Kill ─────────────────────────────────────────────────────────────────────
@app.on_message(filters.command("kill", prefixes=PREFIXES))
async def economy_kill(_, message):
    await _ensure_from_message(message)
    target = _reply_target(message)
    if not target:
        return await message.reply("❌ <b>ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴜꜱᴇʀ ᴛᴏ ᴜꜱᴇ /kill.</b>")

    # ✅ Ensure target exists in DB (naya ho toh 300 se)
    await ensure_user(target)

    result = await kill_user(message.from_user.id, target.id)
    reason = result.get("reason")

    if reason == "elara_kill_roast":
        return await message.reply(
            f"😎 <b>{result.get('roast', 'Nice try.')}</b>",
            parse_mode=ParseMode.HTML,
        )

    if reason == "daily_limit":
        return await message.reply(f"⛔ <b>ᴅᴀɪʟʏ ʟɪᴍɪᴛ ({result['limit']}) ʀᴇᴀᴄʜᴇᴅ. /premium</b>", parse_mode=ParseMode.HTML)

    if reason == "protected":
        return await message.reply(
            "🛡️ <b>ᴠɪᴄᴛɪᴍ ɪꜱ ᴘʀᴏᴛᴇᴄᴛᴇᴅ ʀɪɢʜᴛ ɴᴏᴡ.</b>\n\n"
            "🔒 <b>ᴄʜᴇᴄᴋ ᴘʀᴏᴛᴇᴄᴛɪᴏɴ ᴛɪᴍᴇ :</b> <code>/check</code> <i>(reply)</i>",
            parse_mode=ParseMode.HTML,
        )

    if not result["ok"]:
        return await message.reply({
            "self": "❌ ʏᴏᴜ ᴄᴀɴɴᴏᴛ ᴋɪʟʟ ʏᴏᴜʀꜱᴇʟꜰ.",
            "dead": "☠️ ᴛʜᴀᴛ ᴜꜱᴇʀ ɪꜱ ᴀʟʀᴇᴀᴅʏ ᴅᴇᴀᴅ.",
            "killer_dead": "☠️ ᴅᴇᴀᴅ ᴜꜱᴇʀꜱ ᴄᴀɴɴᴏᴛ ᴋɪʟʟ.",
            "killer_unavailable": "❌ ʏᴏᴜʀ ᴋɪʟʟ ꜰᴀɪʟᴇᴅ.",
            "not_available": "❌ ᴛᴀʀɢᴇᴛ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.",
            "transaction_unavailable": "❌ ᴛʀᴀɴꜱᴀᴄᴛɪᴏɴ ꜰᴀɪʟᴇᴅ.",
        }.get(reason, "❌ <b>ᴋɪʟʟ ꜰᴀɪʟᴇᴅ.</b>"), parse_mode=ParseMode.HTML)

    level_info = result.get("level", {})
    level_note = f"\n💠 <b>ʟᴇᴠᴇʟ ᴜᴘ</b> — <code>{level_info['level']}</code>" if level_info.get("levels") else ""

    await message.reply(
        "⚔️ <b>ᴋɪʟʟ ꜱᴜᴄᴄᴇꜱꜱ</b>\n\n"
        f"<blockquote>"
        f"💀 <b>ᴛᴀʀɢᴇᴛ</b> — {_mention(target.id, _name(target))}\n"
        f"💰 <b>ʀᴇᴡᴀʀᴅ</b> — <code>+{result['coins']}</code> $\n"
        f"✨ <b>xᴘ</b> — <code>+{result['xp']}</code>{level_note}"
        f"</blockquote>\n\n"
        f"<i>⏳ ᴛᴀʀɢᴇᴛ ᴡɪʟʟ ᴀᴜᴛᴏ-ʀᴇᴠɪᴠᴇ ɪɴ {AUTO_REVIVE_HOURS}ʜ</i>",
        parse_mode=ParseMode.HTML,
    )


# ─── Revive ───────────────────────────────────────────────────────────────────
@app.on_message(filters.command("revive", prefixes=PREFIXES))
async def economy_revive(_, message):
    await _ensure_from_message(message)

    target = message.from_user
    is_self = True
    if message.reply_to_message and message.reply_to_message.from_user:
        target = message.reply_to_message.from_user
        is_self = (int(target.id) == int(message.from_user.id))

    if not target or target.is_bot:
        return await message.reply("❌ <b>ɪɴᴠᴀʟɪᴅ ᴜꜱᴇʀ.</b>")

    reviver = await get_user(message.from_user.id)
    victim_doc = await get_user(target.id)

    if reviver is None or victim_doc is None:
        return await message.reply("❌ <b>ᴇᴄᴏɴᴏᴍʏ ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.</b>")

    if str(victim_doc.get("status", "alive")).lower() != "dead":
        return await message.reply(
            f"❌ {_mention(target.id, _name(target))} ɪꜱ ɴᴏᴛ ᴅᴇᴀᴅ.",
            parse_mode=ParseMode.HTML,
        )

    if not is_self:
        if str(reviver.get("status", "alive")).lower() != "alive":
            return await message.reply(
                "☠️ <b>ᴅᴇᴀᴅ ᴜꜱᴇʀꜱ ᴄᴀɴɴᴏᴛ ʀᴇᴠɪᴠᴇ ᴏᴛʜᴇʀꜱ.</b>\n"
                "<i>ʀᴇᴠɪᴠᴇ ʏᴏᴜʀꜱᴇʟꜰ ꜰɪʀꜱᴛ ᴡɪᴛʜ <code>/revive</code>.</i>",
                parse_mode=ParseMode.HTML,
            )

    if int(reviver.get("coins", 0)) < REVIVE_FEE:
        return await message.reply(
            f"❌ <b>ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ᴇᴅᴏʟʟᴇʀꜱ.</b>\n"
            f"<i>ʀᴇᴠɪᴠᴇ ꜰᴇᴇ — <code>{REVIVE_FEE}</code> $</i>",
            parse_mode=ParseMode.HTML,
        )

    if db is None:
        return await message.reply("❌ <b>ᴇᴄᴏɴᴏᴍʏ ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.</b>")

    users_col = db["users"]
    deduct = await users_col.update_one(
        {"_id": message.from_user.id, "coins": {"$gte": REVIVE_FEE}},
        {"$inc": {"coins": -REVIVE_FEE}},
    )
    if deduct.modified_count != 1:
        return await message.reply("❌ <b>ꜰᴀɪʟᴇᴅ ᴛᴏ ᴅᴇᴅᴜᴄᴛ ꜰᴇᴇ.</b>")

    await users_col.update_one(
        {"_id": target.id},
        {"$set": {"status": "alive", "dead_since": None}},   # ✅ reset dead_since
    )

    await users_col.update_one(
        {"_id": ELARA_BOT_ID},
        {"$inc": {"coins": REVIVE_FEE}, "$set": {"updated_at": datetime.now(timezone.utc)}},
        upsert=True,
    )

    new_balance = int(reviver.get("coins", 0)) - REVIVE_FEE
    await message.reply(
        "✨ <b>ʀᴇᴠɪᴠᴇ ꜱᴜᴄᴄᴇꜱꜱ</b>\n\n"
        f"<blockquote>"
        f"👤 <b>ᴜꜱᴇʀ</b> — {_mention(target.id, _name(target))}\n"
        f"🔓 <b>ꜱᴛᴀᴛᴜꜱ</b> — 🟢 ᴀʟɪᴠᴇ\n"
        f"💰 <b>ꜰᴇᴇ</b> — <code>-{REVIVE_FEE}</code> $\n"
        f"💳 <b>ʏᴏᴜʀ ʙᴀʟᴀɴᴄᴇ</b> — <code>{new_balance}</code> $"
        f"</blockquote>",
        parse_mode=ParseMode.HTML,
    )


# ─── Rob ──────────────────────────────────────────────────────────────────────
@app.on_message(filters.command("rob", prefixes=PREFIXES))
async def economy_rob(_, message):
    await _ensure_from_message(message)
    target = _reply_target(message)
    if not target:
        return await message.reply(
            "❌ <b>ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴜꜱᴇʀ ᴛᴏ ᴜꜱᴇ /rob.</b>",
            parse_mode=ParseMode.HTML,
        )

    # ✅ Amount mandatory
    if len(message.command or []) != 2:
        return await message.reply(
            "❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/rob &lt;amount&gt;</code>",
            parse_mode=ParseMode.HTML,
        )

    try:
        amount = int(message.command[1])
    except ValueError:
        return await message.reply(
            "❌ <b>ɪɴᴠᴀʟɪᴅ ᴀᴍᴏᴜɴᴛ.</b>",
            parse_mode=ParseMode.HTML,
        )

    if amount <= 0:
        return await message.reply(
            "❌ <b>ᴀᴍᴏᴜɴᴛ ᴍᴜꜱᴛ ʙᴇ ᴘᴏꜱɪᴛɪᴠᴇ.</b>",
            parse_mode=ParseMode.HTML,
        )

    # ✅ Ensure target exists in DB
    await ensure_user(target)

    result = await rob_user(message.from_user.id, target.id, amount)
    reason = result.get("reason")

    if reason == "elara_roast":
        return await message.reply(
            f"😎 <b>{result.get('roast', 'Nice try.')}</b>",
            parse_mode=ParseMode.HTML,
        )

    if reason == "daily_limit":
        return await message.reply(f"⛔ <b>ᴅᴀɪʟʏ ʟɪᴍɪᴛ ({result['limit']}) ʀᴇᴀᴄʜᴇᴅ. /premium</b>", parse_mode=ParseMode.HTML)

    if reason == "protected":
        return await message.reply(
            "🛡️ <b>ᴠɪᴄᴛɪᴍ ɪꜱ ᴘʀᴏᴛᴇᴄᴛᴇᴅ ʀɪɢʜᴛ ɴᴏᴡ.</b>\n\n"
            "🔒 <b>ᴄʜᴇᴄᴋ ᴘʀᴏᴛᴇᴄᴛɪᴏɴ ᴛɪᴍᴇ :</b> <code>/check</code> <i>(reply)</i>",
            parse_mode=ParseMode.HTML,
        )

    if reason == "invalid_amount":
        return await message.reply(
            "❌ <b>ɪɴᴠᴀʟɪᴅ ᴀᴍᴏᴜɴᴛ.</b>",
            parse_mode=ParseMode.HTML,
        )

    if reason == "insufficient":
        return await message.reply(
            f"❌ <b>ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ʙᴀʟᴀɴᴄᴇ!</b>\n\n"
            f"<blockquote>"
            f"👤 <b>ᴛᴀʀɢᴇᴛ</b> — {_mention(target.id, _name(target))}\n"
            f"💰 <b>ʜᴀꜱ</b> — <code>{result.get('available', 0)}</code> $\n"
            f"🎯 <b>ʏᴏᴜ ᴛʀɪᴇᴅ</b> — <code>{amount}</code> $"
            f"</blockquote>",
            parse_mode=ParseMode.HTML,
        )

    if not result.get("ok"):
        return await message.reply({
            "self": "❌ ʏᴏᴜ ᴄᴀɴ'ᴛ ʀᴏʙ ʏᴏᴜʀꜱᴇʟꜰ.",
            "user": "❌ ᴜꜱᴇʀ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.",
            "database": "❌ ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.",
            "not_available": "❌ ᴛᴀʀɢᴇᴛ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.",
            "transaction_unavailable": "❌ ᴛʀᴀɴꜱᴀᴄᴛɪᴏɴ ꜰᴀɪʟᴇᴅ.",
        }.get(reason, "❌ <b>ʀᴏʙ ꜰᴀɪʟᴇᴅ.</b>"), parse_mode=ParseMode.HTML)

    # Start the victim's 6-hour low-balance recovery timer after a successful rob.
    if db is not None:
        try:
            users_col = db["users"]
            victim = await users_col.find_one(
                {"_id": int(target.id)}, {"coins": 1, "low_balance_since": 1}
            )
            if victim and int(victim.get("coins", 0)) < MIN_BALANCE and not victim.get("low_balance_since"):
                await users_col.update_one(
                    {"_id": int(target.id), "low_balance_since": None},
                    {"$set": {"low_balance_since": datetime.now(timezone.utc)}},
                )
        except Exception as e:
            print(f"[ROB RECOVERY TIMER ERROR] {type(e).__name__}: {e}", flush=True)

    # ✅ Success
    await message.reply(
        "💸 <b>ʀᴏʙ ꜱᴜᴄᴄᴇꜱꜱ</b>\n\n"
        f"<blockquote>"
        f"👤 <b>ᴛᴀʀɢᴇᴛ</b> — {_mention(target.id, _name(target))}\n"
        f"💰 <b>ꜱᴛᴏʟᴇɴ</b> — <code>{result.get('gross', amount)}</code> $\n"
        f"🧾 <b>ᴛᴀx</b> — <code>{result.get('tax', 0)}</code> $\n"
        f"📥 <b>ʀᴇᴄᴇɪᴠᴇᴅ</b> — <code>{result['amount']}</code> $"
        f"</blockquote>",
        parse_mode=ParseMode.HTML,
    )

    await _notify_robbed(message, target, result.get("gross", amount))


async def _notify_robbed(message, target, stolen):
    """DM the victim. Fails quietly if they never started the bot or blocked it."""
    if getattr(target, "is_bot", False):
        return
    thief = message.from_user
    group = _esc(message.chat.title or "Private chat")
    if message.chat.username:
        group = f'<a href="https://t.me/{message.chat.username}">{group}</a>'
    try:
        await app.send_message(
            target.id,
            "💸 <b>Yᴏᴜ Wᴇʀᴇ Rᴏʙʙᴇᴅ</b>\n\n"
            f"👤 <b>Tʜɪᴇꜰ:</b> 👤 {_mention(thief.id, _name(thief))}\n"
            f"💰 <b>Aᴍᴏᴜɴᴛ Sᴛᴏʟᴇɴ:</b> ${int(stolen)}\n"
            f"📍 <b>Gʀᴏᴜᴘ:</b> {group}",
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception as e:
        print(f"[ROB DM] {type(e).__name__}: {e}", flush=True)



# ─── Wallet ───────────────────────────────────────────────────────────────────
@app.on_message(filters.command("wallet", prefixes=PREFIXES))
async def economy_wallet(_, message):
    await _ensure_from_message(message)
    if len(message.command or []) != 2:
        doc = await get_user(message.from_user.id)
        total = int(doc.get("coins", 0)) + int(doc.get("wallet", 0))
        maximum = int(total * 0.30)
        return await message.reply(
            "🏦 <b>ᴡᴀʟʟᴇᴛ</b>\n\n"
            f"<blockquote>"
            f"💰 <b>ʟɪQᴜɪᴅ</b> — <code>{int(doc.get('coins', 0))}</code> $\n"
            f"🔐 <b>ᴡᴀʟʟᴇᴛ</b> — <code>{int(doc.get('wallet', 0))}</code> $\n"
            f"📦 <b>ᴍᴀx ᴄᴀᴘᴀᴄɪᴛʏ</b> — <code>{maximum}</code> $"
            f"</blockquote>",
            parse_mode=ParseMode.HTML,
        )
    raw = message.command[1]
    try:
        amount = int(raw)
    except ValueError:
        return await message.reply("❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/wallet +300</code> ᴏʀ <code>/wallet -300</code>", parse_mode=ParseMode.HTML)
    if amount == 0:
        return await message.reply("❌ <b>ᴀᴍᴏᴜɴᴛ ᴄᴀɴɴᴏᴛ ʙᴇ ᴢᴇʀᴏ.</b>")
    result = (
        await deposit_wallet(message.from_user.id, amount)
        if amount > 0
        else await withdraw_wallet(message.from_user.id, abs(amount))
    )
    if not result["ok"]:
        if result["reason"] == "premium_only":
            return await message.reply("💓 <b>ꜱᴀᴠɪɴɢ ᴍᴏɴᴇʏ ɪɴ ᴛʜᴇ ᴡᴀʟʟᴇᴛ ɪꜱ ᴘʀᴇᴍɪᴜᴍ ᴏɴʟʏ. /premium</b>", parse_mode=ParseMode.HTML)
        if result["reason"] == "wallet_limit":
            return await message.reply(f"❌ <b>ᴡᴀʟʟᴇᴛ ʟɪᴍɪᴛ ʀᴇᴀᴄʜᴇᴅ.</b>\n<i>ᴍᴀx — <code>{result['maximum']}</code> $</i>", parse_mode=ParseMode.HTML)
        if result["reason"] == "insufficient":
            return await message.reply("❌ <b>ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ʙᴀʟᴀɴᴄᴇ.</b>")
        return await message.reply("❌ <b>ɪɴᴠᴀʟɪᴅ ᴡᴀʟʟᴇᴛ ᴏᴘᴇʀᴀᴛɪᴏɴ.</b>")
    await message.reply(
        "🏦 <b>ᴡᴀʟʟᴇᴛ ᴜᴘᴅᴀᴛᴇᴅ</b>\n\n"
        f"<blockquote>"
        f"💰 <b>ʟɪQᴜɪᴅ</b> — <code>{result['coins']}</code> $\n"
        f"🔐 <b>ᴡᴀʟʟᴇᴛ</b> — <code>{result['wallet']}</code> $"
        f"</blockquote>",
        parse_mode=ParseMode.HTML,
    )


# ─── Give ─────────────────────────────────────────────────────────────────────
@app.on_message(filters.command("give", prefixes=PREFIXES))
async def economy_give(_, message):
    await _ensure_from_message(message)
    target = _reply_target(message)
    if not target:
        return await message.reply("❌ <b>ʀᴇᴘʟʏ ᴛᴏ ʀᴇᴄɪᴘɪᴇɴᴛ.</b>\n<i>ᴜꜱᴀɢᴇ — <code>/give &lt;amount&gt;</code></i>", parse_mode=ParseMode.HTML)

    if target.is_bot and int(target.id) != ELARA_BOT_ID:
        return await message.reply(
            "🤖 <b>ʏᴏᴜ ᴄᴀɴ'ᴛ ᴛʀᴀɴꜱꜰᴇʀ ᴛᴏ ᴀ ʙᴏᴛ.</b>",
            parse_mode=ParseMode.HTML,
        )

    if len(message.command or []) != 2:
        return await message.reply("❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/give &lt;amount&gt;</code>", parse_mode=ParseMode.HTML)
    try:
        amount = int(message.command[1])
    except ValueError:
        return await message.reply("❌ <b>ɪɴᴠᴀʟɪᴅ ᴀᴍᴏᴜɴᴛ.</b>")

    # ✅ Ensure recipient exists
    await ensure_user(target)

    result = await transfer(message.from_user.id, target.id, amount)
    if not result["ok"]:
        return await message.reply({
            "self": "❌ ʏᴏᴜ ᴄᴀɴɴᴏᴛ ɢɪᴠᴇ ᴛᴏ ʏᴏᴜʀꜱᴇʟꜰ.",
            "invalid_amount": "❌ ᴀᴍᴏᴜɴᴛ ᴍᴜꜱᴛ ʙᴇ ᴀʙᴏᴠᴇ 0.",
            "insufficient": "❌ ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ʟɪQᴜɪᴅ.",
            "transaction_unavailable": "❌ ᴛʀᴀɴꜱꜰᴇʀ ꜰᴀɪʟᴇᴅ.",
        }.get(result.get("reason"), "❌ <b>ᴛʀᴀɴꜱꜰᴇʀ ꜰᴀɪʟᴇᴅ.</b>"), parse_mode=ParseMode.HTML)
    await message.reply(
        "💸 <b>ᴛʀᴀɴꜱꜰᴇʀ ᴄᴏᴍᴘʟᴇᴛᴇ</b>\n\n"
        f"<blockquote>"
        f"👤 <b>ᴛᴏ</b> — {_mention(target.id, _name(target))}\n"
        f"💰 <b>ꜱᴇɴᴛ</b> — <code>{result['gross']}</code> $\n"
        f"🧾 <b>ᴛᴀx</b> — <code>{result['tax']}</code> $\n"
        f"📥 <b>ʀᴇᴄᴇɪᴠᴇᴅ</b> — <code>{result['net']}</code> $"
        f"</blockquote>",
        parse_mode=ParseMode.HTML,
    )


# ─── Protect ──────────────────────────────────────────────────────────────────
@app.on_message(filters.command("protect", prefixes=PREFIXES))
async def economy_protect(_, message):
    await _ensure_from_message(message)
    if len(message.command or []) != 2 or message.command[1].lower() not in ("1d", "2d"):
        return await message.reply("❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/protect 1d</code> (Premium: <code>2d</code>)", parse_mode=ParseMode.HTML)
    result = await protect_user(message.from_user.id, 2 if message.command[1].lower() == "2d" else 1)
    if not result["ok"]:
        if result["reason"] == "premium_only":
            return await message.reply("💓 <b>2 ᴅᴀʏ ᴘʀᴏᴛᴇᴄᴛɪᴏɴ ɪꜱ ᴘʀᴇᴍɪᴜᴍ ᴏɴʟʏ. /premium</b>", parse_mode=ParseMode.HTML)
        if result["reason"] == "already_protected":
            return await message.reply("🛡️ <b>ᴘʀᴏᴛᴇᴄᴛɪᴏɴ ᴀʟʀᴇᴀᴅʏ ᴀᴄᴛɪᴠᴇ.</b>")
        if result["reason"] == "insufficient":
            return await message.reply("❌ <b>ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ᴇᴅᴏʟʟᴇʀꜱ.</b>")
        return await message.reply("❌ <b>ᴘʀᴏᴛᴇᴄᴛɪᴏɴ ꜰᴀɪʟᴇᴅ.</b>")

    until = result["until"].astimezone(timezone.utc).strftime("%d %b %Y, %I:%M %p")
    dm_text = (
        "🛡️ <b>ᴘʀᴏᴛᴇᴄᴛɪᴏɴ ᴀᴄᴛɪᴠᴀᴛᴇᴅ</b>\n\n"
        f"<blockquote>"
        f"💰 <b>ᴄᴏꜱᴛ</b> — <code>{result['cost']}</code> $\n"
        f"⏳ <b>ᴇxᴘɪʀᴇꜱ</b> — <code>{until}</code>\n"
        f"🔒 <b>ᴘʀᴏᴛᴇᴄᴛᴇᴅ ꜰʀᴏᴍ</b> — /rob & /kill"
        f"</blockquote>"
    )
    try:
        await app.send_message(message.from_user.id, dm_text, parse_mode=ParseMode.HTML)
        dm_note = "ᴅᴇᴛᴀɪʟꜱ ꜱᴇɴᴛ ɪɴ ᴅᴍ."
    except Exception:
        dm_note = "ᴅᴍ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ."
    await message.reply(f"🛡️ <b>ᴘʀᴏᴛᴇᴄᴛɪᴏɴ ᴀᴄᴛɪᴠᴀᴛᴇᴅ.</b>\n<i>{dm_note}</i>", parse_mode=ParseMode.HTML)


# ─── Check ────────────────────────────────────────────────────────────────────
@app.on_message(filters.command("check", prefixes=PREFIXES))
async def economy_check(_, message):
    await _ensure_from_message(message)
    target = None
    if message.chat.type == ChatType.PRIVATE:
        if len(message.command or []) != 2:
            return await message.reply("❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/check @username</code> ᴏʀ <code>/check user_id</code>", parse_mode=ParseMode.HTML)
        target = await _resolve_private_target(message, message.command[1])
    else:
        target = _reply_target(message)
        if len(message.command or []) > 1:
            return await message.reply("❌ <b>ɪɴ ɢʀᴏᴜᴘꜱ ʀᴇᴘʟʏ ᴏɴʟʏ.</b>")
    if not target:
        return await message.reply("❌ <b>ᴛᴀʀɢᴇᴛ ɴᴏᴛ ꜰᴏᴜɴᴅ.</b>")
    if target.is_bot:
        return await message.reply("🤖 <b>ʙᴏᴛꜱ ᴄᴀɴɴᴏᴛ ʙᴇ ᴄʜᴇᴄᴋᴇᴅ.</b>")
    if target.id == message.from_user.id:
        return await message.reply("❌ <b>ʏᴏᴜ ᴄᴀɴɴᴏᴛ ᴄʜᴇᴄᴋ ʏᴏᴜʀꜱᴇʟꜰ.</b>")

    # ✅ Ensure target exists
    await ensure_user(target)

    result = await check_user(message.from_user.id, target.id)
    if not result["ok"]:
        if result["reason"] == "premium_only":
            return await message.reply("💓 <b>ᴄʜᴇᴄᴋɪɴɢ ᴘʀᴏᴛᴇᴄᴛɪᴏɴ ᴛɪᴍᴇ ɪꜱ ᴀɴ ᴇʟᴀʀᴀ ᴘʀᴇᴍɪᴜᴍ ꜰᴇᴀᴛᴜʀᴇ.\n✨ ᴜɴʟᴏᴄᴋ ɪᴛ → /premium</b>", parse_mode=ParseMode.HTML)
        return await message.reply("❌ <b>ᴄʜᴇᴄᴋ ꜰᴀɪʟᴇᴅ.</b>")

    doc = result["target"]
    protected = "🟢 ᴀᴄᴛɪᴠᴇ" if result["protected"] else "🔴 ɪɴᴀᴄᴛɪᴠᴇ"

    protection_line = ""
    if result["protected"]:
        secs = int(result.get("protection_remaining", 0))
        if secs > 0:
            protection_line = f"\n⏳ <b>ᴇxᴘɪʀᴇꜱ ɪɴ</b> — <code>{_format_remaining(secs)}</code>"

    details = (
        f"🔎 <b>ᴄʜᴇᴄᴋ — {_esc(_name(target))}</b>\n\n"
        f"<blockquote>"
        f"👤 <b>ᴜꜱᴇʀ</b> — {_mention(target.id, _name(target))}\n"
        f"💰 <b>ᴇᴅᴏʟʟᴇʀꜱ</b> — <code>{int(doc.get('coins', 0))}</code> $\n"
        f"🔐 <b>ᴡᴀʟʟᴇᴛ</b> — <code>{int(doc.get('wallet', 0))}</code> $\n"
        f"💠 <b>ʟᴇᴠᴇʟ</b> — <code>{int(doc.get('level', 1))}</code>\n"
        f"⚔️ <b>ᴋɪʟʟꜱ</b> — <code>{int(doc.get('kills', 0))}</code>\n"
        f"🔓 <b>ꜱᴛᴀᴛᴜꜱ</b> — {_esc(doc.get('status', 'alive')).upper()}\n"
        f"🛡️ <b>ᴘʀᴏᴛᴇᴄᴛɪᴏɴ</b> — {protected}"
        f"{protection_line}"
        f"</blockquote>"
    )
    try:
        await app.send_message(message.from_user.id, details, parse_mode=ParseMode.HTML)
        if message.chat.type != ChatType.PRIVATE:
            return await message.reply(
                "🔎 <b>ᴄʜᴇᴄᴋ ᴅᴇᴛᴀɪʟꜱ ꜱᴇɴᴛ ɪɴ ᴅᴍ.</b>",
                parse_mode=ParseMode.HTML,
            )
    except Exception:
        return await message.reply(
            "❌ <b>ᴄᴏᴜʟᴅ ɴᴏᴛ ꜱᴇɴᴅ ʏᴏᴜ ᴀ ᴅᴍ.</b>\n"
            "<i>ᴘʟᴇᴀꜱᴇ ꜱᴛᴀʀᴛ ᴛʜᴇ ʙᴏᴛ ɪɴ ᴅᴍ ꜰɪʀꜱᴛ.</i>",
            parse_mode=ParseMode.HTML,
        )


# ─── Set Custom Emoji ─────────────────────────────────────────────────────────
@app.on_message(filters.command(["setemoji", "set_emoji"], prefixes=PREFIXES))
async def economy_setemoji(_, message):
    await _ensure_from_message(message)
    if not await is_premium(message.from_user.id):
        return await message.reply("💓 <b>ᴏɴʟʏ ᴇʟᴀʀᴀ ᴘʀᴇᴍɪᴜᴍ ᴍᴇᴍʙᴇʀꜱ ᴄᴀɴ ꜱᴇᴛ ᴀ ᴄᴜꜱᴛᴏᴍ ᴇᴍᴏᴊɪ.\n✨ ᴜɴʟᴏᴄᴋ ɪᴛ → /premium</b>", parse_mode=ParseMode.HTML)
    if len(message.command or []) != 2:
        return await message.reply(
            "❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/setemoji 😎</code>\n\n"
            f"<i>ꜰᴇᴇ — <code>{SET_EMOJI_FEE}</code> $</i>",
            parse_mode=ParseMode.HTML,
        )
    emoji = message.command[1].strip()
    if not emoji or len(emoji) > 8:
        return await message.reply("❌ <b>ɪɴᴠᴀʟɪᴅ ᴇᴍᴏᴊɪ.</b>")

    user = await get_user(message.from_user.id)
    if user is None:
        return await message.reply("❌ <b>ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.</b>")

    if int(user.get("coins", 0)) < SET_EMOJI_FEE:
        return await message.reply(
            f"❌ <b>ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ᴇᴅᴏʟʟᴇʀꜱ.</b>\n"
            f"<i>ꜰᴇᴇ — <code>{SET_EMOJI_FEE}</code> $</i>\n"
            f"<i>ʏᴏᴜʀ ʙᴀʟᴀɴᴄᴇ — <code>{int(user.get('coins', 0))}</code> $</i>",
            parse_mode=ParseMode.HTML,
        )

    if db is None:
        return await message.reply("❌ <b>ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.</b>")

    users_col = db["users"]
    result = await users_col.update_one(
        {"_id": message.from_user.id, "coins": {"$gte": SET_EMOJI_FEE}},
        {"$inc": {"coins": -SET_EMOJI_FEE}, "$set": {"custom_emoji": emoji}},
    )
    if result.modified_count != 1:
        return await message.reply("❌ <b>ꜰᴀɪʟᴇᴅ ᴛᴏ ꜱᴇᴛ ᴇᴍᴏᴊɪ.</b>")

    await users_col.update_one(
        {"_id": ELARA_BOT_ID},
        {"$inc": {"coins": SET_EMOJI_FEE}, "$set": {"updated_at": datetime.now(timezone.utc)}},
        upsert=True,
    )

    new_balance = int(user.get("coins", 0)) - SET_EMOJI_FEE
    await message.reply(
        f"{emoji} <b>ᴄᴜꜱᴛᴏᴍ ᴇᴍᴏᴊɪ ꜱᴇᴛ</b>\n\n"
        f"<blockquote>"
        f"✨ <b>ᴇᴍᴏᴊɪ</b> — {emoji}\n"
        f"💰 <b>ꜰᴇᴇ</b> — <code>{SET_EMOJI_FEE}</code> $\n"
        f"💳 <b>ɴᴇᴡ ʙᴀʟᴀɴᴄᴇ</b> — <code>{new_balance}</code> $"
        f"</blockquote>",
        parse_mode=ParseMode.HTML,
    )


# ─── Top Rich: Global / Group ──────────────────────────────────────────────────
def _format_toprich(rows, mode_title):
    if not rows:
        return f"<b>💰 ᴛᴏᴘ ʀɪᴄʜ — {mode_title}</b>\n\n❌ ɴᴏ ᴅᴀᴛᴀ ꜰᴏᴜɴᴅ."

    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = [f"<b>💰 ᴛᴏᴘ ʀɪᴄʜ — {mode_title}</b>\n"]

    for i, doc in enumerate(rows, 1):
        rank = medals.get(i, f"{i}.")
        name = doc.get("first_name") or doc.get("username") or "Unknown"
        name = _esc(name)
        coins = int(doc.get("coins", 0))
        wallet = int(doc.get("wallet", 0))
        # Global top_rich() may return a pre-calculated wealth field.
        wealth = int(doc.get("wealth", coins + wallet))
        emoji = _esc(doc.get("custom_emoji") or "👤")
        lines.append(f"{rank} {emoji} <b>{name}</b> — <code>{wealth:,}</code> 💰")

    return "\n".join(lines)


async def _fetch_group_toprich(chat_id, limit=10):
    """Fetch group members and rank their stored wealth."""
    try:
        if db is None:
            return []

        user_ids = []
        async for member in app.get_chat_members(chat_id, limit=500):
            if member.user and not member.user.is_bot:
                user_ids.append(member.user.id)

        if not user_ids:
            return []

        pipeline = [
            {"$match": {"_id": {"$in": user_ids}}},
            {"$project": {
                "_id": 1,
                "username": 1,
                "first_name": 1,
                "coins": {"$ifNull": ["$coins", 0]},
                "wallet": {"$ifNull": ["$wallet", 0]},
                "custom_emoji": {"$ifNull": ["$custom_emoji", "👤"]},
            }},
            {"$set": {"wealth": {"$add": ["$coins", "$wallet"]}}},
            {"$sort": {"wealth": -1, "_id": 1}},
            {"$limit": limit},
        ]
        return await db["users"].aggregate(pipeline).to_list(length=limit)
    except Exception as e:
        print(f"[TOPRICH GROUP ERROR] {type(e).__name__}: {e}", flush=True)
        return []


@app.on_message(filters.command("toprich", prefixes=PREFIXES))
async def economy_toprich(_, message):
    await _ensure_from_message(message)
    rows = await top_rich(10)
    text = _format_toprich(rows, "ɢʟᴏʙᴀʟ 🌍")

    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "🔄 Switch to Group",
            callback_data=f"tr:group:{message.chat.id}"
        )]
    ])
    await message.reply(text, parse_mode=ParseMode.HTML, reply_markup=markup)


@app.on_callback_query(filters.regex(r"^tr:"))
async def cb_toprich_switch(_, q):
    try:
        parts = q.data.split(":")
        if len(parts) != 3:
            return await q.answer("Invalid button.", show_alert=True)

        mode = parts[1]
        chat_id = int(parts[2])

        if mode == "global":
            rows = await top_rich(10)
            text = _format_toprich(rows, "ɢʟᴏʙᴀʟ 🌍")
            button = InlineKeyboardButton(
                "🔄 Switch to Group",
                callback_data=f"tr:group:{chat_id}"
            )
        elif mode == "group":
            rows = await _fetch_group_toprich(chat_id, 10)
            text = _format_toprich(rows, "ɢʀᴏᴜᴘ 👥")
            button = InlineKeyboardButton(
                "🔄 Switch to Global",
                callback_data=f"tr:global:{chat_id}"
            )
        else:
            return await q.answer("Invalid mode.", show_alert=True)

        markup = InlineKeyboardMarkup([[button]])
        await q.message.edit_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        await q.answer()
    except Exception as e:
        print(f"[TOPRICH CALLBACK ERROR] {type(e).__name__}: {e}", flush=True)
        try:
            await q.answer("Unable to switch leaderboard.", show_alert=True)
        except Exception:
            pass


# ─── Top Killers ──────────────────────────────────────────────────────────────
@app.on_message(filters.command("topkillers", prefixes=PREFIXES))
async def economy_topkillers(_, message):
    await _ensure_from_message(message)
    rows = await top_killers(10)
    if not rows:
        return await message.reply("❌ <b>ɴᴏ ᴇᴄᴏɴᴏᴍʏ ᴜꜱᴇʀꜱ.</b>")
    lines = ["⚔️ <b>ɢʟᴏʙᴀʟ ᴛᴏᴘ 10 ᴋɪʟʟᴇʀꜱ</b>\n"]
    for i, row in enumerate(rows, 1):
        name = row.get("first_name") or row.get("username") or str(row["_id"])
        emoji = row.get("custom_emoji") or "👤"
        kills = int(row.get("kills", 0))
        lines.append(f"{i}. {emoji} <b>{_esc(name)}</b> — <code>{kills}</code> ⚔️")
    lines.append("\n<blockquote><i>ᴜꜱᴇ <code>/kill</code> ᴛᴏ ᴄʟɪᴍʙ ᴛʜᴇ ʀᴀɴᴋꜱ.</i></blockquote>")
    await message.reply("\n".join(lines), parse_mode=ParseMode.HTML)


# ─── Owner: Add/Remove Coins ──────────────────────────────────────────────────
@app.on_message(filters.command(["addcoins", "add_edollers"], prefixes=PREFIXES))
async def economy_addcoins(_, message):
    if not await _is_owner(message):
        return
    target = _reply_target(message)
    if not target:
        return await message.reply("❌ <b>ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴜꜱᴇʀ.</b>\n<i>ᴜꜱᴀɢᴇ — <code>/addcoins 500</code></i>", parse_mode=ParseMode.HTML)
    if len(message.command or []) != 2:
        return await message.reply("❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/addcoins 500</code>", parse_mode=ParseMode.HTML)
    try:
        amount = int(message.command[1])
    except ValueError:
        return await message.reply("❌ <b>ɪɴᴠᴀʟɪᴅ ᴀᴍᴏᴜɴᴛ.</b>")
    if amount <= 0:
        return await message.reply("❌ <b>ᴀᴍᴏᴜɴᴛ ᴍᴜꜱᴛ ʙᴇ ᴘᴏꜱɪᴛɪᴠᴇ.</b>")
    if db is None:
        return await message.reply("❌ <b>ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.</b>")
    await ensure_user(target)
    users_col = db["users"]
    await users_col.update_one(
        {"_id": target.id},
        {"$inc": {"coins": amount}, "$set": {"updated_at": datetime.now(timezone.utc)}},
        upsert=True,
    )
    await message.reply(
        f"✅ <b>ᴀᴅᴅᴇᴅ</b>\n\n"
        f"<blockquote>"
        f"👤 <b>ᴜꜱᴇʀ</b> — {_mention(target.id, _name(target))}\n"
        f"💰 <b>ᴀᴍᴏᴜɴᴛ</b> — <code>+{amount}</code> $"
        f"</blockquote>",
        parse_mode=ParseMode.HTML,
    )


@app.on_message(filters.command(["removecoins", "remove_edollers"], prefixes=PREFIXES))
async def economy_removecoins(_, message):
    if not await _is_owner(message):
        return
    target = _reply_target(message)
    if not target:
        return await message.reply("❌ <b>ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴜꜱᴇʀ.</b>\n<i>ᴜꜱᴀɢᴇ — <code>/removecoins 500</code></i>", parse_mode=ParseMode.HTML)
    if len(message.command or []) != 2:
        return await message.reply("❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/removecoins 500</code>", parse_mode=ParseMode.HTML)
    try:
        amount = int(message.command[1])
    except ValueError:
        return await message.reply("❌ <b>ɪɴᴠᴀʟɪᴅ ᴀᴍᴏᴜɴᴛ.</b>")
    if amount <= 0:
        return await message.reply("❌ <b>ᴀᴍᴏᴜɴᴛ ᴍᴜꜱᴛ ʙᴇ ᴘᴏꜱɪᴛɪᴠᴇ.</b>")
    if db is None:
        return await message.reply("❌ <b>ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.</b>")
    users_col = db["users"]
    result = await users_col.update_one(
        {"_id": target.id, "coins": {"$gte": amount}},
        {"$inc": {"coins": -amount}, "$set": {"updated_at": datetime.now(timezone.utc)}},
    )
    if result.modified_count != 1:
        return await message.reply("❌ <b>ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ᴏʀ ɴᴏᴛ ꜰᴏᴜɴᴅ.</b>")
    await message.reply(
        f"✅ <b>ʀᴇᴍᴏᴠᴇᴅ</b>\n\n"
        f"<blockquote>"
        f"👤 <b>ᴜꜱᴇʀ</b> — {_mention(target.id, _name(target))}\n"
        f"💰 <b>ᴀᴍᴏᴜɴᴛ</b> — <code>-{amount}</code> $"
        f"</blockquote>",
        parse_mode=ParseMode.HTML,
    )
