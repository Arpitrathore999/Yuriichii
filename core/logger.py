# --------------------------------------------------------------------------------
# Elara © 2026
# core/logger.py — Reliable bot activity logger (Fixed & Hardened)
# --------------------------------------------------------------------------------

from __future__ import annotations

import html
import os
import platform
import sys
from datetime import datetime, timezone
from typing import Any, Optional

try:
    import psutil
except Exception:
    psutil = None

from pyrogram.enums import ChatType, ParseMode
from pyrogram.types import LinkPreviewOptions

import config
from core.bot import app
from database.mongo import db

# Config fallback
try:
    LOG_GROUP_ID = int(
        os.getenv("LOG_GROUP_ID")
        or getattr(config, "LOG_GROUP_ID", 0)
        or 0
    )
except (TypeError, ValueError):
    LOG_GROUP_ID = 0

_NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _esc(value: Any) -> str:
    """Escape untrusted values before inserting them into Telegram HTML."""
    if value is None:
        return "—"
    return html.escape(str(value), quote=True)


def _collection(name: str):
    if db is None:
        return None
    try:
        return db[name]
    except Exception as exc:
        print(f"[LOGGER db:{name}] {type(exc).__name__}: {exc}", flush=True)
        return None


def _groups_col():
    return _collection("bot_groups")


def _startups_col():
    return _collection("bot_startups")


async def _send_log(message: str) -> bool:
    """Send to the configured log group; fall back to the owner if needed."""
    destinations = []

    if LOG_GROUP_ID:
        destinations.append(("log-group", LOG_GROUP_ID))

    try:
        owner_id = int(getattr(config, "OWNER_ID", 0) or 0)
        if owner_id and owner_id != LOG_GROUP_ID:
            destinations.append(("owner-dm", owner_id))
    except (TypeError, ValueError):
        print("[LOGGER] config.OWNER_ID is missing or invalid", flush=True)

    for label, chat_id in destinations:
        try:
            # Primary attempt with HTML
            await app.send_message(
                chat_id,
                message,
                parse_mode=ParseMode.HTML,
                link_preview_options=_NO_PREVIEW,
            )
            return True
        except Exception as exc:
            # Fallback: If HTML fails (e.g., invalid markup), send as plain text
            print(f"[LOGGER {label} HTML failed] {type(exc).__name__}: {exc}", flush=True)
            try:
                await app.send_message(chat_id, message, link_preview_options=_NO_PREVIEW)
                return True
            except Exception as e2:
                print(f"[LOGGER {label} fallback failed] {type(e2).__name__}: {e2}", flush=True)

    if not destinations:
        print("[LOGGER] No LOG_GROUP_ID or valid OWNER_ID configured", flush=True)
    return False


async def _fresh_chat(chat: Any):
    """Refresh Chat fields; use the original object if Telegram lookup fails."""
    try:
        chat_id = int(chat.id)
        return await app.get_chat(chat_id)
    except Exception as exc:
        print(f"[LOGGER get_chat:{getattr(chat, 'id', '?')}] {type(exc).__name__}: {exc}", flush=True)
        return chat


async def _member_count(chat: Any) -> Optional[int]:
    """Ask Telegram for the current count instead of trusting a stale Chat field."""
    try:
        count = await app.get_chat_members_count(int(chat.id))
        return int(count)
    except Exception as exc:
        fallback = getattr(chat, "members_count", None)
        if fallback is not None:
            try:
                return int(fallback)
            except (TypeError, ValueError):
                pass
        # print(f"[LOGGER member-count:{getattr(chat, 'id', '?')}] {type(exc).__name__}: {exc}", flush=True)
        return None


def _chat_type(chat: Any) -> str:
    value = getattr(chat, "type", None)
    value = getattr(value, "value", value)
    if value is None:
        return "unknown"
    return str(value).lower().replace("chattype.", "")


async def _group_link(chat: Any, create_if_missing: bool = True) -> Optional[str]:
    username = getattr(chat, "username", None)
    if username:
        return f"https://t.me/{str(username).lstrip('@')}"

    invite_link = getattr(chat, "invite_link", None)
    if invite_link and str(invite_link).startswith(("https://t.me/", "http://t.me/")):
        return str(invite_link)

    if create_if_missing:
        try:
            exported = await app.export_chat_invite_link(int(chat.id))
            if exported and str(exported).startswith(("https://t.me/", "http://t.me/")):
                return str(exported)
        except Exception:
            pass # Bot likely doesn't have admin rights to export link

    return None


def _link_line(link: Optional[str]) -> str:
    if link:
        safe_url = _esc(link)
        return f'🔗 <b>ʟɪɴᴋ:</b> <a href="{safe_url}">Open group</a>\n'
    return "🔗 <b>ʟɪɴᴋ:</b> <code>Private link unavailable (bot needs invite permission)</code>\n"


def _user_details(user: Any) -> str:
    if not user:
        return "Unknown / not provided"
    user_id = getattr(user, "id", None)
    name = (
        getattr(user, "first_name", None)
        or getattr(user, "title", None)
        or getattr(user, "username", None)
        or str(user_id or "Unknown")
    )
    username = getattr(user, "username", None)
    if user_id:
        mention = f'<a href="tg://user?id={int(user_id)}">{_esc(name)}</a>'
        username_line = f"\n🔗 <b>ᴜsᴇʀɴᴀᴍᴇ:</b> <code>@{_esc(username)}</code>" if username else ""
        return f"{mention}\n🆔 <b>ɪᴅ:</b> <code>{int(user_id)}</code>{username_line}"
    return _esc(name)


async def log_startup():
    try:
        boot_time = _now()
        cpu_count = os.cpu_count() or 0
        ram_total_gb = disk_total_gb = cpu_percent = 0.0
        
        if psutil is not None:
            try:
                ram_total_gb = round(psutil.virtual_memory().total / (1024 ** 3), 2)
                disk_total_gb = round(psutil.disk_usage(os.path.abspath(os.sep)).total / (1024 ** 3), 2)
                cpu_percent = round(psutil.cpu_percent(interval=None), 1)
            except Exception as exc:
                print(f"[LOGGER system-stats] {type(exc).__name__}: {exc}", flush=True)

        try:
            me = await app.get_me()
            bot_id = int(me.id)
            bot_username = getattr(me, "username", None)
            bot_name = getattr(me, "first_name", None) or "Elara"
        except Exception as exc:
            print(f"[LOGGER startup get_me] {type(exc).__name__}: {exc}", flush=True)
            bot_id = 0
            bot_username = None
            bot_name = getattr(config, "BOT_NAME", None) or "Elara"

        data = {
            "boot_time": boot_time,
            "bot_id": bot_id,
            "bot_username": bot_username or "",
            "bot_name": bot_name,
            "python_version": sys.version.split()[0],
            "platform": f"{platform.system()} {platform.release()}",
            "cpu_count": cpu_count,
            "cpu_percent": cpu_percent,
            "ram_total_gb": ram_total_gb,
            "disk_total_gb": disk_total_gb,
            "pid": os.getpid(),
        }

        col = _startups_col()
        if col is not None:
            try:
                await col.insert_one(data)
            except Exception as exc:
                print(f"[LOGGER startup-db] {type(exc).__name__}: {exc}", flush=True)

        if bot_username:
            bot_line = f'<a href="https://t.me/{_esc(bot_username)}">{_esc(bot_name)}</a>'
            username_line = f"@{_esc(bot_username)}"
        else:
            bot_line = _esc(bot_name)
            username_line = "Not set"

        message = (
            "🚀 <b>ᴇʟᴀʀᴀ sᴛᴀʀᴛᴇᴅ</b>\n\n"
            f"🕐 <b>ᴛɪᴍᴇ:</b> <code>{boot_time.strftime('%Y-%m-%d %H:%M:%S')} UTC</code>\n"
            f"🤖 <b>ʙᴏᴛ:</b> {bot_line}\n"
            f"🆔 <b>ʙᴏᴛ ɪᴅ:</b> <code>{bot_id or 'Unavailable'}</code>\n"
            f"👤 <b>ᴜsᴇʀɴᴀᴍᴇ:</b> <code>{username_line}</code>\n\n"
            "💻 <b>sʏsᴛᴇᴍ:</b>\n"
            f"• <b>ᴏs:</b> <code>{_esc(data['platform'])}</code>\n"
            f"• <b>ᴘʏᴛʜᴏɴ:</b> <code>{_esc(data['python_version'])}</code>\n"
            f"• <b>ᴄᴘᴜ:</b> <code>{cpu_count} cores ({cpu_percent}%)</code>\n"
            f"• <b>ʀᴀᴍ:</b> <code>{ram_total_gb} GB</code>\n"
            f"• <b>ᴅɪsᴋ:</b> <code>{disk_total_gb} GB</code>\n"
            f"• <b>ᴘɪᴅ:</b> <code>{data['pid']}</code>"
        )
        await _send_log(message)
        print(f"[LOGGER] startup logged — {bot_username or bot_id}", flush=True)
    except Exception as exc:
        print(f"[LOGGER startup] {type(exc).__name__}: {exc}", flush=True)


async def log_group_join(chat, added_by=None, is_new: Optional[bool] = None):
    try:
        chat = await _fresh_chat(chat)
        chat_id = int(chat.id)
        title = getattr(chat, "title", None) or "Unknown group"
        username = getattr(chat, "username", None) or ""
        chat_type = _chat_type(chat)
        member_count = await _member_count(chat)
        group_link = await _group_link(chat, create_if_missing=True)
        now = _now()

        col = _groups_col()
        previous = None
        if col is not None:
            try:
                previous = await col.find_one({"chat_id": chat_id})
            except Exception as exc:
                print(f"[LOGGER group-read] {type(exc).__name__}: {exc}", flush=True)

        was_active = bool(previous and previous.get("active") is True)
        joined_as_new = (not was_active) if is_new is None else bool(is_new)
        if previous is not None and was_active:
            joined_as_new = False

        data = {
            "chat_id": chat_id,
            "title": title,
            "username": username,
            "type": chat_type,
            "member_count": member_count,
            "link": group_link or "",
            "last_seen_at": now,
        }

        if col is not None:
            try:
                update = {
                    "$set": {**data, "active": True, "last_joined_at": now},
                    "$setOnInsert": {"first_joined_at": now},
                }
                if not was_active:
                    update["$inc"] = {"join_count": 1}
                await col.update_one({"chat_id": chat_id}, update, upsert=True)
            except Exception as exc:
                print(f"[LOGGER group-db] {type(exc).__name__}: {exc}", flush=True)

        count_text = str(member_count) if member_count is not None else "Unavailable"
        message = (
            f"📍 <b>ɢʀᴏᴜᴘ {'🆕 ᴊᴏɪɴᴇᴅ' if joined_as_new else '🔄 ʀᴇ-ᴊᴏɪɴᴇᴅ'}</b>\n\n"
            f"📛 <b>ᴛɪᴛʟᴇ:</b> {_esc(title)}\n"
            f"🆔 <b>ɢʀᴏᴜᴘ ɪᴅ:</b> <code>{chat_id}</code>\n"
            f"{_link_line(group_link)}"
            f"👥 <b>ᴍᴇᴍʙᴇʀs:</b> <code>{count_text}</code>\n"
            f"📂 <b>ᴛʏᴘᴇ:</b> <code>{_esc(chat_type)}</code>\n\n"
            f"👤 <b>ᴀᴅᴅᴇᴅ ʙʏ:</b>\n{_user_details(added_by)}"
        )
        await _send_log(message)
        print(f"[LOGGER] group joined: {title} ({chat_id}), members={count_text}", flush=True)
    except Exception as exc:
        print(f"[LOGGER group-join] {type(exc).__name__}: {exc}", flush=True)


async def log_group_leave(chat):
    try:
        chat = await _fresh_chat(chat)
        chat_id = int(chat.id)
        title = getattr(chat, "title", None) or "Unknown group"
        member_count = await _member_count(chat)
        group_link = await _group_link(chat, create_if_missing=False)

        col = _groups_col()
        if col is not None:
            try:
                await col.update_one(
                    {"chat_id": chat_id},
                    {"$set": {
                        "title": title,
                        "member_count": member_count,
                        "link": group_link or "",
                        "left_at": _now(),
                        "active": False,
                    }},
                    upsert=True,
                )
            except Exception as exc:
                print(f"[LOGGER leave-db] {type(exc).__name__}: {exc}", flush=True)

        count_text = str(member_count) if member_count is not None else "Unavailable"
        message = (
            "🚪 <b>ɢʀᴏᴜᴘ ʟᴇꜰᴛ</b>\n\n"
            f"📛 <b>ᴛɪᴛʟᴇ:</b> {_esc(title)}\n"
            f"🆔 <b>ɢʀᴏᴜᴘ ɪᴅ:</b> <code>{chat_id}</code>\n"
            f"{_link_line(group_link)}"
            f"👥 <b>ᴍᴇᴍʙᴇʀs:</b> <code>{count_text}</code>"
        )
        await _send_log(message)
        print(f"[LOGGER] group left: {title} ({chat_id})", flush=True)
    except Exception as exc:
        print(f"[LOGGER leave] {type(exc).__name__}: {exc}", flush=True)


async def sync_existing_groups():
    try:
        col = _groups_col()
        if col is None:
            print("[LOGGER sync] MongoDB unavailable; skipped", flush=True)
            return 0

        synced = 0
        async for dialog in app.get_dialogs():
            chat = getattr(dialog, "chat", None)
            if chat is None:
                continue

            chat_type = _chat_type(chat)
            if chat_type not in ("group", "supergroup"):
                continue

            chat_id = int(chat.id)
            member_count = await _member_count(chat)
            link = await _group_link(chat, create_if_missing=False)
            now = _now()

            try:
                await col.update_one(
                    {"chat_id": chat_id},
                    {"$set": {
                        "chat_id": chat_id,
                        "title": getattr(chat, "title", None) or "Unknown group",
                        "username": getattr(chat, "username", None) or "",
                        "type": chat_type,
                        "member_count": member_count,
                        "link": link or "",
                        "active": True,
                        "last_seen_at": now,
                    },
                    "$setOnInsert": {
                        "first_joined_at": now,
                        "join_count": 0,
                    }},
                    upsert=True,
                )
                synced += 1
            except Exception as exc:
                print(f"[LOGGER sync-group:{chat_id}] {type(exc).__name__}: {exc}", flush=True)

        print(f"[LOGGER] synced {synced} groups from Telegram dialogs", flush=True)
        return synced
    except Exception as exc:
        print(f"[LOGGER sync] {type(exc).__name__}: {exc}", flush=True)
        return 0
