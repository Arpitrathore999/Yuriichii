"""Group coupons. One active coupon per group, funded from the creator's balance."""
from html import escape

from pymongo.errors import DuplicateKeyError
from pyrogram import filters, StopPropagation
from pyrogram.enums import ChatMemberStatus, ChatType, ParseMode

from core.bot import app
from core.database import ensure_user
from core.premium import is_premium
from database.mongo import db

PREFIXES = ["/", ".", "!"]


def command(name, group_only=True):
    def wrap(fn):
        async def run(_, m):
            if m.from_user and db is not None:
                if group_only and m.chat.type == ChatType.PRIVATE:
                    await m.reply("⚠️ Use this command in a group.")
                else:
                    await ensure_user(m.from_user)
                    await fn(m)
            raise StopPropagation
        app.on_message(filters.command(name, prefixes=PREFIXES), group=-1)(run)
        return fn
    return wrap


async def _is_admin(m):
    member = await app.get_chat_member(m.chat.id, m.from_user.id)
    return member.status in (ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR)


async def _pay(user_id, amount):
    await db["users"].update_one({"_id": user_id}, {"$inc": {"coins": amount}})


@command("create_coupon")
async def create(m):
    args = m.command[1:]
    if len(args) != 3 or not (args[1].isdecimal() and args[2].isdecimal()):
        return await m.reply("⚠️ Use: /create_coupon CODE amount users\nExample: /create_coupon PARTY 100 10")
    code, amount, users = args[0].upper(), int(args[1]), int(args[2])
    if not (code.isalnum() and len(code) <= 20 and amount >= 1 and 1 <= users <= 1000):
        return await m.reply("⚠️ Code: letters/numbers (max 20). Amount: 1+. Users: 1 - 1000.")
    if not await _is_admin(m) or not await is_premium(m.from_user.id):
        return await m.reply("⚠️ Only a Premium group admin can create coupons.")
    await db["coupons"].delete_one({"_id": m.chat.id, "left": 0})
    if await db["coupons"].find_one({"_id": m.chat.id}):
        return await m.reply("⚠️ This group already has a coupon. Delete it with /del_coupon")
    total = amount * users
    paid = await db["users"].update_one({"_id": m.from_user.id, "coins": {"$gte": total}},
                                        {"$inc": {"coins": -total}})
    if not paid.modified_count:
        return await m.reply(f"⚠️ You need ${total:,} in your balance.")
    try:
        await db["coupons"].insert_one({"_id": m.chat.id, "code": code, "amount": amount, "users": users,
                                        "left": users, "claimed": [], "creator": m.from_user.id})
    except DuplicateKeyError:
        await _pay(m.from_user.id, total)
        return await m.reply("⚠️ This group already has a coupon.")
    await m.reply(f"🎟 Coupon created!\n${amount:,} each for {users} users\nClaim: <code>/coupon {code}</code>",
                  parse_mode=ParseMode.HTML)


@command("coupon")
async def redeem(m):
    if len(m.command) != 2:
        return await m.reply("⚠️ Use: /coupon CODE")
    code, uid = m.command[1].upper(), m.from_user.id
    coupon = await db["coupons"].find_one_and_update(
        {"_id": m.chat.id, "code": code, "left": {"$gt": 0}, "claimed": {"$ne": uid}},
        {"$inc": {"left": -1}, "$push": {"claimed": uid}})
    if coupon:
        await _pay(uid, coupon["amount"])
        return await m.reply(f"🎉 You claimed ${coupon['amount']:,}!")
    coupon = await db["coupons"].find_one({"_id": m.chat.id, "code": code})
    if not coupon:
        return await m.reply("⚠️ Invalid coupon code.")
    await m.reply("⚠️ You already claimed it." if uid in coupon["claimed"] else "⚠️ This coupon is fully claimed.")


@command("del_coupon")
async def delete(m):
    coupon = await db["coupons"].find_one({"_id": m.chat.id})
    if not coupon:
        return await m.reply("⚠️ No coupon in this group.")
    if m.from_user.id != coupon["creator"] and not await _is_admin(m):
        return await m.reply("⚠️ Only the creator or a group admin can delete it.")
    coupon = await db["coupons"].find_one_and_delete({"_id": m.chat.id})
    if not coupon:
        return
    refund = coupon["left"] * coupon["amount"]
    await _pay(coupon["creator"], refund)
    await m.reply(f"🗑 Coupon deleted. ${refund:,} returned to the creator.")


@command("status")
async def status(m):
    query = {"_id": m.chat.id}
    if len(m.command) > 1:
        query["code"] = m.command[1].upper()
    c = await db["coupons"].find_one(query)
    if not c:
        return await m.reply("⚠️ Coupon not found.")
    await m.reply(f"🎟 {escape(c['code'])}: ${c['amount']:,} each, {c['left']}/{c['users']} claims left")


@command("coupons", group_only=False)
async def coupons(m):
    await m.reply("🎟 Coupon commands\n\n/create_coupon CODE amount users\n/coupon CODE - redeem\n"
                  "/status - check coupon\n/del_coupon - delete and refund\n\n"
                  "One coupon per group. Creator must be a Premium admin.")
