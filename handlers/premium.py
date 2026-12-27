"""Elara Premium System
/premium, /epay, /giftpremium, Telegram Stars, Mini App and /detail
"""

from html import escape
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web
from pyrogram import filters, StopPropagation
from pyrogram.enums import ChatType, ParseMode
from pyrogram.types import (
    InlineKeyboardButton as Btn,
    InlineKeyboardMarkup as KB,
    LabeledPrice,
    WebAppInfo,
)

import config
from core import webhub
from core.bot import app
from core.database import ensure_user, get_user
from core.premium import DEFAULT_EMOJI, PLANS, activate, is_premium, premium_until
from database.mongo import db

# ─── CONFIGURATION ──────────────────────────────────────────
PREFIXES = ["/", ".", "!"]
SUPPORT = os.getenv("PREMIUM_SUPPORT") or "@YuniteCrew"
WEB_URL = (os.getenv("PREMIUM_WEB_URL") or "https://yuriichii-production.up.railway.app").rstrip("/")
UPI_ID = os.getenv("PREMIUM_UPI_ID") or "8982566129@fam"
UPI_ENABLED = os.getenv("UPI_ENABLED", "1") != "0"
TERMS_URL = "https://t.me/Yunitecrew/176"
FEATURES_URL = "https://t.me/Yunitecrew/175"

# ─── PREMIUM INTRO ──────────────────────────────────────────
INTRO = (
    "💓 <b>ᴇʟᴀʀᴀ ᴘʀᴇᴍɪᴜᴍ</b>\n\n"
    "<blockquote><b>ᴇᴀʀɴ ᴍᴏʀᴇ, ᴘᴀʏ ʟᴇꜱꜱ ᴛᴀx ᴀɴᴅ ꜱᴛᴀɴᴅ ᴏᴜᴛ.</b></blockquote>\n"
    "<blockquote>⏳ ʙᴜʏɪɴɢ ᴀɢᴀɪɴ ᴇxᴛᴇɴᴅꜱ ʏᴏᴜʀ ᴘʀᴇᴍɪᴜᴍ.\n"
    "⭐ ᴘᴀʏ ᴡɪᴛʜ ᴛᴇʟᴇɢʀᴀᴍ ꜱᴛᴀʀꜱ : /epay\n"
    "🇮🇳 ᴜᴘɪ ᴘᴀʏᴍᴇɴᴛ : ᴏᴘᴇɴ ᴛʜᴇ ᴘʀᴇᴍɪᴜᴍ ᴡᴇʙ ᴘᴀɢᴇ\n"
    "🎁 ɢɪꜰᴛ ᴀ ꜰʀɪᴇɴᴅ : <code>/epay user_id</code>\n"
    "🆔 ᴄʜᴇᴄᴋ ʏᴏᴜʀ ɪᴅ : /id</blockquote>\n"
    f"💬 <b>ꜱᴜᴘᴘᴏʀᴛ :</b> {SUPPORT}"
)


# ─── HELPERS ────────────────────────────────────────────────
def _owner_ids():
    """Read owner IDs from common config formats. Fails closed if unset."""
    raw = getattr(config, "OWNER_ID", None)
    if raw is None:
        raw = getattr(config, "OWNER_IDS", [])
    if isinstance(raw, (str, int)):
        raw = [raw]
    result = set()
    for value in raw or []:
        try:
            result.add(int(value))
        except (TypeError, ValueError):
            continue
    return result


def _menu(private: bool, gift: int = 0, user_id: int = 0):
    rows = []

    if not private:
        rows.append([
            Btn("💓 ʙᴜʏ ɪɴ ᴅᴍ", url=f"https://t.me/{config.BOT_USERNAME}")
        ])
    elif WEB_URL:
        rows.append([
            Btn("💳 ᴘᴀʏ ɴᴏᴡ", web_app=WebAppInfo(url=f"{WEB_URL}/premium?gift={gift}"))
        ])

    if private:
        for key, plan in PLANS.items():
            rows.append([
                Btn(
                    f"⭐ {plan[1].upper()} • {plan[2]} ꜱᴛᴀʀꜱ",
                    callback_data=f"prem:buy:{key}:{gift}",
                )
            ])

    if private and user_id in _owner_ids() and WEB_URL:
        rows.append([Btn("🔐 ᴏᴡɴᴇʀ ᴘᴀʏᴍᴇɴᴛ ᴘᴀɴᴇʟ", web_app=WebAppInfo(url=f"{WEB_URL}/premium/admin"))])

    rows.append([
        Btn("💗 ꜰᴇᴀᴛᴜʀᴇꜱ", url=FEATURES_URL),
        Btn("📜 ᴛᴇʀᴍꜱ ᴀɴᴅ ᴘᴏʟɪᴄʏ", url=TERMS_URL),
    ])
    return KB(rows)


async def _status(uid: int):
    until = premium_until(await get_user(uid))
    return f"\n\n✅ <b>ᴀᴄᴛɪᴠᴇ ᴛɪʟʟ :</b> {until:%d %b %Y}" if until else ""


# ─── /PREMIUM ───────────────────────────────────────────────
@app.on_message(filters.command(["premium", "pay"], prefixes=PREFIXES))
async def premium_cmd(_, m):
    if not m.from_user:
        return
    await ensure_user(m.from_user)
    await m.reply(
        INTRO + await _status(m.from_user.id),
        parse_mode=ParseMode.HTML,
        reply_markup=_menu(m.chat.type == ChatType.PRIVATE, user_id=m.from_user.id),
    )


# ─── /EPAY ──────────────────────────────────────────────────
@app.on_message(filters.command("epay", prefixes=PREFIXES))
async def epay_cmd(_, m):
    gift = 0
    if len(m.command) > 1:
        if not m.command[1].isdigit():
            return await m.reply(
                "❌ <b>ᴜꜱᴀɢᴇ: <code>/epay</code> ᴏʀ <code>/epay user_id</code></b>",
                parse_mode=ParseMode.HTML,
            )
        gift = int(m.command[1])
        if gift <= 0 or not await get_user(gift):
            return await m.reply(
                "❌ <b>ᴜꜱᴇʀ ɴᴏᴛ ꜰᴏᴜɴᴅ ɪɴ ᴇʟᴀʀᴀ. ᴀꜱᴋ ᴛʜᴇᴍ ᴛᴏ ꜱᴛᴀʀᴛ ᴛʜᴇ ʙᴏᴛ ꜰɪʀꜱᴛ.</b>",
                parse_mode=ParseMode.HTML,
            )

    who = f"🎁 <b>ɢɪꜰᴛ ꜰᴏʀ :</b> <code>{gift}</code>" if gift else "💓 <b>ᴄʜᴏᴏꜱᴇ ʏᴏᴜʀ ᴘʟᴀɴ</b>"
    await m.reply(
        who,
        parse_mode=ParseMode.HTML,
        reply_markup=_menu(m.chat.type == ChatType.PRIVATE, gift, m.from_user.id if m.from_user else 0),
    )


# ─── OWNER-ONLY /GIFTPREMIUM ─────────────────────────────────
@app.on_message(filters.command("giftpremium", prefixes=PREFIXES), group=-1)
async def giftpremium_cmd(_, m):
    if not m.from_user or m.from_user.id not in _owner_ids():
        return
    args, reply = m.command[1:], m.reply_to_message
    target = 0
    if reply and reply.from_user:
        await ensure_user(reply.from_user)
        target = reply.from_user.id
    elif args:
        target = await _resolve_target(args.pop(0))
    plan_key = args[0].lower() if args else "1m"
    if target and plan_key in PLANS:
        await _gift(m, target, plan_key)
    else:
        await m.reply("❌ <b>ᴜꜱᴀɢᴇ :</b> <code>/giftpremium user_id 1m</code> (or reply / @username)", parse_mode=ParseMode.HTML)
    raise StopPropagation


async def _gift(m, target, plan_key):
    days, label, _stars, _inr = PLANS[plan_key]
    charge_id = f"gift:{m.from_user.id}:{target}:{uuid.uuid4().hex}"
    try:
        until = await activate(target, days, charge_id, m.from_user.id, 0)
        if not until:
            return await m.reply("⚠️ Gift could not be activated. Please try again or check the database.")

        if db is not None:
            try:
                await db["premium_gifts"].insert_one({
                    "charge_id": charge_id,
                    "user_id": target,
                    "gifted_by": m.from_user.id,
                    "plan": plan_key,
                    "days": days,
                    "created_at": datetime.now(timezone.utc),
                })
            except Exception as log_exc:
                print(f"[PREMIUM] GIFT LOG FAILED charge={charge_id}: {log_exc}", flush=True)
    except Exception as exc:
        print(f"[PREMIUM] GIFT ACTIVATION FAILED target={target}: {exc}", flush=True)
        return await m.reply(
            f"⚠️ Premium gift activation failed. Please contact {SUPPORT}.",
            parse_mode=ParseMode.HTML,
        )

    await m.reply(
        f"🎁 <b>Premium gifted successfully!</b>\n\n"
        f"👤 User: <code>{target}</code>\n"
        f"✦ Plan: <b>{escape(label)}</b> ({days} days)\n"
        f"📅 Active till: <b>{until:%d %b %Y}</b>",
        parse_mode=ParseMode.HTML,
    )
    try:
        await app.send_message(
            target,
            f"🎁 <b>You received Elara Premium as a gift!</b>\n\n"
            f"✦ Plan: <b>{escape(label)}</b>\n"
            f"📅 Active till: <b>{until:%d %b %Y}</b>\n\n"
            "Enjoy your Premium benefits. 💓",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass


@app.on_message(filters.command("removepremium", prefixes=PREFIXES), group=-1)
async def removepremium_cmd(_, m):
    """Owner only: reply to a user, or pass ID / @username."""
    if not m.from_user or m.from_user.id not in _owner_ids():
        return
    reply, target = m.reply_to_message, 0
    if db is not None:
        if reply and reply.from_user:
            target = reply.from_user.id
        elif len(m.command) == 2:
            target = await _resolve_target(m.command[1])
    if not target:
        await m.reply("❌ <b>ᴜꜱᴀɢᴇ :</b> <code>/removepremium user_id</code> (or reply / @username)", parse_mode=ParseMode.HTML)
    elif not await is_premium(target):
        await m.reply("ℹ️ <b>ᴛʜɪꜱ ᴜꜱᴇʀ ᴅᴏᴇꜱ ɴᴏᴛ ʜᴀᴠᴇ ᴘʀᴇᴍɪᴜᴍ.</b>", parse_mode=ParseMode.HTML)
    else:
        await db["users"].update_one(
            {"_id": target},
            {"$unset": {"premium_until": ""}, "$set": {"custom_emoji": DEFAULT_EMOJI}},
        )
        await m.reply(f"✅ <b>ᴘʀᴇᴍɪᴜᴍ ʀᴇᴍᴏᴠᴇᴅ :</b> <code>{target}</code>", parse_mode=ParseMode.HTML)
        try:
            await app.send_message(target, f"ℹ️ <b>Your Elara Premium has been removed.</b>\nSupport: {SUPPORT}", parse_mode=ParseMode.HTML)
        except Exception:
            pass
    raise StopPropagation


# ─── PAYMENT SUPPORT ────────────────────────────────────────
@app.on_message(filters.command("paysupport", prefixes=PREFIXES))
async def paysupport_cmd(_, m):
    await m.reply(f"💬 Payment help: {SUPPORT}")


# ─── INVOICE ────────────────────────────────────────────────
def _invoice(plan, buyer, gift):
    days, label, stars, _inr = PLANS[plan]
    return {
        "title": f"Elara Premium - {label}",
        "description": f"{days} days Premium" + (f" (gift to {gift})" if gift else ""),
        "payload": f"prem:{plan}:{gift or buyer}",
        "currency": "XTR",
        "prices": [LabeledPrice(label=label, amount=stars)],
    }


# ─── PREMIUM CALLBACKS ──────────────────────────────────────
@app.on_callback_query(filters.regex(r"^prem:"))
async def premium_cb(_, q):
    try:
        _prefix, action, *rest = q.data.split(":")
        if action != "buy" or len(rest) != 2:
            return await q.answer("This button is no longer valid.", show_alert=True)
        plan_key, gift_raw = rest
        if plan_key not in PLANS or not gift_raw.isdigit():
            return await q.answer("Invalid Premium plan.", show_alert=True)
        gift = int(gift_raw)
        if gift and not await get_user(gift):
            return await q.answer("Gift recipient was not found.", show_alert=True)
        await app.send_invoice(
            q.from_user.id,
            **_invoice(plan_key, q.from_user.id, gift),
        )
        await q.answer()
    except Exception as exc:
        print(f"[PREMIUM] CALLBACK ERROR: {exc}", flush=True)
        await q.answer("Could not create the invoice. Please try /premium again.", show_alert=True)


# ─── PAYMENT VERIFICATION ───────────────────────────────────
def _parse(payload):
    try:
        tag, plan, target = payload.split(":")
        return (plan, int(target)) if tag == "prem" and plan in PLANS and int(target) > 0 else None
    except (ValueError, AttributeError):
        return None


@app.on_pre_checkout_query()
async def pre_checkout(_, q):
    data = _parse(q.invoice_payload)
    ok = bool(
        data
        and db is not None
        and q.currency == "XTR"
        and int(q.total_amount) == PLANS[data[0]][2]
    )
    await app.answer_pre_checkout_query(
        q.id,
        ok=ok,
        error_message=None if ok else "The plan has changed, send /premium again.",
    )


# ─── SUCCESSFUL PAYMENT ─────────────────────────────────────
@app.on_message(filters.successful_payment, group=-60)
async def paid(_, m):
    pay = m.successful_payment
    data = _parse(pay.invoice_payload)
    if not data:
        return

    plan, target = data
    payer = m.from_user.id if m.from_user else m.chat.id
    try:
        until = await activate(
            target,
            PLANS[plan][0],
            pay.telegram_payment_charge_id,
            payer,
            int(pay.total_amount),
        )
    except Exception as exc:
        print(
            f"[PREMIUM] ACTIVATION FAILED target={target} "
            f"charge={pay.telegram_payment_charge_id}: {exc}",
            flush=True,
        )
        return await m.reply(
            f"⚠️ <b>ᴘᴀʏᴍᴇɴᴛ ʀᴇᴄᴇɪᴠᴇᴅ ʙᴜᴛ ᴀᴄᴛɪᴠᴀᴛɪᴏɴ ɢᴏᴛ ꜱᴛᴜᴄᴋ. ᴄᴏɴᴛᴀᴄᴛ {SUPPORT}.</b>",
            parse_mode=ParseMode.HTML,
        )

    if not until:
        return
    await m.reply(
        f"💓 <b>ᴘʀᴇᴍɪᴜᴍ ᴀᴄᴛɪᴠᴇ ᴛɪʟʟ {until:%d %b %Y}!</b>",
        parse_mode=ParseMode.HTML,
    )
    if target != payer:
        try:
            await app.send_message(
                target,
                f"🎁 <b>ʏᴏᴜ ʀᴇᴄᴇɪᴠᴇᴅ ᴇʟᴀʀᴀ ᴘʀᴇᴍɪᴜᴍ ᴀꜱ ᴀ ɢɪғᴛ, ᴀᴄᴛɪᴠᴇ ᴛɪʟʟ {until:%d %b %Y}!</b>",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass


# ─── MINI APP ───────────────────────────────────────────────
def _verify_init(init_data):
    try:
        data = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = data.pop("hash")
        auth_date = int(data["auth_date"])
        if auth_date > time.time() + 30 or time.time() - auth_date > 86400:
            return None

        check = "\n".join(f"{key}={value}" for key, value in sorted(data.items()))
        secret = hmac.new(
            b"WebAppData",
            config.BOT_TOKEN.encode(),
            hashlib.sha256,
        ).digest()
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, received_hash):
            return None
        user_data = json.loads(data["user"])
        return user_data if isinstance(user_data, dict) and user_data.get("id") else None
    except Exception:
        return None


async def page(request):
    html_path = Path(__file__).resolve().parent.parent / "webapp" / "premium.html"
    if not html_path.is_file():
        html_path = Path(__file__).resolve().parent / "webapp" / "premium.html"
    if not html_path.is_file():
        return web.Response(text="Premium page not found.", status=404)
    html = html_path.read_text("utf-8")
    plans = [
        {"id": key, "label": plan[1], "stars": plan[2], "days": plan[0], "inr": int(plan[3])}
        for key, plan in PLANS.items()
    ]
    return web.Response(text=html.replace("__PLANS__", json.dumps(plans)).replace("__UPI__", json.dumps(UPI_ID if UPI_ENABLED else "")), content_type="text/html")


async def admin_page(request):
    html_path = Path(__file__).resolve().parent.parent / "webapp" / "premium_admin.html"
    if not html_path.is_file():
        html_path = Path(__file__).resolve().parent / "webapp" / "premium_admin.html"
    if not html_path.is_file():
        return web.Response(text="Admin page not found.", status=404)
    return web.Response(text=html_path.read_text("utf-8"), content_type="text/html")


def _web_user(request_data):
    init_data = request_data.get("init_data", "") if isinstance(request_data, dict) else ""
    return _verify_init(init_data)


async def _resolve_target(raw_target):
    raw_target = str(raw_target or "").strip()
    if raw_target.startswith("@"):
        username = raw_target[1:]
        if not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
            return None
        found = await db["users"].find_one({"username": {"$regex": f"^{re.escape(username)}$", "$options": "i"}})
        return int(found["_id"]) if found and found.get("_id") else None
    if raw_target.isdigit() and int(raw_target) > 0:
        uid = int(raw_target)
        return uid if await get_user(uid) else None
    return None


async def invoice_api(request):
    user = _verify_init(request.headers.get("X-Init-Data", ""))
    plan = request.query.get("plan", "")
    if not user or plan not in PLANS:
        return web.json_response({"error": "Open this page from the bot again."}, status=401)
    target = await _resolve_target(request.query.get("target", ""))
    if not target:
        return web.json_response({"error": "User not found. They must start the bot first."}, status=404)
    link = await app.create_invoice_link(**_invoice(plan, int(user["id"]), target))
    return web.json_response({"link": link})


async def me_api(request):
    user = _verify_init(request.headers.get("X-Init-Data", ""))
    if not user or db is None:
        return web.json_response({"error": "Not authorized."}, status=401)
    uid = int(user["id"])
    until = premium_until(await get_user(uid))
    rows = await db["premium_upi_orders"].find({"buyer_id": uid}).sort("created_at", -1).limit(3).to_list(3)
    return web.json_response({
        "until": until.strftime("%d %b %Y") if until else "",
        "orders": [{"plan": r["plan_label"], "amount": r["amount_inr"], "status": r["status"]} for r in rows],
    })


async def upi_submit(request):
    if not UPI_ENABLED:
        return web.json_response({"error": "UPI is currently unavailable."}, status=403)
    if db is None:
        return web.json_response({"error": "Payment service is temporarily unavailable."}, status=503)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)
    buyer = _web_user(body)
    plan_key = str(body.get("plan", ""))
    target_raw = body.get("target", "")
    utr = str(body.get("utr", "")).strip().upper()
    if not buyer or plan_key not in PLANS:
        return web.json_response({"error": "Open this checkout from Elara in Telegram."}, status=401)
    if not re.fullmatch(r"[A-Z0-9]{8,30}", utr):
        return web.json_response({"error": "Enter a valid UTR / transaction reference (8–30 letters or digits)."}, status=400)
    target = await _resolve_target(target_raw)
    if not target:
        return web.json_response({"error": "Elara user not found. Enter their Telegram numeric ID or username after they start the bot."}, status=404)
    orders = db["premium_upi_orders"]
    try:
        await orders.create_index("utr", unique=True)
    except Exception as index_exc:
        print(f"[PREMIUM UPI] UTR index check: {index_exc}", flush=True)
    duplicate = await orders.find_one({"utr": utr})
    if duplicate:
        return web.json_response({"error": "This transaction reference has already been submitted."}, status=409)
    if await orders.count_documents({"buyer_id": int(buyer["id"]), "status": "pending"}) >= 3:
        return web.json_response({"error": "You already have 3 requests waiting for review."}, status=429)
    plan = PLANS[plan_key]
    order_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    await orders.insert_one({
        "_id": order_id, "buyer_id": int(buyer["id"]), "target_id": int(target),
        "plan": plan_key, "plan_label": plan[1], "days": int(plan[0]),
        "amount_inr": int(plan[3]), "utr": utr, "status": "pending",
        "created_at": now,
    })
    for owner in _owner_ids():
        try:
            await app.send_message(owner, f"🔔 <b>New UPI request</b>\n₹{int(plan[3])} • {plan[1]}\nUTR: <code>{utr}</code>\nOpen /premium → Owner Payment Panel.", parse_mode=ParseMode.HTML)
        except Exception:
            pass
    return web.json_response({"ok": True, "order_id": order_id, "status": "pending", "message": "Payment request submitted. It will be activated after owner verification."})


async def admin_data(request):
    if db is None:
        return web.json_response({"error": "Database unavailable."}, status=503)
    user = _verify_init(request.headers.get("X-Init-Data", ""))
    if not user or int(user.get("id", 0)) not in _owner_ids():
        return web.json_response({"error": "Not authorized."}, status=403)
    rows = await db["premium_upi_orders"].find({}).sort("created_at", -1).limit(100).to_list(100)
    items = []
    for row in rows:
        items.append({
            "id": str(row.get("_id", "")), "buyer_id": row.get("buyer_id"),
            "target_id": row.get("target_id"), "plan": row.get("plan_label"),
            "days": row.get("days"), "amount": row.get("amount_inr"),
            "utr": row.get("utr"), "status": row.get("status"),
            "created_at": row.get("created_at").isoformat() if row.get("created_at") else "",
        })
    return web.json_response({"ok": True, "items": items})


async def admin_action(request):
    if db is None:
        return web.json_response({"error": "Database unavailable."}, status=503)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid request."}, status=400)
    user = _web_user(body)
    if not user or int(user.get("id", 0)) not in _owner_ids():
        return web.json_response({"error": "Not authorized."}, status=403)
    order_id = str(body.get("order_id", ""))
    action = str(body.get("action", ""))
    if not re.fullmatch(r"[a-f0-9]{32}", order_id) or action not in {"accept", "deny"}:
        return web.json_response({"error": "Invalid action."}, status=400)
    orders = db["premium_upi_orders"]
    if action == "deny":
        result = await orders.update_one({"_id": order_id, "status": "pending"}, {"$set": {
            "status": "denied", "reviewed_by": int(user["id"]), "reviewed_at": datetime.now(timezone.utc)
        }})
        if not result.modified_count:
            return web.json_response({"error": "This request is no longer pending."}, status=409)
        order = await orders.find_one({"_id": order_id})
        try:
            await app.send_message(order["buyer_id"], f"❌ Your UPI payment request could not be verified. Contact {SUPPORT}.")
        except Exception:
            pass
        return web.json_response({"ok": True, "message": "Request denied."})

    order = await orders.find_one_and_update(
        {"_id": order_id, "status": {"$in": ["pending", "processing"]}},
        {"$set": {"status": "processing", "reviewed_by": int(user["id"]), "reviewed_at": datetime.now(timezone.utc)}}
    )
    if not order:
        return web.json_response({"error": "This request is no longer pending."}, status=409)
    try:
        until = await activate(
            int(order["target_id"]), int(order["days"]), f"upi:{order_id}",
            int(order["buyer_id"]), 0,
        )
        if not until:
            await orders.update_one({"_id": order_id, "status": "processing"}, {"$set": {"status": "approved"}})
            return web.json_response({"ok": True, "message": "Already processed; no duplicate activation was made."})
        await orders.update_one({"_id": order_id, "status": "processing"}, {"$set": {
            "status": "approved", "premium_until": until,
            "approved_by": int(user["id"]), "approved_at": datetime.now(timezone.utc)
        }})
        try:
            await app.send_message(int(order["target_id"]), f"💓 <b>Elara Premium activated!</b>\nPlan: <b>{escape(str(order['plan_label']))}</b>\nValid till: <b>{until:%d %b %Y}</b>", parse_mode=ParseMode.HTML)
        except Exception:
            pass
        return web.json_response({"ok": True, "message": f"Premium activated for user {order['target_id']}."})
    except Exception as exc:
        print(f"[PREMIUM UPI] approval failed for {order_id}: {exc}", flush=True)
        await orders.update_one({"_id": order_id, "status": "processing"}, {"$set": {"status": "pending"}})
        return web.json_response({"error": "Activation failed. Request returned to pending."}, status=500)


webhub.get("/premium", page)
webhub.get("/premium/admin", admin_page)
webhub.get("/premium/invoice", invoice_api)
webhub.get("/premium/me", me_api)
webhub.post("/premium/upi/submit", upi_submit)
webhub.get("/premium/admin/data", admin_data)
webhub.post("/premium/admin/action", admin_action)
webhub.start_soon()


# ─── /DETAIL ────────────────────────────────────────────────
@app.on_message(filters.command("detail", prefixes=PREFIXES))
async def detail_cmd(_, m):
    if not m.from_user or db is None:
        return

    reply = m.reply_to_message
    if reply and reply.from_user:
        uid = reply.from_user.id
    elif len(m.command) == 2:
        if not await is_premium(m.from_user.id):
            return await m.reply(
                "💓 <b>ʜɪꜱᴛᴏʀʏ ʙʏ ᴜꜱᴇʀɴᴀᴍᴇ ɪꜱ ᴘʀᴇᴍɪᴜᴍ ᴏɴʟʏ. /premium</b>",
                parse_mode=ParseMode.HTML,
            )
        key = m.command[1].lstrip("@")
        if key.isdigit():
            uid = int(key)
        else:
            found = await db["users"].find_one({
                "username": {"$regex": f"^{re.escape(key)}$", "$options": "i"}
            })
            uid = found["_id"] if found else 0
    else:
        return await m.reply(
            "❌ <b>ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴜꜱᴇʀ ᴏʀ ᴜꜱᴇ <code>/detail @username</code></b>",
            parse_mode=ParseMode.HTML,
        )

    doc = await get_user(uid)
    if not doc:
        return await m.reply("❌ <b>ᴜꜱᴇʀ ɴᴏᴛ ꜰᴏᴜɴᴅ.</b>", parse_mode=ParseMode.HTML)

    rows = await (
        db["economy_transactions"]
        .find({"user_id": uid})
        .sort("created_at", -1)
        .limit(8)
        .to_list(8)
    )
    history = "\n".join(
        f"• {escape(str(row.get('type', 'transaction')).replace('_', ' '))}: "
        f"<code>{int(row.get('amount', 0)):+}</code>"
        for row in rows
    ) or "No history yet."

    await m.reply(
        f"📜 <b>{escape(str(doc.get('first_name') or uid))}</b>\n"
        f"💰 {int(doc.get('coins', 0))} $ • ⚔️ {int(doc.get('kills', 0))}\n\n"
        f"<blockquote>{history}</blockquote>",
        parse_mode=ParseMode.HTML,
    )
