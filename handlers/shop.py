from pyrogram import filters, enums
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from core.bot import app
from database.mongo import db
from utils.helpers import get_reply_target
import config

PREFIXES = ["/", "!", "."]
OWNER_ID = int(getattr(config, "OWNER_ID", 0) or 0)

# 🔥 Yahan apni Premium Image ka URL ya File ID daal dena (jo aapne bheji thi)
MARKET_IMAGE = "https://carder.top/imagens/1796555910997-419159162.jpg" 

# ══════════════════════════════════════════════════════════════════════════════
#  SHOP MENU (/shop)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command(["shop", "market"], prefixes=PREFIXES))
async def cmd_shop(_, message):
    if db is None:
        return await message.reply("❌ Database not connected.")
        
    items = await db["economy_shop"].find({"enabled": True}).to_list(length=50)
    
    if not items:
        return await message.reply("🛒 The shop is currently empty. Owner needs to add items.")
        
    text = (
        "🏪 <b>Eʟᴀʀᴀ Sᴛᴏʀᴇ ♡</b>\n\n"
        f"📊 <code>{len(items)}</code> ʀᴇꜱᴜʟᴛ(ꜱ) · ᴘᴀɢᴇ 1/1\n\n"
    )
    
    for i, item in enumerate(items, 1):
        name = item.get("name", "Unknown")
        price = int(item.get("price", 0))
        stock = int(item.get("stock", -1))
        stock_txt = "∞" if stock < 0 else str(stock)
        
        # 🔥 Blockquote format for premium look
        text += (
            f"<blockquote>"
            f"<b>{i}. {name}</b>\n"
            f"💰 <b>Price:</b> <code>{price:,}</code> $\n"
            f"📦 <b>Stock:</b> <code>{stock_txt}</code>"
            f"</blockquote>\n"
        )
        
    text += (
        "\n💡 <b>How to buy/gift:</b>\n"
        "• <code>/buy &lt;name&gt;</code> - To buy for yourself\n"
        "• <code>/gift &lt;name&gt;</code> - Reply to a user to gift them\n"
        "• <code>/inv</code> - To check your inventory"
    )
    
    try:
        await message.reply_photo(
            photo=MARKET_IMAGE,
            caption=text,
            parse_mode=ParseMode.HTML
        )
    except Exception:
        await message.reply(text, parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════════════
#  INVENTORY (/inv)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command(["inv", "inventory"], prefixes=PREFIXES))
async def cmd_inventory(_, message):
    if db is None:
        return await message.reply("❌ Database not connected.")
        
    target = get_reply_target(message) or message.from_user
    target_name = target.first_name or "User"
    
    items = await db["economy_inventory"].find({"user_id": target.id, "quantity": {"$gt": 0}}).to_list(length=50)
    
    if not items:
        return await message.reply(f"🎒 <b>{target_name}'s ɪɴᴠᴇɴᴛᴏʀʏ is empty.</b>", parse_mode=ParseMode.HTML)
        
    text = (
        f"🎒 <b>{target_name}'ꜱ ɪɴᴠᴇɴᴛᴏʀʏ</b>\n\n"
        f"📦 <b>Total Items:</b> <code>{len(items)}</code>\n\n"
    )
    
    for i, item in enumerate(items, 1):
        name = item.get("name", "Unknown Item")
        qty = item.get("quantity", 1)
        
        text += (
            f"<blockquote>"
            f"<b>{i}. {name}</b>\n"
            f"🔢 <b>Quantity:</b> <code>{qty}</code>"
            f"</blockquote>\n"
        )
        
    await message.reply(text, parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════════════
#  BUY ITEM (/buy <name>)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("buy", prefixes=PREFIXES))
async def cmd_buy(_, message):
    if len(message.command) < 2:
        return await message.reply("⚠️ <b>Usage:</b> <code>/buy &lt;item_name&gt;</code>", parse_mode=ParseMode.HTML)
        
    item_name = " ".join(message.command[1:]).lower()
    
    # Name se search (case-insensitive)
    item = await db["economy_shop"].find_one({"enabled": True, "name": {"$regex": f"^{item_name}$", "$options": "i"}})
    if not item:
        return await message.reply(f"❌ Item '<b>{item_name}</b>' not found in shop.", parse_mode=ParseMode.HTML)
        
    price = int(item.get("price", 0))
    stock = int(item.get("stock", -1))
    
    if stock == 0:
        return await message.reply("❌ This item is out of stock!")
        
    user = await db["users"].find_one({"_id": message.from_user.id})
    if not user or user.get("coins", 0) < price:
        return await message.reply(f"❌ Insufficient balance. You need <code>{price:,}</code> $.", parse_mode=ParseMode.HTML)
        
    deduct = await db["users"].update_one(
        {"_id": message.from_user.id, "coins": {"$gte": price}},
        {"$inc": {"coins": -price}}
    )
    if deduct.modified_count != 1:
        return await message.reply("❌ Transaction failed.")
        
    if stock > 0:
        await db["economy_shop"].update_one(
            {"item_id": item["item_id"], "stock": {"$gte": 1}},
            {"$inc": {"stock": -1}}
        )
        
    await db["economy_inventory"].update_one(
        {"user_id": message.from_user.id, "item_id": item["item_id"]},
        {"$inc": {"quantity": 1}, "$set": {"name": item.get("name")}},
        upsert=True
    )
    
    await message.reply(
        f"<blockquote>✅ <b>Successfully Purchased!</b>\n\n"
        f"📦 <b>Item:</b> {item.get('name')}\n"
        f"💸 <b>Paid:</b> <code>{price:,}</code> $</blockquote>",
        parse_mode=ParseMode.HTML
    )


# ══════════════════════════════════════════════════════════════════════════════
#  GIFT ITEM (/gift <name>) - Smart Inventory Check
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("gift", prefixes=PREFIXES))
async def cmd_gift(_, message):
    target = get_reply_target(message)
    if not target:
        return await message.reply("⚠️ <b>Reply to a user</b> and type <code>/gift &lt;item_name&gt;</code>", parse_mode=ParseMode.HTML)
        
    if len(message.command) < 2:
        return await message.reply("⚠️ <b>Usage:</b> Reply with <code>/gift &lt;item_name&gt;</code>", parse_mode=ParseMode.HTML)
        
    if target.is_bot or target.id == message.from_user.id:
        return await message.reply("❌ Invalid target.")
        
    item_name = " ".join(message.command[1:]).lower()
    
    item = await db["economy_shop"].find_one({"enabled": True, "name": {"$regex": f"^{item_name}$", "$options": "i"}})
    if not item:
        return await message.reply(f"❌ Item '<b>{item_name}</b>' not found.", parse_mode=ParseMode.HTML)
        
    item_id = item["item_id"]
    
    # Check Inventory
    sender_inv = await db["economy_inventory"].find_one({
        "user_id": message.from_user.id, 
        "item_id": item_id,
        "quantity": {"$gte": 1}
    })
    
    if sender_inv:
        # Inventory se minus
        await db["economy_inventory"].update_one(
            {"_id": sender_inv["_id"]},
            {"$inc": {"quantity": -1}}
        )
        if sender_inv.get("quantity", 1) - 1 <= 0:
            await db["economy_inventory"].delete_one({"_id": sender_inv["_id"]})
            
        source_text = "<i>(Sent from inventory)</i>"
        cost_text = "0"
    else:
        # Shop se buy karke gift
        price = int(item.get("price", 0))
        stock = int(item.get("stock", -1))
        
        if stock == 0:
            return await message.reply("❌ This item is out of stock!")
            
        user = await db["users"].find_one({"_id": message.from_user.id})
        if not user or user.get("coins", 0) < price:
            return await message.reply(f"❌ You don't have this item in inventory, and insufficient balance to buy it. Need <code>{price:,}</code> $.", parse_mode=ParseMode.HTML)
            
        deduct = await db["users"].update_one(
            {"_id": message.from_user.id, "coins": {"$gte": price}},
            {"$inc": {"coins": -price}}
        )
        if deduct.modified_count != 1:
            return await message.reply("❌ Transaction failed.")
            
        if stock > 0:
            await db["economy_shop"].update_one(
                {"item_id": item_id, "stock": {"$gte": 1}},
                {"$inc": {"stock": -1}}
            )
            
        source_text = "<i>(Bought from shop)</i>"
        cost_text = f"{price:,}"

    # Target ko add karo
    await db["economy_inventory"].update_one(
        {"user_id": target.id, "item_id": item_id},
        {"$inc": {"quantity": 1}, "$set": {"name": item.get("name")}},
        upsert=True
    )
    
    sender_name = message.from_user.first_name or "Someone"
    await message.reply(
        f"<blockquote>🎁 <b>Gift Sent!</b>\n\n"
        f"👤 <b>From:</b> {sender_name}\n"
        f"🎯 <b>To:</b> <a href='tg://user?id={target.id}'>{target.first_name}</a>\n"
        f"📦 <b>Item:</b> {item.get('name')}\n"
        f"💸 <b>Cost:</b> <code>{cost_text}</code> $ {source_text}</blockquote>",
        parse_mode=ParseMode.HTML
    )


# ══════════════════════════════════════════════════════════════════════════════
#  ADMIN COMMAND (/addshop)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("addshop", prefixes=PREFIXES))
async def cmd_addshop(_, message):
    if message.from_user.id != OWNER_ID:
        return
        
    if len(message.command) < 4:
        return await message.reply(
            "⚠️ <b>Usage:</b> <code>/addshop &lt;id&gt; &lt;price&gt; &lt;stock&gt; &lt;name&gt;</code>\n"
            "<i>Example: /addshop 1 5000 -1 Bismarck</i>", 
            parse_mode=ParseMode.HTML
        )
        
    try:
        item_id = message.command[1]
        price = int(message.command[2])
        stock = int(message.command[3])
        name = " ".join(message.command[4:])
    except ValueError:
        return await message.reply("❌ Invalid price or stock format.")
        
    await db["economy_shop"].update_one(
        {"item_id": item_id},
        {"$set": {
            "item_id": item_id,
            "price": price,
            "stock": stock,
            "name": name,
            "enabled": True
        }},
        upsert=True
    )
    await message.reply(f"✅ Added <b>{name}</b> to shop for {price}$ (Stock: {stock})", parse_mode=ParseMode.HTML)
