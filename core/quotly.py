# --------------------------------------------------------------------------------
# Elara © 2026
# core/quotly.py — Quote generation engine using public QuotLy API
# No database or persistent storage is used.
# --------------------------------------------------------------------------------

from __future__ import annotations

import base64
import binascii
import json
import os
from io import BytesIO
from typing import Optional

import aiohttp

from core.bot import app


# The first URL is the official public LyoSU deployment documented by
# https://github.com/LyoSU/quote-api. Public-instance uptime is not guaranteed.
# The Vercel endpoint is retained as a compatible fallback.
QUOTE_APIS = (
    ("https://quote.yuri.ly/quote/generate.png", "binary"),
    ("https://quote.yuri.ly/quote/generate", "json"),
    ("https://quote-generator-green-three.vercel.app/", "wrapped_json"),
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _entity_type(entity) -> str:
    value = str(getattr(entity, "type", "")).lower()
    for prefix in ("messageentitytype.", "message_entity_type."):
        if value.startswith(prefix):
            value = value[len(prefix):]
    return value


def convert_entities(entities) -> list[dict]:
    """Convert Pyrogram entities to the entity format expected by QuotLy."""
    if not entities:
        return []

    supported = {
        "bold", "italic", "underline", "strikethrough", "spoiler", "code",
        "pre", "blockquote", "text_link", "url", "mention", "text_mention",
        "hashtag", "cashtag", "bot_command", "email", "phone_number",
        "custom_emoji",
    }
    converted = []

    for entity in entities:
        entity_type = _entity_type(entity)
        if entity_type not in supported:
            continue

        item = {
            "type": entity_type,
            "offset": int(entity.offset),
            "length": int(entity.length),
        }
        url = getattr(entity, "url", None)
        if url:
            item["url"] = url

        custom_emoji_id = getattr(entity, "custom_emoji_id", None)
        if custom_emoji_id:
            item["custom_emoji_id"] = str(custom_emoji_id)

        mentioned_user = getattr(entity, "user", None)
        if mentioned_user:
            item["user"] = {
                "id": int(mentioned_user.id),
                "name": getattr(mentioned_user, "first_name", "") or "",
                "username": getattr(mentioned_user, "username", "") or "",
            }
        converted.append(item)

    return converted


async def _avatar_data_uri(user_id: int) -> Optional[str]:
    """Download a sender avatar temporarily and return it as a data URI."""
    path = None
    try:
        async for photo in app.get_chat_photos(user_id, limit=1):
            path = await app.download_media(photo.file_id)
            if not path:
                return None
            with open(path, "rb") as image_file:
                raw = image_file.read()
            if not raw:
                return None
            encoded = base64.b64encode(raw).decode("ascii")
            return f"data:image/jpeg;base64,{encoded}"
    except Exception as exc:
        print(f"[QUOTE avatar] {type(exc).__name__}: {exc}", flush=True)
        return None
    finally:
        if path and isinstance(path, str):
            try:
                os.remove(path)
            except OSError:
                pass
    return None


def _user_name(user) -> str:
    if not user:
        return "Unknown"
    first = getattr(user, "first_name", None) or ""
    last = getattr(user, "last_name", None) or ""
    full_name = f"{first} {last}".strip()
    return full_name or getattr(user, "username", None) or str(user.id)


async def build_message_dict(msg, *, include_reply: bool = False) -> dict:
    """Convert a Pyrogram Message into the payload accepted by QuotLy."""
    sender = getattr(msg, "from_user", None)
    sender_id = int(sender.id) if sender else 0
    avatar_uri = await _avatar_data_uri(sender_id) if sender else None

    message_text = getattr(msg, "text", None) or getattr(msg, "caption", None) or ""
    entities = getattr(msg, "entities", None) or getattr(msg, "caption_entities", None)

    from_data = {
        "id": sender_id,
        "name": _user_name(sender),
        "username": (getattr(sender, "username", None) or "") if sender else "",
    }
    if avatar_uri:
        from_data["photo"] = {"url": avatar_uri}

    result = {
        "entities": convert_entities(entities),
        "avatar": bool(avatar_uri),
        "from": from_data,
        "text": message_text,
    }

    if include_reply and getattr(msg, "reply_to_message", None):
        replied = msg.reply_to_message
        reply_sender = getattr(replied, "from_user", None)
        reply_text = getattr(replied, "text", None) or getattr(replied, "caption", None) or ""
        reply_entities = getattr(replied, "entities", None) or getattr(replied, "caption_entities", None)
        reply_from = {
            "id": int(reply_sender.id) if reply_sender else 0,
            "name": _user_name(reply_sender),
            "username": (getattr(reply_sender, "username", None) or "") if reply_sender else "",
        }
        result["replyMessage"] = {
            "entities": convert_entities(reply_entities),
            "from": reply_from,
            "name": reply_from["name"],
            "text": reply_text,
            "chatId": int(replied.chat.id) if getattr(replied, "chat", None) else 0,
        }

    return result


def _extract_png(raw: bytes, content_type: str, response_mode: str) -> Optional[bytes]:
    """Extract PNG bytes from either a binary or JSON API response."""
    if raw.startswith(PNG_SIGNATURE):
        return raw

    if content_type.startswith("image/"):
        # Do not mistake a JPEG/WebP response for a PNG.
        return None

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None

    if not isinstance(data, dict):
        return None
    if data.get("error") or data.get("ok") is False or data.get("status") is False:
        print(
            f"[QUOTE API] API returned error: {data.get('error') or data.get('message') or data.get('msg')}",
            flush=True,
        )
        return None

    image_value = data.get("image")
    if not image_value and isinstance(data.get("data"), dict):
        image_value = data["data"].get("image")
    if not image_value and isinstance(data.get("result"), dict):
        image_value = data["result"].get("image")

    if not isinstance(image_value, str) or not image_value:
        print(f"[QUOTE API] JSON response has no image field (mode={response_mode})", flush=True)
        return None

    if image_value.startswith("data:"):
        try:
            image_value = image_value.split(",", 1)[1]
        except IndexError:
            return None

    try:
        decoded = base64.b64decode(image_value, validate=True)
    except (binascii.Error, ValueError):
        # Some compatible forks return base64 with whitespace/newlines.
        try:
            decoded = base64.b64decode(image_value)
        except Exception:
            return None

    return decoded if decoded.startswith(PNG_SIGNATURE) else None


async def generate_quote_png(
    messages: list[dict],
    *,
    bg_color: str = "#1b1429",
    text_color: str = "#ffffff",
    reply_color: str = "#3b3b3b",
    scale: int = 2,
    width: int = 512,
    height: int = 768,
) -> Optional[bytes]:
    """Generate a PNG using public QuotLy API endpoints; no DB is involved."""
    if not messages:
        return None

    payload = {
        "type": "quote",
        "format": "png",
        "backgroundColor": bg_color,
        "width": width,
        "height": height,
        "scale": scale,
        "messages": messages,
    }
    timeout = aiohttp.ClientTimeout(total=45, connect=10)
    headers = {
        "User-Agent": "ElaraQuoteBot/1.1",
        "Accept": "image/png, application/json",
    }

    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            for url, response_mode in QUOTE_APIS:
                try:
                    request_payload = {"json": payload} if response_mode == "wrapped_json" else payload
                    async with session.post(url, json=request_payload) as response:
                        raw = await response.read()
                        if response.status != 200:
                            detail = raw[:250].decode("utf-8", errors="replace")
                            print(
                                f"[QUOTE API] {url} HTTP {response.status}: {detail}",
                                flush=True,
                            )
                            continue

                        png = _extract_png(
                            raw,
                            (response.headers.get("Content-Type") or "").lower(),
                            response_mode,
                        )
                        if png:
                            return png
                        print(f"[QUOTE API] Invalid/unrecognized image response from {url}", flush=True)
                except (aiohttp.ClientError, TimeoutError) as exc:
                    print(f"[QUOTE API] {url} request failed: {type(exc).__name__}: {exc}", flush=True)
                except Exception as exc:
                    print(f"[QUOTE API] {url} failed: {type(exc).__name__}: {exc}", flush=True)
    except Exception as exc:
        print(f"[QUOTE API] Session failed: {type(exc).__name__}: {exc}", flush=True)

    return None


def png_to_webp(png_bytes: bytes) -> Optional[bytes]:
    """Convert PNG to WebP for Telegram sticker output."""
    try:
        from PIL import Image

        with Image.open(BytesIO(png_bytes)) as image:
            output = BytesIO()
            image.convert("RGBA").save(output, format="WEBP", lossless=True, method=6)
            return output.getvalue()
    except Exception as exc:
        print(f"[QUOTE convert] PNG to WebP failed: {type(exc).__name__}: {exc}", flush=True)
        return None


def crop_to_strip(png_bytes: bytes) -> bytes:
    """Crop the center 65% of a quote image, preserving the original on failure."""
    try:
        from PIL import Image

        with Image.open(BytesIO(png_bytes)) as image:
            width, height = image.size
            new_width = max(1, int(width * 0.65))
            left = max(0, (width - new_width) // 2)
            output = BytesIO()
            image.crop((left, 0, left + new_width, height)).save(output, format="PNG")
            return output.getvalue()
    except Exception as exc:
        print(f"[QUOTE crop] {type(exc).__name__}: {exc}", flush=True)
        return png_bytes
