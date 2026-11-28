# --------------------------------------------------------------------------------
#  Elara © 2026
#  handlers/wordgrid.py — 🧩 WordGrid Handlers (Auto-Update, 8x8/10x10, Blue Buttons)
# --------------------------------------------------------------------------------

from __future__ import annotations
import asyncio
import io
import random
from datetime import datetime, timezone

from pyrogram import filters, enums
from pyrogram.enums import ChatType, ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, InputMediaPhoto

from core.bot import app
from core.wordgrid_engine import (
    ACTIVE_GAMES, ELARA_BOT_ID, check_guess, create_game, get_game, remove_game,
    _make_grid, _pick_words, _render_grid_image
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

def _render_game_text(game) -> str:
    title = "🔥 HARD MODE CHALLENGE 🔥" if game.hard else "🔥 WORD GRID CHALLENGE 🔥"
    text = f"<b>{title}</b>\n\n<b>Find these words:</b>\n"
    for i, w in enumerate(game.words):
        if i in game.solved_indices:
            text += f"✅ <b>{w.upper()}</b>\n"
        else:
            text += f"{_mask(w)} ({len(w)})\n"
    text += "\nTap 🔄 <b>Refresh Grid</b> to mark!"
    return text

async def _update_grid_message(game):
    if not game.message_id: return
    
    # Highlight only solved words
    solved_placements = [p for i, p in enumerate(game.placements) if i in game.solved_indices]
    img_bytes = _render_grid_image(game.grid, solved_placements, game.hard)
    
    # BLUE INLINE BUTTON
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔄 Refresh Grid", callback_data=f"wg:refresh:{game.chat_id}", style=enums.ButtonStyle.PRIMARY)
    ]])
    
    text = _render_game_text(game)
    
    try:
        await app.edit_message_media(
            chat_id=game.chat_id, message_id=game.message_id,
            media=InputMediaPhoto(io.BytesIO(img_bytes), caption=text, parse_mode=ParseMode.HTML),
            reply_markup=kb
        )
    except Exception as e:
        print(f"Edit error: {e}")

# ══════════════════════════════════════════════════════════════════════════════
#  COMMANDS
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command(["new", "new_hard"], prefixes=PREFIXES) & filters.group)
async def cmd_new(_, message: Message):
    hard = message.command[0] == "new_hard"
    if get_game(message.chat.id): return await message.reply("⚠️ Game active already!")
    
    game = create_game(message.chat.id, mode="free", hard=hard, starter_id=message.from_user.id, starter_name=_name(message.from_user))
    game.words = _pick_words(hard)
    game.grid, game.placements = _make_grid(game.words, hard)
    game.state = "playing"
    
    img_bytes = _render_grid_image(game.grid, [], hard)
    
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔄 Refresh Grid", callback_data=f"wg:refresh:{game.chat_id}", style=enums.ButtonStyle.PRIMARY)
    ]])
    
    m = await app.send_photo(
        chat_id=message.chat.id, photo=io.BytesIO(img_bytes),
        caption=_render_game_text(game), parse_mode=ParseMode.HTML, reply_markup=kb
    )
    game.message_id = m.id

# ══════════════════════════════════════════════════════════════════════════════
#  GUESS HANDLER (Auto-Update on every correct guess)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.group & filters.text, group=11)
async def guess_handler(_, message: Message):
    if not message.from_user or not message.text: return
    text = message.text.strip()
    if not text or text[0] in PREFIXES: return
    
    game = get_game(message.chat.id)
    if not game or not game.is_playing(): return

    word = text.lower()
    idx = check_guess(game, word)
    if idx is None: return

    uid = message.from_user.id
    name = _name(message.from_user)
    mention = _mention(uid, name)

    if not game.solve_word(idx, uid, name, mention): return

    # 1. Send "WORD UNLOCKED!" card
    pts = game._points_for(idx)
    unlock_text = (
        f"💎 <b>WORD UNLOCKED!</b>\n\n"
        f"👤 {mention}\n\n"
        f"<b>WORD: {word.upper()}</b>\n"
        f"<b>POINTS: +{pts} 💎</b>\n\n"
        f"✅ <i>Added to your score!</i>"
    )
    
    try:
        await message.reply(unlock_text, parse_mode=ParseMode.HTML)
    except:
        pass

    # 2. Auto-update the main grid message (edits image + text)
    await _update_grid_message(game)

    # 3. Check if all solved
    if game.all_solved():
        await _finish_game(game)

# ══════════════════════════════════════════════════════════════════════════════
#  REFRESH BUTTON
# ══════════════════════════════════════════════════════════════════════════════
@app.on_callback_query(filters.regex(r"^wg:refresh:"))
async def cb_refresh(_, q):
    chat_id = int(q.data.split(":")[2])
    game = get_game(chat_id)
    if not game or not game.is_playing():
        return await q.answer("❌ No active game.")
    await _update_grid_message(game)
    await q.answer("🔄 Grid refreshed!")

# ══════════════════════════════════════════════════════════════════════════════
#  FINISH
# ══════════════════════════════════════════════════════════════════════════════
async def _finish_game(game):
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

    try:
        photos = await app.get_chat_photos(top_uid, limit=1)
        if photos:
            await app.send_photo(chat_id=game.chat_id, photo=photos[0].file_id, caption=caption, parse_mode=ParseMode.HTML)
        else:
            await app.send_message(game.chat_id, caption, parse_mode=ParseMode.HTML)
    except:
        await app.send_message(game.chat_id, caption, parse_mode=ParseMode.HTML)
