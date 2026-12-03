from database.mongo import relationships

async def get_status(a, b):
    col = relationships()
    if col is None:
        return None
    key = f"{min(a,b)}:{max(a,b)}"
    doc = await col.find_one({"_id": key})
    return doc["status"] if doc else None

async def set_status(a, b, status, a_name="", b_name=""):
    col = relationships()
    if col is None:
        return
    key = f"{min(a,b)}:{max(a,b)}"
    await col.update_one(
        {"_id": key},
        {"$set": {
            "a": min(a,b), 
            "b": max(a,b), 
            "status": status,
            "a_name": a_name,
            "b_name": b_name
        }},
        upsert=True,
    )

async def clear_status(a, b):
    col = relationships()
    if col is None:
        return
    await col.delete_one({"_id": f"{min(a,b)}:{max(a,b)}"})

async def get_partner(user_id: int):
    col = relationships()
    if col is None:
        return None
    doc = await col.find_one({
        "$or": [{"a": user_id}, {"b": user_id}],
        "status": {"$in": ["engaged", "married"]}
    })
    if not doc:
        return None
    partner_id = doc["b"] if doc["a"] == user_id else doc["a"]
    partner_name = doc["b_name"] if doc["a"] == user_id else doc["a_name"]
    return {"partner_id": partner_id, "partner_name": partner_name, "status": doc["status"]}
