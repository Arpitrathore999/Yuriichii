from pyrogram import filters
from pyrogram.enums import ParseMode
from core.bot import app
from database.mongo import db
from utils.helpers import get_reply_target
from database.shop import get_items, get_item, get_inventory, get_inv_item
import config

PREFIXES = ["/", "!", "."]
OWNER_ID = int(getattr(config, "OWNER_ID", 0) or 0)

# 🔥 Image set karein
SHOP_IMAGE = "https://carder.top/imagens/1796555910997-419159162.jpg"

# ══════════════════════════════════════════════════════════════════════════════
#  /shop (PREMIUM UI)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command(["shop", "store"], prefixes=PREFIXES))
async def cmd_shop(_, message):
    items = await get_items()
    
    if not items:
        return await message.reply("🛒 <b>Eʟᴀʀᴀ Sᴛᴏʀᴇ ♡</b>\n\nThe shop is currently empty.")
        
    text = (
        "🛍️ <b>Eʟᴀʀᴀ Sᴛᴏʀᴇ ♡</b>\n\n"
        f"📊 <b>Total Items:</b> <code>{len(items)}</code>\n\n"
    )
    
    for item in items:
        name = item.get("name", "Unknown")
        item_id = item.get("item_id", "?")
        price = int(item.get("price", 0))
        stock = int(item.get("stock", -1))
        stock_txt = "∞" if stock < 0 else str(stock)
        
        text += (
            f"<blockquote>"
            f"<b>{name}</b> (ID: <code>{item_id}</code>)\n"
            f"💰 <b>Price:</b> <code>{price:,}</code> $\n"
            f"📦 <b>Stock:</b> <code>{stock_txt}</code>"
            f"</blockquote>\n"
        )
        
    text += (
        "\n💡 <b>How to use:</b>\n"
        "• <code>/buy &lt;id or name&gt; [qty]</code> - To buy\n"
        "• <code>/gift &lt;id or name&gt;</code> - Reply to gift\n"
        "• <code>/inv</code> - To check inventory"
    )
    
    try:
        await message.reply_photo(photo=SHOP_IMAGE, caption=text, parse_mode=ParseMode.HTML)
    except Exception:
        await message.reply(text, parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════════════
#  /buy <id or name> <quantity>
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("buy", prefixes=PREFIXES))
async def cmd_buy(_, message):
    args = message.command[1:]
    if not args:
        return await message.reply("⚠️ <b>Usage:</b> <code>/buy &lt;id or name&gt; [quantity]</code>", parse_mode=ParseMode.HTML)
        
    query = args[0]
    qty = 1
    if len(args) > 1:
        try:
            qty = int(args[1])
        except ValueError:
            return await message.reply("⚠️ Quantity must be a number.")
            
    if qty < 1:
        return await message.reply("⚠️ Quantity must be at least 1.")
        
    item = await get_item(query)
    if not item:
        return await message.reply(f"❌ Item '<b>{query}</b>' not found.", parse_mode=ParseMode.HTML)
        
    price = int(item.get("price", 0))
    stock = int(item.get("stock", -1))
    
    if stock >= 0 and stock < qty:
        return await message.reply(f"❌ Only <b>{stock}</b> left in stock!", parse_mode=ParseMode.HTML)
        
    total_cost = price * qty
    
    # Check Balance
    user = await db["users"].find_one({"_id": message.from_user.id})
    if not user or user.get("coins", 0) < total_cost:
        return await message.reply(f"❌ Insufficient balance. You need <code>{total_cost:,}</code> $.", parse_mode=ParseMode.HTML)
        
    # Deduct
    deduct = await db["users"].update_one(
        {"_id": message.from_user.id, "coins": {"$gte": total_cost}},
        {"$inc": {"coins": -total_cost}}
    )
    if deduct.modified_count != 1:
        return await message.reply("❌ Transaction failed.")
        
    # Reduce Stock
    if stock >= 0:
        await db["economy_shop"].update_one(
            {"_id": item["_id"]},
            {"$inc": {"stock": -qty}}
        )
        
    # Add to Inv
    await db["economy_inventory"].update_one(
        {"user_id": message.from_user.id, "item_id": item["item_id"]},
        {"$inc": {"quantity": qty}, "$set": {"name": item.get("name")}},
        upsert=True
    )
    
    await message.reply(
        f"<blockquote>✅ <b>Successfully Purchased!</b>\n\n"
        f"📦 <b>Item:</b> {item.get('name')}\n"
        f"🔢 <b>Quantity:</b> {qty}\n"
        f"💸 <b>Paid:</b> <code>{total_cost:,}</code> $</blockquote>",
        parse_mode=ParseMode.HTML
    )


# ══════════════════════════════════════════════════════════════════════════════
#  /gift <id or name>
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("gift", prefixes=PREFIXES))
async def cmd_gift(_, message):
    target = get_reply_target(message)
    if not target:
        return await message.reply("⚠️ <b>Reply to a user</b> and type <code>/gift &lt;id or name&gt;</code>", parse_mode=ParseMode.HTML)
        
    if len(message.command) < 2:
        return await message.reply("⚠️ <b>Usage:</b> Reply with <code>/gift &lt;id or name&gt;</code>", parse_mode=ParseMode.HTML)
        
    if target.is_bot or target.id == message.from_user.id:
        return await message.reply("❌ Invalid target.")
        
    query = " ".join(message.command[1:])
    item = await get_item(query)
    
    if not item:
        return await message.reply(f"❌ Item '<b>{query}</b>' not found.", parse_mode=ParseMode.HTML)
        
    item_id = item["item_id"]
    item_name = item.get("name")
    sender_name = message.from_user.first_name or "Someone"
    target_mention = f'<a href="tg://user?id={target.id}">{target.first_name}</a>'
    
    # 1. Check if user has it in Inventory
    inv_item = await get_inv_item(message.from_user.id, item_id)
    
    if inv_item:
        # Deduct from inventory
        await db["economy_inventory"].update_one(
            {"_id": inv_item["_id"]},
            {"$inc": {"quantity": -1}}
        )
        if inv_item.get("quantity", 1) - 1 <= 0:
            await db["economy_inventory"].delete_one({"_id": inv_item["_id"]})
            
        text = (
            f"🎁 {sender_name} Gɪꜰᴛᴇᴅ <b>{item_name}</b> Tᴏ {target_mention} 🥰"
        )
        
    else:
        # Buy from shop and gift
        price = int(item.get("price", 0))
        stock = int(item.get("stock", -1))
        
        if stock == 0:
            return await message.reply("❌ This item is out of stock!")
            
        user = await db["users"].find_one({"_id": message.from_user.id})
        if not user or user.get("coins", 0) < price:
            return await message.reply(f"❌ You don't have it in inventory, and insufficient balance to buy it (<code>{price:,}</code> $).", parse_mode=ParseMode.HTML)
            
        deduct = await db["users"].update_one(
            {"_id": message.from_user.id, "coins": {"$gte": price}},
            {"$inc": {"coins": -price}}
        )
        if deduct.modified_count != 1:
            return await message.reply("❌ Transaction failed.")
            
        if stock > 0:
            await db["economy_shop"].update_one(
                {"_id": item["_id"], "stock": {"$gte": 1}},
                {"$inc": {"stock": -1}}
            )
            
        text = (
            f"🎁 {sender_name} Gɪꜰᴛᴇᴅ <b>{item_name}</b> Tᴏ {target_mention} 🥰\n"
            f"<blockquote>Dᴇᴅᴜᴄᴛᴇᴅ : <code>-{price:,}</code> $</blockquote>"
        )

    # Add to target inv
    await db["economy_inventory"].update_one(
        {"user_id": target.id, "item_id": item_id},
        {"$inc": {"quantity": 1}, "$set": {"name": item_name}},
        upsert=True
    )
    
    await message.reply(text, parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════════════
#  /inv (Inventory)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command(["inv", "inventory"], prefixes=PREFIXES))
async def cmd_inv(_, message):
    target = get_reply_target(message) or message.from_user
    target_name = target.first_name or "User"
    
    inv_items = await get_inventory(target.id)
    
    if not inv_items:
        return await message.reply(f"<b>{target_name}'s Inventory is empty.</b>", parse_mode=ParseMode.HTML)
        
    text = (
        f"🎒 <b>{target_name}'s Inventory</b>\n\n"
        f"📦 <b>Total Items:</b> <code>{len(inv_items)}</code>\n\n"
    )
    
    for item in inv_items:
        name = item.get("name", "Unknown")
        qty = item.get("quantity", 1)
        
        text += (
            f"<blockquote>"
            f"<b>{name}</b>\n"
            f"🔢 <b>Quantity:</b> <code>{qty}</code>"
            f"</blockquote>\n"
        )
        
    text += "\n💡 <b>Tip:</b> Reply to someone with <code>/gift &lt;name&gt;</code> to gift them from inventory."
    await message.reply(text, parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════════════
#  /sell (Sell from inventory for 80%)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("sell", prefixes=PREFIXES))
async def cmd_sell(_, message):
    if len(message.command) < 2:
        return await message.reply("⚠️ <b>Usage:</b> <code>/sell &lt;id or name&gt;</code>", parse_mode=ParseMode.HTML)
        
    query = " ".join(message.command[1:])
    item = await get_item(query)
    if not item:
        return await message.reply(f"❌ Item '<b>{query}</b>' not found in shop.", parse_mode=ParseMode.HTML)
        
    inv_item = await get_inv_item(message.from_user.id, item["item_id"])
    if not inv_item:
        return await message.reply("❌ You don't own this item.", parse_mode=ParseMode.HTML)
        
    original_price = int(item.get("price", 0))
    refund = int(original_price * 0.80)
    tax = original_price - refund
    
    # Remove from inv
    await db["economy_inventory"].update_one(
        {"_id": inv_item["_id"]},
        {"$inc": {"quantity": -1}}
    )
    if inv_item.get("quantity", 1) - 1 <= 0:
        await db["economy_inventory"].delete_one({"_id": inv_item["_id"]})
        
    # Give money
    await db["users"].update_one(
        {"_id": message.from_user.id},
        {"$inc": {"coins": refund}}
    )
    
    # Elara Tax
    ELARA_BOT_ID = 8899359004
    await db["users"].update_one(
        {"_id": ELARA_BOT_ID},
        {"$inc": {"coins": tax}},
        upsert=True
    )
    
    await message.reply(
        f"<blockquote>💸 <b>Item Sold!</b>\n\n"
        f"📦 <b>Item:</b> {item.get('name')}\n"
        f"💰 <b>Original Price:</b> <code>{original_price:,}</code> $\n"
        f"💵 <b>Refund (80%):</b> <code>+{refund:,}</code> $\n"
        f"🏦 <b>Tax (20%):</b> <code>{tax:,}</code> $</blockquote>",
        parse_mode=ParseMode.HTML
    )


# ══════════════════════════════════════════════════════════════════════════════
#  /additem (Admin Command)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("additem", prefixes=PREFIXES))
async def cmd_additem(_, message):
    if message.from_user.id != OWNER_ID:
        return
        
    if len(message.command) < 4:
        return await message.reply(
            "⚠️ <b>Usage:</b> <code>/additem &lt;id&gt; &lt;price&gt; &lt;stock&gt; &lt;name&gt;</code>\n"
            "<i>Example: /additem 1 5000 -1 Bismarck</i>", 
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


# ══════════════════════════════════════════════════════════════════════════════
#  /removeitem (Admin Command to delete item)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("removeitem", prefixes=PREFIXES))
async def cmd_removeitem(_, message):
    if message.from_user.id != OWNER_ID:
        return
        
    if len(message.command) < 2:
        return await message.reply(
            "⚠️ <b>Usage:</b> <code>/removeitem &lt;id or name&gt;</code>\n"
            "<i>Example: /removeitem 1</i> OR <i>/removeitem Bismarck</i>", 
            parse_mode=ParseMode.HTML
        )
        
    query = " ".join(message.command[1:])
    
    # Item ko dhoondho
    item = await db["economy_shop"].find_one({
        "$or": [
            {"name": {"$regex": f"^{query}$", "$options": "i"}},
            {"item_id": query}
        ]
    })
    
    if not item:
        return await message.reply(f"❌ Item '<b>{query}</b>' not found.", parse_mode=ParseMode.HTML)
        
    # Database se delete karo
    await db["economy_shop"].delete_one({"_id": item["_id"]})
    
    await message.reply(
        f"<blockquote>🗑️ <b>Item Removed!</b>\n\n"
        f"📦 <b>Item:</b> {item.get('name')}\n"
        f"🆔 <b>ID:</b> <code>{item.get('item_id')}</code></blockquote>",
        parse_mode=ParseMode.HTML
    )
