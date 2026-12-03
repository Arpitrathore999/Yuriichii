import random
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from core.bot import app
from utils.helpers import get_reply_target
from core.database import get_user, remove_coins, add_coins
from database.mongo import db

COMMANDS = ["propose", "marriage", "divorce"]
DIVORCE_COST = 2000
ELARA_BOT_ID = 8899359004

# ══════════════════════════════════════════════════════════════════════════════
#  DATABASE HELPERS
# ══════════════════════════════════════════════════════════════════════════════
def _col():
    return db["relationships"] if db is not None else None

async def get_relationship(user_id):
    col = _col()
    if col is None: return None
    return await col.find_one({"$or": [{"user1_id": int(user_id)}, {"user2_id": int(user_id)}]})

async def create_relationship(u1_id, u1_name, u2_id, u2_name, status="engaged"):
    col = _col()
    if col is None: return
    key = f"{min(u1_id, u2_id)}:{max(u1_id, u2_id)}"
    await col.update_one(
        {"_id": key},
        {"$set": {
            "user1_id": min(u1_id, u2_id),
            "user1_name": u1_name if u1_id < u2_id else u2_name,
            "user2_id": max(u1_id, u2_id),
            "user2_name": u2_name if u1_id < u2_id else u1_name,
            "status": status
        }},
        upsert=True
    )

async def update_relationship_status(key, status):
    col = _col()
    if col is None: return
    await col.update_one({"_id": key}, {"$set": {"status": status}})

async def delete_relationship(key):
    col = _col()
    if col is None: return
    await col.delete_one({"_id": key})

# ══════════════════════════════════════════════════════════════════════════════
#  MAIN COMMAND HANDLER
# ══════════════════════════════════════════════════════════════════════════════
@app.on_message(filters.command(COMMANDS, prefixes=["/", ".", "!", "#"]))
async def marriage_commands(_, message):
    command = (message.command[0] if message.command else "").lower().lstrip("/!.#")
    sender_id = message.from_user.id
    sender_name = message.from_user.first_name or "Someone"

    # Get Target (Reply or Username)
    target = get_reply_target(message)
    if target is None and len(message.command or []) >= 2:
        username = str(message.command[1]).lstrip("@").strip()
        if username:
            try:
                target = await app.get_users(username)
            except Exception:
                pass

    rel = await get_relationship(sender_id)
    partner_id = None
    partner_name = None
    status = None

    if rel:
        status = rel["status"]
        partner_id = rel["user2_id"] if rel["user1_id"] == sender_id else rel["user1_id"]
        partner_name = rel["user2_name"] if rel["user1_id"] == sender_id else rel["user1_name"]

    # ──────────────────────────────────────────────────────────────────────────
    #  MARRIAGE COMMAND LOGIC
    # ──────────────────────────────────────────────────────────────────────────
    if command == "marriage":
        # If NO TARGET
        if target is None:
            if not rel:
                return await message.reply("𝐅𝐢𝐫𝐬𝐭 𝐏𝐫𝐨𝐩𝐨𝐬𝐞 𝐒𝐨𝐦𝐞𝐨𝐧𝐞, 𝐓𝐡𝐞𝐧 𝐌𝐚𝐫𝐫𝐢𝐚𝐠𝐞")
            
            status_text = (
                f"𝐌̲𝐚̲𝐫̲𝐫̲𝐢̲𝐚̲𝐠̲𝐞̲ 𝐬̲𝐭̲𝐚̲𝐭̲𝐮̲𝐬̲:\n"
                f"👤 𝐲𝐨𝐮: {sender_name}\n"
                f"❤️ 𝐩𝐚𝐫𝐭𝐧𝐞𝐫: {partner_name}"
            )
            return await message.reply(status_text)

        # If TARGET is provided
        if not rel:
            return await message.reply("𝐅𝐢𝐫𝐬𝐭 𝐏𝐫𝐨𝐩𝐨𝐬𝐞 𝐒𝐨𝐦𝐞𝐨𝐧𝐞, 𝐓𝐡𝐞𝐧 𝐌𝐚𝐫𝐫𝐢𝐚𝐠𝐞")
        
        if status == "married":
            return await message.reply("𝐘𝐨𝐮 𝐚𝐫𝐞 𝐚𝐥𝐫𝐞𝐚𝐝𝐲 𝐦𝐚𝐫𝐫𝐢𝐞𝐝! 😼")
        
        if status == "engaged":
            if target.id != partner_id:
                return await message.reply("𝐘𝐨𝐮 𝐚𝐫𝐞 𝐚𝐥𝐫𝐞𝐚𝐝𝐲 𝐞𝐧𝐠𝐚𝐠𝐞𝐝 𝐭𝐨 𝐬𝐨𝐦𝐞𝐨𝐧𝐞 𝐞𝐥𝐬𝐞! 😼💍")
            
            # Marry the partner
            await update_relationship_status(rel["_id"], "married")
            return await message.reply(f"💒 𝐂𝐨𝐧𝐠𝐫𝐚𝐭𝐮𝐥𝐚𝐭𝐢𝐨𝐧𝐬! {sender_name} 𝐚𝐧𝐝 {partner_name} 𝐚𝐫𝐞 𝐧𝐨𝐰 𝐌𝐚𝐫𝐫𝐢𝐞𝐝! 💍❤️")

    # ──────────────────────────────────────────────────────────────────────────
    #  PROPOSE COMMAND LOGIC
    # ──────────────────────────────────────────────────────────────────────────
    if command == "propose":
        if target is None:
            return await message.reply("𝐖𝐡𝐨 𝐝𝐨 𝐲𝐨𝐮 𝐰𝐚𝐧𝐭 𝐭𝐨 𝐩𝐫𝐨𝐩𝐨𝐬𝐞 𝐭𝐨? 💍")
        
        if target.id == sender_id:
            return await message.reply("You cannot propose to yourself.")
        
        if target.is_bot:
            return await message.reply("Bots don't get married. 🤖")

        if rel:
            if status == "engaged":
                return await message.reply("𝐘𝐨𝐮 𝐚𝐫𝐞 𝐚𝐥𝐫𝐞𝐚𝐝𝐲 𝐞𝐧𝐠𝐚𝐠𝐞𝐝! 😼💍")
            elif status == "married":
                return await message.reply("𝐘𝐨𝐮 𝐚𝐫𝐞 𝐚𝐥𝐫𝐞𝐚𝐝𝐲 𝐦𝐚𝐫𝐫𝐢𝐞𝐝! 😼")

        # Check if target is already in a relationship
        target_rel = await get_relationship(target.id)
        if target_rel:
            return await message.reply(f"{target.first_name} is already {target_rel['status']}!")

        target_name = target.first_name or "Someone"

        text = (
            f"{sender_name}, {target_name} 𝐢𝐬 𝐩𝐫𝐨𝐩𝐨𝐬𝐢𝐧𝐠 𝐭𝐨 𝐲𝐨𝐮! 💍\n"
            f" 𝑾𝒊𝒍𝒍 𝒚𝒐𝒖 𝒃𝒆 𝒎𝒊𝒏𝒆? 💍❤️"
        )
        
        buttons = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("𝐀𝐜𝐜𝐞𝐩𝐭 💍", callback_data=f"rel_acc:{sender_id}:{target.id}"),
                InlineKeyboardButton("𝐑𝐞𝐣𝐞𝐜𝐭 ❌", callback_data=f"rel_rej:{sender_id}:{target.id}")
            ]
        ])
        return await message.reply(text, reply_markup=buttons)

    # ──────────────────────────────────────────────────────────────────────────
    #  DIVORCE COMMAND LOGIC
    # ──────────────────────────────────────────────────────────────────────────
    if command == "divorce":
        if not rel or status != "married":
            return await message.reply("𝐘𝐨𝐮 𝐚𝐫𝐞 𝐧𝐨𝐭 𝐦𝐚𝐫𝐫𝐢𝐞𝐝! 😿")

        user_doc = await get_user(sender_id)
        balance = int(user_doc.get("coins", 0)) if user_doc else 0

        if balance < DIVORCE_COST:
            return await message.reply(
                "𝐘𝐨𝐮 𝐝𝐨𝐧'𝐭 𝐡𝐚𝐯𝐞 𝐞𝐧𝐨𝐮𝐠𝐡 𝐛𝐚𝐥𝐚𝐧𝐜𝐞 𝐭𝐨 𝐝𝐢𝐯𝐨𝐫𝐜𝐞. 💔\n"
                "𝐘𝐨𝐮 𝐧𝐞𝐞𝐝 𝐚𝐭 𝐥𝐞𝐚𝐬𝐭 $2,000. 💰"
            )

        success = await remove_coins(sender_id, DIVORCE_COST)
        if success:
            await add_coins(ELARA_BOT_ID, DIVORCE_COST)
            await delete_relationship(rel["_id"])
            return await message.reply(
                f"𝐘𝐨𝐮 𝐚𝐫𝐞 𝐧𝐨𝐰 𝐝𝐢𝐯𝐨𝐫𝐜𝐞𝐝 𝐟𝐫𝐨𝐦 {partner_name}! 💔 𝐘𝐨𝐮 𝐥𝐨𝐬𝐭 $2,000 𝐢𝐧 𝐭𝐡𝐞 𝐩𝐫𝐨𝐜𝐞𝐬𝐬. 💸"
            )
        else:
            return await message.reply("❌ Transaction failed. Try again later.")


# ══════════════════════════════════════════════════════════════════════════════
#  CALLBACKS (ACCEPT / REJECT)
# ══════════════════════════════════════════════════════════════════════════════
@app.on_callback_query(filters.regex(r"^rel_(acc|rej):"))
async def proposal_callbacks(_, q):
    try:
        _, action, sender_id, target_id = q.data.split(":")
        sender_id, target_id = int(sender_id), int(target_id)
    except Exception:
        return await q.answer("Invalid data.", show_alert=True)

    if q.from_user.id != target_id:
        return await q.answer("❌ This proposal is not for you!", show_alert=True)

    # Fetch names
    try:
        sender = await app.get_users(sender_id)
        sender_name = sender.first_name or "Someone"
    except Exception:
        sender_name = f"User {sender_id}"
    
    target_name = q.from_user.first_name or "Someone"

    if action == "rej":
        text = f"{target_name} 𝐡𝐚𝐬 𝐝𝐞𝐜𝐥𝐢𝐧𝐞𝐝 𝐭𝐡𝐞 𝐩𝐫𝐨𝐩𝐨𝐬𝐚𝐥 𝐟𝐫𝐨𝐦 {sender_name} 💔"
        try:
            await q.message.edit_text(text, parse_mode=ParseMode.HTML)
        except:
            pass
        return await q.answer("Rejected!")

    if action == "acc":
        # Double check if either is already in a relationship
        if await get_relationship(sender_id) or await get_relationship(target_id):
            return await q.answer("❌ One of you is already in a relationship!", show_alert=True)

        await create_relationship(sender_id, sender_name, target_id, target_name, status="engaged")
        
        text = f"💞 𝐂𝐨𝐧𝐠𝐫𝐚𝐭𝐮𝐥𝐚𝐭𝐢𝐨𝐧𝐬! {sender_name} 𝐚𝐧𝐝 {target_name} 𝐚𝐫𝐞 𝐧𝐨𝐰 𝐄𝐧𝐠𝐚𝐠𝐞𝐝! 💍❤️"
        try:
            await q.message.edit_text(text, parse_mode=ParseMode.HTML)
        except:
            pass
        return await q.answer("Accepted!")
