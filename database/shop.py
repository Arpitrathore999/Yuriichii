from database.mongo import db

def _shop_col():
    return db["economy_shop"] if db is not None else None

def _inv_col():
    return db["economy_inventory"] if db is not None else None

def _users_col():
    return db["users"] if db is not None else None

async def get_items(search=None):
    col = _shop_col()
    if col is None: return []
    
    query = {"enabled": True}
    if search:
        query["$or"] = [
            {"name": {"$regex": f"^{search}$", "$options": "i"}},
            {"item_id": search}
        ]
        
    return await col.find(query).to_list(length=50)

async def get_item(item_id_or_name):
    col = _shop_col()
    if col is None: return None
    return await col.find_one({
        "enabled": True,
        "$or": [
            {"name": {"$regex": f"^{item_id_or_name}$", "$options": "i"}},
            {"item_id": item_id_or_name}
        ]
    })

async def get_inventory(user_id):
    col = _inv_col()
    if col is None: return []
    return await col.find({"user_id": int(user_id), "quantity": {"$gt": 0}}).to_list(length=50)

async def get_inv_item(user_id, item_id):
    col = _inv_col()
    if col is None: return None
    return await col.find_one({"user_id": int(user_id), "item_id": item_id, "quantity": {"$gt": 0}})
