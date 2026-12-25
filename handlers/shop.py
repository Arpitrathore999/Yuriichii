# --------------------------------------------------------------------------------
#  handlers/shop.py - Elara Store & Inventory
#
#    /shop                          store banner + table (ID, Name, Price, Stock)
#    /buy <id or name> [qty]        buy (qty defaults to 1)
#    /gift <id or name>             reply to / tag someone. From your inventory first,
#                                   otherwise bought from the shop and gifted
#    /inv                           your items (reply to see someone else's)
#    /sell <id or name> [qty]       80% back to you, 20% tax to Elara
#    /additem <id> <price> <stock> <name>    owner. stock -1 = unlimited.
#                                   Reply to a GIF to use it as the gift GIF
#    /update <id> <price|stock|name|gif> <value>   owner. For gif, reply to a GIF
#    /removeitem <id or name>       owner. Also removes it from every inventory
#
#  Emoji in item names are ignored: "🌹 Rose" is found by "rose".
# --------------------------------------------------------------------------------
import asyncio
import json
import unicodedata
from html import escape
from urllib.request import Request, urlopen

from pyrogram import filters
from pyrogram.enums import MessageEntityType, ParseMode

import config
from core.bot import app
from database.mongo import db

PREFIXES = ["/", "!", "."]
OWNER_ID = int(getattr(config, "OWNER_ID", 0) or 0)
BOT_TOKEN = getattr(config, "BOT_TOKEN", "")
ELARA_BOT_ID = 8899359004
SHOP_IMAGE = "https://ik.imagekit.io/klirlaxnf/58166_processed.jpg"
TITLE = "Eʟᴀʀᴀ Sᴛᴏʀᴇ ♡"


# ─── lookups ──────────────────────────────────────────────────────────────────
def norm(name) -> str:
    """'🌹 Red Rose' -> 'redrose' : only letters and digits count."""
    text = unicodedata.normalize("NFKC", str(name or ""))
    return "".join(ch for ch in text
                   if unicodedata.category(ch)[0] in "LMN" and not "\ufe00" <= ch <= "\ufe0f").casefold()


def match(docs, query):
    """Find by item ID first, then by name."""
    q = str(query).strip()
    for d in docs:
        if str(d.get("item_id", "")).casefold() == q.casefold():
            return d
    key = norm(q)
    return next((d for d in docs if key and norm(d.get("name")) == key), None)


async def shop_items():
    return await db["economy_shop"].find({"enabled": True}).to_list(length=100)


async def inventory(uid):
    return await db["economy_inventory"].find({"user_id": int(uid), "quantity": {"$gt": 0}}).to_list(length=200)


def owned(inv, query, item):
    """The inventory row the user means (also works for items no longer in the shop)."""
    if item:
        return next((r for r in inv if norm(r.get("name")) == norm(item.get("name"))), None)
    return match(inv, query)


def sort_key(item):
    i = str(item.get("item_id", ""))
    return (0, int(i), "") if i.isdigit() else (1, 0, i)


# ─── money & stock (every step is atomic) ─────────────────────────────────────
async def pay(uid, amount) -> bool:
    if amount <= 0:
        return True
    res = await db["users"].update_one({"_id": int(uid), "coins": {"$gte": amount}}, {"$inc": {"coins": -amount}})
    return res.modified_count == 1


async def credit(uid, amount):
    if amount > 0:
        await db["users"].update_one({"_id": int(uid)}, {"$inc": {"coins": amount}}, upsert=True)


async def buy_from_shop(uid, item, qty):
    """Take stock and money. Returns (ok, reason, cost)."""
    cost = int(item.get("price", 0)) * qty
    limited = int(item.get("stock", -1)) >= 0
    if limited:
        res = await db["economy_shop"].update_one({"_id": item["_id"], "stock": {"$gte": qty}},
                                                  {"$inc": {"stock": -qty}})
        if res.modified_count != 1:
            return False, "stock", cost
    if not await pay(uid, cost):
        if limited:
            await db["economy_shop"].update_one({"_id": item["_id"]}, {"$inc": {"stock": qty}})
        return False, "money", cost
    return True, "", cost


async def give(uid, item_id, name, qty):
    await db["economy_inventory"].update_one(
        {"user_id": int(uid), "item_id": item_id, "name": name}, {"$inc": {"quantity": qty}}, upsert=True)


async def take(row, qty) -> bool:
    res = await db["economy_inventory"].update_one(
        {"_id": row["_id"], "quantity": {"$gte": qty}}, {"$inc": {"quantity": -qty}})
    if res.modified_count != 1:
        return False
    await db["economy_inventory"].delete_one({"_id": row["_id"], "quantity": {"$lte": 0}})
    return True


# ─── helpers ──────────────────────────────────────────────────────────────────
def mention(user):
    return f'<a href="tg://user?id={int(user.id)}">{escape(user.first_name or "User")}</a>'


async def say(message, text):
    return await message.reply(text, parse_mode=ParseMode.HTML)


def split_qty(args):
    """['red', 'rose', '3'] -> ('red rose', 3). A single number is an item ID."""
    if len(args) > 1 and args[-1].isdigit():
        return " ".join(args[:-1]), int(args[-1])
    return " ".join(args), 1


# ─── /shop ────────────────────────────────────────────────────────────────────
def shop_html(items):
    rows = "".join(
        f"<tr><td>{escape(str(i.get('item_id', '')))}</td><td>{escape(str(i.get('name', '')))}</td>"
        f"<td>${int(i.get('price', 0)):,}</td>"
        f"<td>{'∞' if int(i.get('stock', -1)) < 0 else int(i.get('stock', 0))}</td></tr>" for i in items)
    return (f"<h2>🛍️ {TITLE}</h2>"
            f'<img src="{SHOP_IMAGE}"/>'
            f"<blockquote>📊 <b>{len(items)}</b> Available item(s)</blockquote>"
            f"<table bordered striped><tr><th>ID</th><th>Name</th><th>Price</th><th>Stock</th></tr>{rows}</table>"
            "<blockquote>💡 Use <code>/buy &lt;id or name&gt; &lt;quantity&gt;</code> to purchase.</blockquote>")


async def send_rich(message, html) -> bool:
    """Bot API sendRichMessage: the only way to show a real table."""
    if not BOT_TOKEN:
        return False
    # no reply_parameters: the quoted "/shop" box would push the store heading down
    payload = {"chat_id": message.chat.id, "rich_message": {"html": html}}
    if getattr(message, "is_topic_message", False) and getattr(message, "message_thread_id", None):
        payload["message_thread_id"] = message.message_thread_id   # stay in the same topic
    req = Request(f"https://api.telegram.org/bot{BOT_TOKEN}/sendRichMessage",
                  data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})

    def post():
        with urlopen(req, timeout=20) as r:
            return json.loads(r.read())
    try:
        return bool((await asyncio.to_thread(post)).get("ok"))
    except Exception as e:
        detail = e.read().decode(errors="ignore")[:200] if hasattr(e, "read") else e
        print(f"[SHOP rich] {detail}", flush=True)
        return False


@app.on_message(filters.command(["shop", "store", "items"], prefixes=PREFIXES))
async def cmd_shop(_, message):
    items = sorted(await shop_items(), key=sort_key)
    if not items:
        return await say(message, f"🛍️ <b>{TITLE}</b>\n\nThe shop is currently empty.")
    if await send_rich(message, shop_html(items)):
        return
    lines = "\n".join(
        f"<code>{escape(str(i.get('item_id')))}</code> • <b>{escape(str(i.get('name')))}</b> — ${int(i.get('price', 0)):,}"
        f" · Stock: {'∞' if int(i.get('stock', -1)) < 0 else i.get('stock')}" for i in items)
    text = f"🛍️ <b>{TITLE}</b>\n\n{lines}\n\n💡 <code>/buy &lt;id or name&gt; &lt;quantity&gt;</code>"
    try:
        if len(text) > 1000:
            raise ValueError("too long for a caption")
        await message.reply_photo(SHOP_IMAGE, caption=text, parse_mode=ParseMode.HTML)
    except Exception:
        await say(message, text[:4000])


# ─── /buy ─────────────────────────────────────────────────────────────────────
@app.on_message(filters.command("buy", prefixes=PREFIXES))
async def cmd_buy(_, message):
    args = message.command[1:]
    if not args or not message.from_user:
        return await say(message, "⚠️ <b>Usage:</b> <code>/buy &lt;id or name&gt; [quantity]</code>")
    items = await shop_items()
    item, qty = match(items, " ".join(args)), 1         # a name may itself end in a number
    if not item:
        query, qty = split_qty(args)
        item = match(items, query)
    if not item:
        return await say(message, "❌ Item not found. Check <code>/shop</code>.")
    if not 1 <= qty <= 1000:
        return await say(message, "⚠️ Quantity must be between 1 and 1000.")
    ok, reason, cost = await buy_from_shop(message.from_user.id, item, qty)
    if not ok:
        if reason == "stock":
            return await say(message, f"❌ Not enough stock. Left: <b>{max(0, int(item.get('stock', 0)))}</b>")
        return await say(message, f"❌ Insufficient balance. You need <code>${cost:,}</code>.")
    await give(message.from_user.id, item["item_id"], item["name"], qty)
    await say(message, "<blockquote>✅ <b>Successfully Purchased!</b>\n\n"
                       f"📦 <b>Item:</b> {escape(item['name'])}\n"
                       f"🔢 <b>Quantity:</b> {qty}\n"
                       f"💸 <b>Paid:</b> <code>${cost:,}</code></blockquote>")


# ─── /gift ────────────────────────────────────────────────────────────────────
async def gift_target(message):
    """The replied user, or a tagged one. Returns (user, words naming the item)."""
    words = message.command[1:]
    reply = message.reply_to_message
    tagged = None
    for ent in message.entities or []:
        if ent.type == MessageEntityType.TEXT_MENTION and ent.user:
            tagged = ent.user
            units = message.text.encode("utf-16-le")           # Telegram offsets are UTF-16
            label = units[ent.offset * 2:(ent.offset + ent.length) * 2].decode("utf-16-le")
            words = " ".join(words).replace(label, "").split()
            break
    if not tagged:
        at = next((w for w in words if w.startswith("@") and len(w) > 1), None)
        if at:
            words = [w for w in words if w != at]
            try:
                tagged = await app.get_users(at[1:])
            except Exception:
                return None, words
    if not tagged and reply and reply.from_user:
        # in forum topics every message "replies" to the topic header
        if not (getattr(message, "is_topic_message", False) and getattr(reply, "forum_topic_created", None)):
            tagged = reply.from_user
    return tagged, words


async def send_gift_notice(message, text, media):
    if media:
        send = {"animation": message.reply_animation, "photo": message.reply_photo,
                "video": message.reply_video, "sticker": message.reply_sticker}.get(media.get("type"))
        try:
            if media["type"] == "sticker":
                await send(media["file_id"])
            else:
                return await send(media["file_id"], caption=text, parse_mode=ParseMode.HTML)
        except Exception as e:
            print(f"[SHOP gift media] {type(e).__name__}: {e}", flush=True)
    await say(message, text)


@app.on_message(filters.command("gift", prefixes=PREFIXES))
async def cmd_gift(_, message):
    sender = message.from_user
    if not sender:
        return
    target, words = await gift_target(message)
    if not target or not words:
        return await say(message, "⚠️ <b>Usage:</b> reply to a user with <code>/gift &lt;id or name&gt;</code>\n"
                                  "or <code>/gift &lt;id or name&gt; @username</code>")
    if target.is_bot or target.id == sender.id:
        return await say(message, "❌ Invalid target.")

    query = " ".join(words)
    items = await shop_items()
    item = match(items, query)
    row = owned(await inventory(sender.id), query, item)
    if not item and not row:
        return await say(message, "❌ Item not found. Check <code>/shop</code> or <code>/inv</code>.")

    deducted = ""
    if row and await take(row, 1):
        item_id, name = row["item_id"], row["name"]
    elif item:
        ok, reason, cost = await buy_from_shop(sender.id, item, 1)
        if not ok:
            if reason == "stock":
                return await say(message, "❌ This item is out of stock!")
            return await say(message, "❌ You don't have it in inventory, and your balance is too low "
                                      f"to buy it (<code>${cost:,}</code>).")
        item_id, name = item["item_id"], item["name"]
        deducted = f"\nDᴇᴅᴜᴄᴛᴇᴅ : -${cost:,}"
    else:
        return await say(message, "❌ You don't have this item.")

    await give(target.id, item_id, name, 1)
    text = f"{mention(sender)} Gɪꜰᴛᴇᴅ <b>{escape(name)}</b> Tᴏ {mention(target)} 🥰{deducted}"
    catalogue = match(items, name)
    await send_gift_notice(message, text, (catalogue or {}).get("media"))


# ─── /inv ─────────────────────────────────────────────────────────────────────
@app.on_message(filters.command(["inv", "inventory"], prefixes=PREFIXES))
async def cmd_inv(_, message):
    reply = message.reply_to_message
    target = (reply.from_user if reply else None) or message.from_user
    if not target:
        return
    rows = await inventory(target.id)
    who = escape(target.first_name or "User")
    if not rows:
        return await say(message, f"🎒 <b>{who}'s Inventory</b>\n\n❌ Inventory is empty.\n"
                                  "🛒 Use <code>/shop</code> to buy items!")
    lines = "\n".join(f"📦 <b>{escape(r.get('name', 'Unknown'))}</b> × <code>{r.get('quantity', 1)}</code>"
                      for r in sorted(rows, key=sort_key))
    await say(message, f"🎒 <b>{who}'s Inventory</b>\n\n<blockquote>{lines[:3500]}</blockquote>\n"
                       "💡 Reply to someone with <code>/gift &lt;name&gt;</code> to gift them.")


# ─── /sell ────────────────────────────────────────────────────────────────────
@app.on_message(filters.command("sell", prefixes=PREFIXES))
async def cmd_sell(_, message):
    args = message.command[1:]
    if not args or not message.from_user:
        return await say(message, "⚠️ <b>Usage:</b> <code>/sell &lt;id or name&gt; [quantity]</code>")
    items, inv = await shop_items(), await inventory(message.from_user.id)
    query, qty = " ".join(args), 1
    if not match(items, query) and not match(inv, query):
        query, qty = split_qty(args)
    item = match(items, query)
    row = owned(inv, query, item)
    if not row:
        return await say(message, "❌ You don't own this item.")
    item = item or match(items, row.get("name"))
    if not item:
        return await say(message, "❌ This item is no longer in the shop, so it can't be sold.")
    if qty < 1 or not await take(row, qty):
        return await say(message, f"❌ You only have <b>{row.get('quantity', 0)}</b>.")
    total = int(item.get("price", 0)) * qty
    refund = total * 80 // 100
    await credit(message.from_user.id, refund)
    await credit(ELARA_BOT_ID, total - refund)
    await say(message, "<blockquote>💸 <b>Item Sold!</b>\n\n"
                       f"📦 <b>Item:</b> {escape(row['name'])} × {qty}\n"
                       f"💰 <b>Original Price:</b> <code>${total:,}</code>\n"
                       f"💵 <b>Refund (80%):</b> <code>+${refund:,}</code>\n"
                       f"🏦 <b>Tax (20%):</b> <code>${total - refund:,}</code></blockquote>")


# ─── owner ────────────────────────────────────────────────────────────────────
def replied_media(message):
    reply = message.reply_to_message
    if reply:
        for kind in ("animation", "video", "photo", "sticker"):
            obj = getattr(reply, kind, None)
            if obj:
                return {"type": kind, "file_id": obj.file_id}
    return None


@app.on_message(filters.command("additem", prefixes=PREFIXES))
async def cmd_additem(_, message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    usage = ("⚠️ <b>Usage:</b> <code>/additem &lt;id&gt; &lt;price&gt; &lt;stock&gt; &lt;name&gt;</code>\n"
             "<i>Example: /additem 1 5000 -1 🌹 Rose</i>\n"
             "Stock -1 = unlimited. Reply to a GIF to set the gift GIF.")
    args = message.command[1:]
    if len(args) < 4:
        return await say(message, usage)
    try:
        item_id, price, stock = args[0], int(args[1]), int(args[2])
    except ValueError:
        return await say(message, usage)
    name = " ".join(args[3:])
    if price < 0 or not norm(name):
        return await say(message, "❌ Price can't be negative, and the name needs letters or numbers.")
    if any(norm(i.get("name")) == norm(name) and i.get("item_id") != item_id for i in await shop_items()):
        return await say(message, "❌ Another item already has this name.")
    data = {"item_id": item_id, "price": price, "stock": stock, "name": name, "enabled": True}
    media = replied_media(message)
    if media:
        data["media"] = media
    await db["economy_shop"].update_one({"item_id": item_id}, {"$set": data}, upsert=True)
    await say(message, f"✅ Added <b>{escape(name)}</b> (ID <code>{escape(item_id)}</code>) for ${price:,} "
                       f"(Stock: {'∞' if stock < 0 else stock})" + (" with gift media 🎬" if media else ""))


async def inventory_rows(item):
    """_id of every user's inventory row for this shop item."""
    rows = await db["economy_inventory"].find({}).to_list(length=None)
    key = norm(item.get("name"))
    return [r["_id"] for r in rows if r.get("item_id") == item.get("item_id") or norm(r.get("name")) == key]


@app.on_message(filters.command(["update", "updateitem", "updateitme"], prefixes=PREFIXES))
async def cmd_update(_, message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    usage = ("⚠️ <b>Usage:</b>\n<code>/update &lt;id&gt; price 700</code>\n<code>/update &lt;id&gt; stock 20</code> (-1 = unlimited)\n"
             "<code>/update &lt;id&gt; name 🌹 Red Rose</code>\nReply to a GIF: <code>/update &lt;id&gt; gif</code>\n"
             "<code>/update &lt;id&gt; gif off</code>")
    args = message.command[1:]
    if len(args) < 2:
        return await say(message, usage)
    item_id, field, value = args[0], args[1].lower(), " ".join(args[2:]).strip()
    items = await shop_items()
    item = next((i for i in items if str(i.get("item_id")).casefold() == item_id.casefold()), None)
    if not item:
        return await say(message, "❌ No item with this ID. Check <code>/shop</code>.")

    change, shown = {}, ""
    if field in ("price", "stock"):
        try:
            number = int(value.replace(",", "").lstrip("$"))
        except ValueError:
            return await say(message, usage)
        if field == "price" and number < 0:
            return await say(message, "❌ Price can't be negative.")
        change = {field: number}
        shown = f"${number:,}" if field == "price" else ("∞" if number < 0 else str(number))
    elif field == "name":
        if not norm(value):
            return await say(message, "❌ The name needs letters or numbers.")
        if any(norm(i.get("name")) == norm(value) and i["_id"] != item["_id"] for i in items):
            return await say(message, "❌ Another item already has this name.")
        # users who own it must see the new name too
        ids = await inventory_rows(item)
        await db["economy_inventory"].update_many({"_id": {"$in": ids}}, {"$set": {"name": value}})
        change, shown = {"name": value}, escape(value)
    elif field == "gif":
        media = replied_media(message)
        if value.lower() == "off":
            change, shown = {"media": None}, "removed"
        elif media:
            change, shown = {"media": media}, "new GIF saved 🎬"
        else:
            return await say(message, "❌ Reply to a GIF with <code>/update &lt;id&gt; gif</code>.")
    else:
        return await say(message, usage)

    await db["economy_shop"].update_one({"_id": item["_id"]}, {"$set": change})
    await say(message, "<blockquote>✏️ <b>Item Updated!</b>\n\n"
                       f"📦 <b>Item:</b> {escape(change.get('name') or item.get('name', ''))}\n"
                       f"🔧 <b>{field.title()}:</b> {shown}</blockquote>")


@app.on_message(filters.command("removeitem", prefixes=PREFIXES))
async def cmd_removeitem(_, message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    if len(message.command) < 2:
        return await say(message, "⚠️ <b>Usage:</b> <code>/removeitem &lt;id or name&gt;</code>")
    item = match(await shop_items(), " ".join(message.command[1:]))
    if not item:
        return await say(message, "❌ Item not found.")
    await db["economy_shop"].delete_one({"_id": item["_id"]})
    removed = await db["economy_inventory"].delete_many({"_id": {"$in": await inventory_rows(item)}})
    await say(message, "<blockquote>🗑️ <b>Item Removed!</b>\n\n"
                       f"📦 <b>Item:</b> {escape(item.get('name', ''))}\n"
                       f"🆔 <b>ID:</b> <code>{escape(str(item.get('item_id')))}</code>\n"
                       f"🎒 <b>Removed from:</b> {removed.deleted_count} inventory(s)</blockquote>")
