# --------------------------------------------------------------------------------
#  Elara © 2026
#  handlers/wordgrid.py — 🧩 WordGrid Handlers (UI Match)
# --------------------------------------------------------------------------------

from __future__ import annotations
import asyncio
import io
import random
from datetime import datetime, timezone

from pyrogram import filters
from pyrogram.enums import ChatType, ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from core.bot import app
from core.database import get_user, add_coins, remove_coins
from core.wordgrid_engine import (
    ACTIVE_GAMES, ELARA_BOT_ID, HINT_COST, JOIN_SECONDS,
    INACTIVITY_END_SECONDS, INACTIVITY_HINT_SECONDS, WORDS_PER_ROUND,
    WordGridGame, check_guess, create_game, get_game, remove_game,
    _make_grid, _render_grid_image, WORDS_FREE, WORDS_HARD
)

PREFIXES = ["/", "!", "."]

def _esc(v): return str(v or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
def _mention(uid, name): return f'<a href="tg://user?id={int(uid)}">{_esc(name)}</a>'
def _name(user): return getattr(user, "first_name", None) or getattr(user, "username", None) or str(user.id)
def _is_group(m): return m.chat and m.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP)

def _mask(word: str) -> str:
    w = word.upper()
    if len(w) <= 2: return w
    return w[0] + "-" * (len(w) - 2) + w[-1]

def _render_game_text(game: WordGridGame) -> str:
    title = "🧩 HARD MODE CHALLENGE" if game.hard else "🧩 WORD GRID CHALLENGE"
    text = f"<b>{title}</b>\n\n<b>Find these words:</b>\n"
    for i, w in enumerate(game.words):
        if i in game.solved_indices:
            text += f"✅ <b>{w.upper()}</b>\n"
        else:
            text += f"{_mask(w)} ({len(w)})\n"
    text += "\nTap 🔄 <b>Refresh Grid</b> to mark!"
    return text

async def _update_grid_message(game: WordGridGame, extra_text: str = ""):
    if not game.message_id: return
    
    # Filter placements to only solved ones for highlight
    solved_placements = [p for i, p in enumerate(game.placements) if i in game.solved_indices]
    img_bytes = _render_grid_image(game.grid, solved_placements, game.hard)
    
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔄 Refresh Grid", callback_data=f"wg:refresh:{game.chat_id}")]])
    text = _render_game_text(game)
    if extra_text: text += f"\n\n{extra_text}"
    
    try:
        await app.edit_message_media(
            chat_id=game.chat_id,
            message_id=game.message_id,
            media=InputMediaPhoto(io.BytesIO(img_bytes), caption=text, parse_mode=ParseMode.HTML),
            reply_markup=kb
        )
    except Exception as e:
        print(f"Edit error: {e}")

# ══════════════════════════════════════════════════════════════════════════════
#  START GAMES
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command(["new", "new_hard"], prefixes=PREFIXES) & filters.group)
async def cmd_new(_, message: Message):
    hard = message.command[0] == "new_hard"
    if get_game(message.chat.id): return await message.reply("⚠️ Game active already!")
    
    game = create_game(message.chat.id, mode="free", hard=hard, starter_id=message.from_user.id, starter_name=_name(message.from_user))
    game.words = random.sample(WORDS_HARD if hard else WORDS_FREE, 10)
    game.grid, game.placements = _make_grid(game.words, hard=hard)
    game.state = "playing"
    
    img_bytes = _render_grid_image(game.grid, [], hard)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔄 Refresh Grid", callback_data=f"wg:refresh:{game.chat_id}")]])
    
    m = await app.send_photo(
        chat_id=message.chat.id, photo=io.BytesIO(img_bytes),
        caption=_render_game_text(game), parse_mode=ParseMode.HTML, reply_markup=kb
    )
    game.message_id = m.id
    # _start_timers(game)

@app.on_message(filters.command(["grid", "gridhard"], prefixes=PREFIXES) & filters.group)
async def cmd_grid(_, message: Message):
    # Lobby logic here (same as before, just ensure image starts after lobby)
    pass

# ══════════════════════════════════════════════════════════════════════════════
#  GUESS HANDLER — Shows "WORD UNLOCKED!" card & Updates Grid
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.group & filters.text, group=11)
async def guess_handler(_, message: Message):
    if not message.from_user or not message.text: return
    text = message.text.strip()
    if not text or text[0] in PREFIXES: return
    
    game = get_game(message.chat.id)
    if not game or not game.is_playing(): return
    if game.mode == "wager" and message.from_user.id not in game.participants: return

    word = text.lower()
    idx = check_guess(game, word)
    if idx is None: return

    uid = message.from_user.id
    name = _name(message.from_user)
    mention = _mention(uid, name)

    if not game.solve_word(idx, uid, name, mention): return

    # 1. Send "WORD UNLOCKED!" Card
    pts = game._points_for(idx)
    unlock_text = (
        f"💎 <b>WORD UNLOCKED!</b>\n\n"
        f"👤 <b>{mention}</b>\n\n"
        f"<b>WORD: {word.upper()}</b>\n"
        f"<b>POINTS: +{pts} 💎</b>\n\n"
        f"✅ <i>Added to your score!</i>"
    )
    
    try:
        await message.reply(
            unlock_text, parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("Go to Grid ➡️", url=f"https://t.me/c/{str(game.chat_id)[4:]}/{game.message_id}")
            ]])
        )
    except Exception:
        await message.reply(unlock_text, parse_mode=ParseMode.HTML)

    # 2. Update Main Grid Message
    await _update_grid_message(game)

    # 3. Check Win
    if game.all_solved():
        await _finish_game(game)

# ══════════════════════════════════════════════════════════════════════════════
#  FINISH GAME — MVP Card with Photo
# ══════════════════════════════════════════════════════════════════════════════
async def _finish_game(game: WordGridGame):
    game.state = "finished"
    remove_game(game.chat_id)
    
    if not game.scores: return

    top_uid = max(game.scores, key=game.scores.get)
    top_pts = game.scores[top_uid]
    
    caption = (
        f"🏁 <b>ROUND COMPLETE</b> 🏁\n\n"
        f"<b>MVP OF THE ROUND</b>\n"
        f"⭐ {_mention(top_uid, game.names.get(top_uid, str(top_uid)))} — {top_pts} pts\n\n"
        f"✨ <i>GG everyone! Start another game with /new or /new_hard.</i>"
    )

    # Try sending with profile photo
    try:
        photos = await app.get_chat_photos(top_uid, limit=1)
        if photos:
            await app.send_photo(
                chat_id=game.chat_id, photo=photos[0].file_id,
                caption=caption, parse_mode=ParseMode.HTML
            )
        else:
            await app.send_message(game.chat_id, caption, parse_mode=ParseMode.HTML)
    except Exception:
        await app.send_message(game.chat_id, caption, parse_mode=ParseMode.HTML)
    
    # Record stats here (record_win, record_loss)
