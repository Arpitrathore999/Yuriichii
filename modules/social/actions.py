import random
from pathlib import Path

from .settings import get_social_data, DEFAULT_CAPTIONS
from .relationship import get_status, set_status, clear_status
from core.bot import app

SUPPORTED_MEDIA = {".gif", ".mp4", ".webm", ".jpg", ".jpeg", ".png", ".webp"}


async def mention(user):
    if not user:
        return "User"
        
    user_id = getattr(user, "id", None)
    name = getattr(user, "first_name", None) or getattr(user, "username", None)
    
    if not name and user_id:
        try:
            full_user = await app.get_users(user_id)
            if full_user:
                name = getattr(full_user, "first_name", None) or getattr(full_user, "username", None)
        except Exception as e:
            print(f"[SOCIAL MENTION FETCH ERROR] {user_id}: {e}", flush=True)

    if not name:
        name = getattr(user, "last_name", None)
        
    if not name:
        name = f"User {user_id}" if user_id else "Someone"

    name = str(name).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if user_id:
        return f'<a href="tg://user?id={int(user_id)}">{name}</a>'
    return name


def render_caption(template, a, b):
    fallback = "{a} interacted with {b} ❤️"
    try:
        if not isinstance(template, str) or not template.strip():
            template = fallback
        return template.format(a=a, b=b, pct=random.randint(1, 100))
    except Exception as e:
        print(f"[SOCIAL CAPTION ERROR] {type(e).__name__}: {e}", flush=True)
        return fallback.format(a=a, b=b)


def get_local_media(command):
    try:
        project_root = Path(__file__).resolve().parents[2]
        folder = project_root / "assets" / "social" / command

        if not folder.is_dir():
            return None

        files = sorted(
            p for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_MEDIA
        )
        if not files:
            return None

        return str(random.choice(files))
    except Exception as e:
        print(f"[SOCIAL MEDIA ERROR] /{command}: {type(e).__name__}: {e}", flush=True)
        return None


async def get_gif_file_id(command):
    return get_local_media(command)


async def action(message, command, target):
    a = await mention(message.from_user)
    b = await mention(target)

    try:
        data = await get_social_data(command)
    except Exception:
        data = {"captions": []}

    captions = data.get("captions") or DEFAULT_CAPTIONS.get(command) or ["{a} interacted with {b} ❤️"]
    template = random.choice(captions) if captions else "{a} interacted with {b} ❤️"
    text = render_caption(template, a, b)

    if command == "propose":
        status = await get_status(message.from_user.id, target.id)
        if status in {"engaged", "married"}:
            return "💍 Tum dono ka relationship already hai. ❤️"
            
    elif command == "marriage":
        status = await get_status(message.from_user.id, target.id)
        if status != "engaged":
            return "❌ Pehle proposal accept hona chahiye. 💍"
            
    elif command == "divorce":
        status = await get_status(message.from_user.id, target.id)
        if status != "married":
            return "😭 Tum dono married hi nahi ho."
        await clear_status(message.from_user.id, target.id)

    return text
