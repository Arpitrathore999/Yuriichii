# --------------------------------------------------------------------------------
#  handlers/uno.py - /uno creates a fresh room, Mini App button, web+WebSocket
#  server, rewards and the group result message.
#
#  Files:   handlers/uno.py       <- this file
#           core/uno_engine.py    <- uno_engine.py
#           webapp/uno-game.html  <- uno-game.html
#  And add "handlers.uno" to the module list in core/loader.py.
#
#  Env (optional): UNO_APP_SHORT_NAME (default "uno"), UNO_BANNER_URL (image link)
# --------------------------------------------------------------------------------

import asyncio
import logging
import os
from html import escape
from pathlib import Path

from aiohttp import web
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

import config
from core import uno_engine
from core.bot import app
from core.database import add_coins, add_xp, ensure_user
from core.leaderboard import record_result

logger = logging.getLogger(__name__)

PREFIXES = ["/", "!", "."]
BOT_USERNAME = (getattr(config, "BOT_USERNAME", "") or "OutlawXmusicBot").lstrip("@")
UNO_APP_SHORT_NAME = os.getenv("UNO_APP_SHORT_NAME", "uno")
UNO_BANNER_URL = os.getenv("UNO_BANNER_URL", "")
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


def build_invite_text(host_name: str, code: str) -> str:
    return (
        "<b>🃏 UNO</b>\n"
        "Play UNO with friends! Classic card game with bots &amp; multiplayer.\n\n"
        f"👑 Host: <b>{escape(host_name)}</b>\n"
        f"🎟 Room: <code>{code}</code>\n\n"
        "<b>🏆 Rewards</b> (2+ real players)\n"
        "🥇 1st: <b>$1,000</b> + 200 EXP\n"
        "🥈 2nd: <b>$500</b> + 150 EXP\n"
        "🥉 3rd: <b>$250</b> + 100 EXP\n"
        "4️⃣ 4th: 50 EXP"
    )


@app.on_message(filters.command("uno", prefixes=PREFIXES))
async def uno_command(_, message: Message):
    # every /uno makes a brand-new room with a fresh code
    uid = message.from_user.id if message.from_user else None
    room = uno_engine.create_room(chat_id=message.chat.id, host_uid=uid)
    url = uno_engine.invite_link(room.code)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("Play UNO", url=url)]])
    host = message.from_user.first_name if message.from_user else "Player"
    text = build_invite_text(host, room.code)
    try:
        if UNO_BANNER_URL:
            await message.reply_photo(UNO_BANNER_URL, caption=text,
                                      parse_mode=ParseMode.HTML, reply_markup=kb)
        else:
            await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb,
                                     disable_web_page_preview=True)
    except Exception as e:
        logger.warning("[UNO] send failed: %s: %s", type(e).__name__, e)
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
#  Web server (Railway): / and /uno -> the game, /ws -> realtime rooms.
#  Starts by itself when this module loads, no change needed in main.py.
# --------------------------------------------------------------------------------
WEB_FILE = Path(__file__).resolve().parent.parent / "webapp" / "uno-game.html"
_web_started = False


async def _web_game(_request):
    if not WEB_FILE.exists():
        return web.Response(status=404, text="webapp/uno-game.html not found")
    return web.FileResponse(WEB_FILE, headers={"Cache-Control": "no-cache"})


async def start_uno_web():
    global _web_started
    if _web_started:
        return
    _web_started = True
    port = int(os.getenv("PORT", "8080"))
    try:
        site_app = web.Application()
        site_app.router.add_get("/", _web_game)
        site_app.router.add_get("/uno", _web_game)
        site_app.router.add_get("/uno-game.html", _web_game)
        site_app.router.add_get("/ws", uno_engine.ws_handler)
        runner = web.AppRunner(site_app)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", port).start()
        asyncio.ensure_future(uno_engine.cleanup_loop())
        print(f"[UNO] web app + realtime server on port {port}", flush=True)
    except Exception as e:
        logger.warning("[UNO web] could not start: %s: %s", type(e).__name__, e)


try:  # load_handlers() runs inside the bot's event loop, so this starts the server
    asyncio.get_running_loop().create_task(start_uno_web())
except RuntimeError:
    pass
