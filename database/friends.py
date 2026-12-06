from database.mongo import db

def _col():
    return db["friends"] if db is not None else None

async def add_friend_request(requester_id, requester_name, target_id, target_name, tag_name):
    col = _col()
    if col is None: return False
    
    existing = await col.find_one({"requester_id": requester_id, "tag_name": tag_name.lower()})
    if existing:
        return False

    await col.update_one(
        {"requester_id": requester_id, "target_id": target_id},
        {"$set": {
            "requester_name": requester_name,
            "target_name": target_name,
            "tag_name": tag_name.lower(),
            "status": "pending"
        }},
        upsert=True
    )
    return True

async def accept_friend_request(requester_id, target_id, target_name=None):
    col = _col()
    if col is None: return False
    
    update_data = {"status": "accepted"}
    if target_name:
        update_data["target_name"] = target_name
        
    await col.update_one(
        {"requester_id": requester_id, "target_id": target_id, "status": "pending"},
        {"$set": update_data}
    )
    return True

async def reject_friend_request(requester_id, target_id):
    col = _col()
    if col is None: return False
    await col.delete_one({"requester_id": requester_id, "target_id": target_id, "status": "pending"})
    return True

async def delete_friend(requester_id, tag_name):
    col = _col()
    if col is None: return False
    if tag_name.lower() == "all":
        await col.delete_many({"requester_id": requester_id, "status": "accepted"})
    else:
        await col.delete_one({"requester_id": requester_id, "tag_name": tag_name.lower(), "status": "accepted"})
    return True

async def change_tag(requester_id, old_tag, new_tag):
    col = _col()
    if col is None: return False
    existing = await col.find_one({"requester_id": requester_id, "tag_name": new_tag.lower()})
    if existing: return False
    
    result = await col.update_one(
        {"requester_id": requester_id, "tag_name": old_tag.lower(), "status": "accepted"},
        {"$set": {"tag_name": new_tag.lower()}}
    )
    return result.modified_count > 0

async def get_friends(requester_id):
    col = _col()
    if col is None: return []
    cursor = col.find({"requester_id": requester_id, "status": "accepted"})
    return await cursor.to_list(length=100)

async def get_friend_by_tag(requester_id, tag_name):
    col = _col()
    if col is None: return None
    return await col.find_one({"requester_id": requester_id, "tag_name": tag_name.lower(), "status": "accepted"})

async def get_friend_count(requester_id):
    col = _col()
    if col is None: return 0
    return await col.count_documents({"requester_id": requester_id, "status": "accepted"})

async def get_top_friends(limit=10):
    col = _col()
    if col is None: return []
    pipeline = [
        {"$match": {"status": "accepted"}},
        {"$group": {"_id": "$requester_id", "name": {"$first": "$requester_name"}, "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": limit}
    ]
    return await col.aggregate(pipeline).to_list(length=limit)
