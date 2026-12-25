# handlers/ludo.py - /ludo lobby link, web routes, rewards, leaderboard
from html import escape
from pathlib import Path
import os
from aiohttp import web
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from core import ludo_engine, webhub
from core.bot import app
from core.database import add_coins, add_xp
from core.leaderboard import record_result
from handlers.uno import BOT_USERNAME, PREFIXES, REWARDS, MEDALS, _ensure_record

SHORT = os.getenv("LUDO_APP_SHORT_NAME", "ludo")

@app.on_message(filters.command("ludo", prefixes=PREFIXES))
async def ludo_command(_, message):
    room = ludo_engine.create_room(message.chat.id)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🎲 Play Ludo", url=f"https://t.me/{BOT_USERNAME}/{SHORT}?startapp={room.code}")]])
    host = message.from_user.first_name if message.from_user else "Player"
    await message.reply_text(
        f"<b>🎲 LUDO</b>\n👑 Host: <b>{escape(host)}</b>\n🎟 Room: <code>{room.code}</code>\n\n"
        "2-4 players, AI bots available.\n🥇 $1,000 · 🥈 $500 · 🥉 $250 (2+ real players)",
        parse_mode=ParseMode.HTML, reply_markup=kb)

async def finish(chat_id, ranking, rewards):
    lines = []
    for i, p in enumerate(ranking, 1):
        uid, coins, xp = p["user_id"], *REWARDS[i]
        line = f"{MEDALS[i]} {escape(p['name'])}" + (" 🤖" if p["bot"] else "")
        if rewards and uid:
            try:
                await _ensure_record(uid, p["name"])
                if p["gone"]: coins = xp = 0
                if coins: await add_coins(uid, coins)
                if xp: await add_xp(uid, xp)
                await record_result("ludo", uid, p["name"], "win" if i == 1 else "loss", extra={"earned": coins})
                line += f" — +${coins:,} · +{xp} EXP"
            except Exception as e:
                print("[LUDO payout]", type(e).__name__, e, flush=True)
        lines.append(line)
    if chat_id:
        await app.send_message(chat_id, "<b>🎲 LUDO — Game Over!</b>\n\n" + "\n".join(lines), parse_mode=ParseMode.HTML)

ludo_engine.CFG.update(on_finish=finish, bot=BOT_USERNAME, app=SHORT)
PAGE = Path(__file__).resolve().parent.parent / "webapp" / "ludo-game.html"

async def page(_):
    return web.FileResponse(PAGE, headers={"Cache-Control": "no-cache"})

webhub.get("/ludo", page)
webhub.get("/ludo/ws", ludo_engine.ws_handler)
webhub.start_soon()
