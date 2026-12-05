"""Elara Marketplace: shop, purchases, gifts, inventory and 80/20 resale."""
from datetime import datetime, timezone
from pathlib import Path
from html import escape

from pyrogram import filters
from pyrogram.enums import ParseMode

from core.bot import app
from core.economy import ELARA_BOT_ID
from database.mongo import db, economy_shop, users

P = ["/", ".", "!"]
OWNER_ID = int(getattr(__import__("config"), "OWNER_ID", 0) or 0)
BANNER = Path(__file__).resolve().parent.parent / "assets" / "elara_marketplace.png"
NOW = lambda: datetime.now(timezone.utc)


def esc(value):
    return escape(str(value if value is not None else ""))


def mention(user):
    label = user.first_name or user.username or str(user.id)
    return f'<a href="tg://user?id={int(user.id)}">{esc(label)}</a>'


def shop_col():
    return economy_shop()


def inv_col():
    return db["economy_inventory"] if db is not None else None


async def ensure_user(message):
    if message.from_user:
        from core.database import ensure_user as ensure
        await ensure(message.from_user)


async def get_item(query, enabled=True):
    col = shop_col()
    if col is None:
        return None
    
    query = str(query).strip().casefold()
    base_filter = ({"$or": [{"enabled": True}, {"enabled": {"$exists": False}}]} if enabled else {})
    
    # 1. Try exact ID match
    item = await col.find_one({**base_filter, "item_id": query})
    if item:
        return item
    
    # 2. Try exact name match (case-insensitive)
    items = await col.find(base_filter).to_list(length=500)
    for item in items:
        if str(item.get("name", "")).casefold() == query:
            return item
            
    # 3. Try partial name match (supports "chocolate" matching "Chocolates 🍫")
    matches = [item for item in items if query and query in str(item.get("name", "")).casefold()]
    return matches[0] if len(matches) == 1 else None


async def parse_item_and_quantity(raw_query, enabled=True):
    """Safely parses item name and quantity, avoiding issues with items ending in numbers."""
    raw_query = raw_query.strip()
    item = await get_item(raw_query, enabled)
    quantity = 1
    
    if not item:
        # Fallback to splitting the last word as quantity
        parts = raw_query.rsplit(maxsplit=1)
        if len(parts) == 2 and parts[1].isdigit():
            item = await get_item(parts[0], enabled)
            quantity = int(parts[1])
            
    return item, quantity


def is_gift_enabled(item):
    """Accept the common gift flags used by older marketplace records."""
    if not item:
        return False
    for key in ("gift", "gift_enabled", "is_gift", "giftable", "can_gift"):
        value = item.get(key)
        if value is True or (isinstance(value, str) and value.casefold() in {"true", "yes", "gift", "enabled", "1"}):
            return True
    tags = item.get("tags", [])
    if isinstance(tags, str):
        tags = [part.strip().casefold() for part in tags.replace(",", " ").split()]
    return isinstance(tags, (list, tuple, set)) and "gift" in {str(tag).casefold() for tag in tags}


async def add_inventory(user_id, item, quantity):
    col = inv_col()
    if col is None:
        raise RuntimeError("Inventory database unavailable")
    await col.update_one(
        {"user_id": int(user_id), "item_id": str(item["item_id"])},
        {"$inc": {"quantity": int(quantity)}, "$set": {
            "name": item.get("name", item["item_id"]), "updated_at": NOW()
        }},
        upsert=True,
    )


async def charge_buyer(user_id, total):
    col = users()
    if col is None:
        return False
    result = await col.update_one(
        {"_id": int(user_id), "coins": {"$gte": int(total)}},
        {"$inc": {"coins": -int(total)}, "$set": {"updated_at": NOW()}},
    )
    return result.modified_count == 1


async def buy_item(user_id, item, quantity):
    quantity = int(quantity)
    price = int(item.get("price", 0) or 0)
    stock = int(item.get("stock", -1))
    if quantity < 1 or quantity > 100:
        return False, "Quantity must be between 1 and 100."
    if price <= 0:
        return False, "This item's price is invalid."
    if stock == 0 or (stock >= 0 and stock < quantity):
        return False, "Not enough stock available."

    col = shop_col()
    if stock >= 0:
        # FIX: Allow legacy items without 'enabled' field to be purchased
        stock_filter = {
            "item_id": item["item_id"],
            "$or": [{"enabled": True}, {"enabled": {"$exists": False}}],
            "stock": {"$gte": quantity}
        }
        result = await col.update_one(stock_filter, {"$inc": {"stock": -quantity}})
        if result.modified_count != 1:
            return False, "Stock just ran out. Please try again."

    total = price * quantity
    if not await charge_buyer(user_id, total):
        if stock >= 0:
            await col.update_one({"item_id": item["item_id"]}, {"$inc": {"stock": quantity}})
        return False, "Insufficient coins or user account not found."

    try:
        await add_inventory(user_id, item, quantity)
    except Exception:
        # FIX: Rollback if inventory insert fails
        await users().update_one({"_id": int(user_id)}, {"$inc": {"coins": total}})
        if stock >= 0:
            await col.update_one({"item_id": item["item_id"]}, {"$inc": {"stock": quantity}})
        return False, "Inventory database error. Coins refunded."

    await users().update_one({"_id": ELARA_BOT_ID}, {"$inc": {"coins": total}}, upsert=True)
    return True, total


async def send_gift_media(message, item, caption):
    file_id = item.get("media_file_id")
    media_type = item.get("media_type")
    try:
        if file_id and media_type == "animation":
            await message.reply_animation(file_id, caption=caption, parse_mode=ParseMode.HTML)
            return
        if file_id and media_type == "photo":
            await message.reply_photo(file_id, caption=caption, parse_mode=ParseMode.HTML)
            return
        if file_id and media_type == "video":
            await message.reply_video(file_id, caption=caption, parse_mode=ParseMode.HTML)
            return
    except Exception as error:
        print(f"[market-gift-media] {type(error).__name__}: {error}", flush=True)
    await message.reply(caption, parse_mode=ParseMode.HTML)


async def direct_gift(message, target, item, quantity=1):
    quantity = int(quantity)
    if quantity < 1 or quantity > 100:
        return await message.reply("❌ Quantity must be between 1 and 100.")
    inv = inv_col()
    if inv is None:
        return await message.reply("❌ Inventory database unavailable.")

    owned = await inv.find_one({
        "user_id": message.from_user.id,
        "item_id": item["item_id"],
        "quantity": {"$gte": quantity},
    })
    
    deducted = None
    if owned:
        moved = await inv.update_one(
            {"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$gte": quantity}},
            {"$inc": {"quantity": -quantity}},
        )
        if moved.modified_count != 1:
            return await message.reply("❌ Inventory quantity changed. Please try again.")
        await inv.delete_one({"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$lte": 0}})
    else:
        success, result = await buy_item(message.from_user.id, item, quantity)
        if not success:
            return await message.reply(f"❌ {esc(result)}")
        deducted = int(result)
        
        # FIX: Check modified_count here to prevent duplication
        moved = await inv.update_one(
            {"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$gte": quantity}},
            {"$inc": {"quantity": -quantity}},
        )
        if moved.modified_count != 1:
            # Rollback the purchase
            await users().update_one({"_id": message.from_user.id}, {"$inc": {"coins": deducted}})
            await users().update_one({"_id": ELARA_BOT_ID}, {"$inc": {"coins": -deducted}})
            await inv.delete_one({"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$lte": 0}})
            if int(item.get("stock", -1)) >= 0:
                await shop_col().update_one({"item_id": item["item_id"]}, {"$inc": {"stock": quantity}})
            return await message.reply("❌ Failed to allocate item for gifting. Purchase refunded.")
            
        await inv.delete_one({"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$lte": 0}})

    await inv.update_one(
        {"user_id": target.id, "item_id": item["item_id"]},
        {"$inc": {"quantity": quantity}, "$set": {
            "name": item.get("name", item["item_id"]), "updated_at": NOW()
        }},
        upsert=True,
    )
    sender = esc(message.from_user.first_name or "User")
    caption = f"{sender} Gɪꜰᴛᴇᴅ {esc(item.get('name', item['item_id']))} Tᴏ {mention(target)} 🥰"
    if deducted is not None:
        caption += f"\nDᴇᴅᴜᴄᴛᴇᴅ : -{deducted:,}"
    await send_gift_media(message, item, caption)


def make_shop_table(items):
    # Updated Shop UI to match requested layout: ID | NAME | PRICE | STOCK
    header = f"{'ID':<10} │ {'NAME':<20} │ {'PRICE':>10} │ {'STOCK':>6}"
    separator = "─" * 54
    rows = [header, separator]
    
    for item in items:
        item_id = str(item.get("item_id", ""))[:10]
        name = str(item.get("name", item_id)).replace("\n", " ")[:20]
        price_val = int(item.get("price", 0) or 0)
        price = f"{price_val:,}"
        stock = int(item.get("stock", -1))
        stock_text = "∞" if stock < 0 else str(stock)
        
        # Using simple | separators for clean alignment
        rows.append(f"{item_id:<10} │ {name:<20} │ {price:>10} │ {stock_text:>6}")
        
    return "<pre>" + esc("\n".join(rows)) + "</pre>"


@app.on_message(filters.command("shop", prefixes=P))
async def market_shop(_, message):
    col = shop_col()
    if col is None:
        return await message.reply("❌ Marketplace database unavailable.")
    
    items = await col.find({"$or": [{"enabled": True}, {"enabled": {"$exists": False}}]}).sort("item_id", 1).to_list(length=100)
    
    if not items:
        caption = "🏬 <b>ELARA MARKETPLACE</b>\n\nNo items are available right now."
    else:
        page_text = f"📊 <b>{len(items)} result(s) · Page 1/1</b>\n\n{make_shop_table(items)}"
        page_text += "\n\n💡 <b>Purchase:</b> <code>/buy ID or Name [quantity]</code>"
        page_text += "\n🎁 <b>Gift:</b> Reply to a user's message with <code>/gift ID or Name [quantity]</code>"
        caption = page_text

    if BANNER.exists():
        try:
            await message.reply_photo(str(BANNER), caption=caption, parse_mode=ParseMode.HTML)
        except Exception as error:
            print(f"[market-banner] {type(error).__name__}: {error}", flush=True)
            await message.reply(caption, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    else:
        await message.reply(caption, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


@app.on_message(filters.command("buy", prefixes=P))
async def market_buy(_, message):
    if not message.from_user:
        return
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2:
        return await message.reply("Usage: <code>/buy ID or Name [quantity]</code>", parse_mode=ParseMode.HTML)
    
    # FIX: Use robust parser
    item, quantity = await parse_item_and_quantity(args[1])
    
    if not item:
        return await message.reply("❌ Item ID or name not found, or the name is ambiguous.")
    await ensure_user(message)
    success, result = await buy_item(message.from_user.id, item, quantity)
    if not success:
        return await message.reply(f"❌ {esc(result)}")
    await message.reply(
        f"✅ <b>PURCHASE SUCCESSFUL</b>\n📦 {esc(item.get('name'))} ×{quantity}\n💰 Paid: <code>{result:,}</code> coins",
        parse_mode=ParseMode.HTML,
    )


@app.on_message(filters.command(["inventory", "inv"], prefixes=P))
async def market_inventory(_, message):
    if db is None:
        return await message.reply("❌ Database unavailable.")
    target = message.reply_to_message.from_user if message.reply_to_message and message.reply_to_message.from_user else message.from_user
    if not target:
        return
    docs = await inv_col().find({"user_id": target.id, "quantity": {"$gt": 0}}).sort("name", 1).to_list(length=200)
    if not docs:
        return await message.reply(
            f"🎒 <b>{esc(target.first_name or 'User')}'s Inventory</b>\n\nYour inventory is empty. Use /shop to browse.",
            parse_mode=ParseMode.HTML,
        )
    lines = [f"🎒 <b>{esc(target.first_name or 'User')}'s INVENTORY</b>", ""]
    for doc in docs:
        lines.append(
            f"🆔 <code>{esc(doc.get('item_id'))}</code> · <b>{esc(doc.get('name', doc.get('item_id')))}</b> · ×<code>{int(doc.get('quantity', 0))}</code>"
        )
    lines += ["", "💸 <code>/sell ID or Name [quantity]</code>", "🎁 Reply to a user: <code>/gift ID or Name [quantity]</code>"]
    await message.reply("\n".join(lines), parse_mode=ParseMode.HTML)


@app.on_message(filters.command("gift", prefixes=P))
async def market_gift(_, message):
    target = message.reply_to_message.from_user if message.reply_to_message else None
    if not target:
        return await message.reply("Reply to the receiver's message with /gift ID or Name [quantity].")
    if not message.from_user or target.is_bot or target.id == message.from_user.id:
        return await message.reply("❌ Invalid receiver.")
    
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2:
        return await message.reply("Usage: <code>/gift ID or Name [quantity]</code>", parse_mode=ParseMode.HTML)
    
    # FIX: Use robust parser
    item, quantity = await parse_item_and_quantity(args[1])
    
    if not item:
        return await message.reply("❌ Item not found.")
    if not is_gift_enabled(item):
        return await message.reply("❌ This item is not gift-enabled.")
    await ensure_user(message)
    await direct_gift(message, target, item, quantity)


@app.on_message(filters.command("sell", prefixes=P))
async def market_sell(_, message):
    if not message.from_user or db is None:
        return
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2:
        return await message.reply("Usage: <code>/sell ID or Name [quantity]</code>", parse_mode=ParseMode.HTML)
    
    # FIX: Use robust parser
    item, quantity = await parse_item_and_quantity(args[1], enabled=False)
    
    if not item:
        return await message.reply("❌ Item not found.")
    if quantity < 1:
        return await message.reply("❌ Quantity must be at least 1.")
        
    inventory = inv_col()
    if inventory is None:
        return await message.reply("❌ Inventory database unavailable.")
        
    condition = {"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$gte": quantity}}
    result = await inventory.update_one(condition, {"$inc": {"quantity": -quantity}})
    if result.modified_count != 1:
        return await message.reply("❌ You do not have that many of this item.")
        
    await inventory.delete_one({"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$lte": 0}})
    
    gross = int(item.get("price", 0)) * quantity
    # FIX: Integer math for refund
    refund = (gross * 80) // 100
    tax = gross - refund
    
    await users().update_one({"_id": message.from_user.id}, {"$inc": {"coins": refund}}, upsert=True)
    await users().update_one({"_id": ELARA_BOT_ID}, {"$inc": {"coins": tax}}, upsert=True)
    await message.reply(
        f"💸 <b>ITEM SOLD</b>\n📦 {esc(item.get('name'))} ×{quantity}\n💰 Refund (80%): <code>+{refund:,}</code>\n🏛️ Marketplace tax (20%): <code>{tax:,}</code>",
        parse_mode=ParseMode.HTML,
    )


@app.on_message(filters.command("additem", prefixes=P))
async def market_additem(_, message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    args = (message.text or "").split(maxsplit=4)
    if len(args) < 5:
        return await message.reply(
            "Usage: <code>/additem ID PRICE STOCK NAME [gift]</code>\nReply to a GIF, photo or video to attach it. Add <code>gift</code> at the end to enable gifting.",
            parse_mode=ParseMode.HTML,
        )
    try:
        price, stock = int(args[2]), int(args[3])
    except ValueError:
        return await message.reply("❌ Price and stock must be numbers.")
    if price <= 0 or stock < -1:
        return await message.reply("❌ Price must be positive; stock must be -1 (unlimited) or 0+.")
        
    item_id, name = args[1], args[4].strip()
    gift = False
    
    # FIX: Only strip "gift" if it's the exact last word
    parts = name.rsplit(maxsplit=1)
    if len(parts) == 2 and parts[1].casefold() == "gift":
        name = parts[0].strip()
        gift = True
    elif len(parts) == 1 and parts[0].casefold() == "gift":
        # Handles case where name is just "gift"
        return await message.reply("❌ Item name is required.")
        
    if not name:
        return await message.reply("❌ Item name is required.")

    media = message.reply_to_message
    file_id = media_type = None
    if media:
        if media.animation:
            file_id, media_type = media.animation.file_id, "animation"
        elif media.photo:
            file_id, media_type = media.photo.file_id, "photo"
        elif media.video:
            file_id, media_type = media.video.file_id, "video"

    collection = shop_col()
    now = NOW()
    
    # FIX: Preserve old media if no new media is provided
    set_data = {
        "item_id": item_id, "name": name, "price": price, "stock": stock,
        "gift": gift, "gift_enabled": gift, "enabled": True,
        "updated_at": now,
    }
    if file_id:
        set_data["media_file_id"] = file_id
        set_data["media_type"] = media_type
        
    await collection.update_one(
        {"item_id": item_id},
        {"$set": set_data, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    await message.reply(
        f"✅ <b>ITEM ADDED</b>\n🆔 <code>{esc(item_id)}</code>\n📦 {esc(name)}\n💰 {price:,} coins\n📊 Stock: {'∞' if stock == -1 else stock}\n🎁 Gift: {'Enabled' if gift else 'Disabled'}",
        parse_mode=ParseMode.HTML,
    )


@app.on_message(filters.command("shopstock", prefixes=P))
async def market_stock(_, message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    if len(message.command or []) != 3:
        return await message.reply("Usage: /shopstock ID STOCK")
    try:
        stock = int(message.command[2])
    except ValueError:
        return await message.reply("Stock must be a number.")
    # FIX: Validate stock bounds
    if stock < -1:
        return await message.reply("❌ Stock must be -1 (unlimited) or 0+.")
        
    result = await shop_col().update_one({"item_id": message.command[1]}, {"$set": {"stock": stock}})
    await message.reply("✅ Stock updated." if result.matched_count else "❌ Item not found.")


@app.on_message(filters.command("shopmedia", prefixes=P))
async def market_media(_, message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    if len(message.command or []) != 2 or not message.reply_to_message:
        return await message.reply("Reply to a GIF, photo or video with /shopmedia ID")
    media = message.reply_to_message
    file_id = media_type = None
    if media.animation:
        file_id, media_type = media.animation.file_id, "animation"
    elif media.photo:
        file_id, media_type = media.photo.file_id, "photo"
    elif media.video:
        file_id, media_type = media.video.file_id, "video"
    if not file_id:
        return await message.reply("Unsupported media type.")
    result = await shop_col().update_one(
        {"item_id": message.command[1]},
        {"$set": {"media_file_id": file_id, "media_type": media_type}},
    )
    await message.reply("✅ Media attached." if result.matched_count else "❌ Item not found.")

print("[MARKETPLACE] handlers.shop registered", flush=True)
