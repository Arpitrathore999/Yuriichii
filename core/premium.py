"""Elara Premium: status, expiry, daily limits, tax rate, activation."""
from __future__ import annotations

import os
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import config
from database.mongo import users as users_collection, db

DEFAULT_EMOJI = "👤"
PREMIUM_EMOJI = "💓"
NORMAL_TAX, PREMIUM_TAX = 0.10, 0.05
ELARA_ID = 8899359004

# plan id -> (days, label, stars, INR shown for reference)
PLANS = {
    "1m": (30, "1 Month", int(os.getenv("PREMIUM_STARS_1M", "39")), 49),
    "2m": (60, "2 Months", int(os.getenv("PREMIUM_STARS_2M", "69")), 89),
}
LIMITS = {"kill": (200, 400), "rob": (200, 400)}  # (normal, premium)


def _now():
    return datetime.now(timezone.utc)


def premium_until(doc):
    until = (doc or {}).get("premium_until")
    if not until:
        return None
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    return until if until > _now() else None


async def is_premium(user_id: int) -> bool:
    col = users_collection()
    if col is None:
        return False
    return premium_until(await col.find_one({"_id": int(user_id)}, {"premium_until": 1})) is not None


async def tax_rate(user_id: int) -> float:
    return PREMIUM_TAX if await is_premium(user_id) else NORMAL_TAX


async def activate(user_id: int, days: int, charge_id: str, payer_id: int, stars: int):
    """Add days to premium (extends if active). Same charge_id is applied only once."""
    col = users_collection()
    pay = db["premium_payments"]
    old = await pay.find_one({"_id": charge_id})
    if old and old.get("done"):
        return None
    await pay.update_one({"_id": charge_id}, {"$setOnInsert": {
        "user_id": int(user_id), "payer_id": int(payer_id), "days": days,
        "stars": stars, "done": False, "created_at": _now()}}, upsert=True)
    now = _now()
    # single atomic update; premium_charges stops a double credit on redelivery
    await col.update_one({"_id": int(user_id)}, {"$setOnInsert": {"_id": int(user_id)}}, upsert=True)
    await col.update_one(
        {"_id": int(user_id), "premium_charges": {"$ne": charge_id}},
        [{"$set": {
            "premium_until": {"$add": [
                {"$max": [{"$ifNull": ["$premium_until", now]}, now]},
                days * 86400000]},
            "premium_charges": {"$concatArrays": [{"$ifNull": ["$premium_charges", []]}, [charge_id]]},
            "custom_emoji": {"$cond": [
                {"$in": [{"$ifNull": ["$custom_emoji", DEFAULT_EMOJI]}, [DEFAULT_EMOJI]]},
                PREMIUM_EMOJI, "$custom_emoji"]},
        }}],
    )
    await pay.update_one({"_id": charge_id}, {"$set": {"done": True}})
    doc = await col.find_one({"_id": int(user_id)}, {"premium_until": 1})
    return premium_until(doc)


async def expire_premium():
    """Remove the premium look from expired users."""
    col = users_collection()
    if col is not None:
        await col.update_many(
            {"premium_until": {"$lte": _now()}},
            {"$set": {"custom_emoji": DEFAULT_EMOJI}, "$unset": {"premium_until": ""}},
        )


def _today():
    return datetime.now(ZoneInfo(getattr(config, "ECONOMY_TZ", "Asia/Kolkata"))).date().isoformat()


async def use_quota(user_id: int, kind: str):
    """Reserve one daily kill/rob. Returns (allowed, limit)."""
    limit = LIMITS[kind][1 if await is_premium(user_id) else 0]
    col = users_collection()
    if col is None:
        return True, limit
    day, count, today = f"quota_{kind}_day", f"quota_{kind}", _today()
    await col.update_one({"_id": int(user_id), day: {"$ne": today}}, {"$set": {day: today, count: 0}})
    res = await col.update_one({"_id": int(user_id), count: {"$lt": limit}}, {"$inc": {count: 1}})
    return res.modified_count == 1, limit


async def release_quota(user_id: int, kind: str):
    col = users_collection()
    if col is not None:
        await col.update_one({"_id": int(user_id), f"quota_{kind}": {"$gt": 0}},
                             {"$inc": {f"quota_{kind}": -1}})
