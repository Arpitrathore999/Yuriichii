# --------------------------------------------------------------------------------
#  Elara © 2026
#  handlers/wordgrid.py — 🔠 WordGrid Telegram handlers
#  (game logic / board / renderer live in core/wordgrid_engine.py)
# --------------------------------------------------------------------------------

from __future__ import annotations

import asyncio
import io
from datetime import datetime, timedelta, timezone

from pyrogram import filters
from pyrogram.enums import ChatMemberStatus, ChatType, ParseMode
from pyrogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
    InputMediaPhoto, Message,
)

from core.bot import app
from core.database import add_coins, get_user, remove_coins
from core.wordgrid_engine import (
    ELARA_BOT_ID, HINT_COST, ACTIVE_GAMES, WordGridGame,
    _render_grid_image, build_board, check_guess, create_game,
    delete_saved_game, get_game, load_games, recent_words,
    remember_words, remove_game, save_game, words_per_board,
)
from database.mongo import db

PREFIXES = ["/", "!", "."]
TAX_PERCENT = 10
MIN_WAGER = 10
LOBBY_SECONDS = 60
IDLE_HINT_SECONDS = 5 * 60
IDLE_END_SECONDS = 10 * 60
REFRESH_COOLDOWN = 3

_locks: dict[int, asyncio.Lock] = {}
_lobby_tasks: dict[int, asyncio.Task] = {}
_last_refresh: dict[int, float] = {}
_bg_started = False


def _lock(chat_id: int) -> asyncio.Lock:
    lk = _locks.get(int(chat_id))
    if lk is None:
        lk = _locks[int(chat_id)] = asyncio.Lock()
    return lk


# ══════════════════════════════════════════════════════════════════════════════
#  HELPERS
# ══════════════════════════════════════════════════════════════════════════════
def _esc(v) -> str:
    return str(v or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _name(user) -> str:
    return (getattr(user, "first_name", None) or getattr(user, "username", None)
            or str(getattr(user, "id", "User")))


def _mention(uid: int, name: str) -> str:
    return f'<a href="tg://user?id={int(uid)}">{_esc(name)}</a>'


def _is_group(message: Message) -> bool:
    return bool(message.chat) and message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP)


async def _reply(message: Message, text: str, **kw):
    kw.setdefault("parse_mode", ParseMode.HTML)
    try:
        return await message.reply(text, **kw)
    except Exception as e:
        print(f"[WordGrid reply] {type(e).__name__}: {e}", flush=True)
        return None


async def _send(chat_id: int, text: str, **kw):
    kw.setdefault("parse_mode", ParseMode.HTML)
    try:
        return await app.send_message(chat_id, text, **kw)
    except Exception as e:
        print(f"[WordGrid send] {type(e).__name__}: {e}", flush=True)
        return None


async def _balance(uid: int) -> int:
    try:
        doc = await get_user(int(uid))
        return int((doc or {}).get("coins", 0) or 0)
    except Exception:
        return 0


async def _ensure_user(user) -> None:
    try:
        from database.users import ensure_user
        await ensure_user(user)
    except Exception as e:
        print(f"[WordGrid ensure_user] {type(e).__name__}: {e}", flush=True)


async def _pay(uid: int, amount: int) -> bool:
    if amount <= 0:
        return True
    try:
        if await add_coins(int(uid), int(amount)):
            return True
    except Exception as e:
        print(f"[WordGrid pay] {type(e).__name__}: {e}", flush=True)
    try:
        from database.mongo import users as users_col
        col = users_col()
        if col is not None:
            await col.update_one({"_id": int(uid)}, {"$inc": {"coins": int(amount)}}, upsert=True)
            return True
    except Exception as e:
        print(f"[WordGrid pay fallback] {type(e).__name__}: {e}", flush=True)
    return False


async def _credit_elara(amount: int) -> None:
    if amount > 0:
        await _pay(ELARA_BOT_ID, amount)


async def _is_admin(chat_id: int, user_id: int) -> bool:
    try:
        m = await app.get_chat_member(chat_id, user_id)
        return m.status in (ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR)
    except Exception:
        return False


async def _ensure_bg() -> None:
    """Restore saved games + start the idle watcher (first use, needs a running loop)."""
    global _bg_started
    if _bg_started:
        return
    _bg_started = True
    try:
        await load_games()
    except Exception as e:
        print(f"[WordGrid] restore failed: {type(e).__name__}: {e}", flush=True)
    asyncio.create_task(_idle_watcher())


# ══════════════════════════════════════════════════════════════════════════════
#  STATS
# ══════════════════════════════════════════════════════════════════════════════
async def _stat_inc(uid: int, name: str, **inc) -> None:
    if db is None:
        return
    try:
        await db["wordgrid_stats"].update_one(
            {"_id": int(uid)}, {"$inc": inc, "$set": {"name": name}}, upsert=True)
    except Exception as e:
        print(f"[WordGrid stats] {type(e).__name__}: {e}", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  RENDERING
# ══════════════════════════════════════════════════════════════════════════════
def _caption(game: WordGridGame) -> str:
    kind = "ʜᴀʀᴅ" if game.hard else "ɴᴏʀᴍᴀʟ"
    head = f"🔠 <b>ᴡᴏʀᴅ ɢʀɪᴅ</b> · {kind}"
    if game.mode == "wager":
        head += f" · 💰 <code>{game.wager * max(1, len(game.confirmed))}</code>"
    lines = [head, f"✅ <code>{len(game.solved_indices)}/{len(game.words)}</code>", ""]
    for i, w in enumerate(sorted(range(len(game.words)), key=lambda k: (len(game.words[k]), game.words[k]))):
        idx = w
        word = game.words[idx]
        if idx in game.solved_indices:
            by = game.names.get(game.solved_by.get(idx, 0), "")
            lines.append(f"<s>{_esc(word)}</s> ✔ <i>{_esc(by)}</i>")
        else:
            lines.append(f"<code>{_esc(word)}</code>")
    lines.append("")
    lines.append("<i>ꜱᴇɴᴅ ᴀ ᴡᴏʀᴅ ᴀꜱ ꜱᴏᴏɴ ᴀꜱ ʏᴏᴜ ꜱᴘᴏᴛ ɪᴛ · ᴛᴀᴘ ʀᴇꜰʀᴇꜱʜ ᴛᴏ ꜱᴇᴇ ꜰᴏᴜɴᴅ ᴡᴏʀᴅꜱ</i>")
    return "\n".join(lines)


def _kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔄 ʀᴇꜰʀᴇꜱʜ ɢʀɪᴅ", callback_data="wg_refresh")]])


async def _image(game: WordGridGame) -> bytes:
    done = {game.words[i] for i in game.solved_indices}
    solved = [p for p in game.placements if p["word"] in done]
    return await asyncio.to_thread(_render_grid_image, game.grid, solved, game.hard)


async def _send_board(chat_id: int, game: WordGridGame, reply_to: int | None = None):
    data = await _image(game)
    bio = io.BytesIO(data)
    bio.name = "wordgrid.png"
    msg = await app.send_photo(chat_id, bio, caption=_caption(game), parse_mode=ParseMode.HTML,
                               reply_markup=_kb(), reply_to_message_id=reply_to)
    game.message_id = msg.id
    return msg


# ══════════════════════════════════════════════════════════════════════════════
#  GAME START / LOBBY
# ══════════════════════════════════════════════════════════════════════════════
async def _begin_playing(game: WordGridGame, reply_to: int | None = None) -> bool:
    try:
        recent = await recent_words()
        words, grid, placements = await asyncio.to_thread(build_board, game.hard, recent)
    except Exception as e:
        print(f"[WordGrid build] {type(e).__name__}: {e}", flush=True)
        return False
    game.words, game.grid, game.placements = words, grid, placements
    game.state = "playing"
    game.last_activity = datetime.now(timezone.utc)
    game.started_at = game.last_activity
    await remember_words(words)
    try:
        await _send_board(game.chat_id, game, reply_to)
    except Exception as e:
        print(f"[WordGrid send board] {type(e).__name__}: {e}", flush=True)
        return False
    await save_game(game)
    return True


async def _new_free(message: Message, hard: bool):
    if not _is_group(message) or not message.from_user:
        return await _reply(message, "❌ <b>ᴡᴏʀᴅ ɢʀɪᴅ ᴏɴʟʏ ᴡᴏʀᴋꜱ ɪɴ ɢʀᴏᴜᴘꜱ.</b>")
    await _ensure_bg()
    async with _lock(message.chat.id):
        if get_game(message.chat.id):
            return await _reply(message, "⚠️ <b>ᴀ ɢʀɪᴅ ɢᴀᴍᴇ ɪꜱ ᴀʟʀᴇᴀᴅʏ ʀᴜɴɴɪɴɢ.</b>\n<i>ꜰɪɴɪꜱʜ ɪᴛ ᴏʀ ᴜꜱᴇ</i> <code>/gridend</code>")
        game = create_game(message.chat.id, mode="free", hard=hard,
                           starter_id=message.from_user.id, starter_name=_name(message.from_user))
        if not await _begin_playing(game, message.id):
            remove_game(message.chat.id)
            return await _reply(message, "❌ <b>ᴄᴏᴜʟᴅ ɴᴏᴛ ᴄʀᴇᴀᴛᴇ ᴀ ʙᴏᴀʀᴅ. ᴛʀʏ ᴀɢᴀɪɴ.</b>")


async def _new_wager(message: Message, hard: bool):
    if not _is_group(message) or not message.from_user:
        return await _reply(message, "❌ <b>ᴡᴏʀᴅ ɢʀɪᴅ ᴏɴʟʏ ᴡᴏʀᴋꜱ ɪɴ ɢʀᴏᴜᴘꜱ.</b>")
    await _ensure_bg()
    cmd = "gridhard" if hard else "grid"
    try:
        amount = int(message.command[1].replace(",", ""))
    except Exception:
        return await _reply(message, f"❌ <b>ᴜꜱᴀɢᴇ:</b> <code>/{cmd} &lt;amount&gt;</code>")
    if amount < MIN_WAGER:
        return await _reply(message, f"❌ <b>ᴍɪɴɪᴍᴜᴍ ᴡᴀɢᴇʀ ɪꜱ</b> <code>{MIN_WAGER}</code>.")
    if db is None:
        return await _reply(message, "❌ <b>ᴡᴀɢᴇʀ ɢᴀᴍᴇꜱ ɴᴇᴇᴅ ᴛʜᴇ ᴅᴀᴛᴀʙᴀꜱᴇ.</b>")

    uid = message.from_user.id
    async with _lock(message.chat.id):
        if get_game(message.chat.id):
            return await _reply(message, "⚠️ <b>ᴀ ɢʀɪᴅ ɢᴀᴍᴇ ɪꜱ ᴀʟʀᴇᴀᴅʏ ʀᴜɴɴɪɴɢ.</b>")
        await _ensure_user(message.from_user)
        bal = await _balance(uid)
        if bal < amount:
            return await _reply(message, f"⚡ <b>ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ʙᴀʟᴀɴᴄᴇ.</b> ʏᴏᴜ ʜᴀᴠᴇ <code>{bal}</code>.")
        if not await remove_coins(uid, amount):
            return await _reply(message, "❌ <b>ꜰᴀɪʟᴇᴅ ᴛᴏ ᴅᴇᴅᴜᴄᴛ ᴡᴀɢᴇʀ.</b>")
        game = create_game(message.chat.id, mode="wager", hard=hard, wager=amount,
                           starter_id=uid, starter_name=_name(message.from_user))
        game.confirmed.add(uid)
        game.participants.add(uid)
        game.names[uid] = _name(message.from_user)
        game.mentions[uid] = _mention(uid, _name(message.from_user))
        text = _lobby_text(game)
        msg = await _reply(message, text, reply_markup=_lobby_kb())
        if msg:
            game.lobby_message_id = msg.id
        await save_game(game)
    _lobby_tasks[message.chat.id] = asyncio.create_task(_lobby_timer(message.chat.id))


def _lobby_text(game: WordGridGame) -> str:
    kind = "ʜᴀʀᴅ" if game.hard else "ɴᴏʀᴍᴀʟ"
    players = "\n".join(f"• {game.mentions.get(u) or u}" for u in game.confirmed)
    return (
        f"💰 <b>ᴡᴏʀᴅ ɢʀɪᴅ ᴡᴀɢᴇʀ</b> · {kind}\n\n"
        f"🎟 <b>ᴇɴᴛʀʏ:</b> <code>{game.wager}</code>\n"
        f"🏆 <b>ᴘᴏᴏʟ:</b> <code>{game.wager * len(game.confirmed)}</code> ({100 - TAX_PERCENT}% ᴛᴏ ᴡɪɴɴᴇʀ)\n\n"
        f"<b>ᴘʟᴀʏᴇʀꜱ ({len(game.confirmed)}):</b>\n{players}\n\n"
        f"<i>ꜱᴛᴀʀᴛꜱ ɪɴ {LOBBY_SECONDS}ꜱ · ɴᴇᴇᴅꜱ 2+ ᴘʟᴀʏᴇʀꜱ</i>"
    )


def _lobby_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("➕ ᴊᴏɪɴ", callback_data="wg_join"),
        InlineKeyboardButton("▶️ ꜱᴛᴀʀᴛ", callback_data="wg_start"),
    ]])


async def _join(chat_id: int, user) -> tuple[bool, str]:
    async with _lock(chat_id):
        game = get_game(chat_id)
        if not game or game.state != "lobby":
            return False, "ɴᴏ ᴡᴀɢᴇʀ ʟᴏʙʙʏ ᴏᴘᴇɴ."
        uid = user.id
        if uid in game.confirmed:
            return False, "ʏᴏᴜ ᴀʀᴇ ᴀʟʀᴇᴀᴅʏ ɪɴ."
        await _ensure_user(user)
        if await _balance(uid) < game.wager:
            return False, "ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ʙᴀʟᴀɴᴄᴇ."
        if not await remove_coins(uid, game.wager):
            return False, "ꜰᴀɪʟᴇᴅ ᴛᴏ ᴅᴇᴅᴜᴄᴛ ᴡᴀɢᴇʀ."
        game.confirmed.add(uid)
        game.participants.add(uid)
        game.names[uid] = _name(user)
        game.mentions[uid] = _mention(uid, _name(user))
        await save_game(game)
        if game.lobby_message_id:
            try:
                await app.edit_message_text(chat_id, game.lobby_message_id, _lobby_text(game),
                                            parse_mode=ParseMode.HTML, reply_markup=_lobby_kb())
            except Exception:
                pass
        return True, "ᴊᴏɪɴᴇᴅ!"


async def _refund_all(game: WordGridGame) -> None:
    for uid in list(game.confirmed):
        await _pay(uid, game.wager)


async def _start_wager(chat_id: int) -> None:
    async with _lock(chat_id):
        game = get_game(chat_id)
        if not game or game.state != "lobby":
            return
        if len(game.confirmed) < 2:
            await _refund_all(game)
            remove_game(chat_id)
            await delete_saved_game(chat_id)
            await _send(chat_id, "🚫 <b>ᴡᴀɢᴇʀ ᴄᴀɴᴄᴇʟʟᴇᴅ</b> — ɴᴏᴛ ᴇɴᴏᴜɢʜ ᴘʟᴀʏᴇʀꜱ. ᴇɴᴛʀɪᴇꜱ ʀᴇꜰᴜɴᴅᴇᴅ.")
            return
        if not await _begin_playing(game):
            await _refund_all(game)
            remove_game(chat_id)
            await delete_saved_game(chat_id)
            await _send(chat_id, "❌ <b>ʙᴏᴀʀᴅ ᴇʀʀᴏʀ — ᴇɴᴛʀɪᴇꜱ ʀᴇꜰᴜɴᴅᴇᴅ.</b>")


async def _lobby_timer(chat_id: int) -> None:
    try:
        await asyncio.sleep(LOBBY_SECONDS)
        await _start_wager(chat_id)
    except asyncio.CancelledError:
        pass
    finally:
        _lobby_tasks.pop(chat_id, None)


# ══════════════════════════════════════════════════════════════════════════════
#  FINISH
# ══════════════════════════════════════════════════════════════════════════════
def _scoreboard(game: WordGridGame) -> str:
    if not game.scores:
        return "<i>ɴᴏ ᴏɴᴇ ꜱᴄᴏʀᴇᴅ.</i>"
    medals = ["🥇", "🥈", "🥉"]
    rows = sorted(game.scores.items(), key=lambda kv: -kv[1])
    return "\n".join(
        f"{medals[i] if i < 3 else '▫️'} {game.mentions.get(u) or _esc(game.names.get(u, u))}"
        f" — <code>{s}</code> ᴘᴛꜱ" for i, (u, s) in enumerate(rows[:10]))


async def _finish(game: WordGridGame, reason: str) -> None:
    """Caller must hold the chat lock."""
    if game.state == "finished":
        return
    game.state = "finished"
    chat_id = game.chat_id
    extra = ""
    if game.mode == "wager" and not game.payout_done:
        game.payout_done = True
        pool = game.wager * len(game.confirmed)
        top = max(game.scores.values(), default=0)
        if top <= 0:
            await _refund_all(game)
            extra = "\n\n💸 <i>ɴᴏ ꜱᴄᴏʀᴇ — ᴇɴᴛʀɪᴇꜱ ʀᴇꜰᴜɴᴅᴇᴅ.</i>"
        else:
            winners = [u for u, s in game.scores.items() if s == top and u in game.confirmed]
            tax = pool * TAX_PERCENT // 100
            share = (pool - tax) // max(1, len(winners))
            for u in winners:
                await _pay(u, share)
            await _credit_elara(pool - share * len(winners))
            wn = ", ".join(game.mentions.get(u) or str(u) for u in winners)
            extra = f"\n\n💰 <b>ᴡɪɴɴᴇʀ:</b> {wn} — <code>{share}</code> ᴄᴏɪɴꜱ"
    if game.scores:
        top_uid = max(game.scores, key=lambda u: game.scores[u])
        await _stat_inc(top_uid, game.names.get(top_uid, ""), games_won=1)
    for u in game.scores:
        await _stat_inc(u, game.names.get(u, ""), games_played=1)
    try:
        data = await asyncio.to_thread(_render_grid_image, game.grid, game.placements, game.hard)
        bio = io.BytesIO(data)
        bio.name = "wordgrid_final.png"
        await app.send_photo(chat_id, bio, caption=f"{reason}\n\n{_scoreboard(game)}{extra}",
                             parse_mode=ParseMode.HTML)
    except Exception:
        await _send(chat_id, f"{reason}\n\n{_scoreboard(game)}{extra}")
    remove_game(chat_id)
    await delete_saved_game(chat_id)


# ══════════════════════════════════════════════════════════════════════════════
#  GUESSING
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.group & filters.text, group=11)
async def wordgrid_guess(_, message: Message):
    if not message.from_user or message.from_user.is_bot or not message.text:
        return
    text = message.text.strip()
    if not text or text[0] in PREFIXES or not text.isalpha() or not text.isascii():
        return
    game = get_game(message.chat.id)
    if not game or not game.is_playing():
        return
    if game.mode == "wager" and message.from_user.id not in game.confirmed:
        return
    if check_guess(game, text) is None:
        return
    async with _lock(message.chat.id):
        game = get_game(message.chat.id)
        if not game or not game.is_playing():
            return
        idx = check_guess(game, text)
        if idx is None or idx in game.solved_indices:
            return
        u = message.from_user
        pts = game.solve_word(idx, u.id, _name(u), _mention(u.id, _name(u)))
        await _stat_inc(u.id, _name(u), words=1, points=pts)
        try:
            await message.react("🎉")
        except Exception:
            pass
        if game.all_solved():
            await _reply(message, f"✅ <code>{_esc(game.words[idx])}</code> <b>+{pts}</b>")
            await _finish(game, "🏁 <b>ᴀʟʟ ᴡᴏʀᴅꜱ ꜰᴏᴜɴᴅ!</b>")
            return
        left = len(game.words) - len(game.solved_indices)
        await _reply(message, f"✅ <code>{_esc(game.words[idx])}</code> <b>+{pts}</b> · {left} ʟᴇꜰᴛ")
        await save_game(game)


# ══════════════════════════════════════════════════════════════════════════════
#  COMMANDS
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("new", prefixes=PREFIXES) & filters.group)
async def cmd_new(_, m: Message):
    await _new_free(m, False)


@app.on_message(filters.command(["new_hard", "newhard"], prefixes=PREFIXES) & filters.group)
async def cmd_new_hard(_, m: Message):
    await _new_free(m, True)


@app.on_message(filters.command("grid", prefixes=PREFIXES) & filters.group)
async def cmd_grid(_, m: Message):
    await _new_wager(m, False)


@app.on_message(filters.command("gridhard", prefixes=PREFIXES) & filters.group)
async def cmd_gridhard(_, m: Message):
    await _new_wager(m, True)


@app.on_message(filters.command("joingrid", prefixes=PREFIXES) & filters.group)
async def cmd_joingrid(_, m: Message):
    if not m.from_user:
        return
    await _ensure_bg()
    ok, msg = await _join(m.chat.id, m.from_user)
    await _reply(m, ("✅ " if ok else "❌ ") + f"<b>{msg}</b>")


@app.on_message(filters.command(["gridend", "gridcancel"], prefixes=PREFIXES) & filters.group)
async def cmd_gridend(_, m: Message):
    if not m.from_user:
        return
    async with _lock(m.chat.id):
        game = get_game(m.chat.id)
        if not game:
            return await _reply(m, "❌ <b>ɴᴏ ᴀᴄᴛɪᴠᴇ ɢʀɪᴅ ɢᴀᴍᴇ.</b>")
        if not (m.from_user.id == game.starter_id or await _is_admin(m.chat.id, m.from_user.id)):
            return await _reply(m, "❌ <b>ᴏɴʟʏ ᴛʜᴇ ꜱᴛᴀʀᴛᴇʀ ᴏʀ ᴀᴅᴍɪɴꜱ ᴄᴀɴ ᴇɴᴅ ɪᴛ.</b>")
        task = _lobby_tasks.pop(m.chat.id, None)
        if task:
            task.cancel()
        if game.state == "lobby":
            await _refund_all(game)
            remove_game(m.chat.id)
            await delete_saved_game(m.chat.id)
            return await _reply(m, "🚫 <b>ʟᴏʙʙʏ ᴄᴀɴᴄᴇʟʟᴇᴅ — ᴇɴᴛʀɪᴇꜱ ʀᴇꜰᴜɴᴅᴇᴅ.</b>")
        await _finish(game, "🛑 <b>ɢᴀᴍᴇ ᴇɴᴅᴇᴅ.</b>")


async def _give_hint(game: WordGridGame) -> str | None:
    left = [i for i in range(len(game.words))
            if i not in game.solved_indices and game.words[i] not in game.hint_used]
    if not left:
        left = [i for i in range(len(game.words)) if i not in game.solved_indices]
    if not left:
        return None
    import random
    i = random.choice(left)
    w = game.words[i]
    game.hint_used.add(w)
    return f"💡 <b>ʜɪɴᴛ:</b> ᴀ ᴡᴏʀᴅ ꜱᴛᴀʀᴛɪɴɢ ᴡɪᴛʜ <code>{w[0]}</code> ({len(w)} ʟᴇᴛᴛᴇʀꜱ)"


@app.on_message(filters.command("hint", prefixes=PREFIXES) & filters.group)
async def cmd_hint(_, m: Message):
    if not m.from_user:
        return
    async with _lock(m.chat.id):
        game = get_game(m.chat.id)
        if not game or not game.is_playing():
            return
        uid = m.from_user.id
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        free = False
        if db is not None:
            try:
                r = await db["wordgrid_hint_daily"].update_one(
                    {"_id": uid, "day": {"$ne": today}}, {"$set": {"day": today}}, upsert=False)
                if r.modified_count == 1:
                    free = True
                else:
                    exists = await db["wordgrid_hint_daily"].find_one({"_id": uid})
                    if not exists:
                        try:
                            await db["wordgrid_hint_daily"].insert_one({"_id": uid, "day": today})
                            free = True
                        except Exception:
                            free = False
            except Exception as e:
                print(f"[WordGrid hint] {type(e).__name__}: {e}", flush=True)
        if not free:
            await _ensure_user(m.from_user)
            if not await remove_coins(uid, HINT_COST):
                return await _reply(m, f"⚡ <b>ꜰʀᴇᴇ ʜɪɴᴛ ᴜꜱᴇᴅ ᴛᴏᴅᴀʏ.</b> ᴇxᴛʀᴀ ʜɪɴᴛꜱ ᴄᴏꜱᴛ <code>{HINT_COST}</code> ᴄᴏɪɴꜱ.")
            await _credit_elara(HINT_COST)
        text = await _give_hint(game)
        if text:
            game.last_activity = datetime.now(timezone.utc)
            await _reply(m, text + ("\n<i>(ꜰʀᴇᴇ ᴅᴀɪʟʏ ʜɪɴᴛ)</i>" if free else f"\n<i>(-{HINT_COST} ᴄᴏɪɴꜱ)</i>"))
            await save_game(game)


@app.on_message(filters.command("gridtop", prefixes=PREFIXES))
async def cmd_gridtop(_, m: Message):
    if db is None:
        return await _reply(m, "❌ <b>ᴅᴀᴛᴀʙᴀꜱᴇ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.</b>")
    rows = [d async for d in db["wordgrid_stats"].find({}).sort("points", -1).limit(10)]
    if not rows:
        return await _reply(m, "📭 <b>ɴᴏ ꜱᴛᴀᴛꜱ ʏᴇᴛ.</b>")
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 <b>ᴡᴏʀᴅ ɢʀɪᴅ — ᴛᴏᴘ 10</b>", ""]
    for i, d in enumerate(rows):
        lines.append(f"{medals[i] if i < 3 else f'{i + 1}.'} {_mention(d['_id'], d.get('name') or d['_id'])}"
                     f" — <code>{d.get('points', 0)}</code> ᴘᴛꜱ · {d.get('words', 0)} ᴡᴏʀᴅꜱ")
    await _reply(m, "\n".join(lines))


@app.on_message(filters.command("gridstats", prefixes=PREFIXES))
async def cmd_gridstats(_, m: Message):
    if not m.from_user or db is None:
        return
    target = (m.reply_to_message.from_user if m.reply_to_message and m.reply_to_message.from_user
              else m.from_user)
    d = await db["wordgrid_stats"].find_one({"_id": target.id}) or {}
    await _reply(m, (
        f"📊 <b>{_esc(_name(target))} — ᴡᴏʀᴅ ɢʀɪᴅ</b>\n\n"
        f"🔤 ᴡᴏʀᴅꜱ ꜰᴏᴜɴᴅ: <code>{d.get('words', 0)}</code>\n"
        f"⭐ ᴘᴏɪɴᴛꜱ: <code>{d.get('points', 0)}</code>\n"
        f"🎮 ɢᴀᴍᴇꜱ: <code>{d.get('games_played', 0)}</code>\n"
        f"🏅 ᴡɪɴꜱ: <code>{d.get('games_won', 0)}</code>"))


@app.on_message(filters.command("gridhelp", prefixes=PREFIXES))
async def cmd_gridhelp(_, m: Message):
    n, h = words_per_board(False), words_per_board(True)
    await _reply(m, (
        "🔠 <b>ᴡᴏʀᴅ ɢʀɪᴅ ʜᴇʟᴘ</b>\n\n"
        f"ꜰɪɴᴅ ᴀʟʟ ʜɪᴅᴅᴇɴ ᴡᴏʀᴅꜱ ({n} ɴᴏʀᴍᴀʟ / {h} ʜᴀʀᴅ) — ꜱɪᴅᴇᴡᴀʏꜱ, ʙᴀᴄᴋᴡᴀʀᴅꜱ & ᴅɪᴀɢᴏɴᴀʟ. "
        "ᴛʏᴘᴇ ᴛʜᴇ ᴡᴏʀᴅ ɪɴ ᴛʜᴇ ɢʀᴏᴜᴘ ᴛᴏ ꜱᴄᴏʀᴇ.\n\n"
        "<code>/new</code> · <code>/new_hard</code> — ꜰʀᴇᴇ ɢᴀᴍᴇ\n"
        "<code>/grid &lt;amt&gt;</code> · <code>/gridhard &lt;amt&gt;</code> — ᴡᴀɢᴇʀ ɢᴀᴍᴇ\n"
        "<code>/joingrid</code> — ᴊᴏɪɴ ʟᴏʙʙʏ\n"
        f"<code>/hint</code> — 1 ꜰʀᴇᴇ/ᴅᴀʏ, ᴇxᴛʀᴀ {HINT_COST} $\n"
        "<code>/gridend</code> — ᴇɴᴅ ɢᴀᴍᴇ\n"
        "<code>/gridtop</code> · <code>/gridstats</code>\n\n"
        f"💰 ᴡᴀɢᴇʀ ᴡɪɴɴᴇʀ ɢᴇᴛꜱ {100 - TAX_PERCENT}% ᴏꜰ ᴛʜᴇ ᴘᴏᴏʟ\n"
        "⏳ 5 ᴍɪɴ ɪᴅʟᴇ = ꜰʀᴇᴇ ʜɪɴᴛ · 10 ᴍɪɴ ɪᴅʟᴇ = ʀᴏᴜɴᴅ ᴇɴᴅꜱ"))


# ══════════════════════════════════════════════════════════════════════════════
#  CALLBACKS
# ══════════════════════════════════════════════════════════════════════════════
@app.on_callback_query(filters.regex(r"^wg_refresh$"))
async def cb_refresh(_, q: CallbackQuery):
    chat_id = q.message.chat.id
    game = get_game(chat_id)
    if not game or not game.is_playing():
        return await q.answer("ɢᴀᴍᴇ ᴇɴᴅᴇᴅ.", show_alert=False)
    now = asyncio.get_event_loop().time()
    if now - _last_refresh.get(chat_id, 0) < REFRESH_COOLDOWN:
        return await q.answer("ᴡᴀɪᴛ ᴀ ꜱᴇᴄ…")
    _last_refresh[chat_id] = now
    try:
        data = await _image(game)
        bio = io.BytesIO(data)
        bio.name = "wordgrid.png"
        await q.message.edit_media(
            InputMediaPhoto(bio, caption=_caption(game), parse_mode=ParseMode.HTML),
            reply_markup=_kb())
        await q.answer("🔄")
    except Exception as e:
        print(f"[WordGrid refresh] {type(e).__name__}: {e}", flush=True)
        await q.answer("ᴀʟʀᴇᴀᴅʏ ᴜᴘ ᴛᴏ ᴅᴀᴛᴇ.")


@app.on_callback_query(filters.regex(r"^wg_join$"))
async def cb_join(_, q: CallbackQuery):
    ok, msg = await _join(q.message.chat.id, q.from_user)
    await q.answer(msg, show_alert=not ok)


@app.on_callback_query(filters.regex(r"^wg_start$"))
async def cb_start(_, q: CallbackQuery):
    game = get_game(q.message.chat.id)
    if not game or game.state != "lobby":
        return await q.answer("ɴᴏ ʟᴏʙʙʏ.")
    if q.from_user.id != game.starter_id:
        return await q.answer("ᴏɴʟʏ ᴛʜᴇ ꜱᴛᴀʀᴛᴇʀ ᴄᴀɴ ꜱᴛᴀʀᴛ ɴᴏᴡ.", show_alert=True)
    task = _lobby_tasks.pop(q.message.chat.id, None)
    if task:
        task.cancel()
    await q.answer()
    await _start_wager(q.message.chat.id)


# ══════════════════════════════════════════════════════════════════════════════
#  IDLE WATCHER (5 min → free hint, 10 min → round ends)
# ══════════════════════════════════════════════════════════════════════════════
async def _idle_watcher() -> None:
    while True:
        await asyncio.sleep(20)
        now = datetime.now(timezone.utc)
        for chat_id, game in list(ACTIVE_GAMES.items()):
            try:
                if game.state == "lobby":
                    if chat_id not in _lobby_tasks:     # restored after restart
                        _lobby_tasks[chat_id] = asyncio.create_task(_lobby_timer(chat_id))
                    continue
                if not game.is_playing():
                    continue
                last = game.last_activity
                if last.tzinfo is None:
                    last = last.replace(tzinfo=timezone.utc)
                idle = (now - last).total_seconds()
                if idle >= IDLE_END_SECONDS:
                    async with _lock(chat_id):
                        g = get_game(chat_id)
                        if g and g.is_playing():
                            await _finish(g, "⌛ <b>ʀᴏᴜɴᴅ ᴇɴᴅᴇᴅ — 10 ᴍɪɴ ɪɴᴀᴄᴛɪᴠᴇ.</b>")
                elif idle >= IDLE_HINT_SECONDS and not game.auto_hint_sent:
                    async with _lock(chat_id):
                        g = get_game(chat_id)
                        if g and g.is_playing() and not g.auto_hint_sent:
                            g.auto_hint_sent = True
                            text = await _give_hint(g)
                            if text:
                                await _send(chat_id, text + "\n<i>(ᴀᴜᴛᴏ ʜɪɴᴛ — ɪᴅʟᴇ)</i>")
                            await save_game(g)
            except Exception as e:
                print(f"[WordGrid watcher] {type(e).__name__}: {e}", flush=True)
