import random
import re
from pathlib import Path

from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from core.bot import app
from utils.helpers import get_reply_target

# 🔥 Import economy functions
from core.database import get_user, remove_coins, add_coins
from core.card_engine import ELARA_BOT_ID

from modules.social.actions import action, get_gif_file_id, mention as _mention
from modules.social.settings import DEFAULT_CAPTIONS
from modules.social.relationship import get_partner, get_status, clear_status, set_status

COMMANDS = [
    "hug", "kiss", "bite", "slap", "punch", "cuddle", "pat", "highfive",
    "flirt", "love", "crush", "couple", "propose", "marriage", "divorce"
]

DIVORCE_COST = 2000

def _plain(text):
    return re.sub(r"<[^>]+>", "", str(text or "")).strip()

async def _send_media(message, media_path, caption, reply_markup=None):
    ext = Path(str(media_path)).suffix.lower()
    if ext in {".gif", ".webm"}:
        await message.reply_animation(animation=str(media_path), caption=caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
    elif ext == ".mp4":
        await message.reply_video(video=str(media_path), caption=caption, parse_mode=ParseMode.HTML, supports_streaming=True, reply_markup=reply_markup)
    elif ext in {".jpg", ".jpeg", ".png", ".webp"}:
        await message.reply_photo(photo=str(media_path), caption=caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
    else:
        await message.reply_document(document=str(media_path), caption=caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup)

async def _get_random_members(client, chat_id, exclude_ids=(), limit=100):
    excluded = {int(x) for x in exclude_ids if x}
    members = []
    try:
        async for member in client.get_chat_members(chat_id, limit=limit):
            user = member.user
            if not user or user.is_bot or user.id in excluded:
                continue
            members.append(user)
    except Exception:
        pass
    return members

def _special_caption(command, a, b):
    pool = DEFAULT_CAPTIONS.get(command) or ["{a} ❤️ {b}"]
    template = random.choice(pool)
    return template.format(a=a, b=b, pct=random.randint(1, 100))

async def _send_social_random_media(message, command, caption, reply_markup=None):
    try:
        media = await get_gif_file_id(command)
    except Exception:
        media = None
    if media:
        try:
            await _send_media(message, media, caption, reply_markup)
            return
        except Exception:
            try:
                await _send_media(message, media, _plain(caption), reply_markup)
                return
            except Exception:
                pass
    try:
        await message.reply(caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
    except Exception:
        await message.reply(_plain(caption), reply_markup=reply_markup)

@app.on_message(filters.command(COMMANDS, prefixes=["/", ".", "!", "#"]))
async def social(_, message):
    command = (message.command[0] if message.command else "").lower().lstrip("/!.#")

    # 1. Crush
    if command == "crush":
        target = get_reply_target(message)
        if not target:
            return await message.reply("❌ Reply to the user's message whose crush you want to find.")
        excluded = {target.id, message.from_user.id if message.from_user else 0}
        candidates = await _get_random_members(message._client, message.chat.id, excluded)
        if not candidates:
            return await message.reply("❌ Not enough members. 😭")
        crush = random.choice(candidates)
        caption = _special_caption("crush", _mention(target), _mention(crush))
        return await _send_social_random_media(message, "crush", caption)

    # 2. Couple
    if command == "couple":
        candidates = await _get_random_members(message._client, message.chat.id)
        if len(candidates) < 2:
            return await message.reply("❌ Need at least 2 members. 💞")
        x, y = random.sample(candidates, 2)
        caption = _special_caption("couple", _mention(x), _mention(y))
        return await _send_social_random_media(message, "couple", caption)

    # 3. Target Resolve
    target = get_reply_target(message)
    if target is None and len(message.command or []) >= 2:
        username = str(message.command[1]).lstrip("@").strip()
        if username:
            try:
                target = await app.get_users(username)
            except Exception:
                pass

    # 4. /marriage Status (Without Target)
    if target is None and command == "marriage":
        user_mention = _mention(message.from_user)
        partner_info = await get_partner(message.from_user.id)
        
        if partner_info:
            partner_id = partner_info["partner_id"]
            partner_name = partner_info.get("partner_name") or f"User {partner_id}"
            partner_display = f'<a href="tg://user?id={partner_id}">{partner_name}</a>'
            status_icon = "💍" if partner_info["status"] == "engaged" else "💒"
        else:
            status_icon = "❤️"
            partner_display = "None"

        status_text = (
            f"<b>Marriage status:</b>\n"
            f"👤 you: {user_mention}\n"
            f"{status_icon} partner: {partner_display}\n"
            f"<u>────────────────────</u>"
        )
        return await message.reply(status_text, parse_mode=ParseMode.HTML)

    # 5. Target Missing Fallback
    if target is None:
        return await message.reply(f"❌ Reply to a user's message or use /{command} @username.")
    
    if getattr(target, "is_bot", False):
        return await message.reply("🤖 You can't target a bot with this command.")
    if message.from_user and target.id == message.from_user.id:
        return await message.reply("❌ You can't use this command on yourself.")

    # 6. Propose/Marriage Status Check
    status = await get_status(message.from_user.id, target.id)
    if command == "propose" and status in ["engaged", "married"]:
        return await message.reply("💍 Tum dono ka relationship already hai. ❤️")
    if command == "marriage" and status != "engaged":
        return await message.reply("❌ Pehle proposal accept hona chahiye. 💍")

    # 🔥 7. Divorce Charge Check
    if command == "divorce":
        if status != "married":
            return await message.reply("😭 Tum dono married hi nahi ho.")
            
        user_doc = await get_user(message.from_user.id)
        balance = int(user_doc.get("coins", 0)) if user_doc else 0
        
        if balance < DIVORCE_COST:
            return await message.reply(
                f"❌ <b>Insufficient balance!</b>\n\n"
                f"Divorce karne ke liye <code>{DIVORCE_COST}</code> Edollers chahiye.\n"
                f"Your balance: <code>{balance}</code>",
                parse_mode=ParseMode.HTML
            )
            
        # Deduct fee
        success = await remove_coins(message.from_user.id, DIVORCE_COST)
        if not success:
            return await message.reply("❌ Failed to deduct balance. Try again later.")
            
        # Send fee to Elara Bot
        await add_coins(ELARA_BOT_ID, DIVORCE_COST)
        
        # Clear relationship
        await clear_status(message.from_user.id, target.id)

    # 8. Generate Caption & GIF
    try:
        text = await action(message, command, target)
    except Exception as e:
        print(f"[SOCIAL ACTION ERROR] {type(e).__name__}: {e}", flush=True)
        text = f"❤️ {getattr(message.from_user, 'first_name', 'Someone')} interacted with {getattr(target, 'first_name', 'someone')}!"

    # 9. Add Accept/Reject Buttons for Propose/Marriage
    reply_markup = None
    if command in ["propose", "marriage"]:
        action_type = "prop" if command == "propose" else "marr"
        reply_markup = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("💍 Accept", callback_data=f"soc:acc:{action_type}:{message.from_user.id}:{target.id}"),
                InlineKeyboardButton("❌ Reject", callback_data=f"soc:rej:{action_type}:{message.from_user.id}:{target.id}")
            ]
        ])
    elif command == "divorce":
        # Append fee message to divorce caption
        text += f"\n\n💸 <i>{DIVORCE_COST} Edollers deducted from your balance.</i>"

    # 10. Send Message
    await _send_social_random_media(message, command, text, reply_markup=reply_markup)


@app.on_callback_query(filters.regex(r"^soc:(acc|rej):"))
async def social_accept_reject(_, q):
    try:
        _, action_type, cmd_type, proposer_id, target_id = q.data.split(":")
        proposer_id, target_id = int(proposer_id), int(target_id)
    except Exception:
        return await q.answer("Invalid data.", show_alert=True)

    if q.from_user.id != target_id:
        return await q.answer("❌ Only the targeted user can respond to this!", show_alert=True)

    if action_type == "rej":
        await q.message.edit_caption(
            caption=f"💔 <b>{q.from_user.first_name} rejected the request.</b>", 
            parse_mode=ParseMode.HTML,
            reply_markup=None
        )
        return await q.answer("Rejected.")

    if action_type == "acc":
        try:
            proposer_user = await app.get_users(proposer_id)
            proposer_name = proposer_user.first_name or proposer_user.username or f"User {proposer_id}"
        except:
            proposer_name = f"User {proposer_id}"
            
        target_name = q.from_user.first_name or q.from_user.username or f"User {target_id}"

        status_val = "engaged" if cmd_type == "prop" else "married"
        
        await set_status(proposer_id, target_id, status_val, proposer_name, target_name)
        
        msg = "💍 <b>Proposal Accepted! You are now engaged.</b>" if cmd_type == "prop" else "💒 <b>Marriage Accepted! You are now married.</b>"
        
        await q.message.edit_caption(
            caption=msg, 
            parse_mode=ParseMode.HTML,
            reply_markup=None
        )
        await q.answer("Accepted!")
