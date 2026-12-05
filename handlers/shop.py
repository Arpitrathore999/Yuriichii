"""Elara Marketplace: shop, purchases, gifts, inventory and 80/20 resale."""
from datetime import datetime, timezone
from pathlib import Path
from html import escape

from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from core.bot import app
from core.economy import ELARA_BOT_ID
from database.mongo import db, economy_shop, users

P = ["/", ".", "!"]
OWNER_ID = int(getattr(__import__("config"), "OWNER_ID", 0) or 0)
BANNER = Path(__file__).resolve().parent.parent / "assets" / "elara_marketplace.png"
NOW = lambda: datetime.now(timezone.utc)


def esc(v): return escape(str(v if v is not None else ""))
def mention(u): return f'<a href="tg://user?id={int(u.id)}">{esc(u.first_name or u.username or u.id)}</a>'
def shop_col(): return economy_shop()
def inv_col(): return db["economy_inventory"] if db is not None else None

async def ensure_user(message):
    if message.from_user:
        from core.database import ensure_user as ensure
        await ensure(message.from_user)

async def get_item(query, enabled=True):
    col = shop_col()
    if col is None: return None
    q = str(query).strip()
    filt = {"enabled": True} if enabled else {}
    item = await col.find_one({**filt, "item_id": q})
    if item: return item
    # Case-insensitive exact name, then partial name.
    items = await col.find(filt).to_list(length=500)
    low = q.casefold()
    for it in items:
        if str(it.get("name", "")).casefold() == low: return it
    matches = [it for it in items if low and low in str(it.get("name", "")).casefold()]
    return matches[0] if len(matches) == 1 else None

async def add_inventory(user_id, item, qty):
    await inv_col().update_one(
        {"user_id": int(user_id), "item_id": str(item["item_id"])},
        {"$inc": {"quantity": int(qty)}, "$set": {"name": item.get("name", item["item_id"]), "updated_at": NOW()}},
        upsert=True,
    )

async def charge_buyer(user_id, total):
    col = users()
    if col is None: return False
    result = await col.update_one(
        {"_id": int(user_id), "coins": {"$gte": int(total)}},
        {"$inc": {"coins": -int(total)}, "$set": {"updated_at": NOW()}},
    )
    return result.modified_count == 1

async def buy_item(user_id, item, qty):
    qty = int(qty); price = int(item.get("price", 0)); stock = int(item.get("stock", -1))
    if qty < 1 or qty > 100: return False, "Quantity 1 se 100 ke beech honi chahiye."
    if price <= 0: return False, "Item price invalid hai."
    if stock == 0 or (stock >= 0 and stock < qty): return False, "Itna stock available nahi hai."
    col = shop_col()
    if stock >= 0:
        res = await col.update_one({"item_id": item["item_id"], "enabled": True, "stock": {"$gte": qty}}, {"$inc": {"stock": -qty}})
        if res.modified_count != 1: return False, "Stock abhi khatam ho gaya."
    total = price * qty
    if not await charge_buyer(user_id, total):
        if stock >= 0: await col.update_one({"item_id": item["item_id"]}, {"$inc": {"stock": qty}})
        return False, "Coins kam hain ya user account nahi mila."
    await add_inventory(user_id, item, qty)
    await users().update_one({"_id": ELARA_BOT_ID}, {"$inc": {"coins": total}}, upsert=True)
    return True, total

async def send_gift_media(message, item, caption):
    fid, typ = item.get("media_file_id"), item.get("media_type")
    try:
        if fid and typ == "animation": await message.reply_animation(fid, caption=caption, parse_mode=ParseMode.HTML); return
        if fid and typ == "photo": await message.reply_photo(fid, caption=caption, parse_mode=ParseMode.HTML); return
        if fid and typ == "video": await message.reply_video(fid, caption=caption, parse_mode=ParseMode.HTML); return
    except Exception as e:
        print(f"[market-gift-media] {type(e).__name__}: {e}", flush=True)
    await message.reply(caption, parse_mode=ParseMode.HTML)

async def direct_gift(message, target, item, qty=1):
    inv = inv_col()
    owned = await inv.find_one({"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$gte": int(qty)}})
    deducted = None
    if owned:
        moved = await inv.update_one(
            {"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$gte": int(qty)}},
            {"$inc": {"quantity": -int(qty)}}
        )
        if moved.modified_count != 1:
            return await message.reply("❌ Inventory quantity changed; please try again.")
        await inv.delete_one({"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$lte": 0}})
        await inv.update_one(
            {"user_id": target.id, "item_id": item["item_id"]},
            {"$inc": {"quantity": int(qty)}, "$set": {"name": item.get("name", item["item_id"]), "updated_at": NOW()}},
            upsert=True,
        )
    else:
        ok, result = await buy_item(message.from_user.id, item, qty)
        if not ok: return await message.reply(f"❌ {esc(result)}")
        deducted = int(result)
        # Purchased units are transferred to the recipient, not retained by sender.
        await inv.update_one(
            {"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$gte": int(qty)}},
            {"$inc": {"quantity": -int(qty)}}
        )
        await inv.delete_one({"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$lte": 0}})
        await inv.update_one(
            {"user_id": target.id, "item_id": item["item_id"]},
            {"$inc": {"quantity": int(qty)}, "$set": {"name": item.get("name", item["item_id"]), "updated_at": NOW()}},
            upsert=True,
        )
    sender = esc(message.from_user.first_name or "User")
    caption = f"{sender} Gɪꜰᴛᴇᴅ {esc(item.get('name', item['item_id']))} Tᴏ {mention(target)} 🥰"
    if deducted is not None:
        caption += f"\nDᴇᴅᴜᴄᴛᴇᴅ : -{deducted:,}"
    await send_gift_media(message, item, caption)

@app.on_message(filters.command("shop", prefixes=P))
async def market_shop(_, message):
    col = shop_col()
    if col is None: return await message.reply("❌ Marketplace database unavailable.")
    items = await col.find({"enabled": True}).sort("item_id", 1).to_list(length=100)
    if not items: return await message.reply("🛍️ <b>ELARA MARKETPLACE</b>\n\nAbhi shop mein koi item nahi hai.", parse_mode=ParseMode.HTML)
    lines = ["🛍️ <b>ELARA MARKETPLACE</b>", f"📊 <b>{len(items)} item(s)</b> · Page 1/1", ""]
    keys = []
    for it in items:
        stock = int(it.get("stock", -1)); stock_s = "∞" if stock < 0 else str(stock)
        iid = str(it.get("item_id", ""))
        lines.append(f"🆔 <code>{esc(iid)}</code>  |  <b>{esc(it.get('name', iid))}</b>\n💰 <code>{int(it.get('price', 0)):,}</code> coins  ·  📦 <code>{stock_s}</code>")
        keys.append([InlineKeyboardButton(f"🛒 Buy {iid}", callback_data=f"marketbuy:{iid}")])
    lines += ["", "💡 <code>/buy ID or Name quantity</code>", "🎁 Gift: reply to a user with <code>/gift ID or Name</code>"]
    markup = InlineKeyboardMarkup(keys[:50]) if keys else None
    try:
        if BANNER.exists(): return await message.reply_photo(str(BANNER), caption="\n\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=markup)
    except Exception as e: print(f"[market-banner] {e}", flush=True)
    await message.reply("\n\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=markup)

@app.on_callback_query(filters.regex(r"^marketbuy:"))
async def market_buy_button(_, query):
    if not query.from_user: return await query.answer("User unavailable", show_alert=True)
    iid = query.data.split(":", 1)[1]
    try:
        from core.database import ensure_user as ensure
        await ensure(query.from_user)
    except Exception as e:
        print(f"[market-ensure-user] {type(e).__name__}: {e}", flush=True)
    item = await get_item(iid)
    if not item: return await query.answer("Item nahi mila.", show_alert=True)
    ok, result = await buy_item(query.from_user.id, item, 1)
    if not ok: return await query.answer(str(result), show_alert=True)
    await query.answer("Purchased successfully! 🛍️")
    try: await query.message.reply(f"✅ <b>Purchase successful!</b>\n{esc(item.get('name'))} ×1\n💰 Paid: <code>{result:,}</code> coins", parse_mode=ParseMode.HTML)
    except Exception: pass

@app.on_message(filters.command("buy", prefixes=P))
async def market_buy(_, message):
    if not message.from_user: return
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2: return await message.reply("Usage: <code>/buy ID or Name quantity</code>", parse_mode=ParseMode.HTML)
    bits = args[1].rsplit(maxsplit=1); qty = 1; name = args[1]
    if len(bits) == 2 and bits[1].isdigit(): name, qty = bits[0], int(bits[1])
    item = await get_item(name)
    if not item: return await message.reply("❌ Item ID/Name nahi mila ya name ambiguous hai.")
    await ensure_user(message)
    ok, result = await buy_item(message.from_user.id, item, qty)
    if not ok: return await message.reply(f"❌ {esc(result)}")
    await message.reply(f"✅ <b>PURCHASE SUCCESSFUL</b>\n📦 {esc(item.get('name'))} ×{qty}\n💰 Paid: <code>{result:,}</code> coins", parse_mode=ParseMode.HTML)

@app.on_message(filters.command(["inventory", "inv", "items"], prefixes=P))
async def market_inventory(_, message):
    if db is None: return await message.reply("❌ Database unavailable.")
    target = message.reply_to_message.from_user if message.reply_to_message and message.reply_to_message.from_user else message.from_user
    if not target: return
    docs = await inv_col().find({"user_id": target.id, "quantity": {"$gt": 0}}).sort("name", 1).to_list(length=200)
    if not docs: return await message.reply(f"🎒 <b>{esc(target.first_name or 'User')}'s Inventory</b>\n\nEmpty inventory. Use /shop to browse.", parse_mode=ParseMode.HTML)
    lines = [f"🎒 <b>{esc(target.first_name or 'User')}'s INVENTORY</b>", ""]
    for d in docs:
        lines.append(f"🆔 <code>{esc(d.get('item_id'))}</code>  ·  <b>{esc(d.get('name', d.get('item_id')))}</b>  ×<code>{int(d.get('quantity', 0))}</code>")
    lines += ["", "💸 <code>/sell ID or Name quantity</code>", "🎁 Reply to a user: <code>/gift ID or Name quantity</code>"]
    await message.reply("\n".join(lines), parse_mode=ParseMode.HTML)

@app.on_message(filters.command("gift", prefixes=P))
async def market_gift(_, message):
    target = message.reply_to_message.from_user if message.reply_to_message else None
    if not target: return await message.reply("Gift dene ke liye receiver ke message par reply karke /gift ID or Name bhejo.")
    if not message.from_user or target.is_bot or target.id == message.from_user.id: return await message.reply("❌ Invalid receiver.")
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2: return await message.reply("Usage: <code>/gift ID or Name</code> (quantity optional)", parse_mode=ParseMode.HTML)
    bits = args[1].rsplit(maxsplit=1); qty = 1; query = args[1]
    if len(bits) == 2 and bits[1].isdigit(): query, qty = bits[0], int(bits[1])
    item = await get_item(query)
    if not item or not item.get("gift", False): return await message.reply("❌ Ye item gift-enabled nahi hai.")
    await ensure_user(message)
    await direct_gift(message, target, item, qty)

@app.on_message(filters.command("sell", prefixes=P))
async def market_sell(_, message):
    if not message.from_user or db is None: return
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2: return await message.reply("Usage: <code>/sell ID or Name quantity</code>", parse_mode=ParseMode.HTML)
    bits = args[1].rsplit(maxsplit=1); qty = 1; query = args[1]
    if len(bits) == 2 and bits[1].isdigit(): query, qty = bits[0], int(bits[1])
    if qty < 1: return await message.reply("❌ Quantity 1 ya usse zyada honi chahiye.")
    item = await get_item(query, enabled=False)
    if not item: return await message.reply("❌ Item nahi mila.")
    inv = inv_col(); filt = {"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$gte": qty}}
    res = await inv.update_one(filt, {"$inc": {"quantity": -qty}})
    if res.modified_count != 1: return await message.reply("❌ Inventory mein itni quantity nahi hai.")
    await inv.delete_one({"user_id": message.from_user.id, "item_id": item["item_id"], "quantity": {"$lte": 0}})
    gross = int(item.get("price", 0)) * qty; refund = int(gross * 0.80); tax = gross - refund
    await users().update_one({"_id": message.from_user.id}, {"$inc": {"coins": refund}}, upsert=True)
    await users().update_one({"_id": ELARA_BOT_ID}, {"$inc": {"coins": tax}}, upsert=True)
    await message.reply(f"💸 <b>ITEM SOLD</b>\n📦 {esc(item.get('name'))} ×{qty}\n💰 Refund (80%): <code>+{refund:,}</code>\n🏛️ Elara tax (20%): <code>{tax:,}</code>", parse_mode=ParseMode.HTML)

@app.on_message(filters.command("additem", prefixes=P))
async def market_additem(_, message):
    if not message.from_user or message.from_user.id != OWNER_ID: return
    args = (message.text or "").split(maxsplit=4)
    if len(args) < 5: return await message.reply("Usage: <code>/additem ID PRICE STOCK NAME [gift]</code>\nReply with a GIF/photo and add <code>gift</code> at the end to allow gifting.", parse_mode=ParseMode.HTML)
    try: price, stock = int(args[2]), int(args[3])
    except ValueError: return await message.reply("❌ Price aur stock number hone chahiye.")
    if price <= 0 or stock < -1: return await message.reply("❌ Price positive rakho; stock -1 (unlimited) ya 0+.")
    item_id, name = args[1], args[4].strip(); gift = False
    if name.lower().endswith(" gift"):
        name = name[:-5].strip(); gift = True
    if not name: return await message.reply("❌ Item name required.")
    media = message.reply_to_message
    fid = typ = None
    if media:
        if media.animation: fid, typ = media.animation.file_id, "animation"
        elif media.photo: fid, typ = media.photo.file_id, "photo"
        elif media.video: fid, typ = media.video.file_id, "video"
    col = shop_col(); now = NOW()
    await col.update_one({"item_id": item_id}, {"$set": {"item_id": item_id, "name": name, "price": price, "stock": stock, "gift": gift, "enabled": True, "media_file_id": fid, "media_type": typ, "updated_at": now}, "$setOnInsert": {"created_at": now}}, upsert=True)
    await message.reply(f"✅ <b>ITEM ADDED</b>\n🆔 <code>{esc(item_id)}</code>\n📦 {esc(name)}\n💰 {price:,} coins\n📊 Stock: {'∞' if stock == -1 else stock}\n🎁 Gift: {'Enabled' if gift else 'Disabled'}", parse_mode=ParseMode.HTML)

# Compatibility aliases for the previous owner controls.
@app.on_message(filters.command("shopstock", prefixes=P))
async def market_stock(_, message):
    if not message.from_user or message.from_user.id != OWNER_ID: return
    if len(message.command or []) != 3: return await message.reply("Usage: /shopstock ID STOCK")
    try: stock = int(message.command[2])
    except ValueError: return await message.reply("Stock must be a number.")
    r = await shop_col().update_one({"item_id": message.command[1]}, {"$set": {"stock": stock}})
    await message.reply("✅ Stock updated." if r.matched_count else "❌ Item not found.")

@app.on_message(filters.command("shopmedia", prefixes=P))
async def market_media(_, message):
    if not message.from_user or message.from_user.id != OWNER_ID: return
    if len(message.command or []) != 2 or not message.reply_to_message: return await message.reply("Reply to a GIF/photo with /shopmedia ID")
    m = message.reply_to_message; fid = typ = None
    if m.animation: fid, typ = m.animation.file_id, "animation"
    elif m.photo: fid, typ = m.photo.file_id, "photo"
    elif m.video: fid, typ = m.video.file_id, "video"
    if not fid: return await message.reply("Unsupported media.")
    r = await shop_col().update_one({"item_id": message.command[1]}, {"$set": {"media_file_id": fid, "media_type": typ}})
    await message.reply("✅ Media attached." if r.matched_count else "❌ Item not found.")
