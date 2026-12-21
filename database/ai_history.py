import time
from datetime import datetime, timezone

from .mongo import ai_history

MAX_MESSAGES = 20          # last 20 messages kept per user
TTL_SECONDS = 2 * 60 * 60  # auto-deleted after 2 hours

_index_ready = False


async def _ensure_ttl_index(col):
    """Mongo deletes documents itself 2h after `created` (checked ~every 60s)."""
    global _index_ready
    if _index_ready:
        return
    try:
        await col.create_index("created", expireAfterSeconds=TTL_SECONDS, name="ai_history_ttl")
        _index_ready = True
    except Exception as e:
        print(f"[AI HISTORY] TTL index failed: {type(e).__name__}: {e}", flush=True)


async def get_history(user_id, limit=MAX_MESSAGES):
    col = ai_history()
    if col is None:
        return []
    cutoff = time.time() - TTL_SECONDS
    rows = (
        await col.find({"user_id": int(user_id), "ts": {"$gte": cutoff}})
        .sort("ts", -1)
        .limit(min(limit, MAX_MESSAGES))
        .to_list(length=MAX_MESSAGES)
    )
    return [{"role": x["role"], "content": x["content"]} for x in reversed(rows)]


async def save_exchange(user_id, user_text, answer):
    col = ai_history()
    if col is None:
        return
    await _ensure_ttl_index(col)
    uid = int(user_id)
    now = time.time()
    created = datetime.now(timezone.utc)
    await col.insert_many([
        {"user_id": uid, "role": "user", "content": user_text, "ts": now, "created": created},
        {"user_id": uid, "role": "assistant", "content": answer, "ts": now + 0.001, "created": created},
    ])
    # older than 2h (also covers old rows that have no `created` field)
    await col.delete_many({"user_id": uid, "ts": {"$lt": now - TTL_SECONDS}})
    # keep only the newest 20 messages
    extra = await col.find({"user_id": uid}, {"_id": 1}).sort("ts", -1).skip(MAX_MESSAGES).to_list(length=200)
    if extra:
        await col.delete_many({"_id": {"$in": [x["_id"] for x in extra]}})
