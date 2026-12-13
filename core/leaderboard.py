# --------------------------------------------------------------------------------
# Elara © 2026
# core/leaderboard.py — shared win/loss leaderboard for board & card games.
#
# One MongoDB collection per game:  lb_uno, lb_chess, ...
# Used by:   handlers/uno.py   (records results)
#            handlers/cardgame.py  (/leaders command reads the tops)
#
# HOW TO USE FROM A NEW GAME (e.g. Chess):
#
#     from core.leaderboard import record_result
#     await record_result("chess", user_id, name, "win")    # or "loss" / "draw"
#     await record_result("chess", user_id, name, "loss")
#
# Optional:  points=<int>   → added to the player's "points" total
#            extra={"field": 1}  → any extra counters you want to $inc
# The /leaders → ♟ Chess tab reads this collection automatically.
# --------------------------------------------------------------------------------

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from database.mongo import db

try:  # motor / pymongo
    from pymongo import ReturnDocument
except Exception:  # pragma: no cover
    ReturnDocument = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _col(game: str):
    return db[f"lb_{game}"] if db is not None else None


async def record_result(
    game: str,
    user_id: int,
    name: str,
    result: str,
    *,
    points: int = 0,
    extra: Optional[dict] = None,
) -> None:
    """Record one finished game for one player. result: 'win' | 'loss' | 'draw'."""
    col = _col(game)
    if col is None or not user_id:
        return

    result = (result or "").lower()
    inc = {"played": 1}
    if result == "win":
        inc["won"] = 1
    elif result == "draw":
        inc["draws"] = 1
    else:
        inc["lost"] = 1
    if points:
        inc["points"] = int(points)
    for key, value in (extra or {}).items():
        inc[key] = inc.get(key, 0) + int(value)

    doc = await col.find_one_and_update(
        {"_id": int(user_id)},
        {
            "$inc": inc,
            "$set": {"name": name or str(user_id), "updated_at": _now()},
            "$setOnInsert": {"streak": 0, "best_streak": 0},
        },
        upsert=True,
        return_document=ReturnDocument.AFTER if ReturnDocument else True,
    )

    if result == "win":
        streak = int((doc or {}).get("streak", 0)) + 1
        best = max(streak, int((doc or {}).get("best_streak", 0)))
        await col.update_one({"_id": int(user_id)}, {"$set": {"streak": streak, "best_streak": best}})
    elif result != "draw":
        await col.update_one({"_id": int(user_id)}, {"$set": {"streak": 0}})


async def top_players(game: str, limit: int = 10) -> list:
    """Top players: most wins, then draws/points, then fewest games."""
    col = _col(game)
    if col is None:
        return []
    cursor = col.find().sort([("won", -1), ("points", -1), ("draws", -1), ("played", 1)]).limit(limit)
    return await cursor.to_list(length=limit)


async def get_stats(game: str, user_id: int) -> Optional[dict]:
    col = _col(game)
    if col is None:
        return None
    return await col.find_one({"_id": int(user_id)})
