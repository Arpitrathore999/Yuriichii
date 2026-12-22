import time
from .mongo import ai_history

# conversation_id = chat id (private chat: same as the user id, so old history still works)

async def get_history(conversation_id, limit=20):
    col = ai_history()
    if col is None:
        return []
    cursor = col.find({"user_id": int(conversation_id)}).sort([("ts", -1), ("_id", -1)])
    rows = await cursor.limit(limit).to_list(length=limit)
    return [{"role": x["role"], "content": x["content"]} for x in reversed(rows)]

async def save_exchange(conversation_id, user_text, answer):
    col = ai_history()
    if col is None:
        return
    key = int(conversation_id)
    now = time.time()
    await col.insert_many([
        {"user_id": key, "role": "user", "content": user_text, "ts": now},
        {"user_id": key, "role": "assistant", "content": answer, "ts": now + 0.001},
    ])
    await col.delete_many({"user_id": key, "ts": {"$lt": now - 86400 * 30}})
