# --------------------------------------------------------------------------------
#  Elara © 2026
#  handlers/wordgrid.py — 🧩 WordGrid Game Handlers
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
    ACTIVE_GAMES, HINT_COST, INACTIVITY_END_SECONDS, INACTIVITY_HINT_SECONDS,
    JOIN_SECONDS, WORDS_PER_ROUND,
    WordGridGame, check_guess, create_game, get_game, get_hint_status,
    get_stats, mark_hint_used, persist_game, record_loss, record_win,
    recover_games, remove_game, remove_persisted, top_global,
    _make_grid, _pick_words, _render_grid_image, ELARA_BOT_ID,
)

PREFIXES = ["/", "!", "."]
_BOT_TRIGGER = "elara"


# ══════════════════════════════════════════════════════════════════════════════
#  HELPERS
# ══════════════════════════════════════════════════════════════════════════════
def _esc(v):
    return str(v or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _mention(uid, name):
    return f'<a href="tg://user?id={int(uid)}">{_esc(name)}</a>'


def _name(user):
    return (getattr(user, "first_name", None)
            or getattr(user, "username", None)
            or str(user.id))


def _is_group(m):
    return m.chat and m.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP)


async def _safe_reply(m, text, **kw):
    try:
        return await m.reply(text, **kw)
    except Exception as e:
        print(f"[WordGrid reply] {type(e).__name__}: {e}", flush=True)
        return None


async def _safe_send(chat_id, text, **kw):
    try:
        return await app.send_message(chat_id, text, **kw)
    except Exception as e:
        print(f"[WordGrid send] {type(e).__name__}: {e}", flush=True)
        return None


def _mask(word: str) -> str:
    w = word.upper()
    if len(w) <= 2:
        return w
    return w[0] + " " + " ".join("_" for _ in range(len(w) - 2)) + " " + w[-1]


def _render_words(game: WordGridGame) -> str:
    lines = ["🔍 <b>ᴡᴏʀᴅ ᴛᴏ ꜰɪɴᴅ:</b>", ""]
    for i, w in enumerate(game.words, 1):
        if (i - 1) in game.solved:
            lines.append(f"{i}. <s><code>{_mask(w)}</code></s> ✅")
        else:
            lines.append(f"{i}. <code>{_mask(w)}</code>")
    return "\n".join(lines)


def _render_board(game: WordGridGame) -> str:
    header = "🧩 <b>ᴡᴏʀᴅɢʀɪᴅ</b>"
    if game.hard:
        header += " — <b>ʜᴀʀᴅ</b>"
    if game.mode == "wager":
        header += f"\n💰 <b>ᴡᴀɢᴇʀ:</b> <code>{game.wager:,}</code>"
    lines = [header, "", _render_words(game), ""]
    if game.scores:
        lines.append("<b>📊 ꜱᴄᴏʀᴇꜱ:</b>")
        for uid, pts in sorted(game.scores.items(), key=lambda x: -x[1]):
            lines.append(f"• {game.mentions.get(uid, game.names.get(uid, uid))} — <code>{pts}</code>")
    return "\n".join(lines)


async def _send_grid_image(game: WordGridGame):
    try:
        img = _render_grid_image(game.grid, game.hard)
        await app.send_photo(
            game.chat_id, io.BytesIO(img),
            caption="🧩 <b>ɢʀɪᴅ</b> — ꜰɪɴᴅ ᴛʜᴇ ʜɪᴅᴅᴇɴ ᴡᴏʀᴅꜱ!",
            parse_mode=ParseMode.HTML,
        )
    except Exception as e:
        print(f"[WordGrid image] {type(e).__name__}: {e}", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  /new  —  Free game (starts immediately)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("new", prefixes=PREFIXES) & filters.group)
async def cmd_new(_, message: Message):
    await _start_free(_, message, hard=False)


@app.on_message(filters.command("new_hard", prefixes=PREFIXES) & filters.group)
async def cmd_new_hard(_, message: Message):
    await _start_free(_, message, hard=True)


async def _start_free(_, message: Message, hard: bool):
    if not _is_group(message):
        return await _safe_reply(message, "❌ ᴡᴏʀᴅɢʀɪᴅ ᴏɴʟʏ ᴡᴏʀᴋꜱ ɪɴ ɢʀᴏᴜᴘꜱ.")

    existing = get_game(message.chat.id)
    if existing and existing.state in ("lobby", "playing"):
        return await _safe_reply(message, "⚠️ <b>ᴀ ɢᴀᴍᴇ ɪꜱ ᴀʟʀᴇᴀᴅʏ ᴀᴄᴛɪᴠᴇ.</b>", parse_mode=ParseMode.HTML)

    game = create_game(
        message.chat.id, mode="free", hard=hard,
        starter_id=message.from_user.id if message.from_user else 0,
        starter_name=_name(message.from_user) if message.from_user else "",
    )
    game.words = _pick_words(hard)
    game.grid, game.placements = _make_grid(game.words, hard=hard)
    game.state = "playing"
    game.message_id = None

    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔄 Refresh Grid", callback_data=f"wg:refresh:{message.chat.id}")
    ]])
    m = await _safe_send(
        message.chat.id, _render_board(game),
        parse_mode=ParseMode.HTML, reply_markup=kb,
    )
    if m:
        game.message_id = m.id
    await _send_grid_image(game)
    await persist_game(game)
    _start_timers(game)


# ══════════════════════════════════════════════════════════════════════════════
#  /grid & /gridhard  —  Wager (lobby → DM confirm → 2min → start)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("grid", prefixes=PREFIXES) & filters.group)
async def cmd_grid(_, message: Message):
    await _start_wager(_, message, hard=False)


@app.on_message(filters.command("gridhard", prefixes=PREFIXES) & filters.group)
async def cmd_gridhard(_, message: Message):
    await _start_wager(_, message, hard=True)


async def _start_wager(_, message: Message, hard: bool):
    if not _is_group(message):
        return await _safe_reply(message, "❌ ᴡᴀɢᴇʀ ɢᴀᴍᴇꜱ ᴏɴʟʏ ɪɴ ɢʀᴏᴜᴘꜱ.")

    args = (message.command or [])[1:]
    if not args:
        return await _safe_reply(message, "❌ ᴜꜱᴀɢᴇ: <code>/grid &lt;amount&gt;</code>", parse_mode=ParseMode.HTML)
    try:
        wager = int(args[0])
    except ValueError:
        return await _safe_reply(message, "❌ ɪɴᴠᴀʟɪᴅ ᴀᴍᴏᴜɴᴛ.")
    if wager < 100:
        return await _safe_reply(message, "❌ ᴍɪɴɪᴍᴜᴍ ᴡᴀɢᴇʀ ɪꜱ <code>100</code>.", parse_mode=ParseMode.HTML)

    existing = get_game(message.chat.id)
    if existing and existing.state in ("lobby", "playing"):
        return await _safe_reply(message, "⚠️ <b>ᴀ ɢᴀᴍᴇ ɪꜱ ᴀʟʀᴇᴀᴅʏ ᴀᴄᴛɪᴠᴇ.</b>", parse_mode=ParseMode.HTML)

    game = create_game(
        message.chat.id, mode="wager", hard=hard,
        wager=wager,
        starter_id=message.from_user.id if message.from_user else 0,
        starter_name=_name(message.from_user) if message.from_user else "",
    )
    game.state = "lobby"
    game.entry_fee = wager
    game.lobby_task = asyncio.create_task(_lobby_timer(game))

    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("➕ Join Game", callback_data=f"wg:join:{message.chat.id}")
    ]])
    label = "HARD " if hard else ""
    m = await _safe_send(
        message.chat.id,
        f"🧩 <b>ᴡᴏʀᴅɢʀɪᴅ — {label}ᴡᴀɢᴇʀ ᴍᴏᴅᴇ</b>\n\n"
        f"💰 <b>ᴇɴᴛʀʏ ꜰᴇᴇ:</b> <code>{wager:,}</code>\n"
        f"⏳ <b>ᴊᴏɪɴɪɴɢ ᴇɴᴅꜱ ɪɴ:</b> <code>2 ᴍɪɴᴜᴛᴇꜱ</code>\n"
        f"👥 <b>ᴊᴏɪɴᴇᴅ:</b> <code>0</code>\n\n"
        f"<i>ᴘʀᴇꜱꜱ ᴊᴏɪɴ → ᴄᴏɴꜰɪʀᴍ ɪɴ ᴅᴍ → ᴘᴀʏ {wager:,} ᴇᴅᴏʟʟᴇʀꜱ</i>",
        parse_mode=ParseMode.HTML, reply_markup=kb,
    )
    if m:
        game.message_id = m.id
    await persist_game(game)


async def _lobby_timer(game: WordGridGame):
    try:
        await asyncio.sleep(JOIN_SECONDS)
        if game.state != "lobby":
            return
        await _finalize_lobby(game)
    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[WordGrid lobby] {type(e).__name__}: {e}", flush=True)


async def _finalize_lobby(game: WordGridGame):
    if game.state != "lobby":
        return
    if len(game.participants) < 2:
        game.state = "cancelled"
        remove_game(game.chat_id)
        await remove_persisted(game.chat_id)
        # Refund
        for uid in game.participants:
            try:
                await add_coins(int(uid), game.entry_fee)
            except Exception:
                pass
        return await _safe_send(
            game.chat_id,
            "❌ ɴᴏᴛ ᴇɴᴏᴜɢʜ ᴘʟᴀʏᴇʀꜱ — ɢᴀᴍᴇ ᴄᴀɴᴄᴇʟʟᴇᴅ. ᴇɴᴛʀʏ ꜰᴇᴇꜱ ʀᴇꜰᴜɴᴅᴇᴅ.",
            parse_mode=ParseMode.HTML,
        )

    game.state = "playing"
    game.words = _pick_words(game.hard)
    game.grid, game.placements = _make_grid(game.words, hard=game.hard)

    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔄 Refresh Grid", callback_data=f"wg:refresh:{game.chat_id}")
    ]])
    await _safe_send(
        game.chat_id,
        "🔒 <b>ᴊᴏɪɴɪɴɢ ᴄʟᴏꜱᴇᴅ!</b>\n\n" + _render_board(game),
        parse_mode=ParseMode.HTML, reply_markup=kb,
    )
    await _send_grid_image(game)
    await persist_game(game)
    _start_timers(game)


# ══════════════════════════════════════════════════════════════════════════════
#  JOIN via DM (callback)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_callback_query(filters.regex(r"^wg:join:"))
async def cb_join(_, q):
    chat_id = int(q.data.split(":")[2])
    game = get_game(chat_id)
    if not game or game.state != "lobby":
        return await q.answer("❌ ɢᴀᴍᴇ ɴᴏ ʟᴏɴɢᴇʀ ᴀᴄᴛɪᴠᴇ.", show_alert=True)

    uid = q.from_user.id
    if uid in game.participants:
        return await q.answer("⚠️ ᴀʟʀᴇᴀᴅʏ ᴊᴏɪɴᴇᴅ.", show_alert=True)

    # Send DM
    try:
        await app.send_message(
            uid,
            f"🧩 <b>ᴡᴏʀᴅɢʀɪᴅ ᴡᴀɢᴇʀ</b>\n\n"
            f"💰 <b>ᴇɴᴛʀʏ ꜰᴇᴇ:</b> <code>{game.wager:,}</code>\n"
            f"ᴘʀᴇꜱꜱ <b>ᴄᴏɴꜰɪʀᴍ</b> ᴛᴏ ᴊᴏɪɴ.",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Confirm Join", callback_data=f"wg:cfm:{chat_id}")
            ]]),
        )
        await q.answer("📩 ᴄʜᴇᴄᴋ ʏᴏᴜʀ ᴅᴍ ᴛᴏ ᴄᴏɴꜰɪʀᴍ.", show_alert=True)
    except Exception:
        await q.answer("❌ ᴄᴀɴɴᴏᴛ ᴅᴍ ʏᴏᴜ. ꜱᴛᴀʀᴛ ᴛʜᴇ ʙᴏᴛ ɪɴ ᴅᴍ ꜰɪʀꜱᴛ.", show_alert=True)


@app.on_callback_query(filters.regex(r"^wg:cfm:"))
async def cb_confirm(_, q):
    chat_id = int(q.data.split(":")[2])
    game = get_game(chat_id)
    if not game or game.state != "lobby":
        return await q.answer("❌ ɢᴀᴍᴇ ɴᴏ ʟᴏɴɢᴇʀ ᴀᴄᴛɪᴠᴇ.", show_alert=True)

    uid = q.from_user.id
    if uid in game.participants:
        return await q.answer("⚠️ ᴀʟʀᴇᴀᴅʏ ᴊᴏɪɴᴇᴅ.", show_alert=True)

    user = await get_user(uid)
    if not user:
        return await q.answer("❌ ᴜꜱᴇʀ ɴᴏᴛ ꜰᴏᴜɴᴅ.", show_alert=True)
    balance = int(user.get("coins", 0))
    if balance < game.wager:
        return await q.answer(f"❌ ɪɴꜱᴜꜰꜰɪᴄɪᴇɴᴛ ʙᴀʟᴀɴᴄᴇ. ɴᴇᴇᴅ {game.wager:,}", show_alert=True)

    ok = await remove_coins(uid, game.wager)
    if not ok:
        return await q.answer("❌ ᴘᴀʏᴍᴇɴᴛ ꜰᴀɪʟᴇᴅ.", show_alert=True)

    game.participants.add(uid)
    game.names[uid] = _name(q.from_user)
    game.mentions[uid] = _mention(uid, _name(q.from_user))
    await persist_game(game)

    # Update lobby count
    try:
        await app.edit_message_text(
            chat_id, game.message_id,
            f"🧩 <b>ᴡᴏʀᴅɢʀɪᴅ — {'HARD ' if game.hard else ''}ᴡᴀɢᴇʀ ᴍᴏᴅᴇ</b>\n\n"
            f"💰 <b>ᴇɴᴛʀʏ ꜰᴇᴇ:</b> <code>{game.wager:,}</code>\n"
            f"⏳ <b>ᴊᴏɪɴɪɴɢ ᴇɴᴅꜱ ɪɴ:</b> <code>2 ᴍɪɴᴜᴛᴇꜱ</code>\n"
            f"👥 <b>ᴊᴏɪɴᴇᴅ ({len(game.participants)}):</b>\n"
            + "\n".join(f"• {game.mentions[u]}" for u in game.participants),
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("➕ Join Game", callback_data=f"wg:join:{chat_id}")
            ]]),
        )
    except Exception:
        pass
    await q.answer("✅ ᴊᴏɪɴᴇᴅ!", show_alert=True)


# ══════════════════════════════════════════════════════════════════════════════
#  REFRESH GRID
# ══════════════════════════════════════════════════════════════════════════════
@app.on_callback_query(filters.regex(r"^wg:refresh:"))
async def cb_refresh(_, q):
    chat_id = int(q.data.split(":")[2])
    game = get_game(chat_id)
    if not game or not game.is_playing():
        return await q.answer("❌ ɴᴏ ᴀᴄᴛɪᴠᴇ ɢᴀᴍᴇ.", show_alert=True)
    game.refresh_count += 1
    await _send_grid_image(game)
    await q.answer(f"🔄 ɢʀɪᴅ ʀᴇꜰʀᴇꜱʜᴇᴅ (#{game.refresh_count})")


# ══════════════════════════════════════════════════════════════════════════════
#  GUESS HANDLER
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.group & filters.text, group=11)
async def guess_handler(_, message: Message):
    if not message.from_user or not message.text:
        return
    text = message.text.strip()
    if not text or text[0] in PREFIXES:
        return
    if text.split()[0].lower() == _BOT_TRIGGER:
        return

    game = get_game(message.chat.id)
    if not game or not game.is_playing():
        return
    if game.mode == "wager" and message.from_user.id not in game.participants:
        return

    word = text.lower().strip()
    if " " in word or not word.isalpha():
        return

    idx = check_guess(game, word)
    if idx is None:
        return

    user = message.from_user
    uid = user.id
    name = _name(user)
    mention = _mention(uid, name)

    if not game.solve_word(idx, uid, name, mention):
        return

    await persist_game(game)
    board = _render_board(game)

    if game.all_solved():
        await _finish_game(game)
        return

    await _safe_send(message.chat.id, board, parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════════════
#  FINISH GAME
# ══════════════════════════════════════════════════════════════════════════════
async def _finish_game(game: WordGridGame):
    if game.timer_task and not game.timer_task.done():
        game.timer_task.cancel()
    game.state = "finished"
    remove_game(game.chat_id)

    if not game.scores:
        await _safe_send(game.chat_id, "❌ ɴᴏ ꜱᴄᴏʀᴇꜱ — ɢᴀᴍᴇ ᴇɴᴅᴇᴅ.")
        await remove_persisted(game.chat_id)
        return

    top_uid = max(game.scores, key=game.scores.get)
    top_pts = game.scores[top_uid]

    if game.mode == "free":
        for uid, pts in game.scores.items():
            if uid == top_uid:
                await record_win(uid, game.names.get(uid, str(uid)), pts)
            else:
                await record_loss(uid, game.names.get(uid, str(uid)), pts)

        # Try to send winner with photo
        try:
            user = await app.get_users(top_uid)
            photos = await app.get_chat_photos(top_uid, limit=1)
            caption = (
                f"⠀⠀ 🏁 <b>ʀᴏᴜɴᴅ ᴄᴏᴍᴘʟᴇᴛᴇ</b> 🏁\n\n"
                f"<b>ᴍᴠᴘ ᴏꜰ ᴛʜᴇ ʀᴏᴜɴᴅ</b>\n"
                f"⭐ <b>{_mention(top_uid, game.names.get(top_uid, str(top_uid)))}</b> — <b>{top_pts} ᴘᴛꜱ</b>\n\n"
                f"✨ ɢɢ ᴇᴠᴇʀʏᴏɴᴇ! ꜱᴛᴀʀᴛ ᴀɴᴏᴛʜᴇʀ ɢᴀᴍᴇ ᴡɪᴛʜ /new ᴏʀ /new_hard."
            )
            if photos:
                await app.send_photo(game.chat_id, photos[0].file_id, caption=caption, parse_mode=ParseMode.HTML)
            else:
                await _safe_send(game.chat_id, caption, parse_mode=ParseMode.HTML)
        except Exception:
            await _safe_send(game.chat_id,
                f"🏁 <b>ᴡɪɴɴᴇʀ:</b> {_mention(top_uid, game.names.get(top_uid, str(top_uid)))} — <b>{top_pts} ᴘᴛꜱ</b>\n"
                f"✨ ɢɢ! ᴛʀʏ /new ᴏʀ /new_hard.",
                parse_mode=ParseMode.HTML,
            )

    else:  # wager
        pool = game.wager * len(game.participants)
        prize = int(pool * 0.90)
        tax = pool - prize

        try:
            await add_coins(top_uid, prize)
            await add_coins(ELARA_BOT_ID, tax)
        except Exception as e:
            print(f"[WordGrid payout] {type(e).__name__}: {e}", flush=True)

        for uid, pts in game.scores.items():
            if uid == top_uid:
                await record_win(uid, game.names.get(uid, str(uid)), pts)
            else:
                await record_loss(uid, game.names.get(uid, str(uid)), pts)

        caption = (
            f"⠀⠀ 🏁 <b>ʀᴏᴜɴᴅ ᴄᴏᴍᴘʟᴇᴛᴇ</b> 🏁\n\n"
            f"<b>ᴡɪɴɴᴇʀ</b>\n"
            f"⭐ {_mention(top_uid, game.names.get(top_uid, str(top_uid)))} — <b>{top_pts} ᴘᴛꜱ</b>\n\n"
            f"💰 <b>ᴘᴏᴏʟ:</b> <code>{pool:,}</code>\n"
            f"💵 <b>ᴘʀɪᴢᴇ (90%):</b> <code>{prize:,}</code>\n"
            f"🧾 <b>ᴛᴀx (10%):</b> <code>{tax:,}</code>"
        )
        await _safe_send(game.chat_id, caption, parse_mode=ParseMode.HTML)

    await remove_persisted(game.chat_id)


# ══════════════════════════════════════════════════════════════════════════════
#  TIMERS
# ══════════════════════════════════════════════════════════════════════════════
def _start_timers(game: WordGridGame):
    if game.timer_task and not game.timer_task.done():
        game.timer_task.cancel()
    game.timer_task = asyncio.create_task(_timer_loop(game))


async def _timer_loop(game: WordGridGame):
    try:
        while game.is_playing():
            await asyncio.sleep(30)
            if not game.is_playing():
                return
            now = datetime.now(timezone.utc)
            delta = (now - game.last_activity).total_seconds()

            if delta >= INACTIVITY_END_SECONDS:
                await _safe_send(
                    game.chat_id,
                    "⏰ <b>ɢᴀᴍᴇ ᴇɴᴅᴇᴅ — 30 ᴍɪɴ ɪɴᴀᴄᴛɪᴠɪᴛʏ.</b>",
                    parse_mode=ParseMode.HTML,
                )
                await _finish_game(game)
                return

            if delta >= INACTIVITY_HINT_SECONDS and not game.hint_given_auto:
                game.hint_given_auto = True
                unsolved = [i for i in range(len(game.words)) if i not in game.solved]
                if unsolved:
                    idx = random.choice(unsolved)
                    await _safe_send(
                        game.chat_id,
                        f"💡 <b>ᴀᴜᴛᴏ ʜɪɴᴛ:</b> <code>{_mask(game.words[idx])}</code>",
                        parse_mode=ParseMode.HTML,
                    )
    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[WordGrid timer] {type(e).__name__}: {e}", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  HINT
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("hint", prefixes=PREFIXES) & filters.group)
async def cmd_hint(_, message: Message):
    game = get_game(message.chat.id)
    if not game or not game.is_playing():
        return await _safe_reply(message, "❌ ɴᴏ ᴀᴄᴛɪᴠᴇ ɢᴀᴍᴇ.")
    if game.mode == "wager" and message.from_user.id not in game.participants:
        return

    uid = message.from_user.id
    status = await get_hint_status(uid)
    unsolved = [i for i in range(len(game.words)) if i not in game.solved]
    if not unsolved:
        return await _safe_reply(message, "✅ ᴀʟʟ ᴡᴏʀᴅꜱ ꜱᴏʟᴠᴇᴅ!")

    idx = random.choice(unsolved)
    mask = _mask(game.words[idx])

    if not status["free_used"]:
        await mark_hint_used(uid)
        return await _safe_reply(message,
            f"💡 <b>ꜰʀᴇᴇ ʜɪɴᴛ:</b> <code>{mask}</code>",
            parse_mode=ParseMode.HTML)

    # Paid hint
    user = await get_user(uid)
    if not user or int(user.get("coins", 0)) < HINT_COST:
        return await _safe_reply(message,
            f"❌ ɴᴇᴇᴅ <code>{HINT_COST}</code> ᴇᴅᴏʟʟᴇʀꜱ ꜰᴏʀ ʜɪɴᴛ (ꜰʀᴇᴇ ᴜꜱᴇᴅ).",
            parse_mode=ParseMode.HTML)
    ok = await remove_coins(uid, HINT_COST)
    if not ok:
        return await _safe_reply(message, "❌ ᴘᴀʏᴍᴇɴᴛ ꜰᴀɪʟᴇᴅ.")
    await add_coins(ELARA_BOT_ID, HINT_COST)
    await _safe_reply(message,
        f"💡 <b>ʜɪɴᴛ:</b> <code>{mask}</code>\n"
        f"💸 <code>{HINT_COST}</code> ᴇᴅᴏʟʟᴇʀꜱ ᴅᴇᴅᴜᴄᴛᴇᴅ.",
        parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════════════
#  LEADERBOARD — toggle Global/Group
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command("gridtop", prefixes=PREFIXES))
async def cmd_top(_, message: Message):
    rows = await top_global(10)
    await _safe_reply(message, _render_top(rows, "ɢʟᴏʙᴀʟ"),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔄 Switch to Group", callback_data=f"wg:top:{message.chat.id}:group")
        ]]))


@app.on_callback_query(filters.regex(r"^wg:top:"))
async def cb_top(_, q):
    parts = q.data.split(":")
    chat_id = int(parts[2])
    mode = parts[3] if len(parts) > 3 else "global"
    rows = await top_global(10)  # Same source; group-specific not yet separated
    label = "ɢʟᴏʙᴀʟ" if mode == "global" else "ɢʀᴏᴜᴘ"
    next_mode = "group" if mode == "global" else "global"
    try:
        await q.message.edit_text(
            _render_top(rows, label), parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(f"🔄 Switch to {next_mode.capitalize()}",
                                     callback_data=f"wg:top:{chat_id}:{next_mode}")
            ]]),
        )
    except Exception:
        pass
    await q.answer()


def _render_top(rows, label):
    if not rows:
        return f"🏆 <b>ᴡᴏʀᴅɢʀɪᴅ ʟᴇᴀᴅᴇʀʙᴏᴀʀᴅ — {label}</b>\n\nɴᴏ ɢᴀᴍᴇꜱ ʏᴇᴛ."
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = [f"🏆 <b>ᴡᴏʀᴅɢʀɪᴅ ʟᴇᴀᴅᴇʀʙᴏᴀʀᴅ — {label}</b>\n"]
    for i, r in enumerate(rows, 1):
        name = _esc(r.get("name") or r.get("_id"))
        pts = int(r.get("total_points", 0))
        wins = int(r.get("wins", 0))
        games = int(r.get("games_played", 0))
        rate = (wins / games * 100) if games else 0
        lines.append(
            f"{medals.get(i, str(i) + '.')} <b>{name}</b> — "
            f"<code>{pts}</code> ᴘᴛꜱ • <code>{wins}</code> ᴡɪɴꜱ • {rate:.0f}%"
        )
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  PERSONAL STATS
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command(["gridstats", "wgstats"], prefixes=PREFIXES))
async def cmd_stats(_, message: Message):
    target = message.from_user
    if message.reply_to_message and message.reply_to_message.from_user:
        target = message.reply_to_message.from_user
    doc = await get_stats(target.id)
    name = _name(target)
    if not doc:
        return await _safe_reply(message,
            f"📊 <b>{_esc(name)}</b> — ɴᴏ ɢᴀᴍᴇꜱ ʏᴇᴛ.",
            parse_mode=ParseMode.HTML)

    games = int(doc.get("games_played", 0))
    wins = int(doc.get("wins", 0))
    losses = int(doc.get("losses", 0))
    pts = int(doc.get("total_points", 0))
    rate = (wins / games * 100) if games else 0

    rows = await top_global(1000)
    rank = next((i + 1 for i, r in enumerate(rows) if r["_id"] == target.id), "—")

    await _safe_reply(message,
        f"📊 <b>{_esc(name)}'ꜱ ᴡᴏʀᴅɢʀɪᴅ ꜱᴛᴀᴛꜱ</b>\n\n"
        f"⭐ <b>ᴛᴏᴛᴀʟ ᴘᴏɪɴᴛꜱ:</b> <code>{pts}</code>\n"
        f"🎮 <b>ɢᴀᴍᴇꜱ:</b> <code>{games}</code>\n"
        f"🏆 <b>ᴡɪɴꜱ:</b> <code>{wins}</code>\n"
        f"❌ <b>ʟᴏꜱꜱᴇꜱ:</b> <code>{losses}</code>\n"
        f"📈 <b>ᴡɪɴ ʀᴀᴛᴇ:</b> <code>{rate:.1f}%</code>\n"
        f"🏅 <b>ʀᴀɴᴋ:</b> <code>#{rank}</code>",
        parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════════════
#  HELP
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command(["gridhelp", "wghelp"], prefixes=PREFIXES))
async def cmd_help(_, message: Message):
    await _safe_reply(message,
        "📖 <b>ᴡᴏʀᴅɢʀɪᴅ ʜᴇʟᴘ</b>\n\n"
        "<b>🎮 ꜱᴛᴀʀᴛ:</b>\n"
        "• <code>/new</code> — ꜰʀᴇᴇ ɴᴏʀᴍᴀʟ\n"
        "• <code>/new_hard</code> — ꜰʀᴇᴇ ʜᴀʀᴅ\n"
        "• <code>/grid &lt;amount&gt;</code> — ᴡᴀɢᴇʀ ɴᴏʀᴍᴀʟ\n"
        "• <code>/gridhard &lt;amount&gt;</code> — ᴡᴀɢᴇʀ ʜᴀʀᴅ\n\n"
        "<b>🎯 ʜᴏᴡ ᴛᴏ ᴘʟᴀʏ:</b>\n"
        "• ꜱᴇɴᴅ ᴀɴʏ ᴡᴏʀᴅ ꜰʀᴏᴍ ᴛʜᴇ ʟɪꜱᴛ\n"
        "• 10 ᴡᴏʀᴅꜱ ᴛᴏ ꜰɪɴᴅ\n"
        "• ꜰɪʀꜱᴛ ᴡᴏʀᴅ: 3ᴘᴛ (4 ʜᴀʀᴅ) • ᴍɪᴅᴅʟᴇ: 2ᴘᴛ (3 ʜᴀʀᴅ) • ʟᴀꜱᴛ: 4ᴘᴛ (6 ʜᴀʀᴅ)\n\n"
        "<b>📊 ᴏᴛʜᴇʀ:</b>\n"
        "• <code>/hint</code> — ʜɪɴᴛ (ꜰɪʀꜱᴛ ꜰʀᴇᴇ/ᴅᴀʏ, ᴛʜᴇɴ 500)\n"
        "• <code>/gridtop</code> — ʟᴇᴀᴅᴇʀʙᴏᴀʀᴅ\n"
        "• <code>/gridstats</code> — ʏᴏᴜʀ ꜱᴛᴀᴛꜱ\n\n"
        "<b>⏰ ᴛɪᴍᴇʀꜱ:</b>\n"
        "• 10ᴍ ɪɴᴀᴄᴛɪᴠᴇ → ꜰʀᴇᴇ ᴀᴜᴛᴏ ʜɪɴᴛ\n"
        "• 30ᴍ ɪɴᴀᴄᴛɪᴠᴇ → ɢᴀᴍᴇ ᴇɴᴅꜱ",
        parse_mode=ParseMode.HTML)
