# Elara © 2026 — WordGrid handlers
from __future__ import annotations

import asyncio
import html
import io
import random
from datetime import datetime, timezone, timedelta

from core.premium import tax_rate
from pyrogram import filters, enums
from pyrogram.enums import ChatType, ParseMode
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, InputMediaPhoto
from PIL import Image, ImageDraw, ImageFont, ImageOps

from core.bot import app
from core.wordgrid_engine import (
    ELARA_BOT_ID, HINT_COST, WordGridGame, _make_grid, _pick_words,
    _render_grid_image, check_guess, create_game, get_game, remove_game,
    save_game, load_games, delete_saved_game,
    build_board, recent_words, remember_words,
)
from database.mongo import db, users as users_collection

PREFIXES = ["/", "!", "."]
TASKS = {}
RESTORED = False

def _btn(text, **kwargs):
    """InlineKeyboardButton that is blue. Kurigram compares the style with the
    enums.ButtonStyle members, so a plain string such as "primary" is ignored."""
    try:
        from pyrogram.enums import ButtonStyle
        kwargs.setdefault("style", ButtonStyle.PRIMARY)
    except Exception:  # older Kurigram without button styles
        kwargs.pop("style", None)
    try:
        return InlineKeyboardButton(text, **kwargs)
    except TypeError:
        kwargs.pop("style", None)
        return InlineKeyboardButton(text, **kwargs)

def _esc(value):
    return html.escape(str(value or ""), quote=True)

def _name(user):
    return getattr(user, "first_name", None) or getattr(user, "username", None) or str(user.id)

def _mention(uid, name):
    return f'<a href="tg://user?id={int(uid)}">{_esc(name)}</a>'

def _is_group(message):
    return message.chat and message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP)

def _mask(word):
    word = word.upper()
    if len(word) <= 2:
        return word[0] + " _" if len(word) == 2 else word
    return word[0] + " " + " ".join("_" for _ in word[1:-1]) + " " + word[-1]

def _title(game):
    return "HARD MODE CHALLENGE" if game.hard else "WORD GRID CHALLENGE"

def _dash_mask(word):
    """Reference-style hint: first letter + dashes + length, e.g. P--- (4)."""
    word = word.upper()
    return f"{_esc(word[0])}{'-' * (len(word) - 1)} ({len(word)})"

def _game_caption(game):
    lines = [f"🔠 <b>{_title(game)}</b>", "", "<b>Find these words:</b>"]
    for i, word in enumerate(game.words):
        if i in game.solved_indices:
            lines.append(f"✅ <b>{_esc(word.upper())}</b>")
        else:
            lines.append(_dash_mask(word))
    if game.mode == "wager":
        lines += ["", f"💰 Entry: <b>{game.wager:,} Edollers</b>",
                  f"👥 Players: <b>{len(game.confirmed)}</b>"]
    lines += ["", "Send a word in the group to claim it.",
              "Tap 🔄 <b>Refresh Grid</b> to mark!"]
    return "\n".join(lines)

def _refresh_kb(game):
    return InlineKeyboardMarkup([[_btn("🔄 Refresh Grid", callback_data=f"wg:refresh:{game.chat_id}")]])

def _lobby_kb(chat_id):
    return InlineKeyboardMarkup([[
        _btn("➕ Join Game", callback_data=f"wg:join:{chat_id}")
    ]])

def _grid_link(chat_id, message_id, username=None):
    """t.me link to the grid message (for the 'Go to Grid' button)."""
    if not message_id:
        return None
    if username:
        return f"https://t.me/{username}/{message_id}"
    cid = str(chat_id)
    if cid.startswith("-100"):
        return f"https://t.me/c/{cid[4:]}/{message_id}"
    return None

async def _pin_grid(game):
    if not game.message_id:
        return
    try:
        await app.pin_chat_message(game.chat_id, game.message_id, disable_notification=True)
    except Exception as exc:
        print(f"[WORDGRID] pin failed: {type(exc).__name__}: {exc}", flush=True)

async def _unpin_grid(game):
    """Unpin the grid and drop the Refresh button once the round is over."""
    if not game.message_id:
        return
    try:
        await app.unpin_chat_message(game.chat_id, game.message_id)
    except Exception as exc:
        print(f"[WORDGRID] unpin failed: {type(exc).__name__}: {exc}", flush=True)
    try:
        await app.edit_message_reply_markup(game.chat_id, game.message_id, reply_markup=None)
    except Exception:
        pass

MEDALS = ["🥇", "🥈", "🥉"]

def _round_complete_text(game, ordered, winners=None, share=None, extra_lines=None):
    """ROUND COMPLETE message: MVP + 2nd/3rd in a quote block."""
    if winners is None:
        winners = [ordered[0][0]]
    pts_of = dict(ordered)
    lines = ["🔲 <b>ROUND COMPLETE</b> 🔲", "", "<b>MVP OF THE ROUND</b>"]
    for uid in winners:
        row = f"⭐ {_mention(uid, game.names.get(uid, str(uid)))} — <b>{pts_of[uid]} pts</b>"
        if share is not None:
            row += f" · <b>{(share[uid] if isinstance(share, dict) else share):,}</b> Edollers"
        lines.append(row)
    rest = [(u, p) for u, p in ordered if u not in winners][:2]
    if rest:
        quote = []
        for i, (u, p) in enumerate(rest):
            quote.append(f"{MEDALS[i + 1]} {_mention(u, game.names.get(u, str(u)))} — {p} pts")
        lines.append("<blockquote>" + "\n".join(quote) + "</blockquote>")
    if extra_lines:
        lines += [""] + list(extra_lines)
    lines += ["", "✨ GG everyone! Start another game with /new or /new_hard."]
    return "\n".join(lines)

async def _ensure_loaded():
    global RESTORED
    if not RESTORED:
        await load_games()
        RESTORED = True
        for game in list(__import__("core.wordgrid_engine", fromlist=["ACTIVE_GAMES"]).ACTIVE_GAMES.values()):
            _schedule_watch(game)

def _schedule_watch(game):
    old = TASKS.get(game.chat_id)
    if old and not old.done():
        old.cancel()
    TASKS[game.chat_id] = asyncio.create_task(_watch_game(game.chat_id))

async def _watch_game(chat_id):
    while True:
        await asyncio.sleep(15)
        game = get_game(chat_id)
        if not game:
            return
        now = datetime.now(timezone.utc)
        if game.state == "lobby":
            elapsed = (now - game.created_at).total_seconds()
            if elapsed >= 120:
                await _start_wager_game(game)
                return
        elif game.state == "playing":
            idle = (now - game.last_activity).total_seconds()
            if idle >= 600:      # 10 min no guess -> game ends
                await _end_inactive(game)
                return
            if idle >= 300 and not game.auto_hint_sent:      # 5 min no guess -> hint
                await _send_hint(game, automatic=True)
                game.auto_hint_sent = True
                await save_game(game)

async def _start_wager_game(game):
    if game.state != "lobby":
        return
    game.state = "starting"
    await save_game(game)
    if len(game.confirmed) == 0:
        game.state = "cancelled"
        try:
            await app.edit_message_text(game.chat_id, game.lobby_message_id,
                "⌛ <b>WORDGRID CANCELLED</b>\nNo one joined. No Edollers were charged.",
                parse_mode=ParseMode.HTML, reply_markup=None)
        except Exception:
            pass
        remove_game(game.chat_id)
        await delete_saved_game(game.chat_id)
        return
    try:
        game.words, game.grid, game.placements = build_board(game.hard, await recent_words())
    except Exception as exc:
        print(f"[WORDGRID] board build failed: {exc}", flush=True)
        await _refund_players(game)
        remove_game(game.chat_id)
        await delete_saved_game(game.chat_id)
        return
    await remember_words(game.words)
    game.state = "playing"
    game.started_at = datetime.now(timezone.utc)
    game.last_activity = game.started_at
    shown = list(game.confirmed)[:8]
    more = len(game.confirmed) - len(shown)
    players = "\n".join(f"• {_mention(uid, game.names.get(uid, str(uid)))}" for uid in shown)
    if more > 0:
        players += f"\n• +{more} more"
    caption = ("<b>⌛ JOINING CLOSED</b>\n"
               f"👥 Players: <b>{len(game.confirmed)}</b>\n"
               + players + "\n\n" + _game_caption(game))
    if len(caption) > 1000:  # Telegram photo caption limit is 1024
        caption = _game_caption(game)
    try:
        await app.edit_message_text(game.chat_id, game.lobby_message_id,
            f"✅ <b>Wager game started!</b>\nOnly confirmed players can score.",
            parse_mode=ParseMode.HTML, reply_markup=None)
        sent = await app.send_photo(game.chat_id, io.BytesIO(_render_grid_image(game.grid, [], game.hard)),
                                    caption=caption, parse_mode=ParseMode.HTML,
                                    reply_markup=_refresh_kb(game))
        game.message_id = sent.id
        await _pin_grid(game)
    except Exception as exc:
        print(f"[WORDGRID] wager start failed: {exc}")
        await _refund_players(game)
        remove_game(game.chat_id)
        await delete_saved_game(game.chat_id)
        return
    await save_game(game)
    _schedule_watch(game)

async def _refund_players(game):
    col = users_collection()
    if col is None:
        return
    for uid in list(game.confirmed):
        await col.update_one({"_id": int(uid)}, {"$inc": {"coins": game.wager}})
    game.confirmed.clear()

async def _send_hint(game, automatic=False, uid=None):
    unsolved = [w for i,w in enumerate(game.words) if i not in game.solved_indices]
    if not unsolved:
        return None
    word = random.choice(unsolved)
    text = ("💡 <b>FREE AUTO HINT</b>\n" if automatic else "💡 <b>WORDGRID HINT</b>\n")
    text += f"One hidden word: <code>{_mask(word)}</code>"
    return await app.send_message(game.chat_id, text, parse_mode=ParseMode.HTML)

async def _end_inactive(game):
    game.state = "finished"
    refunded = False
    if game.mode == "wager" and game.confirmed and not game.payout_done:
        try:
            await _refund_players(game)
            refunded = True
        except Exception as exc:
            print(f"[WORDGRID] refund failed: {exc}", flush=True)
    await _unpin_grid(game)
    try:
        await app.send_message(
            game.chat_id,
            "⌛ <b>WORDGRID ENDED</b>\nNo valid word was found for 10 minutes."
            + ("\n💸 Entry fees have been refunded." if refunded else ""),
            parse_mode=ParseMode.HTML)
    except Exception:
        pass
    remove_game(game.chat_id)
    await delete_saved_game(game.chat_id)

async def _update_grid_message(game):
    if not game.message_id:
        return
    solved = [p for i,p in enumerate(game.placements)
              if p["word"] in [game.words[x] for x in game.solved_indices]]
    media = InputMediaPhoto(io.BytesIO(_render_grid_image(game.grid, solved, game.hard)),
                            caption=_game_caption(game), parse_mode=ParseMode.HTML)
    await app.edit_message_media(game.chat_id, game.message_id, media, reply_markup=_refresh_kb(game))

async def _finish_game(game):
    if game.state == "finished":
        return
    game.state = "finished"
    ordered = sorted(game.scores.items(), key=lambda x: (-x[1], game.names.get(x[0], "").lower()))
    await _unpin_grid(game)
    if not ordered:
        await app.send_message(
            game.chat_id,
            "🔲 <b>ROUND COMPLETE</b> 🔲\n\nNo player scored this round.\n\n"
            "✨ GG everyone! Start another game with /new or /new_hard.",
            parse_mode=ParseMode.HTML)
    elif game.mode == "wager":
        await _pay_winner(game, ordered)
    else:
        await app.send_message(game.chat_id, _round_complete_text(game, ordered),
                               parse_mode=ParseMode.HTML)
    await _record_stats(game)
    remove_game(game.chat_id)
    await delete_saved_game(game.chat_id)

async def _make_wager_winner_card(uid, name, points, prize, pool, tax, hard):
    """Create a shareable winner card with the winner's Telegram profile photo."""
    width, height = 1000, 620
    card = Image.new("RGB", (width, height), (12, 16, 27))
    draw = ImageDraw.Draw(card)
    try:
        title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 54)
        big_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 42)
        body_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 30)
        small_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 23)
    except Exception:
        title_font = big_font = body_font = small_font = ImageFont.load_default()

    draw.rounded_rectangle((24, 24, width-24, height-24), radius=34,
                           outline=(190, 165, 100), width=5)
    draw.text((65, 55), "WORDGRID CHAMPION", font=title_font, fill=(245, 213, 135))
    draw.text((68, 130), "HARD MODE" if hard else "NORMAL MODE",
              font=small_font, fill=(160, 190, 230))

    # Circular profile photo; if Telegram photo is unavailable, render a monogram.
    avatar_box = (70, 220, 330, 480)
    avatar = None
    try:
        async for photo in app.get_chat_photos(int(uid), limit=1):
            downloaded = await app.download_media(photo.file_id, in_memory=True)
            if downloaded:
                if hasattr(downloaded, "getvalue"):
                    avatar = Image.open(io.BytesIO(downloaded.getvalue())).convert("RGB")
                elif isinstance(downloaded, bytes):
                    avatar = Image.open(io.BytesIO(downloaded)).convert("RGB")
            break
    except Exception:
        avatar = None
    if avatar is not None:
        avatar = ImageOps.fit(avatar, (240, 240))
        mask = Image.new("L", (240, 240), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, 239, 239), fill=255)
        card.paste(avatar, (80, 225), mask)
    else:
        draw.ellipse((80, 225, 320, 465), fill=(55, 70, 100), outline=(245, 213, 135), width=5)
        initial = (name or "?")[:1].upper()
        draw.text((165, 285), initial, font=title_font, fill=(255,255,255))

    draw.text((375, 225), str(name)[:24], font=big_font, fill=(255,255,255))
    draw.text((375, 295), f"{points} POINTS", font=body_font, fill=(245,213,135))
    draw.line((375, 355, 900, 355), fill=(85, 100, 125), width=2)
    draw.text((375, 385), f"PRIZE: {prize:,} EDOLLERS", font=body_font, fill=(130,230,170))
    draw.text((375, 440), f"TOTAL POOL: {pool:,}", font=small_font, fill=(230,230,240))
    draw.text((375, 485), f"ELARA TAX: {tax:,}", font=small_font, fill=(190,190,205))
    draw.text((70, 545), "ELARA • WORDGRID WAGER", font=small_font, fill=(140,155,180))
    out = io.BytesIO()
    card.save(out, format="PNG")
    out.seek(0)
    return out

async def _pay_winner(game, ordered):
    if game.payout_done:
        return
    game.payout_done = True
    await save_game(game)
    total_pool = len(game.confirmed) * game.wager
    tax = int(total_pool * 0.10)
    prize = total_pool - tax
    top_points = ordered[0][1]
    winners = [uid for uid, pts in ordered if pts == top_points]
    base = total_pool // len(winners)
    shares = {uid: base - int(base * await tax_rate(uid)) for uid in winners}
    share = min(shares.values())
    tax = total_pool - sum(shares.values())
    col = users_collection()
    if col is None:
        game.payout_done = False
        await save_game(game)
        return
    for uid in winners:
        await col.update_one({"_id": int(uid)}, {"$inc": {"coins": shares[uid]}}, upsert=True)
    if tax:
        await col.update_one({"_id": ELARA_BOT_ID}, {"$inc": {"coins": tax}}, upsert=True)
    caption = _round_complete_text(
        game, ordered, winners=winners, share=shares,
        extra_lines=[f"💰 Total Pool: <b>{total_pool:,}</b>",
                     f"🎁 Prize Paid: <b>{sum(shares.values()):,}</b>",
                     f"🪙 Elara Tax: <b>{tax:,}</b>",
                     f"🎮 Mode: <b>{'Hard' if game.hard else 'Normal'}</b>"])
    await app.send_message(game.chat_id, caption, parse_mode=ParseMode.HTML)

async def _record_stats(game):
    if db is None:
        return
    col = db["wordgrid_stats"]
    for uid in game.confirmed if game.mode == "wager" else set(game.scores) | {game.starter_id}:
        if not uid:
            continue
        won = bool(game.scores) and game.scores.get(uid, 0) == max(game.scores.values())
        await col.update_one({"_id": int(uid)}, {
            "$inc": {"games": 1, "wins": 1 if won else 0, "points": int(game.scores.get(uid, 0))},
            "$set": {"name": game.names.get(uid, str(uid))},
        }, upsert=True)
        await col.update_one({"_id": int(uid)}, {"$addToSet": {"groups": game.chat_id}})

@app.on_message(filters.command(["new", "new_hard"], prefixes=PREFIXES) & filters.group)
async def free_game(_, message: Message):
    await _ensure_loaded()
    if get_game(message.chat.id):
        return await message.reply("⚠️ WordGrid is already active in this group.")
    hard = message.command[0] == "new_hard"
    game = create_game(message.chat.id, mode="free", hard=hard,
                       starter_id=message.from_user.id, starter_name=_name(message.from_user))
    try:
        game.words, game.grid, game.placements = build_board(hard, await recent_words())
    except Exception as exc:
        remove_game(message.chat.id)
        print(f"[WORDGRID] board build failed: {exc}", flush=True)
        return await message.reply("❌ Could not create the board, please try again.")
    await remember_words(game.words)
    game.participants.add(message.from_user.id)
    sent = await app.send_photo(message.chat.id, io.BytesIO(_render_grid_image(game.grid, [], hard)),
                                caption=_game_caption(game), parse_mode=ParseMode.HTML,
                                reply_markup=_refresh_kb(game))
    game.message_id = sent.id
    await _pin_grid(game)
    await save_game(game)
    _schedule_watch(game)

async def _create_wager(message, hard, amount):
    await _ensure_loaded()
    if amount <= 0:
        return await message.reply("Usage: /grid 100")
    if get_game(message.chat.id):
        return await message.reply("⚠️ WordGrid is already active in this group.")
    game = create_game(message.chat.id, mode="wager", hard=hard, wager=amount,
                       starter_id=message.from_user.id, starter_name=_name(message.from_user))
    game.created_at = datetime.now(timezone.utc)
    sent = await message.reply(
        f"<b>{'🟥 HARD' if hard else '🟦 NORMAL'} WORDGRID WAGER</b>\n\n"
        f"💰 Entry Fee: <b>{amount:,} Edollers</b>\n"
        "⏳ Joining closes in <b>2 minutes</b>.\n"
        "👥 Joined: <b>0</b>\n\n"
        "Press Join Game. Confirm entry in DM to pay and join.",
        parse_mode=ParseMode.HTML, reply_markup=_lobby_kb(game.chat_id))
    game.lobby_message_id = sent.id
    await save_game(game)
    _schedule_watch(game)

@app.on_message(filters.command("grid", prefixes=PREFIXES) & filters.group)
async def normal_wager(_, message: Message):
    if len(message.command) != 2 or not message.command[1].isdigit():
        return await message.reply("Usage: /grid <amount>")
    await _create_wager(message, False, int(message.command[1]))

@app.on_message(filters.command("gridhard", prefixes=PREFIXES) & filters.group)
async def hard_wager(_, message: Message):
    if len(message.command) != 2 or not message.command[1].isdigit():
        return await message.reply("Usage: /gridhard <amount>")
    await _create_wager(message, True, int(message.command[1]))

@app.on_callback_query(filters.regex(r"^wg:join:-?\d+$"))
async def join_lobby(_, query):
    await _ensure_loaded()
    chat_id = int(query.data.split(":")[2])
    game = get_game(chat_id)
    uid = query.from_user.id
    if not game or game.state != "lobby":
        return await query.answer("Joining is closed.", show_alert=True)
    if uid in game.confirmed:
        return await query.answer("You have already joined.", show_alert=True)
    try:
        await app.send_message(uid,
            f"<b>WORDGRID WAGER ENTRY</b>\n\nGroup: <code>{chat_id}</code>\n"
            f"Entry fee: <b>{game.wager:,} Edollers</b>\n"
            "Confirm only if you want to pay and join.",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[
                _btn("✅ Confirm & Pay", callback_data=f"wg:confirm:{chat_id}")
            ]]))
        await query.answer("Check your DM to confirm.")
    except Exception:
        await query.answer("Start the bot in DM first, then join again.", show_alert=True)

@app.on_callback_query(filters.regex(r"^wg:confirm:-?\d+$"))
async def confirm_join(_, query):
    await _ensure_loaded()
    chat_id = int(query.data.split(":")[2])
    game = get_game(chat_id)
    uid = query.from_user.id
    if not game or game.state != "lobby":
        return await query.answer("Joining is closed.", show_alert=True)
    if uid in game.confirmed:
        return await query.answer("Already joined.", show_alert=True)
    col = users_collection()
    if col is None:
        return await query.answer("Economy database unavailable.", show_alert=True)
    result = await col.update_one({"_id": uid, "coins": {"$gte": game.wager}},
                                  {"$inc": {"coins": -game.wager}})
    if result.modified_count != 1:
        return await query.answer("Insufficient Edollers.", show_alert=True)
    game.confirmed.add(uid)
    game.participants.add(uid)
    game.names[uid] = _name(query.from_user)
    game.mentions[uid] = _mention(uid, _name(query.from_user))
    await save_game(game)
    try:
        await app.edit_message_reply_markup(chat_id, game.lobby_message_id, reply_markup=_lobby_kb(chat_id))
        await app.edit_message_text(chat_id, game.lobby_message_id,
            f"<b>{'🟥 HARD' if game.hard else '🟦 NORMAL'} WORDGRID WAGER</b>\n\n"
            f"💰 Entry Fee: <b>{game.wager:,} Edollers</b>\n"
            "⏳ Joining closes in <b>2 minutes from lobby start</b>.\n"
            f"👥 Joined: <b>{len(game.confirmed)}</b>\n"
            + "\n".join(f"• {_mention(x, game.names.get(x, str(x)))}" for x in game.confirmed)
            + "\n\nPress Join Game. Confirm entry in DM to pay and join.",
            parse_mode=ParseMode.HTML, reply_markup=_lobby_kb(chat_id))
    except Exception:
        pass
    await query.message.edit_text("✅ Entry paid and confirmed. You are in the game.")
    await query.answer("Joined!")

@app.on_message(filters.command("hint", prefixes=PREFIXES) & filters.group)
async def hint_command(_, message: Message):
    await _ensure_loaded()
    game = get_game(message.chat.id)
    if not game or not game.is_playing():
        return await message.reply("No active WordGrid game.")
    uid = message.from_user.id
    if game.mode == "wager" and uid not in game.confirmed:
        return await message.reply("Only confirmed wager players can use hints.")
    today = datetime.now(timezone.utc).date().isoformat()
    hint_col = db["wordgrid_daily_hints"] if db is not None else None
    free_hint = False
    if hint_col is not None:
        claim = await hint_col.update_one(
            {"_id": int(uid), "$or": [{"date": {"$ne": today}}, {"date": {"$exists": False}}]},
            {"$set": {"date": today}}, upsert=False
        )
        free_hint = claim.modified_count == 1
        if await hint_col.find_one({"_id": int(uid)}) is None:
            try:
                await hint_col.insert_one({"_id": int(uid), "date": today})
                free_hint = True
            except Exception:
                # Another simultaneous claim may have inserted the daily record.
                claim = await hint_col.update_one(
                    {"_id": int(uid), "date": {"$ne": today}},
                    {"$set": {"date": today}}
                )
                free_hint = claim.modified_count == 1
    if free_hint:
        return await _send_hint(game, uid=uid)
    col = users_collection()
    if col is None:
        return await message.reply("Economy database unavailable.")
    charged = await col.update_one({"_id": uid, "coins": {"$gte": HINT_COST}},
                                    {"$inc": {"coins": -HINT_COST}})
    if charged.modified_count != 1:
        return await message.reply(f"❌ Need {HINT_COST} Edollers for another hint.")
    await _send_hint(game, uid=uid)
    await message.reply(f"🪙 {HINT_COST:,} Edollers deducted for extra hint.")

@app.on_message(filters.group & filters.text, group=11)
async def guess_handler(_, message: Message):
    await _ensure_loaded()
    if not message.from_user or not message.text or message.text[0] in PREFIXES:
        return
    game = get_game(message.chat.id)
    if not game or not game.is_playing():
        return
    uid = message.from_user.id
    if game.mode == "wager" and uid not in game.confirmed:
        return
    idx = check_guess(game, message.text.strip())
    if idx is None:
        return
    if idx in game.solved_indices:
        old_uid = game.solved_by.get(idx)
        return await message.reply(
            f"<b>{_esc(message.text.upper())}</b> was already found by "
            f"{_mention(old_uid, game.names.get(old_uid, 'Someone'))}.",
            parse_mode=ParseMode.HTML)
    name = _name(message.from_user)
    points = game.solve_word(idx, uid, name, _mention(uid, name))
    if not points:
        return
    await save_game(game)
    link = _grid_link(message.chat.id, game.message_id, getattr(message.chat, "username", None))
    kb = InlineKeyboardMarkup([[_btn("Go to Grid ➡️", url=link)]]) if link else None
    try:
        await message.reply(
            "💎 <b>WORD UNLOCKED!</b>\n\n"
            f"👤 <b>{_esc(name)}</b>\n\n"
            f"<b>WORD: {_esc(game.words[idx].upper())}\n"
            f"POINTS: +{points}</b> 💎\n\n"
            "☑️ <i>Added to your score!</i>",
            parse_mode=ParseMode.HTML, reply_markup=kb)
    except Exception as exc:
        print(f"[WORDGRID] unlock reply failed: {type(exc).__name__}: {exc}", flush=True)
    try:
        await _update_grid_message(game)
    except Exception as exc:  # e.g. MESSAGE_NOT_MODIFIED / flood — must not block the round ending
        print(f"[WORDGRID] grid update failed: {type(exc).__name__}: {exc}", flush=True)
    if game.all_solved():
        await _finish_game(game)

@app.on_callback_query(filters.regex(r"^wg:refresh:-?\d+$"))
async def refresh_grid(_, query):
    chat_id = int(query.data.split(":")[2])
    game = get_game(chat_id)
    if not game or not game.is_playing():
        return await query.answer("No active game.")
    try:
        await _update_grid_message(game)
        await query.answer("Grid refreshed!")
    except Exception:
        await query.answer("Could not refresh grid.", show_alert=True)

@app.on_message(filters.command(["gridtop", "gridleaders"], prefixes=PREFIXES) & filters.group)
async def gridtop(_, message: Message):
    await _ensure_loaded()
    await _show_leaderboard(message.chat.id, message.from_user.id, global_view=True)

async def _show_leaderboard(chat_id, requester, global_view):
    if db is None:
        return await app.send_message(chat_id, "Leaderboard database unavailable.")
    col = db["wordgrid_stats"]
    docs = []
    async for d in col.find({}).sort([("points",-1),("wins",-1)]).limit(100):
        docs.append(d)
    if not global_view:
        docs = [d for d in docs if chat_id in d.get("groups", [])]
    docs.sort(key=lambda d: (-int(d.get("points",0)), -int(d.get("wins",0)),
                             -(int(d.get("wins",0))/max(1,int(d.get("games",0))))))
    docs = docs[:10]
    title = "🌍 GLOBAL TOP 10" if global_view else "👥 GROUP TOP 10"
    lines = [f"<b>{title}</b>", ""]
    for i,d in enumerate(docs,1):
        uid = int(d["_id"])
        lines.append(f"<b>{i}.</b> {_mention(uid,d.get('name',uid))} — "
                     f"<b>{int(d.get('points',0))}</b> pts · {int(d.get('wins',0))} wins")
    if len(lines) == 2:
        lines.append("No stats yet.")
    label = "🔄 Switch to Group" if global_view else "🔄 Switch to Global"
    kb = InlineKeyboardMarkup([[_btn(label,
          callback_data=f"wg:top:{chat_id}:{requester}:{0 if global_view else 1}")]])
    await app.send_message(chat_id, "\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=kb)

@app.on_callback_query(filters.regex(r"^wg:top:-?\d+:\d+:[01]$"))
async def toggle_top(_, query):
    _,_,chat,requester,view = query.data.split(":")
    if int(requester) != query.from_user.id:
        return await query.answer("This leaderboard belongs to another user.", show_alert=True)
    chat_id, global_view = int(chat), bool(int(view))
    col = db["wordgrid_stats"] if db is not None else None
    docs = []
    if col is not None:
        async for d in col.find({}).sort([("points",-1),("wins",-1)]).limit(100):
            if global_view or chat_id in d.get("groups", []):
                docs.append(d)
    docs.sort(key=lambda d: (-int(d.get("points",0)), -int(d.get("wins",0)),
                             -(int(d.get("wins",0))/max(1,int(d.get("games",0))))))
    lines = [f"<b>{'🌍 GLOBAL TOP 10' if global_view else '👥 GROUP TOP 10'}</b>", ""]
    for i,d in enumerate(docs[:10],1):
        lines.append(f"<b>{i}.</b> {_mention(d['_id'],d.get('name',d['_id']))} — "
                     f"<b>{int(d.get('points',0))}</b> pts · {int(d.get('wins',0))} wins")
    if len(lines)==2: lines.append("No stats yet.")
    label = "🔄 Switch to Group" if global_view else "🔄 Switch to Global"
    kb = InlineKeyboardMarkup([[_btn(label,
          callback_data=f"wg:top:{chat_id}:{requester}:{0 if global_view else 1}")]])
    await query.message.edit_text("\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=kb)
    await query.answer()

@app.on_message(filters.command("gridstats", prefixes=PREFIXES))
async def gridstats(_, message: Message):
    if db is None:
        return await message.reply("Stats database unavailable.")
    target = message.from_user.id
    doc = await db["wordgrid_stats"].find_one({"_id": target})
    if not doc:
        return await message.reply("No WordGrid stats yet. Play a round first!")
    games, wins = int(doc.get("games",0)), int(doc.get("wins",0))
    rank = await db["wordgrid_stats"].count_documents({"points":{"$gt":int(doc.get("points",0))}}) + 1
    rate = wins*100/games if games else 0
    await message.reply(
        f"<b>🧩 WORDGRID STATS</b>\n\n"
        f"👤 {_mention(target,_name(message.from_user))}\n"
        f"💎 Total Points: <b>{int(doc.get('points',0))}</b>\n"
        f"🎮 Games Played: <b>{games}</b>\n"
        f"🏆 Wins: <b>{wins}</b>\n"
        f"❌ Losses: <b>{max(0,games-wins)}</b>\n"
        f"📈 Win Rate: <b>{rate:.1f}%</b>\n"
        f"🌍 Global Rank: <b>#{rank}</b>",
        parse_mode=ParseMode.HTML)

@app.on_message(filters.command("gridhelp", prefixes=PREFIXES))
async def gridhelp(_, message: Message):
    await message.reply(
        "<b>🧩 WORDGRID HELP</b>\n\n"
        "<code>/new</code> — Normal free game\n"
        "<code>/new_hard</code> — Hard free game\n"
        "<code>/grid amount</code> — Normal wager game\n"
        "<code>/gridhard amount</code> — Hard wager game\n"
        "<code>/hint</code> — One free daily hint; extra hints cost 500 Edollers\n"
        "<code>/gridtop</code> — Global / group Top 10\n"
        "<code>/gridstats</code> — Your personal stats\n"
        "<code>/gridhelp</code> — Show this help\n\n"
        "<b>Rules</b>\n"
        "• Find all hidden words (14 normal / 15 hard) by sending the exact word in the group.\n"
        "• First / middle / last word scoring: Normal 3 / 2 / 4; Hard 4 / 3 / 6.\n"
        "• Wager lobby stays open for 2 minutes. Entry is charged only after DM confirmation.\n"
        "• Wager winner receives 90% of the pool; Elara receives 10% tax (Premium: 5%).\n"
        "• Equal top scores split the prize equally.\n"
        "• 5 minutes idle: automatic hint. 10 minutes idle: round ends.",
        parse_mode=ParseMode.HTML)
