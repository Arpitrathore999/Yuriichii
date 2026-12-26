"""/premium, /epay, Stars checkout, Mini App payment page and /detail."""
from html import escape
import asyncio, hashlib, hmac, json, os, time
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web
from pyrogram import filters, StopPropagation
from pyrogram.enums import ChatType, ParseMode
from pyrogram.types import (InlineKeyboardButton as Btn, InlineKeyboardMarkup as KB,
                            LabeledPrice, WebAppInfo)

import config
from core import webhub
from core.bot import app
from core.database import ensure_user, get_user
from core.premium import PLANS, activate, is_premium, premium_until
from database.mongo import db

PREFIXES = ["/", ".", "!"]
SUPPORT = os.getenv("PREMIUM_SUPPORT", "@ElaraSupporBot")
_domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "")
WEB_URL = (os.getenv("PREMIUM_WEB_URL") or os.getenv("UNO_WEB_URL")
           or (f"https://{_domain}" if _domain else "")).rstrip("/")

# Put your Terms & Policy page here (or set PREMIUM_TERMS_URL in env)
TERMS_URL = os.getenv("PREMIUM_TERMS_URL", "")

INTRO = (
    "💓 <b>ᴇʟᴀʀᴀ ᴘʀᴇᴍɪᴜᴍ</b>\n\n"
    "<blockquote><b>ᴇᴀʀɴ ᴍᴏʀᴇ, ᴘᴀʏ ʟᴇꜱꜱ ᴛᴀx ᴀɴᴅ ꜱᴛᴀɴᴅ ᴏᴜᴛ.</b></blockquote>\n"
    "<blockquote>⏳ ʙᴜʏɪɴɢ ᴀɢᴀɪɴ ᴇxᴛᴇɴᴅꜱ ʏᴏᴜʀ ᴘʀᴇᴍɪᴜᴍ.\n"
    "⭐ ᴘᴀʏ ᴡɪᴛʜ ᴛᴇʟᴇɢʀᴀᴍ ꜱᴛᴀʀꜱ : /epay\n"
    "🎁 ɢɪꜰᴛ ᴀ ꜰʀɪᴇɴᴅ : <code>/epay their_ID</code>\n"
    "🆔 ᴄʜᴇᴄᴋ ʏᴏᴜʀ ɪᴅ : /id</blockquote>\n"
    f"💬 <b>ꜱᴜᴘᴘᴏʀᴛ :</b> {SUPPORT}"
)
FEATURES = (
    "✨ <b>ᴘʀᴇᴍɪᴜᴍ ꜰᴇᴀᴛᴜʀᴇꜱ</b>\n\n<blockquote>"
    "💓 ᴘʀᴇᴍɪᴜᴍ ʟᴏᴏᴋ + /setemoji\n"
    "🎁 ᴅᴀɪʟʏ ʀᴇᴡᴀʀᴅ : $5000\n"
    "⚔️ ᴋɪʟʟ ʀᴇᴡᴀʀᴅ : $200–400\n"
    "🔢 400 ᴋɪʟʟꜱ ᴀɴᴅ 400 ʀᴏʙꜱ ᴅᴀɪʟʏ\n"
    "🧾 ᴏɴʟʏ 5% ᴛᴀx\n"
    "🛡️ <code>/protect 2d</code>\n"
    "🔎 /check ᴘʀᴏᴛᴇᴄᴛɪᴏɴ ᴛɪᴍᴇ\n"
    "📜 <code>/detail @username</code>\n"
    "🏦 30% ᴡᴀʟʟᴇᴛ ꜱᴀꜰᴇᴛʏ\n"
    "🏆 ᴘʀᴇᴍɪᴜᴍ ʟᴇᴀᴅᴇʀʙᴏᴀʀᴅ ʟᴏᴏᴋ</blockquote>"
)


def _menu(private: bool, gift: int = 0):
    rows = []
    if not private:
        rows.append([Btn("💓 ʙᴜʏ ɪɴ ᴅᴍ", url=f"https://t.me/{config.BOT_USERNAME}")])
    elif WEB_URL:
        rows.append([Btn("💳 ᴘᴀʏ ɴᴏᴡ", web_app=WebAppInfo(url=f"{WEB_URL}/premium?gift={gift}"))])
    if private:
        rows += [[Btn(f"⭐ {p[1].upper()} • {p[2]} ꜱᴛᴀʀꜱ", callback_data=f"prem:buy:{k}:{gift}")]
                 for k, p in PLANS.items()]
    rows.append([Btn("✨ ꜰᴇᴀᴛᴜʀᴇꜱ", callback_data=f"prem:features:{gift}"),
                 Btn("📄 ᴛᴇʀᴍꜱ ᴀɴᴅ ᴘᴏʟɪᴄʏ", url=TERMS_URL) if TERMS_URL else
                 Btn("📄 ᴛᴇʀᴍꜱ ᴀɴᴅ ᴘᴏʟɪᴄʏ", callback_data=f"prem:terms:{gift}")])
    return KB(rows)


async def _status(uid):
    until = premium_until(await get_user(uid))
    return f"\n\n✅ <b>ᴀᴄᴛɪᴠᴇ ᴛɪʟʟ :</b> {until:%d %b %Y}" if until else ""


@app.on_message(filters.command(["premium", "pay"], prefixes=PREFIXES))
async def premium_cmd(_, m):
    if not m.from_user:
        return
    await ensure_user(m.from_user)
    await m.reply(INTRO + await _status(m.from_user.id), parse_mode=ParseMode.HTML,
                  reply_markup=_menu(m.chat.type == ChatType.PRIVATE))


@app.on_message(filters.command("epay", prefixes=PREFIXES))
async def epay_cmd(_, m):
    gift = 0
    if len(m.command) > 1:
        if not m.command[1].isdigit():
            return await m.reply("❌ <b>ᴜꜱᴀɢᴇ: <code>/epay</code> ᴏʀ <code>/epay user_id</code></b>", parse_mode=ParseMode.HTML)
        gift = int(m.command[1])
        if not await get_user(gift):
            return await m.reply("❌ <b>ᴜꜱᴇʀ ɴᴏᴛ ꜰᴏᴜɴᴅ ɪɴ ᴇʟᴀʀᴀ. ᴀꜱᴋ ᴛʜᴇᴍ ᴛᴏ ꜱᴛᴀʀᴛ ᴛʜᴇ ʙᴏᴛ ꜰɪʀꜱᴛ.</b>", parse_mode=ParseMode.HTML)
    who = f"🎁 <b>ɢɪꜰᴛ ꜰᴏʀ :</b> <code>{gift}</code>" if gift else "💓 <b>ᴄʜᴏᴏꜱᴇ ʏᴏᴜʀ ᴘʟᴀɴ</b>"
    await m.reply(who, parse_mode=ParseMode.HTML,
                  reply_markup=_menu(m.chat.type == ChatType.PRIVATE, gift))


@app.on_message(filters.command("paysupport", prefixes=PREFIXES))
async def paysupport_cmd(_, m):
    await m.reply(f"💬 Payment help: {SUPPORT}")


# group=-1: runs before the AI chat handler, so ai.py needs no change
@app.on_message(filters.command("giftpremium", prefixes=PREFIXES), group=-1)
async def giftpremium_cmd(_, m):
    """Owner only: free Premium. Reply to a user, or pass ID / @username. Optional days."""
    owner = int(getattr(config, "OWNER_ID", 0) or 0)
    if not m.from_user or m.from_user.id != owner:
        return
    args = m.command[1:]
    reply = m.reply_to_message
    user, uid = None, 0
    if reply and reply.from_user:
        user, uid = reply.from_user, reply.from_user.id
    elif args:
        key = args.pop(0).lstrip("@")
        try:
            user = await app.get_users(int(key) if key.isdigit() else key)
            uid = user.id
        except Exception:
            # Telegram could not resolve it; accept an ID already saved in the database
            uid = int(key) if key.isdigit() and await get_user(int(key)) else 0
    plan = args[0].lower() if args else "1m"
    days = PLANS[plan][0] if plan in PLANS else int(plan) if plan.isdigit() else 0
    if not uid or not 1 <= days <= 3650 or (user and user.is_bot):
        await m.reply(
            "❌ <b>ᴜꜱᴀɢᴇ :</b> <code>/giftpremium user_id 1m</code>\n"
            "<blockquote>ʏᴏᴜ ᴄᴀɴ ᴀʟꜱᴏ ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴜꜱᴇʀ, ᴏʀ ᴜꜱᴇ @username.\n"
            "ᴅᴜʀᴀᴛɪᴏɴ : <code>1m</code>, <code>2m</code> ᴏʀ ɴᴜᴍʙᴇʀ ᴏꜰ ᴅᴀʏꜱ.</blockquote>",
            parse_mode=ParseMode.HTML)
        raise StopPropagation
    if user:
        await ensure_user(user)
    await _gift(m, uid, days, owner)
    raise StopPropagation


async def _gift(m, uid, days, owner):
    until = await activate(uid, days, f"gift:{m.chat.id}:{m.id}", owner, 0)
    if not until:
        return
    await m.reply(f"🎁 <b>ᴘʀᴇᴍɪᴜᴍ ɢɪꜰᴛᴇᴅ</b>\n\n<blockquote>👤 <code>{uid}</code>\n"
                  f"⏳ {days} ᴅᴀʏꜱ, ᴀᴄᴛɪᴠᴇ ᴛɪʟʟ {until:%d %b %Y}</blockquote>",
                  parse_mode=ParseMode.HTML)
    try:
        await app.send_message(uid, f"🎁 <b>ʏᴏᴜ ʀᴇᴄᴇɪᴠᴇᴅ ᴇʟᴀʀᴀ ᴘʀᴇᴍɪᴜᴍ ᴀꜱ ᴀ ɢɪꜰᴛ, ᴀᴄᴛɪᴠᴇ ᴛɪʟʟ {until:%d %b %Y}!</b>",
                               parse_mode=ParseMode.HTML)
    except Exception:
        pass


def _invoice(plan, buyer, gift):
    days, label, stars, _inr = PLANS[plan]
    return dict(title=f"Elara Premium - {label}",
                description=f"{days} days Premium" + (f" (gift to {gift})" if gift else ""),
                payload=f"prem:{plan}:{gift or buyer}", currency="XTR",
                prices=[LabeledPrice(label=label, amount=stars)])


@app.on_callback_query(filters.regex(r"^prem:"))
async def premium_cb(_, q):
    _p, action, *rest = q.data.split(":")
    private = q.message.chat.type == ChatType.PRIVATE
    gift = int(rest[-1])
    if action == "buy":
        if rest[0] in PLANS:
            await app.send_invoice(q.from_user.id, **_invoice(rest[0], q.from_user.id, gift))
        return await q.answer()
    if action == "terms":  # only reachable while TERMS_URL is empty
        return await q.answer("Terms page coming soon.", show_alert=True)
    text = FEATURES if action == "features" else INTRO
    kb = _menu(private, gift)
    await q.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    await q.answer()


def _parse(payload):
    try:
        tag, plan, target = payload.split(":")
        return (plan, int(target)) if tag == "prem" and plan in PLANS else None
    except (ValueError, AttributeError):
        return None


@app.on_pre_checkout_query()
async def pre_checkout(_, q):
    data = _parse(q.invoice_payload)
    ok = bool(data and db is not None and q.currency == "XTR"
              and int(q.total_amount) == PLANS[data[0]][2])
    await app.answer_pre_checkout_query(q.id, ok=ok,
                                        error_message=None if ok else "The plan has changed, send /premium again.")


@app.on_message(filters.successful_payment, group=-60)
async def paid(_, m):
    pay = m.successful_payment
    data = _parse(pay.invoice_payload)
    if not data:
        return
    plan, target = data
    payer = m.from_user.id if m.from_user else m.chat.id
    try:
        until = await activate(target, PLANS[plan][0], pay.telegram_payment_charge_id,
                               payer, int(pay.total_amount))
    except Exception as e:
        print(f"[PREMIUM] ACTIVATION FAILED target={target} charge={pay.telegram_payment_charge_id}: {e}", flush=True)
        return await m.reply(f"⚠️ <b>ᴘᴀʏᴍᴇɴᴛ ʀᴇᴄᴇɪᴠᴇᴅ ʙᴜᴛ ᴀᴄᴛɪᴠᴀᴛɪᴏɴ ɢᴏᴛ ꜱᴛᴜᴄᴋ. ᴄᴏɴᴛᴀᴄᴛ {SUPPORT}.</b>", parse_mode=ParseMode.HTML)
    if not until:
        return
    await m.reply(f"💓 <b>ᴘʀᴇᴍɪᴜᴍ ᴀᴄᴛɪᴠᴇ ᴛɪʟʟ {until:%d %b %Y}!</b>", parse_mode=ParseMode.HTML)
    if target != payer:
        try:
            await app.send_message(target, f"🎁 <b>ʏᴏᴜ ʀᴇᴄᴇɪᴠᴇᴅ ᴇʟᴀʀᴀ ᴘʀᴇᴍɪᴜᴍ ᴀꜱ ᴀ ɢɪꜰᴛ, ᴀᴄᴛɪᴠᴇ ᴛɪʟʟ {until:%d %b %Y}!</b>", parse_mode=ParseMode.HTML)
        except Exception:
            pass


# ─── Mini App ─────────────────────────────────────────────────────────────────
def _verify_init(init):
    try:
        data = dict(parse_qsl(init, keep_blank_values=True))
        got = data.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", config.BOT_TOKEN.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got):
            return None
        if time.time() - int(data["auth_date"]) > 86400:
            return None
        return json.loads(data["user"])
    except Exception:
        return None


async def page(request):
    html = (Path(__file__).resolve().parent.parent / "webapp" / "premium.html").read_text("utf-8")
    plans = [{"id": k, "label": p[1], "stars": p[2], "days": p[0]} for k, p in PLANS.items()]
    return web.Response(text=html.replace("__PLANS__", json.dumps(plans)), content_type="text/html")


async def invoice_api(request):
    user = _verify_init(request.query.get("init", ""))
    plan = request.query.get("plan")
    gift = request.query.get("gift", "0")
    if not user or plan not in PLANS or not gift.isdigit():
        return web.json_response({"error": "Please reopen this from Telegram."}, status=400)
    if int(gift) and not await get_user(int(gift)):
        return web.json_response({"error": "Gift user not found."}, status=404)
    link = await app.create_invoice_link(**_invoice(plan, user["id"], int(gift)))
    return web.json_response({"link": link})


webhub.get("/premium", page)
webhub.get("/premium/invoice", invoice_api)
webhub.start_soon()


# ─── /detail ──────────────────────────────────────────────────────────────────
@app.on_message(filters.command("detail", prefixes=PREFIXES))
async def detail_cmd(_, m):
    if not m.from_user or db is None:
        return
    reply = m.reply_to_message
    if reply and reply.from_user:
        uid = reply.from_user.id
    elif len(m.command) == 2:
        if not await is_premium(m.from_user.id):
            return await m.reply("💓 <b>ʜɪꜱᴛᴏʀʏ ʙʏ ᴜꜱᴇʀɴᴀᴍᴇ ɪꜱ ᴘʀᴇᴍɪᴜᴍ ᴏɴʟʏ. /premium</b>", parse_mode=ParseMode.HTML)
        key = m.command[1].lstrip("@")
        if key.isdigit():
            uid = int(key)
        else:
            found = await db["users"].find_one({"username": {"$regex": f"^{__import__('re').escape(key)}$", "$options": "i"}})
            uid = found["_id"] if found else 0
    else:
        return await m.reply("❌ <b>ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴜꜱᴇʀ ᴏʀ ᴜꜱᴇ <code>/detail @username</code></b>", parse_mode=ParseMode.HTML)
    doc = await get_user(uid)
    if not doc:
        return await m.reply("❌ <b>ᴜꜱᴇʀ ɴᴏᴛ ꜰᴏᴜɴᴅ.</b>", parse_mode=ParseMode.HTML)
    rows = await db["economy_transactions"].find({"user_id": uid}).sort("created_at", -1).limit(8).to_list(8)
    hist = "\n".join(f"• {r['type'].replace('_', ' ')}: <code>{r['amount']:+}</code>" for r in rows) or "No history yet."
    await m.reply(f"📜 <b>{escape(doc.get('first_name') or str(uid))}</b>\n"
                  f"💰 {doc.get('coins', 0)} $ • ⚔️ {doc.get('kills', 0)}\n\n<blockquote>{hist}</blockquote>",
                  parse_mode=ParseMode.HTML)
