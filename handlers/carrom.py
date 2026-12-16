# --------------------------------------------------------------------------------
#  handlers/carrom.py - /carrom [amount]  ->  Carrom Club table (Mini App)
#
#    /carrom          free table : winner +500 edollars +100 XP, loser +0 edollars +50 XP
#    /carrom 500      bet table  : every real player pays 500 when the host starts,
#                                  winner team splits the pot, 10% goes to Elara
#
#  Result message is the same style as the card game: winner PFP + caption.
#
#  Files:   handlers/carrom.py         <- this file
#           core/carrom_engine.py      <- physics, rules, bots, rooms, websocket, payouts
#           core/webhub.py             <- shared web server (same as UNO / Chess)
#           webapp/carrom-game.html    <- the Mini App
#  BotFather: /newapp -> your bot -> URL https://<your-domain>/carrom -> short name "carrom"
#  Env (optional): CARROM_APP_SHORT_NAME (default "carrom"), CARROM_BANNER_URL,
#                  CARROM_WIN_COINS (500), CARROM_WIN_XP (100), CARROM_LOSE_XP (50),
#                  CARROM_FEE_PERCENT (10), CARROM_FREE_REQUIRE_PVP (0/1: pay the free
#                  500 only when both teams have a real player - stops bot farming)
# --------------------------------------------------------------------------------

import asyncio
import logging
import os
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from aiohttp import web
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

import config
from core import carrom_engine, webhub
from core.bot import app
from core.card_engine import ENTRY_FEE_MAX, ENTRY_FEE_MIN
from core.database import add_coins, add_xp, get_user, remove_coins
from core.leaderboard import record_result

logger = logging.getLogger(__name__)

PREFIXES = ["/", "!", "."]
ELARA_BOT_ID = 8899359004
BOT_USERNAME = (getattr(config, "BOT_USERNAME", "") or "ItzElaraBot").lstrip("@")
CARROM_APP_SHORT_NAME = os.getenv("CARROM_APP_SHORT_NAME", "carrom")
CARROM_BANNER_URL = os.getenv("CARROM_BANNER_URL", "")
WIN_COINS = int(os.getenv("CARROM_WIN_COINS", "500"))
WIN_XP = int(os.getenv("CARROM_WIN_XP", "100"))
LOSE_XP = int(os.getenv("CARROM_LOSE_XP", "50"))
FEE_PERCENT = int(os.getenv("CARROM_FEE_PERCENT", "10"))
FREE_REQUIRE_PVP = os.getenv("CARROM_FREE_REQUIRE_PVP", "0") == "1"
TEAM_NAMES = ["⚪ White", "⚫ Black"]


# ─── money helpers (same behaviour as the card game) ──────────────────────────
async def _balance(uid: int) -> int:
    doc = await get_user(int(uid))
    return int((doc or {}).get("coins", 0) or 0)


async def _credit(uid: int, amount: int) -> bool:
    if amount <= 0:
        return False
    try:
        return await add_coins(int(uid), int(amount))
    except Exception as e:
        logger.warning("[CARROM credit] %s: %s", type(e).__name__, e)
        return False


async def _credit_elara(amount: int) -> bool:
    if amount <= 0:
        return False
    try:
        from database.mongo import users as users_col
        col = users_col()
        if col is None:
            return False
        await col.update_one(
            {"_id": int(ELARA_BOT_ID)},
            {"$inc": {"coins": int(amount)}, "$set": {"updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )
        return True
    except Exception as e:
        logger.warning("[CARROM tax] %s: %s", type(e).__name__, e)
        return False


async def _charge(uids, amount):
    """Take `amount` from every uid. All-or-nothing. Returns the uids that could not pay."""
    failed = [u for u in uids if await _balance(u) < amount]
    if failed:
        return failed
    done = []
    for u in uids:
        if await remove_coins(int(u), int(amount)):
            done.append(u)
        else:
            for d in done:
                await _credit(d, amount)
            return [u]
    return []


async def _refund(uids, amount):
    for u in uids:
        await _credit(u, amount)


# ─── result message ───────────────────────────────────────────────────────────
def _who(p) -> str:
    if p.get("bot"):
        return f"🤖 {escape(p['name'])}"
    if p.get("verified") and (p.get("uid") or 0) > 0:
        return f'<a href="tg://user?id={int(p["uid"])}">{escape(p["name"])}</a>'
    return escape(p["name"])


async def _record_leaderboard(s: dict):
    """/leaders -> Carrom: only matches where BOTH teams have a real, verified player."""
    real = [[p for p in t if not p["bot"] and p["verified"] and p["uid"] and p["uid"] > 0] for t in s["teams"]]
    if not (real[0] and real[1]):
        return
    for k, members in enumerate(real):
        res = "win" if s["winner"] == k else "loss"
        pts = int(s["left"][1 - k]) if s["winner"] == k else 0
        for p in members:
            try:
                await record_result("carrom", int(p["uid"]), p["name"], res, points=pts)
            except Exception as e:
                logger.warning("[CARROM leaderboard] %s: %s", type(e).__name__, e)


async def _winner_photo(uid: int):
    path = None
    try:
        user = await app.get_users(int(uid))
        if user.photo:
            path = await app.download_media(user.photo.big_file_id, file_name=f"/tmp/elara_carrom_{uid}.jpg")
    except Exception as e:
        logger.warning("[CARROM photo1] %s", e)
    if not path:
        try:
            async for ph in app.get_chat_photos(int(uid), limit=1):
                path = await app.download_media(ph.file_id, file_name=f"/tmp/elara_carrom_{uid}.jpg")
                break
        except Exception as e:
            logger.warning("[CARROM photo2] %s", e)
    return path


async def on_finish(s: dict):
    await _record_leaderboard(s)
    win, left, bet = s["winner"], s["left"], int(s.get("bet") or 0)
    pay = carrom_engine.compute_payouts(s, WIN_COINS, WIN_XP, LOSE_XP, FEE_PERCENT)
    humans_pvp = bool(pay["losers"]) and bool(pay["winners"])
    if not bet and FREE_REQUIRE_PVP and not humans_pvp:
        pay["coins"] = {}
    for uid, amt in pay["coins"].items():
        await _credit(uid, amt)
    if pay["fee"]:
        await _credit_elara(pay["fee"])
    for uid, xp in pay["xp"].items():
        try:
            await add_xp(uid, xp)
        except Exception:
            pass

    win_names = ", ".join(_who(p) for p in s["teams"][win]) or "-"
    lines = "\n".join(
        f"• {TEAM_NAMES[k]}: {', '.join(_who(p) for p in s['teams'][k]) or '-'} — <code>{left[k]}</code>"
        for k in (0, 1))
    how = {"forfeit": "ꜰᴏʀꜰᴇɪᴛ", "queen": "ǫᴜᴇᴇɴ ɴᴏᴛ ᴄᴏᴠᴇʀᴇᴅ"}.get(s["reason"], "ᴄʟᴇᴀʀᴇᴅ ᴀʟʟ ᴄᴏɪɴꜱ")
    if bet:
        money = (f"💰 <b>ᴘᴏᴛ:</b> <code>{pay['pot']}</code>\n"
                 f"🏆 <b>ᴘʀɪᴢᴇ:</b> <code>{pay['prize']}</code>\n"
                 f"⚡ <b>xᴘ:</b> <code>+{WIN_XP}</code>\n"
                 f"💵 <b>ɢᴀᴍᴇ ꜰᴇᴇ ({FEE_PERCENT}%):</b> <code>{pay['fee']}</code>\n\n")
        again = f"<code>/carrom {bet}</code>"
    else:
        won = max(pay["coins"].values()) if pay["coins"] else 0
        money = (f"💰 <b>ᴘʀɪᴢᴇ:</b> <code>{won}</code>\n"
                 f"⚡ <b>xᴘ:</b> <code>+{WIN_XP}</code> <i>(ʟᴏꜱᴇʀꜱ +{LOSE_XP})</i>\n\n")
        again = "<code>/carrom</code>"
    text = (
        "🏁 <b>ɢᴀᴍᴇ ᴏᴠᴇʀ!</b>\n\n"
        f"🏆 <b>ᴡɪɴɴᴇʀ:</b> {win_names}\n"
        f"🎯 <b>ʀᴇꜱᴜʟᴛ:</b> {how}\n\n"
        f"🪙 <b>ᴄᴏɪɴꜱ ʟᴇꜰᴛ:</b>\n{lines}\n\n"
        f"{money}"
        f"👉 ᴘʟᴀʏ ᴀɢᴀɪɴ ᴜꜱɪɴɢ:\n{again}"
    )

    chat_id = s.get("chat_id")
    targets = [chat_id] if chat_id else [p["uid"] for p in pay["winners"] + pay["losers"]]
    photo = await _winner_photo(pay["winners"][0]["uid"]) if pay["winners"] else None
    default_img = (getattr(config, "CARD_WINNER_IMAGE", "") or getattr(config, "START_IMAGE_URL", "") or "").strip()
    for t in targets:
        sent = None
        for src in (photo, default_img):
            if not src or sent:
                continue
            try:
                sent = await app.send_photo(t, photo=src, caption=text, parse_mode=ParseMode.HTML)
            except Exception as e:
                logger.warning("[CARROM photo-send] %s: %s", type(e).__name__, e)
        if not sent:
            try:
                await app.send_message(t, text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
            except Exception as e:
                logger.warning("[CARROM text-send] %s: %s", type(e).__name__, e)
    if photo and os.path.exists(photo):
        try:
            os.remove(photo)
        except Exception:
            pass

    # short DM to each real player
    for p in pay["winners"] + pay["losers"]:
        won_it = p in pay["winners"]
        got = pay["coins"].get(p["uid"], 0)
        dm = ("🏆 <b>ʏᴏᴜ ᴡᴏɴ ᴄᴀʀʀᴏᴍ!</b>" if won_it else "🎯 <b>ᴄᴀʀʀᴏᴍ ᴏᴠᴇʀ.</b>") + \
             f"\n💰 <code>+{got}</code>  ⚡ <code>+{pay['xp'].get(p['uid'], 0)}</code> xᴘ"
        try:
            await app.send_message(p["uid"], dm, parse_mode=ParseMode.HTML)
        except Exception:
            pass


carrom_engine.configure(
    token=config.BOT_TOKEN, bot=BOT_USERNAME, app=CARROM_APP_SHORT_NAME, on_finish=on_finish,
    charge=_charge, refund=_refund,
    free_note=f"🏆 Win: +{WIN_COINS} edollars +{WIN_XP} XP · Lose: +0 +{LOSE_XP} XP",
)


# ─── /carrom ──────────────────────────────────────────────────────────────────
def build_invite_text(host: str, code: str, bet: int) -> str:
    prize = (f"💰 <b>ʙᴇᴛ:</b> <code>{bet}</code> ᴇᴀᴄʜ — ᴡɪɴɴᴇʀ ᴛᴀᴋᴇꜱ ᴛʜᴇ ᴘᴏᴛ ({FEE_PERCENT}% ꜰᴇᴇ ᴛᴏ ᴇʟᴀʀᴀ)\n"
             if bet else
             f"🏆 ᴡɪɴ: <code>+{WIN_COINS}</code> 💰 <code>+{WIN_XP}</code> xᴘ · ʟᴏꜱᴇ: <code>+{LOSE_XP}</code> xᴘ\n")
    return (
        "<b>🎯 ᴄᴀʀʀᴏᴍ ᴄʟᴜʙ</b>\n"
        "Pull back, aim and pocket your coins! 1 vs 1 or 2 vs 2 — empty seats are filled with bots.\n\n"
        f"👑 Host: <b>{escape(host)}</b>\n"
        f"🎟 Table: <code>{code}</code>\n"
        f"{prize}\n"
        "👀 Everyone else can <b>watch live and chat</b> at the same table.\n"
        "Clear your coins first to win. Tap below to join!"
    )


@app.on_message(filters.command("carrom", prefixes=PREFIXES))
async def carrom_command(_, message: Message):
    uid = message.from_user.id if message.from_user else None
    args = list(message.command or [])[1:]
    bet = 0
    if args:
        try:
            bet = int(args[0].replace(",", ""))
        except ValueError:
            return await message.reply("❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/carrom</code> ᴏʀ <code>/carrom &lt;amount&gt;</code>",
                                       parse_mode=ParseMode.HTML)
        if bet < ENTRY_FEE_MIN or bet > ENTRY_FEE_MAX:
            return await message.reply(
                f"❌ <b>ʙᴇᴛ ᴍᴜꜱᴛ ʙᴇ ʙᴇᴛᴡᴇᴇɴ</b> <code>{ENTRY_FEE_MIN}</code> ᴀɴᴅ <code>{ENTRY_FEE_MAX}</code>.",
                parse_mode=ParseMode.HTML)
        if not uid or await _balance(uid) < bet:
            return await message.reply("❌ <b>ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ʙᴀʟᴀɴᴄᴇ.</b>", parse_mode=ParseMode.HTML)

    room = carrom_engine.create_room(chat_id=message.chat.id, host_uid=uid, bet=bet)
    url = carrom_engine.invite_link(room.code)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🎯 Join table", url=url)]])
    host = message.from_user.first_name if message.from_user else "Player"
    text = build_invite_text(host, room.code, bet)
    try:
        if CARROM_BANNER_URL:
            await message.reply_photo(CARROM_BANNER_URL, caption=text, parse_mode=ParseMode.HTML, reply_markup=kb)
        else:
            await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb, disable_web_page_preview=True)
    except Exception as e:
        logger.warning("[CARROM] send failed: %s: %s", type(e).__name__, e)
        await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


# ─── web routes (served by core/webhub.py) ────────────────────────────────────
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
