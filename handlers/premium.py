"""Elara Premium System
/premium, /epay, /giftpremium, Telegram Stars, Mini App and /detail
"""

from html import escape
import hashlib
import hmac
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web
from pyrogram import filters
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
from core.premium import PLANS, activate, is_premium, premium_until
from database.mongo import db

# ─── CONFIGURATION ──────────────────────────────────────────
PREFIXES = ["/", ".", "!"]
SUPPORT = "@YuniteCrew"
WEB_URL = "https://yuriichii-production.up.railway.app"
TERMS_URL = "https://t.me/Yunitecrew/176"
FEATURES_URL = "https://t.me/Yunitecrew/175"

# ─── PREMIUM INTRO ──────────────────────────────────────────
INTRO = (
    "💓 <b>ᴇʟᴀʀᴀ ᴘʀᴇᴍɪᴜᴍ</b>\n\n"
    "<blockquote><b>ᴇᴀʀɴ ᴍᴏʀᴇ, ᴘᴀʏ ʟᴇꜱꜱ ᴛᴀx ᴀɴᴅ ꜱᴛᴀɴᴅ ᴏᴜᴛ.</b></blockquote>\n"
    "<blockquote>⏳ ʙᴜʏɪɴɢ ᴀɢᴀɪɴ ᴇxᴛᴇɴᴅꜱ ʏᴏᴜʀ ᴘʀᴇᴍɪᴜᴍ.\n"
    "⭐ ᴘᴀʏ ᴡɪᴛʜ ᴛᴇʟᴇɢʀᴀᴍ ꜱᴛᴀʀꜱ : /epay\n"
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


def _menu(private: bool, gift: int = 0):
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
        reply_markup=_menu(m.chat.type == ChatType.PRIVATE),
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
        reply_markup=_menu(m.chat.type == ChatType.PRIVATE, gift),
    )


# ─── OWNER-ONLY /GIFTPREMIUM ─────────────────────────────────
@app.on_message(filters.command("giftpremium", prefixes=PREFIXES))
async def giftpremium_cmd(_, m):
    if not m.from_user or m.from_user.id not in _owner_ids():
        return await m.reply("⛔ This command is reserved for the bot owner.")

    if len(m.command) != 3 or not m.command[1].isdigit():
        return await m.reply(
            "<b>Usage:</b> <code>/giftpremium user_id 1m</code>\n"
            "<b>Example:</b> <code>/giftpremium 123456789 2m</code>",
            parse_mode=ParseMode.HTML,
        )

    target = int(m.command[1])
    plan_key = m.command[2].lower()
    if target <= 0 or plan_key not in PLANS:
        return await m.reply(
            "❌ Invalid user ID or plan. Available plans: "
            + ", ".join(f"<code>{key}</code>" for key in PLANS),
            parse_mode=ParseMode.HTML,
        )

    if not await get_user(target):
        return await m.reply(
            "❌ User not found in Elara. Ask them to start the bot first.",
            parse_mode=ParseMode.HTML,
        )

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
        # Also support placing this handler beside the webapp directory.
        html_path = Path(__file__).resolve().parent / "webapp" / "premium.html"
    if not html_path.is_file():
        return web.Response(text="Premium page not found.", status=404)

    html = html_path.read_text("utf-8")
    plans = [
        {"id": key, "label": plan[1], "stars": plan[2], "days": plan[0]}
        for key, plan in PLANS.items()
    ]
    return web.Response(
        text=html.replace("__PLANS__", json.dumps(plans)),
        content_type="text/html",
    )


async def invoice_api(request):
    user = _verify_init(request.query.get("init", ""))
    plan = request.query.get("plan")
    gift_raw = request.query.get("gift", "0")
    if not user or plan not in PLANS or not gift_raw.isdigit():
        return web.json_response({"error": "Please reopen this from Telegram."}, status=400)

    gift = int(gift_raw)
    if gift and not await get_user(gift):
        return web.json_response({"error": "Gift user not found."}, status=404)

    link = await app.create_invoice_link(**_invoice(plan, user["id"], gift))
    return web.json_response({"link": link})


webhub.get("/premium", page)
webhub.get("/premium/invoice", invoice_api)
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
