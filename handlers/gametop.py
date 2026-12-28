"""/topgamers: money won per game. /mystats: your numbers across all games."""
from html import escape

from pyrogram import filters, StopPropagation
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from core.bot import app
from database.mongo import db

PREFIXES = ["/", ".", "!"]
ELARA_ID = 8899359004

_NET = {"$subtract": [{"$ifNull": ["$gross_won", 0]}, {"$ifNull": ["$tax_paid", 0]}]}
# key: (label, collection, money-won expression)
GAMES = {
    "rps": ("✂️ ʀᴘꜱ", "rps_stats", _NET),
    "ttt": ("❌ ᴛɪᴄ ᴛᴀᴄ ᴛᴏᴇ", "ttt_stats", {"$ifNull": ["$ttt_total_coins_won", 0]}),
    "pixel": ("🟦 ᴘɪxᴇʟ", "pixelbattle_stats", _NET),
    "mafia": ("🕵️ ᴍᴀꜰɪᴀ", "mafia_stats", _NET),
    "syn": ("👑 ꜱʏɴᴅɪᴄᴀᴛᴇ", "shadow_stats", {"$ifNull": ["$total_coins_won", 0]}),
    "grid": ("🔠 ᴡᴏʀᴅɢʀɪᴅ", "wordgrid_stats", {"$ifNull": ["$coins_won", 0]}),
}


async def _totals(key, user_id=None):
    """{user_id: money won} for one game."""
    _label, collection, amount = GAMES[key]
    match = {"_id": user_id} if user_id else {"_id": {"$ne": ELARA_ID}}
    rows = db[collection].aggregate([{"$match": match}, {"$project": {"won": amount}}])
    return {r["_id"]: int(r["won"]) async for r in rows}


async def _board(key):
    totals = {}
    for game in (GAMES if key == "all" else [key]):
        for uid, won in (await _totals(game)).items():
            totals[uid] = totals.get(uid, 0) + won
    top = sorted((x for x in totals.items() if x[1] > 0), key=lambda x: -x[1])[:10]
    docs = {d["_id"]: d async for d in db["users"].find({"_id": {"$in": [u for u, _ in top]}})}
    title = "ᴀʟʟ ɢᴀᴍᴇꜱ" if key == "all" else GAMES[key][0]
    lines = [f"🏆 <b>ᴛᴏᴘ ɢᴀᴍᴇʀꜱ : {title}</b>\n"]
    for n, (uid, won) in enumerate(top, 1):
        doc = docs.get(uid, {})
        name = escape(doc.get("first_name") or str(uid))
        lines.append(f"{n}. {escape(doc.get('custom_emoji') or '👤')} "
                     f'<a href="tg://user?id={uid}">{name}</a> : <b>${won:,}</b>')
    if not top:
        lines.append("ɴᴏ ᴡɪɴɴɪɴɢꜱ ʏᴇᴛ.")
    buttons = [InlineKeyboardButton(label, callback_data=f"gt:{k}")
               for k, label in [("all", "🏆 ᴀʟʟ")] + [(k, v[0]) for k, v in GAMES.items()] if k != key]
    keys = InlineKeyboardMarkup([buttons[i:i + 2] for i in range(0, len(buttons), 2)])
    return "\n".join(lines), keys


@app.on_message(filters.command("topgamers", prefixes=PREFIXES), group=-1)
async def topgamers(_, m):
    if db is not None:
        text, keys = await _board("all")
        await m.reply(text, parse_mode=ParseMode.HTML, reply_markup=keys)
    raise StopPropagation


@app.on_callback_query(filters.regex(r"^gt:"))
async def topgamers_cb(_, q):
    key = q.data.split(":", 1)[1]
    if db is None or (key != "all" and key not in GAMES):
        return await q.answer()
    text, keys = await _board(key)
    await q.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=keys)
    await q.answer()


@app.on_message(filters.command("mystats", prefixes=PREFIXES), group=-1)
async def mystats(_, m):
    if not m.from_user or db is None:
        raise StopPropagation
    uid = m.from_user.id
    lines, total = [], 0
    for key, (label, collection, _amount) in GAMES.items():
        doc = await db[collection].find_one({"_id": uid}) or {}
        won = (await _totals(key, uid)).get(uid, 0)
        total += won
        played = doc.get("games_played", doc.get("games", 0))
        wins = doc.get("wins", doc.get("games_won", 0))
        if key == "ttt":
            wins = doc.get("ttt_wins", 0)
            played = wins + doc.get("ttt_losses", 0) + doc.get("ttt_draws", 0)
        elif key == "mafia":
            wins = sum(doc.get(f"{r}_wins", 0) for r in ("mafia", "detective", "doctor", "villager"))
        elif key == "syn":
            wins = sum(doc.get(f"wins_as_{r}", 0) for r in ("monarch", "strategist", "sentinel", "phantom"))
        lines.append(f"{label} : {played} ᴘʟᴀʏᴇᴅ, {wins} ᴡᴏɴ, <b>${won:,}</b>")
    for label, collection in (("🔤 ᴡᴏʀᴅꜱᴇᴇᴋ", "wordseek_stats"), ("🔗 ᴡᴏʀᴅᴄʜᴀɪɴ", "wordchain_stats")):
        doc = await db[collection].find_one({"_id": uid}) or {}
        lines.append(f"{label} : {doc.get('games_played', 0)} ᴘʟᴀʏᴇᴅ, {doc.get('games_won', 0)} ᴡᴏɴ, "
                     f"{doc.get('points', 0)} ᴘᴏɪɴᴛꜱ")
    await m.reply(f"📊 <b>ᴍʏ ꜱᴛᴀᴛꜱ</b>\n<blockquote>" + "\n".join(lines) +
                  f"</blockquote>\n💰 <b>ᴛᴏᴛᴀʟ ᴡᴏɴ : ${total:,}</b>", parse_mode=ParseMode.HTML)
    raise StopPropagation
