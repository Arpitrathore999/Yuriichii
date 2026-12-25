# --------------------------------------------------------------------------------
#  handlers/uno.py - /uno creates a fresh room, Mini App button, web+WebSocket
#  server, rewards and the group result message.
#
#  Files:   handlers/uno.py       <- this file
#           core/uno_engine.py    <- uno_engine.py
#           webapp/uno-game.html  <- uno-game.html
#           webapp/uno-banner.jpg <- picture shown by /uno
#  And add "handlers.uno" to the module list in core/loader.py.
#
#  Telegram Game mode (header shows "<player> is playing a game"):
#    @BotFather -> /newgame -> short name "unogame". Without it /uno sends the photo message.
#  Env (optional): UNO_GAME_SHORT_NAME, UNO_WEB_URL (default: Railway public domain), UNO_APP_SHORT_NAME (default "uno"), UNO_BANNER_URL (image link)
# --------------------------------------------------------------------------------

import asyncio
import json
import logging
import os
from html import escape
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from aiohttp import web
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

import config
from core import uno_engine, webhub
from core.bot import app
from core.database import add_coins, add_xp, ensure_user
from core.leaderboard import record_result
from database.mongo import db

logger = logging.getLogger(__name__)

PREFIXES = ["/", "!", "."]
BOT_USERNAME = (getattr(config, "BOT_USERNAME", "") or "OutlawXmusicBot").lstrip("@")
UNO_APP_SHORT_NAME = os.getenv("UNO_APP_SHORT_NAME", "uno")
UNO_BANNER_URL = os.getenv("UNO_BANNER_URL", "https://ik.imagekit.io/klirlaxnf/IMG_20261226_022054_607.jpg")
UNO_GAME_SHORT_NAME = os.getenv("UNO_GAME_SHORT_NAME", "ElaraUno")
_DOMAIN = os.getenv("RAILWAY_PUBLIC_DOMAIN", "")
UNO_WEB_URL = (os.getenv("UNO_WEB_URL", "") or (f"https://{_DOMAIN}" if _DOMAIN else "")).rstrip("/")
_GAME_ROOMS = {}  # (chat_id, message_id) of a game message -> room code
OWNER_ID = int(getattr(config, "OWNER_ID", 0) or 0)

# rank -> (coins, exp)
REWARDS = {1: (1000, 200), 2: (500, 150), 3: (250, 100), 4: (0, 50)}
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉", 4: "4️⃣"}

_PAID_GAMES = set()  # game_ids already paid out (stops double rewards)


def _mention(uid: int, name: str) -> str:
    return f'<a href="tg://user?id={int(uid)}">{escape(name or "Player")}</a>'


async def _ensure_record(uid: int, name: str):
    try:
        class _U:
            id = int(uid)
            first_name = name or "User"
            username = None
            is_bot = False
            language_code = "en"

        await ensure_user(_U())
    except Exception as e:
        logger.warning("[UNO ensure_user] %s: %s", type(e).__name__, e)


BANNER_FILE = Path(__file__).resolve().parent.parent / "webapp" / "uno-banner.jpg"


async def _add_group_score(chat_id: int, uid: int, name: str, coins: int):
    """Money won from UNO in one group -> the Top Players list of /uno."""
    if db is None or not chat_id or not uid or coins <= 0:
        return
    try:
        await db["uno_group_top"].update_one(
            {"_id": f"{int(chat_id)}:{int(uid)}"},
            {"$set": {"chat_id": int(chat_id), "user_id": int(uid), "name": name or "Player"},
             "$inc": {"earned": int(coins)}},
            upsert=True)
    except Exception as e:
        logger.warning("[UNO group top] %s: %s", type(e).__name__, e)


async def build_top_text(chat_id: int) -> str:
    rows = []
    if db is not None:
        try:
            rows = await db["uno_group_top"].find({"chat_id": int(chat_id)}).sort("earned", -1).limit(10).to_list(length=10)
        except Exception as e:
            logger.warning("[UNO group top] %s: %s", type(e).__name__, e)
    lines = "\n".join(f"{i}. {escape(r.get('name', 'Player')[:28])} – <b>{int(r.get('earned', 0))}</b>"
                      for i, r in enumerate(rows, start=1))
    return f"<blockquote><b>UNO</b>\n<b>Top Players</b>\n{lines or 'No winners yet, play the first game!'}</blockquote>"


async def _bot_api(method: str, payload: dict):
    def post():
        req = Request(f"https://api.telegram.org/bot{config.BOT_TOKEN}/{method}",
                      data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=20) as r:
            return json.loads(r.read())
    try:
        return (await asyncio.to_thread(post)).get("result")
    except Exception as e:
        detail = e.read().decode(errors="ignore")[:200] if hasattr(e, "read") else e
        print(f"[UNO game] {method}: {detail}", flush=True)
        return None


async def _send_game(message, text: str, code: str) -> bool:
    """Send the real Telegram Game message and write the Top Players list into it."""
    if not UNO_WEB_URL:
        print("[UNO game] no public URL, set UNO_WEB_URL", flush=True)
        return False
    payload = {"chat_id": message.chat.id, "game_short_name": UNO_GAME_SHORT_NAME,
               "reply_markup": {"inline_keyboard": [[{"text": "Play UNO", "callback_game": {}}]]}}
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


@app.on_callback_query(filters.create(lambda _, __, q: q.game_short_name == UNO_GAME_SHORT_NAME), group=-5)
async def uno_game_button(_, query):
    """"Play UNO" on a game message: open the room as this user."""
    user, msg = query.from_user, query.message
    chat_id = msg.chat.id if msg else None
    key = (chat_id, msg.id if msg else 0)
    code = _GAME_ROOMS.get(key)
    if code not in uno_engine.ROOMS:   # expired or bot restarted
        code = uno_engine.create_room(chat_id=chat_id, host_uid=user.id).code
        _GAME_ROOMS[key] = code
    token = uno_engine.game_token(user.id, (user.first_name or "Player")[:24], user.username, code)
    await query.answer(url=f"{UNO_WEB_URL}/uno?" + urlencode({"room": code, "u": token}))
    query.stop_propagation()


@app.on_message(filters.command("uno", prefixes=PREFIXES))
async def uno_command(_, message: Message):
    # every /uno makes a brand-new room with a fresh code
    uid = message.from_user.id if message.from_user else None
    room = uno_engine.create_room(chat_id=message.chat.id, host_uid=uid)
    url = uno_engine.invite_link(room.code)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("Play UNO", url=url)]])
    text = await build_top_text(message.chat.id)
    if await _send_game(message, text, room.code):
        return
    photo = UNO_BANNER_URL or (str(BANNER_FILE) if BANNER_FILE.exists() else "")
    if photo:
        try:
            # show_caption_above_media: list on top, picture under it, then the button
            return await message.reply_photo(photo, caption=text, parse_mode=ParseMode.HTML,
                                             show_caption_above_media=True, reply_markup=kb)
        except Exception as e:
            logger.warning("[UNO] photo failed: %s: %s", type(e).__name__, e)
    await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def _record_leaderboard(ranking: list):
    """Uno leaderboard: only real players, only when rewards apply (2+ real players).
    1st place = win, everyone else = loss (leaving the game counts as a loss too)."""
    for i, p in enumerate(ranking, start=1):
        uid = int(p.get("user_id") or 0)
        if p.get("bot") or not uid:
            continue
        coins = REWARDS.get(i, (0, 0))[0] if not p.get("gone") else 0
        try:
            await record_result(
                "uno", uid, p.get("name") or "Player",
                "win" if i == 1 else "loss",
                extra={"podium": 1 if i <= 3 and not p.get("gone") else 0, "earned": coins},
            )
        except Exception as e:
            logger.warning("[UNO leaderboard] %s: %s", type(e).__name__, e)


async def finish_game(chat_id, ranking: list, game_id: str = None, rewards: bool = True) -> bool:
    """Pay rewards to real players and post the result message.
    chat_id=None (room opened in a private chat) -> the result is sent to each player's DM."""
    if game_id:
        if game_id in _PAID_GAMES:
            return False
        _PAID_GAMES.add(game_id)

    lines = []
    for i, p in enumerate(ranking[:4], start=1):
        coins, exp = REWARDS.get(i, (0, 0))
        is_bot = bool(p.get("bot"))
        uid = int(p.get("user_id") or 0)
        gone = bool(p.get("gone"))
        name = p.get("name") or ("Bot" if is_bot else "Player")
        uname = p.get("username")

        if is_bot:
            who, reward = escape(name) + " 🤖", "no reward"
        elif not uid:
            who, reward = escape(name) + " (guest)", "no reward"
        else:
            who = _mention(uid, name)
            if uname:
                who += f" (@{escape(uname.lstrip('@'))})"
            reward = "left the game" if gone else "no reward"
            if rewards and not gone:
                await _ensure_record(uid, name)
                try:
                    if coins:
                        await add_coins(uid, coins)
                        await _add_group_score(chat_id, uid, name, coins)
                    if exp:
                        await add_xp(uid, exp)
                except Exception as e:
                    logger.warning("[UNO payout] %s: %s", type(e).__name__, e)
                reward = f"+${coins:,} · +{exp} EXP" if coins else f"+{exp} EXP"
        lines.append(f"{MEDALS[i]} {who} — <b>{reward}</b>")

    text = (
        "<b>🃏 UNO — Game Over!</b>\n\n"
        f"👥 Players: <b>{min(len(ranking), 4)}</b>\n\n"
        + "\n".join(lines)
        + ("\n\nGG everyone! Send /uno to play again." if rewards else
           "\n\nℹ️ Rewards are paid only when 2 or more real players play.")
    )
    if rewards:
        await _record_leaderboard(ranking)

    targets = [chat_id] if chat_id else [int(p["user_id"]) for p in ranking
                                         if p.get("user_id") and not p.get("bot")]
    ok = False
    for t in targets:
        try:
            await app.send_message(t, text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
            ok = True
        except Exception as e:
            logger.warning("[UNO result msg] %s: %s", type(e).__name__, e)
    return ok


uno_engine.configure(token=config.BOT_TOKEN, bot=BOT_USERNAME, app=UNO_APP_SHORT_NAME, on_finish=finish_game)


@app.on_message(filters.command("unotest", prefixes=PREFIXES))
async def uno_test(_, message: Message):
    """Owner only: simulate a finished game to test rewards + the result message."""
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    me = message.from_user
    ranking = [
        {"user_id": me.id, "name": me.first_name, "username": me.username},
        {"name": "Yuna", "bot": True},
        {"name": "Kaito", "bot": True},
        {"name": "Mira", "bot": True},
    ]
    await finish_game(message.chat.id, ranking, rewards=True)


# --------------------------------------------------------------------------------
#  Web routes (served by core/webhub.py): / and /uno -> the game, /ws -> realtime rooms.
# --------------------------------------------------------------------------------
WEB_FILE = Path(__file__).resolve().parent.parent / "webapp" / "uno-game.html"


async def _web_game(_request):
    if not WEB_FILE.exists():
        return web.Response(status=404, text="webapp/uno-game.html not found")
    return web.FileResponse(WEB_FILE, headers={"Cache-Control": "no-cache"})


webhub.get("/", _web_game)
webhub.get("/uno", _web_game)
webhub.get("/uno-game.html", _web_game)
webhub.get("/ws", uno_engine.ws_handler)
webhub.on_start(uno_engine.cleanup_loop)
webhub.start_soon()
