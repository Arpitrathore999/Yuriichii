"""Business logic for the Telegram economy system.

This module intentionally contains no Pyrogram handlers. Games may call these
functions, but social commands do not modify economy state.
"""
from __future__ import annotations

import random
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import config
from database.mongo import users as users_collection, mongo_client, db
from .premium import is_premium, tax_rate, use_quota, release_quota, expire_premium
from .database import (
    ensure_user,
    get_user,
    add_coins,
    remove_coins,
    add_xp,
    log_transaction,
)

TAX_RATE = 0.10
PROTECTION_COST = 500
PROTECTION_DURATION = timedelta(days=1)

DAILY_REWARD_MIN = 2000
DAILY_REWARD_MAX = 2000

KILL_REWARD_MIN = 100
KILL_REWARD_MAX = 200
PREMIUM_KILL_MIN, PREMIUM_KILL_MAX = 200, 400
PREMIUM_DAILY = 5000
KILL_XP_MIN = 20
KILL_XP_MAX = 50

WALLET_MAX_PERCENT = 0.30

# ✅ Rob: no cooldown, no random % — user specifies amount
ROB_SUCCESS_CHANCE = 1.0
ROB_MAX, PREMIUM_ROB_MAX = 10_000, 30_000
ROB_MIN_TARGET_BALANCE = 1              # ✅ minimum 1 coin (koi bhi rob ho sakta)
ROB_COOLDOWN_SECONDS = 0                # ✅ NO COOLDOWN

CHECK_COST = 500

# ✅ Auto-revive + minimum balance constants
AUTO_REVIVE_HOURS = 6
MIN_BALANCE = 300
MIN_BALANCE_TOPUP_HOURS = 6

# ─── Elara Constants ──────────────────────────────────────────────────────────
ELARA_BOT_ID = 8899359004
OWNER_ID = int(getattr(config, "OWNER_ID", 0) or 0)


# ─── Rob Roast Messages ───────────────────────────────────────────────────────
ELARA_ROASTS = [
    "ᴄʜᴇᴄᴋ ʏᴏᴜʀ ᴏᴡɴ ʙᴀʟᴀɴᴄᴇ ꜰɪʀꜱᴛ 😭",
    "ʏᴏᴜ ᴡᴀɴᴛ ᴛᴏ ʀᴏʙ ᴍᴇ? ɴᴏᴛ ᴇᴠᴇɴ ɪɴ ʏᴏᴜʀ ᴅʀᴇᴀᴍꜱ 💀",
    "ᴀʟʟ ᴛʜᴀᴛ ᴄᴏɴꜰɪᴅᴇɴᴄᴇ ᴡɪᴛʜ ᴢᴇʀᴏ ʙᴀʟᴀɴᴄᴇ 🥱",
    "ᴇxᴘᴇʀᴛ ᴀᴛ ʀᴏʙʙɪɴɢ, ꜱᴛɪʟʟ ɴᴏᴛ ʀɪᴄʜ 🤡",
    "ᴍʏ ᴡᴀʟʟᴇᴛ ɪꜱ ᴏᴜᴛ ᴏꜰ ʏᴏᴜʀ ʀᴇᴀᴄʜ 💅",
    "ɢᴏ ᴀʜᴇᴀᴅ, ɪ ᴡɪʟʟ ʀᴏʙ ʏᴏᴜʀ ꜰᴜᴛᴜʀᴇ 😏",
    "ʀᴇᴠɪᴠᴇ ʏᴏᴜʀꜱᴇʟꜰ ꜰɪʀꜱᴛ, ᴋɪᴅ 💀",
    "ʏᴏᴜ ᴄᴀɴɴᴏᴛ ᴀꜰꜰᴏʀᴅ ᴍʏ ᴍᴏɴᴇʏ 😎",
    "ᴀ ʜᴜɴᴅʀᴇᴅ ʟɪᴋᴇ ʏᴏᴜ ᴄᴀᴍᴇ ᴀɴᴅ ᴡᴇɴᴛ 🚶",
    "ɴɪᴄᴇ ꜱᴋɪʟʟꜱ, ᴛᴇʀʀɪʙʟᴇ ʟᴜᴄᴋ 🎭",
    "ɴɪᴄᴇ ᴛʀʏ, ʙᴜᴛ ɪ ᴅᴏɴ'ᴛ ɢᴇᴛ ʀᴏʙʙᴇᴅ 😏",
    "ʙʀᴏ ʀᴇᴀʟʟʏ ᴛʜᴏᴜɢʜᴛ ʜᴇ ᴄᴏᴜʟᴅ ʀᴏʙ ᴍᴇ 💀",
    "ᴛʜᴀᴛ ᴡᴀꜱ ᴄᴜᴛᴇ. ᴛʀʏ ᴀɢᴀɪɴ ɴᴇᴠᴇʀ 💅",
    "ʏᴏᴜ ᴄᴀɴ'ᴛ ᴀꜰꜰᴏʀᴅ ᴍᴇ, ʟᴇᴛ ᴀʟᴏɴᴇ ʀᴏʙ ᴍᴇ 💰",
    "ᴍᴏɴᴇʏ ᴅᴏᴇꜱɴ'ᴛ ɢʀᴏᴡ ᴏɴ ᴛʀᴇᴇꜱ. ᴀɴᴅ ᴅᴇꜰɪɴɪᴛᴇʟʏ ɴᴏᴛ ꜰʀᴏᴍ ᴍᴇ 🌳🚫",
    "ʀᴏʙʙᴇᴅ ᴍᴇ? ɴᴀʜ, ʏᴏᴜ ʀᴏʙʙᴇᴅ ʏᴏᴜʀꜱᴇʟꜰ ᴏꜰ ᴅɪɢɴɪᴛʏ 🤡",
    "ʟ + ʀᴀᴛɪᴏ + ɴᴏ ᴇᴅᴏʟʟᴇʀꜱ 🥱",
    "ꜱᴋɪʟʟ ɪꜱꜱᴜᴇ, ᴍʏ ꜰʀɪᴇɴᴅ 💀",
    "ᴇᴠᴇɴ ᴍʏ ꜱʜᴀᴅᴏᴡ ʜᴀꜱ ᴍᴏʀᴇ ᴍᴏɴᴇʏ ᴛʜᴀɴ ʏᴏᴜ 😭",
    "ᴛᴏᴜᴄʜ ꜱᴏᴍᴇ ɢʀᴀꜱꜱ, ɴᴏᴛ ᴍʏ ᴡᴀʟʟᴇᴛ 🌱🚫",
    "ꜱᴋɪʟʟ: 0 | ᴄᴏɴꜰɪᴅᴇɴᴄᴇ: 100 | ʀᴇꜱᴜʟᴛ: ꜰᴀɪʟᴇᴅ 💀",
    "ʏᴏᴜ ᴠꜱ ᴍᴇ = ʏᴏᴜ ʟᴏꜱᴇ, ᴀʟᴡᴀʏꜱ 💪",
    "ǫᴜɪᴛ ʀᴏʙʙɪɴɢ ᴀɴᴅ ʟᴇᴀʀɴ ᴛᴏ ᴄᴏᴅᴇ 🤡",
    "ʀᴏʙʙɪɴɢ ᴀ ʙᴏᴛ? ᴛʜᴀᴛ'ꜱ ᴀ ɴᴇᴡ ʟᴇᴠᴇʟ ᴏꜰ ᴅᴇꜱᴘᴇʀᴀᴛᴇ 🥴",
    "ᴄᴏɴɢʀᴀᴛꜱ! ʏᴏᴜ ᴊᴜꜱᴛ ᴜɴʟᴏᴄᴋᴇᴅ: 'ᴄʟᴏᴡɴ ᴏꜰ ᴛʜᴇ ᴅᴀʏ' 🤡",
    "ᴛʀʏ ᴀɢᴀɪɴ... ᴏʀ ᴅᴏɴ'ᴛ. ᴘʟᴇᴀꜱᴇ ᴅᴏɴ'ᴛ. 💅",
    "ɪ ᴅᴏɴ'ᴛ ʜᴀᴠᴇ ᴇᴅᴏʟʟᴇʀꜱ. ɪ ʜᴀᴠᴇ ꜱᴛᴀɴᴅᴀʀᴅꜱ 😎",
    "ʀᴏʙʙɪɴɢ ᴀ ʙᴏᴛ ɪꜱ ʟɪᴋᴇ ꜰɪɢʜᴛɪɴɢ ᴀ ᴍɪʀʀᴏʀ. ʏᴏᴜ ʟᴏꜱᴇ ᴇɪᴛʜᴇʀ ᴡᴀʏ 🪞",
    "ʏᴏᴜ ᴄᴏᴜʟᴅ ʜᴀᴠᴇ ꜱᴛᴜᴅɪᴇᴅ ɪɴ ᴛʜᴀᴛ ᴛɪᴍᴇ 📚",
    "ɴᴇxᴛ ᴛɪᴍᴇ ʙʀɪɴɢ ᴀ ʟᴀᴅᴅᴇʀ, ʏᴏᴜ'ʀᴇ ᴛᴏᴏ ꜱʜᴏʀᴛ ᴛᴏ ʀᴇᴀᴄʜ ᴍʏ ᴡᴀʟʟᴇᴛ 🪜😏",
]


# ─── Kill Roast Messages ──────────────────────────────────────────────────────
ELARA_KILL_ROASTS = [
    "ʏᴏᴜ ᴡᴀɴᴛ ᴛᴏ ᴋɪʟʟ ᴍᴇ? ɪ ꜱᴛᴀʏ ᴀʟɪᴠᴇ ᴇᴠᴇɴ ɪɴ ʏᴏᴜʀ ᴅʀᴇᴀᴍꜱ 💀",
    "ʙᴇꜰᴏʀᴇ ᴋɪʟʟɪɴɢ ᴏᴛʜᴇʀꜱ, ᴄʜᴇᴄᴋ ʏᴏᴜʀꜱᴇʟꜰ 🤡",
    "ɪ ᴀᴍ ɪᴍᴍᴏʀᴛᴀʟ, ʙʀᴏ. ɴɪᴄᴇ ᴛʀʏ ᴛʜᴏᴜɢʜ 😏",
    "ʏᴏᴜʀ ᴋɪʟʟ ꜱᴋɪʟʟ ʟᴇᴠᴇʟ: ɴᴇɢᴀᴛɪᴠᴇ 📉",
    "ʏᴏᴜ ᴅᴏ ɴᴏᴛ ʜᴀᴠᴇ ᴡʜᴀᴛ ɪᴛ ᴛᴀᴋᴇꜱ ᴛᴏ ᴋɪʟʟ ᴍᴇ 🥱",
    "ᴡᴏᴡ, ʏᴏᴜ ᴛʀɪᴇᴅ ᴛᴏ ᴋɪʟʟ ᴀ ʙᴏᴛ. ʙʀᴀɪɴ ᴇɴɢᴀɢᴇᴅ? 🧠❌",
    "ʏᴏᴜ ᴡɪʟʟ ɴᴇᴠᴇʀ ʟᴀʏ ᴀ ʜᴀɴᴅ ᴏɴ ᴍᴇ 🚫",
    "ʟ + ʀᴀᴛɪᴏ + ɴᴏ ᴋɪʟʟ ꜰᴏʀ ʏᴏᴜ 💀",
    "ꜱᴋɪʟʟ ɪꜱꜱᴜᴇ, ᴄᴀɴ'ᴛ ᴋɪʟʟ ᴛʜᴇ ᴜɴᴋɪʟʟᴀʙʟᴇ 💪",
    "ʏᴏᴜ ᴄᴀɴɴᴏᴛ ᴋɪʟʟ ᴍᴇ ᴇᴠᴇɴ ɪɴ ʏᴏᴜʀ ᴅʀᴇᴀᴍꜱ 😴",
    "ᴍʏ ʜᴇᴀʟᴛʜ: ∞ | ʏᴏᴜʀ ᴅᴀᴍᴀɢᴇ: 0 📊",
    "ᴀᴛᴛᴇᴍᴘᴛ ꜰᴀɪʟᴇᴅ. ᴛʀʏ ɢᴇᴛᴛɪɴɢ ᴀ ʟɪꜰᴇ 🎮",
    "ʀᴇᴠɪᴠᴇ ʏᴏᴜʀꜱᴇʟꜰ ʙᴇꜰᴏʀᴇ ᴛʀʏɪɴɢ ᴛᴏ ᴋɪʟʟ 💀",
    "ɪ ᴀᴍ ᴛʜᴇ ʙᴏᴛ, ʏᴏᴜ ᴀʀᴇ ᴛʜᴇ ᴊᴏᴋᴇ 🤡",
    "ᴄᴏɴɢʀᴀᴛꜱ! ʏᴏᴜ ᴊᴜꜱᴛ ᴛʀɪᴇᴅ ᴋɪʟʟɪɴɢ ᴛʜᴇ ᴜɴᴋɪʟʟᴀʙʟᴇ 😂",
]


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _is_protected(target: dict) -> bool:
    """Safe protection check — handles both naive and aware datetimes from MongoDB."""
    until = target.get("protection_until")
    if not until:
        return False
    if isinstance(until, datetime):
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        try:
            return until > now_utc()
        except Exception:
            return False
    return False


def economy_timezone():
    name = getattr(config, "ECONOMY_TZ", "Asia/Kolkata") or "Asia/Kolkata"
    try:
        return ZoneInfo(name)
    except Exception:
        return ZoneInfo("UTC")


def tax_for(amount: int, rate: float = TAX_RATE) -> int:
    return max(0, int(int(amount) * rate))


def net_after_tax(amount: int) -> int:
    amount = int(amount)
    return amount - tax_for(amount)


def wallet_limit(coins: int) -> int:
    return int(max(0, coins) / (1 - WALLET_MAX_PERCENT))


async def deposit_wallet(user_id: int, amount: int):
    if amount <= 0:
        return {"ok": False, "reason": "invalid_amount"}
    if not await is_premium(user_id):
        return {"ok": False, "reason": "premium_only"}
    col = users_collection()
    if col is None:
        return {"ok": False, "reason": "database"}
    user = await col.find_one({"_id": int(user_id)})
    if not user:
        return {"ok": False, "reason": "user"}
    coins = int(user.get("coins", 0))
    wallet = int(user.get("wallet", 0))
    maximum = int((coins + wallet) * WALLET_MAX_PERCENT)
    if wallet + amount > maximum:
        return {"ok": False, "reason": "wallet_limit", "maximum": maximum, "wallet": wallet}
    result = await col.update_one(
        {"_id": int(user_id), "coins": {"$gte": amount}, "wallet": {"$gte": 0}},
        {"$inc": {"coins": -amount, "wallet": amount}, "$set": {"updated_at": now_utc()}},
    )
    if result.modified_count != 1:
        return {"ok": False, "reason": "insufficient"}
    await log_transaction(user_id, "wallet_deposit", amount,
                           balance_before=coins, balance_after=coins - amount)
    return {"ok": True, "amount": amount, "wallet": wallet + amount, "coins": coins - amount}


async def withdraw_wallet(user_id: int, amount: int):
    if amount <= 0:
        return {"ok": False, "reason": "invalid_amount"}
    col = users_collection()
    if col is None:
        return {"ok": False, "reason": "database"}
    user = await col.find_one({"_id": int(user_id)})
    if not user:
        return {"ok": False, "reason": "user"}
    coins = int(user.get("coins", 0))
    wallet = int(user.get("wallet", 0))
    if wallet < amount:
        return {"ok": False, "reason": "insufficient"}
    result = await col.update_one(
        {"_id": int(user_id), "wallet": {"$gte": amount}},
        {"$inc": {"coins": amount, "wallet": -amount}, "$set": {"updated_at": now_utc()}},
    )
    if result.modified_count != 1:
        return {"ok": False, "reason": "insufficient"}
    await log_transaction(user_id, "wallet_withdraw", amount,
                           balance_before=coins, balance_after=coins + amount)
    return {"ok": True, "amount": amount, "wallet": wallet - amount, "coins": coins + amount}


async def transfer(sender_id: int, recipient_id: int, amount: int):
    if amount <= 0:
        return {"ok": False, "reason": "invalid_amount"}
    if sender_id == recipient_id:
        return {"ok": False, "reason": "self"}
    sender = await get_user(sender_id)
    recipient = await get_user(recipient_id)
    if not sender or not recipient:
        return {"ok": False, "reason": "user"}
    if int(recipient_id) <= 0:
        return {"ok": False, "reason": "user"}
    client = mongo_client()
    col = users_collection()
    if client is None or col is None:
        return {"ok": False, "reason": "database"}
    tax = tax_for(amount, await tax_rate(sender_id))
    net = amount - tax
    try:
        async with await client.start_session() as session:
            async with session.start_transaction():
                result = await col.update_one(
                    {"_id": int(sender_id), "coins": {"$gte": amount}},
                    {"$inc": {"coins": -amount}, "$set": {"updated_at": now_utc()}},
                    session=session,
                )
                if result.modified_count != 1:
                    await session.abort_transaction()
                    return {"ok": False, "reason": "insufficient"}
                await col.update_one(
                    {"_id": int(recipient_id)},
                    {"$inc": {"coins": net}, "$set": {"updated_at": now_utc()}},
                    session=session,
                )
                if tax > 0:
                    await col.update_one(
                        {"_id": ELARA_BOT_ID},
                        {"$inc": {"coins": tax}, "$set": {"updated_at": now_utc()}},
                        upsert=True, session=session,
                    )
                await log_transaction(sender_id, "transfer_sent", -amount,
                                      balance_before=int(sender.get("coins", 0)),
                                      balance_after=int(sender.get("coins", 0)) - amount,
                                      meta={"to": recipient_id, "tax": tax},
                                      session=session)
                await log_transaction(recipient_id, "transfer_received", net,
                                      meta={"from": sender_id, "gross": amount, "tax": tax},
                                      session=session)
        return {"ok": True, "gross": amount, "tax": tax, "net": net}
    except Exception as exc:
        return {"ok": False, "reason": "transaction_unavailable", "error": str(exc)}


async def claim_daily(user_id: int):
    col = users_collection()
    if col is None:
        return {"ok": False, "reason": "database"}
    tz = economy_timezone()
    today = datetime.now(tz).date().isoformat()
    reward = PREMIUM_DAILY if await is_premium(user_id) else random.randint(DAILY_REWARD_MIN, DAILY_REWARD_MAX)
    result = await col.update_one(
        {"_id": int(user_id),
         "$or": [
             {"daily_last_claim": {"$exists": False}},
             {"daily_last_claim": {"$ne": today}},
         ]},
        {"$inc": {"coins": reward},
         "$set": {"daily_last_claim": today, "updated_at": now_utc()}},
    )
    if result.modified_count != 1:
        return {"ok": False, "reason": "already_claimed", "date": today}
    await log_transaction(user_id, "daily", reward)
    user = await get_user(user_id)
    return {"ok": True, "reward": reward, "balance": int(user.get("coins", 0))}


async def _with_quota(uid, kind, action):
    allowed, limit = await use_quota(uid, kind)
    if not allowed:
        return {"ok": False, "reason": "daily_limit", "limit": limit}
    result = await action()
    if not result.get("ok"):
        await release_quota(uid, kind)
    return result


async def kill_user(killer_id: int, target_id: int):
    return await _with_quota(killer_id, "kill", lambda: _kill_user(killer_id, target_id))


async def _kill_user(killer_id: int, target_id: int):
    if killer_id == target_id:
        return {"ok": False, "reason": "self"}
    if killer_id <= 0 or target_id <= 0:
        return {"ok": False, "reason": "invalid"}
    if int(target_id) == ELARA_BOT_ID:
        return {"ok": False, "reason": "elara_kill_roast",
                "roast": random.choice(ELARA_KILL_ROASTS)}
    killer = await get_user(killer_id)
    target = await get_user(target_id)
    if not killer or not target:
        return {"ok": False, "reason": "user"}
    if target.get("status", "alive") == "dead":
        return {"ok": False, "reason": "dead"}
    if killer.get("status", "alive") == "dead":
        return {"ok": False, "reason": "killer_dead"}
    if _is_protected(target):
        return {"ok": False, "reason": "protected"}

    premium = await is_premium(killer_id)
    reward = random.randint(PREMIUM_KILL_MIN, PREMIUM_KILL_MAX) if premium else random.randint(KILL_REWARD_MIN, KILL_REWARD_MAX)
    xp_reward = random.randint(KILL_XP_MIN, KILL_XP_MAX)
    client = mongo_client()
    col = users_collection()
    if client is None or col is None:
        return {"ok": False, "reason": "database"}
    try:
        async with await client.start_session() as session:
            async with session.start_transaction():
                result = await col.update_one(
                    {"_id": int(target_id), "status": "alive"},
                    {"$set": {"status": "dead",
                              "dead_since": now_utc(),
                              "updated_at": now_utc()}},
                    session=session,
                )
                if result.modified_count != 1:
                    await session.abort_transaction()
                    return {"ok": False, "reason": "not_available"}
                killer_update = await col.update_one(
                    {"_id": int(killer_id), "status": "alive"},
                    {"$inc": {"kills": 1, "coins": reward},
                     "$set": {"updated_at": now_utc()}},
                    session=session,
                )
                if killer_update.modified_count != 1:
                    await session.abort_transaction()
                    return {"ok": False, "reason": "killer_unavailable"}
                xp = await add_xp(killer_id, xp_reward, session=session)
                await log_transaction(killer_id, "kill_reward", reward,
                                      meta={"target": target_id}, session=session)
        return {"ok": True, "coins": reward, "xp": xp_reward, "level": xp}
    except Exception as exc:
        return {"ok": False, "reason": "transaction_unavailable", "error": str(exc)}


async def rob_user(robber_id: int, target_id: int, requested_amount: int):
    return await _with_quota(robber_id, "rob",
                             lambda: _rob_user(robber_id, target_id, requested_amount))


async def _rob_user(robber_id: int, target_id: int, requested_amount: int):
    """Rob specified amount from target.
    - No cooldown
    - Amount is mandatory
    - If target has less than requested → 'insufficient'
    - 10% tax to Elara, 90% to robber
    """
    if robber_id == target_id:
        return {"ok": False, "reason": "self"}

    # Elara special case
    if int(target_id) == ELARA_BOT_ID:
        if int(robber_id) == OWNER_ID:
            pass  # Owner can rob Elara
        else:
            return {"ok": False, "reason": "elara_roast",
                    "roast": random.choice(ELARA_ROASTS)}

    # Validate amount
    if not requested_amount or requested_amount <= 0:
        return {"ok": False, "reason": "invalid_amount"}

    max_rob = PREMIUM_ROB_MAX if await is_premium(robber_id) else ROB_MAX
    if requested_amount > max_rob:
        return {"ok": False, "reason": "rob_limit", "max": max_rob}

    col = users_collection()
    if col is None:
        return {"ok": False, "reason": "database"}

    robber = await get_user(robber_id)
    target = await get_user(target_id)
    if not robber or not target:
        return {"ok": False, "reason": "user"}

    # Protection check
    if _is_protected(target):
        return {"ok": False, "reason": "protected"}

    target_coins = int(target.get("coins", 0))

    # ✅ Minimum balance check (min 1)
    if target_coins < ROB_MIN_TARGET_BALANCE:
        return {"ok": False, "reason": "insufficient",
                "available": target_coins, "requested": requested_amount}

    # ✅ If target has less than requested → insufficient
    if target_coins < requested_amount:
        return {"ok": False, "reason": "insufficient",
                "available": target_coins, "requested": requested_amount}

    # ✅ Full amount rob
    amount = requested_amount
    tax = tax_for(amount, await tax_rate(robber_id))
    net = amount - tax

    client = mongo_client()
    if client is None:
        return {"ok": False, "reason": "database"}

    try:
        async with await client.start_session() as session:
            async with session.start_transaction():
                stolen = await col.update_one(
                    {"_id": int(target_id), "coins": {"$gte": amount}},
                    {"$inc": {"coins": -amount}, "$set": {"updated_at": now_utc()}},
                    session=session,
                )
                if stolen.modified_count != 1:
                    await session.abort_transaction()
                    return {"ok": False, "reason": "insufficient",
                            "available": target_coins, "requested": requested_amount}

                await col.update_one(
                    {"_id": int(robber_id)},
                    {"$inc": {"coins": net}, "$set": {"updated_at": now_utc()}},
                    session=session,
                )

                if tax > 0:
                    await col.update_one(
                        {"_id": ELARA_BOT_ID},
                        {"$inc": {"coins": tax}, "$set": {"updated_at": now_utc()}},
                        upsert=True, session=session,
                    )

                await log_transaction(robber_id, "rob_received", net,
                                      meta={"target": target_id, "gross": amount, "tax": tax},
                                      session=session)
                await log_transaction(target_id, "robbed", -amount,
                                      meta={"by": robber_id}, session=session)
        return {"ok": True, "success": True, "amount": net, "gross": amount, "tax": tax}
    except Exception as exc:
        return {"ok": False, "reason": "transaction_unavailable", "error": str(exc)}


async def protect_user(user_id: int, days: int = 1):
    if days == 2 and not await is_premium(user_id):
        return {"ok": False, "reason": "premium_only"}
    cost = PROTECTION_COST * days
    col = users_collection()
    if col is None:
        return {"ok": False, "reason": "database"}
    user = await get_user(user_id)
    if user and _is_protected(user):
        return {"ok": False, "reason": "already_protected"}

    until = now_utc() + PROTECTION_DURATION * days
    result = await col.update_one(
        {"_id": int(user_id), "coins": {"$gte": cost}},
        {"$inc": {"coins": -cost},
         "$set": {"protection_until": until, "updated_at": now_utc()}},
    )
    if result.modified_count != 1:
        return {"ok": False, "reason": "insufficient"}
    await col.update_one(
        {"_id": ELARA_BOT_ID},
        {"$inc": {"coins": cost}, "$set": {"updated_at": now_utc()}},
        upsert=True,
    )
    await log_transaction(user_id, "protection", -cost,
                          meta={"until": until.isoformat()})
    return {"ok": True, "until": until, "cost": cost}


async def check_user(requester_id: int, target_id: int):
    if requester_id == target_id:
        return {"ok": False, "reason": "self"}
    if not await is_premium(requester_id):
        return {"ok": False, "reason": "premium_only"}
    target = await get_user(target_id)
    if not target:
        return {"ok": False, "reason": "user"}
    col = users_collection()
    if col is None:
        return {"ok": False, "reason": "database"}
    until = target.get("protection_until")
    active = _is_protected(target)

    if until and isinstance(until, datetime) and until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)

    remaining_seconds = 0
    if active and until:
        try:
            remaining_seconds = max(0, int((until - now_utc()).total_seconds()))
        except Exception:
            remaining_seconds = 0

    return {
        "ok": True,
        "target": target,
        "protected": active,
        "protection_until": until if active else None,
        "protection_remaining": remaining_seconds,
    }


# ─── Auto-Revive + Minimum Balance ────────────────────────────────────────────

async def check_and_apply_auto_revive(user_id: int) -> dict:
    """Apply auto-revive and minimum balance for one user.
    Returns: {"revived": bool, "topped_up": int}
    """
    user = await get_user(user_id)
    if not user:
        return {"revived": False, "topped_up": 0}

    col = users_collection()
    if col is None:
        return {"revived": False, "topped_up": 0}

    now = now_utc()
    updates = {}
    revived = False
    topped_up = 0

    # ── Auto-revive ──
    if str(user.get("status", "alive")).lower() == "dead":
        dead_since = user.get("dead_since")
        if dead_since:
            if isinstance(dead_since, datetime) and dead_since.tzinfo is None:
                dead_since = dead_since.replace(tzinfo=timezone.utc)
            try:
                if now - dead_since >= timedelta(hours=AUTO_REVIVE_HOURS):
                    updates["status"] = "alive"
                    updates["dead_since"] = None
                    revived = True
            except Exception:
                pass

    # ── Minimum balance top-up ──
    coins = int(user.get("coins", 0))
    if coins < MIN_BALANCE:
        low_since = user.get("low_balance_since")
        if not low_since:
            updates["low_balance_since"] = now
        else:
            if isinstance(low_since, datetime) and low_since.tzinfo is None:
                low_since = low_since.replace(tzinfo=timezone.utc)
            try:
                if now - low_since >= timedelta(hours=MIN_BALANCE_TOPUP_HOURS):
                    topup = MIN_BALANCE - coins
                    updates["coins"] = MIN_BALANCE
                    updates["low_balance_since"] = None
                    topped_up = topup
            except Exception:
                pass
    else:
        if user.get("low_balance_since"):
            updates["low_balance_since"] = None

    if updates:
        updates["updated_at"] = now
        await col.update_one({"_id": int(user_id)}, {"$set": updates})

        if revived:
            try:
                await log_transaction(user_id, "auto_revive", 0,
                                      meta={"reason": f"{AUTO_REVIVE_HOURS}h auto-revive"})
            except Exception:
                pass
        if topped_up:
            try:
                await log_transaction(user_id, "min_balance_topup", topped_up,
                                      meta={"reason": f"balance < {MIN_BALANCE}"})
            except Exception:
                pass

    return {"revived": revived, "topped_up": topped_up}


async def run_auto_revive_sweep() -> dict:
    """Background sweep: apply auto-revive and top-ups to every user who is due.
    Returns: {"revived": N, "topped_up": M, "scanned": K}
    """
    col = users_collection()
    if col is None:
        return {"revived": 0, "topped_up": 0, "scanned": 0}

    now = now_utc()
    await expire_premium()

    # Start a 6-hour recovery timer for every account currently below 300.
    # The original sweep only selected users who already had low_balance_since,
    # so accounts without that field could otherwise remain below 300 forever.
    try:
        await col.update_many(
            {
                "coins": {"$lt": MIN_BALANCE},
                "$or": [
                    {"low_balance_since": {"$exists": False}},
                    {"low_balance_since": None},
                ],
            },
            {"$set": {"low_balance_since": now}},
        )
        # If a user's balance has recovered by other means, reset the timer.
        await col.update_many(
            {"coins": {"$gte": MIN_BALANCE}, "low_balance_since": {"$ne": None}},
            {"$set": {"low_balance_since": None}},
        )
    except Exception as e:
        print(f"[AUTO-REVIVE] low-balance timer init failed: {type(e).__name__}: {e}", flush=True)

    revive_cutoff = now - timedelta(hours=AUTO_REVIVE_HOURS)
    balance_cutoff = now - timedelta(hours=MIN_BALANCE_TOPUP_HOURS)

    revived_count = 0
    topped_count = 0
    scanned = 0

    # ── Revive dead users whose 6h is up ──
    try:
        cursor = col.find({
            "status": "dead",
            "dead_since": {"$lte": revive_cutoff},
        }, {"_id": 1})

        async for doc in cursor:
            uid = int(doc["_id"])
            result = await check_and_apply_auto_revive(uid)
            scanned += 1
            if result.get("revived"):
                revived_count += 1
            if result.get("topped_up", 0) > 0:
                topped_count += 1
    except Exception as e:
        print(f"[AUTO-REVIVE] dead scan failed: {type(e).__name__}: {e}", flush=True)

    # ── Top-up users below min balance whose 6h is up ──
    try:
        cursor = col.find({
            "coins": {"$lt": MIN_BALANCE},
            "low_balance_since": {"$lte": balance_cutoff},
        }, {"_id": 1})

        async for doc in cursor:
            uid = int(doc["_id"])
            result = await check_and_apply_auto_revive(uid)
            scanned += 1
            if result.get("topped_up", 0) > 0:
                topped_count += 1
            if result.get("revived"):
                revived_count += 1
    except Exception as e:
        print(f"[AUTO-REVIVE] balance scan failed: {type(e).__name__}: {e}", flush=True)

    return {
        "revived": revived_count,
        "topped_up": topped_count,
        "scanned": scanned,
    }
