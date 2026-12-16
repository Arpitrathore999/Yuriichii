# --------------------------------------------------------------------------------
#  handlers/carrom.py - /carrom creates a fresh Carrom room + Mini App button.
#  Lobby (1v1 / 2v2, bots Easy/Medium/Hard), live spectators, in-game chat, results
#  posted to the group, wins on the /leaders -> Carrom tab.
#
#  Files:   handlers/carrom.py         <- this file
#           core/carrom_engine.py      <- physics, rules, bots, rooms, websocket
#           core/webhub.py             <- shared web server (same as UNO / Chess)
#           webapp/carrom-game.html    <- the Mini App
#  Add "handlers.carrom" to the module list in core/loader.py.
#
#  BotFather: /newapp -> your bot -> URL https://<your-domain>/carrom -> short name "carrom"
#  Env (optional): CARROM_APP_SHORT_NAME (default "carrom"), CARROM_BANNER_URL (image link)
# --------------------------------------------------------------------------------

import logging
import os
from html import escape
from pathlib import Path

from aiohttp import web
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

import config
from core import carrom_engine, webhub
from core.bot import app
from core.leaderboard import record_result

logger = logging.getLogger(__name__)

PREFIXES = ["/", "!", "."]
BOT_USERNAME = (getattr(config, "BOT_USERNAME", "") or "OutlawXmusicBot").lstrip("@")
CARROM_APP_SHORT_NAME = os.getenv("CARROM_APP_SHORT_NAME", "carrom")
CARROM_BANNER_URL = os.getenv("CARROM_BANNER_URL", "")
TEAM_NAMES = ["⚪ White", "⚫ Black"]


def _who(p) -> str:
    if p.get("bot"):
        return f"🤖 {escape(p['name'])}"
    if p.get("verified") and p.get("uid", 0) > 0:
        return f'<a href="tg://user?id={int(p["uid"])}">{escape(p["name"])}</a>'
    return escape(p["name"])


async def _record_leaderboard(s: dict):
    """Carrom leaderboard (/leaders -> Carrom tab): only matches where BOTH teams have
    at least one real, verified player (solo-vs-bots games are practice, not counted)."""
    teams = s["teams"]
    real = [[p for p in t if not p["bot"] and p["verified"] and p["uid"] and p["uid"] > 0] for t in teams]
    if not (real[0] and real[1]):
        return
    for k, members in enumerate(real):
        res = "win" if s["winner"] == k else "loss"
        pts = int(s["left"][1 - k]) if s["winner"] == k else 0   # winner earns the coins the other team had left
        for p in members:
            try:
                await record_result("carrom", int(p["uid"]), p["name"], res, points=pts)
            except Exception as e:
                logger.warning("[CARROM leaderboard] %s: %s", type(e).__name__, e)


async def on_finish(s: dict):
    await _record_leaderboard(s)
    win, left = s["winner"], s["left"]
    lines = []
    for k in (0, 1):
        names = ", ".join(_who(p) for p in s["teams"][k]) or "-"
        lines.append(f"{TEAM_NAMES[k]}: {names} — <b>{left[k]}</b> coins left")
    how = {"forfeit": "forfeit", "queen": "the other team cleared before covering the queen"}.get(
        s["reason"], "clearing all coins first")
    text = (
        "<b>🎯 Carrom — Match Over!</b>\n\n" + "\n".join(lines) + "\n\n"
        f"🏆 <b>{TEAM_NAMES[win]}</b> won by {how}.\n"
        f"🎮 {s['mode'].replace('v', ' vs ')}\n\nSend /carrom to play again."
    )
    targets = [s["chat_id"]] if s.get("chat_id") else [
        p["uid"] for t in s["teams"] for p in t if not p["bot"] and p["verified"]]
    for t in targets:
        try:
            await app.send_message(t, text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
        except Exception as e:
            logger.warning("[CARROM result msg] %s: %s", type(e).__name__, e)


carrom_engine.configure(token=config.BOT_TOKEN, bot=BOT_USERNAME, app=CARROM_APP_SHORT_NAME,
                        on_finish=on_finish)


def build_invite_text(host: str, code: str) -> str:
    return (
        "<b>🎯 Carrom Club</b>\n"
        "Pull back, aim and pocket your coins! Play 1 vs 1 or 2 vs 2 — empty seats are filled with bots.\n\n"
        f"👑 Host: <b>{escape(host)}</b>\n"
        f"🎟 Table: <code>{code}</code>\n\n"
        "👀 Everyone else can <b>watch live and chat</b> at the same table.\n"
        "🏆 Clear your coins first to win. Tap below to join!"
    )


@app.on_message(filters.command("carrom", prefixes=PREFIXES))
async def carrom_command(_, message: Message):
    # every /carrom makes a brand-new table with a fresh code
    uid = message.from_user.id if message.from_user else None
    room = carrom_engine.create_room(chat_id=message.chat.id, host_uid=uid)
    url = carrom_engine.invite_link(room.code)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🎯 Join table", url=url)]])
    host = message.from_user.first_name if message.from_user else "Player"
    text = build_invite_text(host, room.code)
    try:
        if CARROM_BANNER_URL:
            await message.reply_photo(CARROM_BANNER_URL, caption=text,
                                      parse_mode=ParseMode.HTML, reply_markup=kb)
        else:
            await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb,
                                     disable_web_page_preview=True)
    except Exception as e:
        logger.warning("[CARROM] send failed: %s: %s", type(e).__name__, e)
        await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


# ---------- web routes (served by core/webhub.py) ----------
WEB_FILE = Path(__file__).resolve().parent.parent / "webapp" / "carrom-game.html"


async def _web_carrom(_request):
    if not WEB_FILE.exists():
        return web.Response(status=404, text="webapp/carrom-game.html not found")
    return web.FileResponse(WEB_FILE, headers={"Cache-Control": "no-cache"})


webhub.get("/carrom", _web_carrom)
webhub.get("/carrom-game.html", _web_carrom)
webhub.get("/carrom-ws", carrom_engine.ws_handler)
webhub.on_start(carrom_engine.cleanup_loop)
webhub.start_soon()
