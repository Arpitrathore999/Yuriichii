from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from core.bot import app
from utils.helpers import get_reply_target
from database.friends import (
    add_friend_request, accept_friend_request, reject_friend_request,
    delete_friend, change_tag, get_friends, get_friend_by_tag,
    get_friend_count, get_top_friends
)

PREFIXES = ["/", "!", "."]

# ─── MENTION HELPERS ──────────────────────────────────────────────────────────
def _hidden_mention(user_id):
    return f'<a href="tg://user?id={int(user_id)}">&#8203;</a>'

def _visible_mention(user_id, name):
    safe_name = str(name or "User").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return f'<a href="tg://user?id={int(user_id)}">{safe_name}</a>'

FRIENDS_MENU = (
    "👥 <b>ꜰʀɪᴇɴᴅꜱ ꜱʏꜱᴛᴇᴍ ᴍᴇɴᴜ</b>\n\n"
    "• <code>/addf &lt;tag&gt;</code> - ʀᴇᴘʟʏ ᴛᴏ ᴀᴅᴅ ᴀ ꜰʀɪᴇɴᴅ\n"
    "• <code>/tag &lt;tag|all&gt;</code> - ᴛᴀɢ ꜰʀɪᴇɴᴅ(ꜱ)\n"
    "• <code>/t &lt;tag|all&gt;</code> - ꜱʜᴏʀᴛᴄᴜᴛ ꜰᴏʀ ᴛᴀɢ\n"
    "• <code>/ctag &lt;old&gt; &lt;new&gt;</code> - ᴄʜᴀɴɢᴇ ᴛᴀɢ ɴᴀᴍᴇ\n"
    "• <code>/delf &lt;tag|all&gt;</code> - ᴅᴇʟᴇᴛᴇ ᴀ ꜰʀɪᴇɴᴅ ᴏʀ ᴀʟʟ\n"
    "• <code>/allf</code> - ʟɪꜱᴛ ᴀʟʟ ʏᴏᴜʀ ꜰʀɪᴇɴᴅꜱ\n"
    "• <code>/friend</code> - ꜱʜᴏᴡ ꜰʀɪᴇɴᴅꜱ ᴄᴏᴜɴᴛ\n"
    "• <code>/topf</code> - ᴛᴏᴘ 10 ᴜꜱᴇʀꜱ ᴡɪᴛʜ ᴍᴏꜱᴛ ꜰʀɪᴇɴᴅꜱ"
)

@app.on_message(filters.command("friends", prefixes=PREFIXES))
async def cmd_friends_menu(_, message):
    await message.reply(FRIENDS_MENU, parse_mode=ParseMode.HTML)

# ─── ADD FRIEND ───────────────────────────────────────────────────────────────
@app.on_message(filters.command("addf", prefixes=PREFIXES))
async def cmd_add_friend(_, message):
    target = get_reply_target(message)
    if not target:
        return await message.reply("⚠️ <b>ᴜꜱᴀɢᴇ:</b> /addf &lt;TAG&gt; (REPLY)", parse_mode=ParseMode.HTML)
    if target.is_bot:
        return await message.reply("❌ You can't add a bot as a friend.")
    if target.id == message.from_user.id:
        return await message.reply("❌ You can't add yourself.")

    args = message.command[1:]
    if not args:
        return await message.reply("❗ <b>ᴘʀᴏᴠɪᴅᴇ ᴀ ᴛᴀɢ ɴᴀᴍᴇ:</b> /addf &lt;tag_name&gt;", parse_mode=ParseMode.HTML)
    
    tag_name = args[0].lower()
    requester_name = message.from_user.first_name or "Someone"
    target_name = target.first_name or "User"

    success = await add_friend_request(message.from_user.id, requester_name, target.id, target_name, tag_name)
    if not success:
        return await message.reply("❌ You already have a friend with this tag!")

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ ACCEPT", callback_data=f"fr:acc:{message.from_user.id}:{target.id}:{tag_name}"),
            InlineKeyboardButton("❗ DECLINE", callback_data=f"fr:dec:{message.from_user.id}:{target.id}:{tag_name}")
        ]
    ])
    
    text = (
        f"👤 {_visible_mention(message.from_user.id, requester_name)}, {_visible_mention(target.id, target_name)} "
        f"ᴡᴀɴᴛꜱ ᴛᴏ ᴛᴀɢ ʏᴏᴜ ᴀꜱ '<b>{tag_name}</b>'."
    )
    await message.reply(text, parse_mode=ParseMode.HTML, reply_markup=kb)

# ─── ACCEPT / DECLINE CALLBACKS ───────────────────────────────────────────────
@app.on_callback_query(filters.regex(r"^fr:(acc|dec):"))
async def cb_friend_req(_, q):
    parts = q.data.split(":")
    action = parts[1]
    requester_id = int(parts[2])
    target_id = int(parts[3])
    tag_name = parts[4]

    if q.from_user.id != target_id:
        return await q.answer("❌ This request is not for you!", show_alert=True)

    if action == "acc":
        # Yahan target ka real-time naam update kar rahe hain taaki "User" na aaye
        target_name = q.from_user.first_name or "User"
        await accept_friend_request(requester_id, target_id, target_name)
        await q.message.edit_text(f"✅ <b>ACCEPTED!</b> They can now tag you using <code>/tag {tag_name}</code>.", parse_mode=ParseMode.HTML)
        await q.answer("Friend Added!")
    else:
        await reject_friend_request(requester_id, target_id)
        await q.message.edit_text("❌ <b>Request Declined.</b>", parse_mode=ParseMode.HTML)
        await q.answer("Declined.")

# ─── TAG / T (MULTIPLE TAGS SUPPORT) ──────────────────────────────────────────
@app.on_message(filters.command(["tag", "t"], prefixes=PREFIXES))
async def cmd_tag(_, message):
    args = message.command[1:]
    if not args:
        return await message.reply("⚠️ <b>ᴜꜱᴀɢᴇ:</b> /tag &lt;TAG1&gt; &lt;TAG2&gt; ... [TEXT]", parse_mode=ParseMode.HTML)

    sender_name = message.from_user.first_name or "Someone"
    sender_mention = _visible_mention(message.from_user.id, sender_name)

    tag_matches = []
    custom_text_words = []
    parsing_tags = True

    # ── Step 1: Parse Multiple Tags ──
    if args[0].lower() == "all":
        friends = await get_friends(message.from_user.id)
        if not friends:
            return await message.reply("❌ You don't have any friends to tag.")
        tag_matches = friends
        custom_text_words = args[1:]
        parsing_tags = False
    else:
        for word in args:
            if parsing_tags:
                friend = await get_friend_by_tag(message.from_user.id, word.lower())
                if friend:
                    # Fix purane "User" naam ko real-time fetch karke
                    t_name = friend.get("target_name")
                    if not t_name or t_name == "User":
                        try:
                            u = await app.get_users(friend["target_id"])
                            t_name = u.first_name or "User"
                        except Exception:
                            t_name = "User"
                    friend["target_name"] = t_name
                    tag_matches.append(friend)
                else:
                    parsing_tags = False
                    custom_text_words.append(word)
            else:
                custom_text_words.append(word)

    if not tag_matches:
        return await message.reply(f"❌ ɴᴏ ғʀɪᴇɴᴅ ғᴏᴜɴᴅ ᴡɪᴛʜ ᴛᴀɢ '{args[0]}'.", parse_mode=ParseMode.HTML)

    custom_text = " ".join(custom_text_words).strip()

    # ── Step 2: Build Mentions ──
    target_mentions = [_visible_mention(f["target_id"], f["target_name"]) for f in tag_matches]
    hidden_tags = "".join([_hidden_mention(f["target_id"]) for f in tag_matches])
    
    joined_mentions = ", ".join(target_mentions)

    # ── Step 3: Format Message ──
    if custom_text:
        display_text = f"{joined_mentions} {custom_text}"
    else:
        display_text = f"🙈 {sender_mention} ᴛᴀɢɢᴇᴅ {joined_mentions}"

    final_text = f"{display_text}{hidden_tags}"
    await message.reply(final_text, parse_mode=ParseMode.HTML)

# ─── CHANGE TAG ───────────────────────────────────────────────────────────────
@app.on_message(filters.command("ctag", prefixes=PREFIXES))
async def cmd_change_tag(_, message):
    args = message.command[1:]
    if len(args) < 2:
        return await message.reply("⚠️ <b>ᴜꜱᴀɢᴇ:</b> /ctag &lt;old_tag&gt; &lt;new_tag&gt;", parse_mode=ParseMode.HTML)
    
    old_tag, new_tag = args[0].lower(), args[1].lower()
    success = await change_tag(message.from_user.id, old_tag, new_tag)
    if success:
        await message.reply(f"✅ Tag changed from '<b>{old_tag}</b>' to '<b>{new_tag}</b>'.", parse_mode=ParseMode.HTML)
    else:
        await message.reply("❌ Failed. Either old tag not found, or new tag is already taken.", parse_mode=ParseMode.HTML)

# ─── DELETE FRIEND ────────────────────────────────────────────────────────────
@app.on_message(filters.command("delf", prefixes=PREFIXES))
async def cmd_delete_friend(_, message):
    args = message.command[1:]
    if not args:
        return await message.reply("⚠️ <b>ᴜꜱᴀɢᴇ:</b> /delf &lt;TAG|ALL&gt;", parse_mode=ParseMode.HTML)
    
    tag_name = args[0].lower()
    await delete_friend(message.from_user.id, tag_name)
    await message.reply(f"✅ ғʀɪᴇɴᴅ ᴡɪᴛʜ ᴛᴀɢ '{tag_name}' ʜᴀs ʙᴇᴇɴ ᴅᴇʟᴇᴛᴇᴅ.", parse_mode=ParseMode.HTML)

# ─── ALL FRIENDS ──────────────────────────────────────────────────────────────
@app.on_message(filters.command("allf", prefixes=PREFIXES))
async def cmd_all_friends(_, message):
    friends = await get_friends(message.from_user.id)
    if not friends:
        return await message.reply("❗️ ʏᴏᴜ ᴅᴏɴ'ᴛ ʜᴀᴠᴇ ᴀɴʏ ғʀɪᴇɴᴅs ʏᴇᴛ.‌‍‌")
    
    text = f"👥 <b>{message.from_user.first_name}'s ꜰʀɪᴇɴᴅꜱ ʟɪꜱᴛ:</b>\n\n"
    for f in friends:
        t_name = f.get("target_name")
        # Agar DB me "User" save hai, toh live fetch karo
        if not t_name or t_name == "User":
            try:
                u = await app.get_users(f["target_id"])
                t_name = u.first_name or "User"
            except Exception:
                t_name = "User"
                
        text += f"• <b>{f['tag_name']}</b> - {_visible_mention(f['target_id'], t_name)}\n"
    
    await message.reply(text, parse_mode=ParseMode.HTML)

# ─── FRIEND COUNT ─────────────────────────────────────────────────────────────
@app.on_message(filters.command("friend", prefixes=PREFIXES))
async def cmd_friend_count(_, message):
    count = await get_friend_count(message.from_user.id)
    await message.reply(f"👥 <b>{message.from_user.first_name}'ꜱ ᴛᴏᴛᴀʟ ꜰʀɪᴇɴᴅꜱ :</b> {count}", parse_mode=ParseMode.HTML)

# ─── TOP FRIENDS (EXTROVERTS) ─────────────────────────────────────────────────
@app.on_message(filters.command("topf", prefixes=PREFIXES))
async def cmd_top_friends(_, message):
    top_users = await get_top_friends(10)
    if not top_users:
        return await message.reply("❌ ɴᴏ ᴅᴀᴛᴀ ᴀᴠᴀɪʟᴀʙʟᴇ.")

    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    text = "🏆 <b>ᴛᴏᴘ 10 ᴜꜱᴇʀꜱ ᴡɪᴛʜ ᴍᴏꜱᴛ ꜰʀɪᴇɴᴅꜱ:</b>\n\n"
    
    for i, user in enumerate(top_users, 1):
        rank = medals.get(i, f"{i}.")
        name = user.get("name") or str(user["_id"])
        count = user["count"]
        text += f"{rank} {name} - <b>{count}</b> 👥\n"
        
    await message.reply(text, parse_mode=ParseMode.HTML)
