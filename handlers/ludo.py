# handlers/ludo.py - /ludo lobby link, web routes, rewards, leaderboard
# Telegram Game mode (header shows "<player> is playing a game"):
#   @BotFather -> /newgame -> short name "ludogame". Without it /ludo sends the old message.
# Env (optional): LUDO_GAME_SHORT_NAME, LUDO_WEB_URL (default: Railway public domain)
import asyncio
import json
from html import escape
from pathlib import Path
import os
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from aiohttp import web
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import config
from core import ludo_engine, webhub
from core.bot import app
from core.database import add_xp
from core.leaderboard import record_result, get_stats
from database.mongo import db
from handlers.uno import BOT_USERNAME, PREFIXES, _ensure_record

SHORT = os.getenv("LUDO_APP_SHORT_NAME", "ludo")
GAME = os.getenv("LUDO_GAME_SHORT_NAME", "ludogame")
_DOMAIN = os.getenv("RAILWAY_PUBLIC_DOMAIN", "")
WEB_URL = (os.getenv("LUDO_WEB_URL", "") or os.getenv("UNO_WEB_URL", "")
           or (f"https://{_DOMAIN}" if _DOMAIN else "")).rstrip("/")
_GAME_ROOMS = {}  # (chat_id, message_id) of a game message -> room code


# ---------- group Top Players ----------
async def _add_group_score(chat_id, uid, name, pts):
    if db is None or not chat_id or not uid or pts <= 0:
        return
    try:
        await db["ludo_group_top"].update_one(
            {"_id": f"{int(chat_id)}:{int(uid)}"},
            {"$set": {"chat_id": int(chat_id), "user_id": int(uid), "name": name or "Player"},
             "$inc": {"points": int(pts)}},
            upsert=True)
    except Exception as e:
        print("[LUDO group top]", type(e).__name__, e, flush=True)


async def build_top_text(chat_id):
    rows = []
    if db is not None:
        try:
            rows = await db["ludo_group_top"].find({"chat_id": int(chat_id)}).sort("points", -1).limit(10).to_list(length=10)
        except Exception as e:
            print("[LUDO group top]", type(e).__name__, e, flush=True)
    lines = "\n".join(f"{i}. {escape(r.get('name', 'Player')[:28])} – <b>{int(r.get('points', 0))}</b>"
                      for i, r in enumerate(rows, start=1))
    return f"<blockquote><b>LUDO</b>\n<b>Top Players</b> (points)\n{lines or 'No winners yet, play the first game!'}</blockquote>"


# ---------- Telegram Game ----------
async def _bot_api(method, payload):
    def post():
        req = Request(f"https://api.telegram.org/bot{config.BOT_TOKEN}/{method}",
                      data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=20) as r:
            return json.loads(r.read())
    try:
        return (await asyncio.to_thread(post)).get("result")
    except Exception as e:
        detail = e.read().decode(errors="ignore")[:200] if hasattr(e, "read") else e
        print(f"[LUDO game] {method}: {detail}", flush=True)
        return None


async def _send_game(message, text, code):
    if not WEB_URL:
        print("[LUDO game] no public URL, set LUDO_WEB_URL", flush=True)
        return False
    payload = {"chat_id": message.chat.id, "game_short_name": GAME,
               "reply_markup": {"inline_keyboard": [[{"text": "Play Ludo", "callback_game": {}}]]}}
    if getattr(message, "is_topic_message", False) and getattr(message, "message_thread_id", None):
        payload["message_thread_id"] = message.message_thread_id
    sent = await _bot_api("sendGame", payload)
    if not sent:
        return False
    _GAME_ROOMS[(message.chat.id, sent["message_id"])] = code
    await _bot_api("editMessageText", {
        "chat_id": message.chat.id, "message_id": sent["message_id"], "text": text,
        "parse_mode": "HTML", "reply_markup": payload["reply_markup"]})
    return True


@app.on_callback_query(filters.create(lambda _, __, q: q.game_short_name == GAME), group=-5)
async def ludo_game_button(_, query):
    user, msg = query.from_user, query.message
    chat_id = msg.chat.id if msg else None
    key = (chat_id, msg.id if msg else 0)
    room = ludo_engine.ROOMS.get(_GAME_ROOMS.get(key))
    # expired, restarted, or a finished game that this user was not part of -> fresh room
    if room is None or (room.phase == "over" and room.find(user.id) < 0):
        room = ludo_engine.create_room(chat_id)
        _GAME_ROOMS[key] = room.code
    token = ludo_engine.game_token(user.id, (user.first_name or "Player")[:24], room.code)
    await query.answer(url=f"{WEB_URL}/ludo?" + urlencode({"room": room.code, "u": token}))
    query.stop_propagation()

@app.on_message(filters.command("ludo", prefixes=PREFIXES))
async def ludo_command(_, message):
    room = ludo_engine.create_room(message.chat.id)
    if await _send_game(message, await build_top_text(message.chat.id), room.code):
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🎲 Play Ludo", url=f"https://t.me/{BOT_USERNAME}/{SHORT}?startapp={room.code}")]])
    host = message.from_user.first_name if message.from_user else "Player"
    await message.reply_text(
        f"<b>🎲 LUDO</b>\n👑 Host: <b>{escape(host)}</b>\n🎟 Room: <code>{room.code}</code>\n\n"
        "2-4 players, AI bots available.\n🥇 200 XP · 🥈 100 XP · 🥉 50 XP · 4th 25 XP",
        parse_mode=ParseMode.HTML, reply_markup=kb)

POINTS = (200, 100, 50, 25)

async def finish(chat_id, code, ranking):
    lines, record = [], ""
    for n, p in enumerate(ranking):
        uid, pts = p["user_id"], 0 if p["gone"] else POINTS[n]
        lines.append(f"{'🏆 ' if n == 0 else ''}{n + 1}. {escape(p['name'])} · +{pts} pts")
        if not uid:
            continue
        try:
            await _ensure_record(uid, p["name"])
            if pts:
                await add_xp(uid, pts)
            await record_result("ludo", uid, p["name"], "win" if n == 0 else "loss", points=pts)
            await _add_group_score(chat_id, uid, p["name"], pts)
            if n == 0:
                st = await get_stats("ludo", uid) or {}
                record = f"\n\n🥇 Winner's record · {st.get('won', 0)} wins · {st.get('points', 0)} points"
        except Exception as e:
            print("[LUDO payout]", type(e).__name__, e, flush=True)
    if chat_id:
        text = "<b>🎲 Ludo results</b>\n\n" + "\n".join(lines) + record + f"\nRoom <code>{code}</code>"
        await app.send_message(chat_id, text, parse_mode=ParseMode.HTML)

ludo_engine.CFG.update(on_finish=finish, bot=BOT_USERNAME, app=SHORT)
PAGE = Path(__file__).resolve().parent.parent / "webapp" / "ludo-game.html"

async def page(_):
    return web.FileResponse(PAGE, headers={"Cache-Control": "no-cache"})

webhub.get("/ludo", page)
webhub.get("/ludo/ws", ludo_engine.ws_handler)
webhub.start_soon()
