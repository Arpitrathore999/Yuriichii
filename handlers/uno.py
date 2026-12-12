# --------------------------------------------------------------------------------
#  handlers/uno.py - /uno command, Play UNO Mini App button, rewards + group result
#
#  Setup:
#   1. Put uno-game.html at  <project root>/webapp/uno-game.html
#   2. Add "handlers.uno" to the module list in core/loader.py.
#   3. Railway: generate a public domain; Mini App URL = https://<domain>/uno
#      BotFather -> /newapp -> that URL -> short name "uno".
#   4. Optional env: UNO_APP_SHORT_NAME (default "uno"), UNO_BANNER_URL (image URL).
#
#  The game server calls:  await finish_game(chat_id, ranking, game_id)
#  ranking = players in finishing order, e.g.
#     [{"user_id": 123, "name": "Ali"}, {"user_id": 0, "name": "Yuna", "bot": True}, ...]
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
from core.bot import app
from core.database import add_coins, add_xp, ensure_user

logger = logging.getLogger(__name__)

PREFIXES = ["/", "!", "."]
BOT_USERNAME = (getattr(config, "BOT_USERNAME", "") or "OutlawXmusicBot").lstrip("@")
UNO_APP_SHORT_NAME = os.getenv("UNO_APP_SHORT_NAME", "uno")
UNO_BANNER_URL = os.getenv("UNO_BANNER_URL", "")
OWNER_ID = int(getattr(config, "OWNER_ID", 0) or 0)

# rank -> (coins, exp)
REWARDS = {
    1: (1000, 200),
    2: (500, 150),
    3: (250, 100),
    4: (0, 50),
}
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉", 4: "4️⃣"}

_PAID_GAMES = set()  # game_ids already paid out (stops double rewards)

# --------------------------------------------------------------------------------
#  Tiny web server: serves webapp/uno-game.html at /uno (Railway gives it a URL).
#  Starts by itself when this module is loaded - no change needed in main.py.
# --------------------------------------------------------------------------------
WEB_FILE = Path(__file__).resolve().parent.parent / "webapp" / "uno-game.html"
_web_started = False


async def _web_index(_request):
    # "/" also opens the game, so the Mini App works whatever URL is set in BotFather
    if WEB_FILE.exists():
        return web.FileResponse(WEB_FILE, headers={"Cache-Control": "no-cache"})
    return web.Response(text="UNO web app is running, but webapp/uno-game.html is missing.")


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
        site_app.router.add_get("/", _web_index)
        site_app.router.add_get("/uno", _web_game)
        site_app.router.add_get("/uno-game.html", _web_game)
        runner = web.AppRunner(site_app)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", port).start()
        print(f"[UNO] web app serving on port {port} -> /uno", flush=True)
    except Exception as e:
        logger.warning("[UNO web] could not start: %s: %s", type(e).__name__, e)


try:  # load_handlers() runs inside the bot's event loop, so this starts the server
    asyncio.get_running_loop().create_task(start_uno_web())
except RuntimeError:
    pass


def _mention(uid: int, name: str) -> str:
    return f'<a href="tg://user?id={int(uid)}">{escape(name or "Player")}</a>'


async def _ensure_record(uid: int, name: str):
    """Make sure the user has a DB record so add_coins / add_xp don't silently fail."""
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


async def _resolve_name(p: dict) -> str:
    """Use the given name; if empty, fetch the real name from Telegram."""
    name = (p.get("name") or "").strip()
    if name:
        return name
    try:
        u = await app.get_users(int(p["user_id"]))
        return (u.first_name or "Player").strip() or "Player"
    except Exception:
        return "Player"


def build_invite_text() -> str:
    return (
        "<b>🃏 UNO</b>\n"
        "Play UNO with friends! Classic card game with bots &amp; multiplayer.\n\n"
        "<b>🏆 Rewards</b>\n"
        "🥇 1st: <b>$1,000</b> + 200 EXP\n"
        "🥈 2nd: <b>$500</b> + 150 EXP\n"
        "🥉 3rd: <b>$250</b> + 100 EXP\n"
        "4️⃣ 4th: 50 EXP"
    )


@app.on_message(filters.command("uno", prefixes=PREFIXES))
async def uno_command(_, message: Message):
    chat_id = message.chat.id
    # Groups can't use web_app inline buttons, so open the Mini App through a direct link.
    url = f"https://t.me/{BOT_USERNAME}/{UNO_APP_SHORT_NAME}?startapp={chat_id}"
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("Play UNO", url=url)]])
    text = build_invite_text()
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


async def finish_game(chat_id: int, ranking: list, game_id: str = None) -> bool:
    """Pay rewards to human players and post the result message in the group."""
    if game_id:
        if game_id in _PAID_GAMES:
            return False
        _PAID_GAMES.add(game_id)

    lines = []
    for i, p in enumerate(ranking[:4], start=1):
        coins, exp = REWARDS.get(i, (0, 0))
        is_bot = bool(p.get("bot")) or not p.get("user_id")
        name = (p.get("name") or "Bot") if is_bot else await _resolve_name(p)
        uname = p.get("username")
        who = escape(name) + " 🤖" if is_bot else _mention(p["user_id"], name)
        if uname and not is_bot:
            who += f" (@{escape(uname.lstrip('@'))})"

        if not is_bot:
            uid = int(p["user_id"])
            await _ensure_record(uid, name)
            try:
                if coins:
                    await add_coins(uid, coins)
                if exp:
                    await add_xp(uid, exp)
            except Exception as e:
                logger.warning("[UNO payout] %s: %s", type(e).__name__, e)

        reward = f"+${coins:,} · +{exp} EXP" if coins else f"+{exp} EXP"
        if is_bot:
            reward = "no reward"
        lines.append(f"{MEDALS[i]} {who} — <b>{reward}</b>")

    text = (
        "<b>🃏 UNO — Game Over!</b>\n\n"
        f"👥 Players: <b>{min(len(ranking), 4)}</b>\n\n"
        + "\n".join(lines)
        + "\n\nGG everyone! Send /uno to play again."
    )
    try:
        await app.send_message(chat_id, text, parse_mode=ParseMode.HTML,
                               disable_web_page_preview=True)
    except Exception as e:
        logger.warning("[UNO result msg] %s: %s", type(e).__name__, e)
        return False
    return True


@app.on_message(filters.command("unotest", prefixes=PREFIXES))
async def uno_test(_, message: Message):
    """Owner only: simulate a finished game to test rewards + the result message."""
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    me = message.from_user
    ranking = [
        {"user_id": me.id, "name": me.first_name},
        {"name": "Yuna", "bot": True},
        {"name": "Kaito", "bot": True},
        {"name": "Mira", "bot": True},
    ]
    await finish_game(message.chat.id, ranking)
