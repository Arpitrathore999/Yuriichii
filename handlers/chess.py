# --------------------------------------------------------------------------------
#  handlers/chess.py - /chess creates a fresh room + Mini App button, spectators can
#  watch and chat, ratings live in MongoDB, result message goes to the group.
#
#  Files:   handlers/chess.py       <- this file
#           core/chess_engine.py    <- chess_engine.py
#           core/webhub.py          <- webhub.py (shared web server, same as UNO)
#           webapp/chess-game.html  <- chess-game.html
#  Add "handlers.chess" to the module list in core/loader.py.
#
#  BotFather: /newapp -> your bot -> URL https://<your-domain>/chess -> short name "chess"
#  Env (optional): CHESS_APP_SHORT_NAME (default "chess"), CHESS_BANNER_URL (image link)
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
from core import chess_engine, webhub
from core.bot import app
from core.database import db
from core.leaderboard import record_result

logger = logging.getLogger(__name__)

PREFIXES = ["/", "!", "."]
BOT_USERNAME = (getattr(config, "BOT_USERNAME", "") or "OutlawXmusicBot").lstrip("@")
CHESS_APP_SHORT_NAME = os.getenv("CHESS_APP_SHORT_NAME", "chess")
CHESS_BANNER_URL = os.getenv("CHESS_BANNER_URL", "")

REASONS = {
    "checkmate": "checkmate",
    "resign": "resignation",
    "timeout": "timeout",
    "stalemate": "stalemate",
    "insufficient": "insufficient material",
    "repetition": "threefold repetition",
    "fifty": "the 50-move rule",
    "agreement": "agreement",
    "timeout_insufficient": "timeout vs insufficient material",
}


# ---------- ratings (MongoDB collection "chess_ratings") ----------
async def rating_load(uid: int) -> int:
    if db is None:
        return 1600
    d = await db["chess_ratings"].find_one({"_id": int(uid)})
    return int(d["rating"]) if d and "rating" in d else 1600


async def rating_save(uid: int, rating: int):
    if db is None:
        return
    await db["chess_ratings"].update_one(
        {"_id": int(uid)}, {"$set": {"rating": int(rating)}, "$inc": {"games": 1}}, upsert=True)


def _who(p) -> str:
    if not p:
        return "?"
    if p.get("verified") and p.get("uid", 0) > 0:
        return f'<a href="tg://user?id={int(p["uid"])}">{escape(p["name"])}</a>'
    return escape(p["name"])


def _rate(p, rated: bool) -> str:
    if not rated or not p or not p.get("verified"):
        return ""
    d = p["after"] - p["before"]
    return f" ({p['after']} {'+' if d >= 0 else '−'}{abs(d)})"


async def _record_leaderboard(s: dict):
    """Chess leaderboard (/leaders -> Chess tab): only games between 2 real players."""
    w, b, win = s["white"], s["black"], s["winner"]
    if not (w and b and w.get("verified") and b.get("verified") and w["uid"] != b["uid"]):
        return
    for p, c in ((w, "w"), (b, "b")):
        res = "draw" if win is None else ("win" if win == c else "loss")
        try:
            await record_result("chess", int(p["uid"]), p["name"], res,
                                extra={"rated": 1} if s["rated"] else None)
        except Exception as e:
            logger.warning("[CHESS leaderboard] %s: %s", type(e).__name__, e)


async def on_finish(s: dict):
    await _record_leaderboard(s)
    w, b, win, reason = s["white"], s["black"], s["winner"], s["reason"]
    if win == "w":
        head = f"🏆 {_who(w)} won"
    elif win == "b":
        head = f"🏆 {_who(b)} won"
    else:
        head = "🤝 Draw"
    how = REASONS.get(reason, reason)
    text = (
        "<b>♟ Chess — Game Over!</b>\n\n"
        f"⚪ {_who(w)}{_rate(w, s['rated'])}\n"
        f"⚫ {_who(b)}{_rate(b, s['rated'])}\n\n"
        f"{head} by <b>{how}</b> after {(s['plies'] + 1) // 2} moves.\n"
        f"⏱ {s['mins']}+{s.get('inc', 0)} · {'Rated' if s['rated'] else 'Casual'}\n\n"
        "Send /chess to play again."
    )
    targets = [s["chat_id"]] if s.get("chat_id") else [
        p["uid"] for p in (w, b) if p and p.get("verified")]
    for t in targets:
        try:
            await app.send_message(t, text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
        except Exception as e:
            logger.warning("[CHESS result msg] %s: %s", type(e).__name__, e)


chess_engine.configure(token=config.BOT_TOKEN, bot=BOT_USERNAME, app=CHESS_APP_SHORT_NAME,
                       on_finish=on_finish, rating_load=rating_load, rating_save=rating_save)


def build_invite_text(host: str, code: str) -> str:
    return (
        "<b>♟ Chess</b>\n"
        "Play chess with friends! Pick your time and color, then anyone can accept the game.\n\n"
        f"👑 Host: <b>{escape(host)}</b>\n"
        f"🎟 Room: <code>{code}</code>\n\n"
        "👀 Everyone else can <b>watch live and chat</b> in the same room.\n"
        "📈 Rated games change your rating (start: 1600)."
    )


@app.on_message(filters.command("chess", prefixes=PREFIXES))
async def chess_command(_, message: Message):
    # every /chess makes a brand-new room with a fresh code
    uid = message.from_user.id if message.from_user else None
    room = chess_engine.create_room(chat_id=message.chat.id, host_uid=uid)
    url = chess_engine.invite_link(room.code)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("Play Chess", url=url)]])
    host = message.from_user.first_name if message.from_user else "Player"
    text = build_invite_text(host, room.code)
    try:
        if CHESS_BANNER_URL:
            await message.reply_photo(CHESS_BANNER_URL, caption=text,
                                      parse_mode=ParseMode.HTML, reply_markup=kb)
        else:
            await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb,
                                     disable_web_page_preview=True)
    except Exception as e:
        logger.warning("[CHESS] send failed: %s: %s", type(e).__name__, e)
        await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


@app.on_message(filters.command(["chessrating", "crating"], prefixes=PREFIXES))
async def chess_rating_command(_, message: Message):
    if not message.from_user:
        return
    r = await rating_load(message.from_user.id)
    await message.reply_text(f"♟ Your chess rating: <b>{r}</b>", parse_mode=ParseMode.HTML)


# ---------- web routes (served by core/webhub.py) ----------
WEB_FILE = Path(__file__).resolve().parent.parent / "webapp" / "chess-game.html"


async def _web_chess(_request):
    if not WEB_FILE.exists():
        return web.Response(status=404, text="webapp/chess-game.html not found")
    return web.FileResponse(WEB_FILE, headers={"Cache-Control": "no-cache"})


webhub.get("/chess", _web_chess)
webhub.get("/chess-game.html", _web_chess)
webhub.get("/chess-ws", chess_engine.ws_handler)
webhub.on_start(chess_engine.cleanup_loop)
webhub.start_soon()
