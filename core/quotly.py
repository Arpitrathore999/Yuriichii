# --------------------------------------------------------------------------------
# Elara © 2026
# core/quotly.py — Local quote renderer (Pillow). No external API, no database.
#
# Renders Telegram-style chat bubbles: avatar, coloured name, wrapped text with
# bold / italic / code / links / strike / underline / spoiler, emoji (needs an
# emoji font on the host, e.g. `apt install fonts-noto-color-emoji`), reply
# block, photo / static-sticker media and several messages in one image.
# --------------------------------------------------------------------------------

from __future__ import annotations

import asyncio
import glob
import io
import os
import re
from io import BytesIO
from typing import Optional

from PIL import Image, ImageDraw, ImageFont, ImageOps

from core.bot import app

# ── Paths / fonts ─────────────────────────────────────────────────────────────
_ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "assets", "fonts")
_FONT_FILES = {
    "r": "NotoSans-Regular.ttf",
    "b": "NotoSans-Bold.ttf",
    "i": "NotoSans-Italic.ttf",
    "bi": "NotoSans-BoldItalic.ttf",
}
_MONO_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
]
_EMOJI_CANDIDATES = [
    os.path.join(_ASSETS, "NotoColorEmoji.ttf"),        # bundled
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/truetype/noto-color-emoji/NotoColorEmoji.ttf",
    "/usr/share/fonts/google-noto-emoji/NotoColorEmoji.ttf",
    "/usr/share/fonts/opentype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/TTF/NotoColorEmoji.ttf",
    "/system/fonts/NotoColorEmoji.ttf",
]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Pixel scale of the generated PNG (sticker conversion later fits it to 512px).
S = 3

# text style flags
B, I, MONO, LINK, STRIKE, UNDER, SPOILER = 1, 2, 4, 8, 16, 32, 64

_ENTITY_FLAGS = {
    "bold": B, "italic": I, "code": MONO, "pre": MONO,
    "underline": UNDER, "strikethrough": STRIKE, "spoiler": SPOILER,
    "text_link": LINK | UNDER, "url": LINK, "mention": LINK, "text_mention": LINK,
    "hashtag": LINK, "cashtag": LINK, "bot_command": LINK, "email": LINK,
    "phone_number": LINK,
}

# Telegram-like name colours (index = user_id % 7)
NAME_COLORS = [
    (255, 98, 98), (255, 168, 76), (190, 135, 255), (120, 214, 90),
    (70, 214, 220), (88, 166, 255), (255, 105, 180),
]
LINK_COLOR = (110, 175, 255)
TEXT_COLOR = (255, 255, 255)
SUB_COLOR = (185, 185, 200)
IMAGE_BG = (38, 31, 58)       # background used for /q img (photo mode)


# ── Font helpers ──────────────────────────────────────────────────────────────
_font_cache: dict = {}
_cmap_cache: dict = {}
_fallback_paths: Optional[list] = None


def _first_existing(paths) -> Optional[str]:
    for path in paths:
        if path and os.path.exists(path):
            return path
    return None


def _primary_path(flags: int) -> str:
    if flags & MONO:
        mono = _first_existing(_MONO_CANDIDATES)
        if mono:
            return mono
    key = ("b" if flags & B else "") + ("i" if flags & I else "")
    return os.path.join(_ASSETS, _FONT_FILES[key or "r"])


def _get_fallbacks(flags: int = 0) -> list:
    global _fallback_paths
    if _fallback_paths is None:
        paths = [os.path.join(_ASSETS, "Poppins-Regular.ttf"),   # bundled: Devanagari/Hindi
                 *(os.path.join(_ASSETS, n) for n in (       # fancy names and symbols
                     "NotoSansMath-Regular.ttf", "NotoSans-Regular.ttf", "DejaVuSans.ttf",
                     "NotoSansSymbols-Regular.ttf", "NotoSansSymbols2-Regular.ttf")),
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
        for pattern in ("/usr/share/fonts/truetype/noto/NotoSans*-Regular.ttf",
                        "/usr/share/fonts/noto/NotoSans*-Regular.ttf",
                        "/usr/share/fonts/truetype/noto/NotoSansDevanagari*.ttf"):
            paths += sorted(glob.glob(pattern))
        _fallback_paths = [p for p in dict.fromkeys(paths) if os.path.exists(p)]
    if flags & B:
        bold = os.path.join(_ASSETS, "Poppins-Bold.ttf")
        if os.path.exists(bold):
            return [bold] + _fallback_paths
    return _fallback_paths


def _font(path: str, size: int):
    key = (path, size)
    font = _font_cache.get(key)
    if font is None:
        try:
            font = ImageFont.truetype(path, size)
        except Exception:
            try:
                font = ImageFont.load_default(size)
            except Exception:
                font = ImageFont.load_default()
        _font_cache[key] = font
    return font


def _cmap(path: str):
    """Set of code points a font covers (needs fontTools; None = unknown)."""
    if path in _cmap_cache:
        return _cmap_cache[path]
    cov = None
    try:
        from fontTools.ttLib import TTFont
        cov = set(TTFont(path, lazy=True).getBestCmap().keys())
    except Exception:
        cov = None
    _cmap_cache[path] = cov
    return cov


def _choose_path(ch: str, flags: int) -> str:
    primary = _primary_path(flags)
    cov = _cmap(primary)
    if cov is None or ord(ch) in cov:
        return primary
    for fb in _get_fallbacks(flags):
        fcov = _cmap(fb)
        if fcov is not None and ord(ch) in fcov:
            return fb
    return primary


# ── Emoji ─────────────────────────────────────────────────────────────────────
_EMOJI_RE = re.compile(
    "(?:[\U0001F1E6-\U0001F1FF]{2}"
    "|[0-9#*]\ufe0f?\u20e3"
    "|(?:[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\u2B55\u2B1B\u2B1C\u231A\u231B"
    "\u23E9-\u23F3\u23F8-\u23FA\u203C\u2049\u2122\u2139\u24C2\u25AA\u25AB\u25B6\u25C0"
    "\u25FB-\u25FE\u2934\u2935\u3030\u303D\u3297\u3299\U0001F000-\U0001F2FF]"
    "[\ufe0f\U0001F3FB-\U0001F3FF]?)"
    "(?:\u200d[\U0001F300-\U0001FAFF\u2600-\u27BF\u2640\u2642\u2695\u2696\u2708\u2764\u2B1B]"
    "[\ufe0f\U0001F3FB-\U0001F3FF]?)*)"
)
_emoji_font_obj = None
_emoji_font_checked = False
_emoji_img_cache: dict = {}


def _emoji_font():
    global _emoji_font_obj, _emoji_font_checked
    if not _emoji_font_checked:
        _emoji_font_checked = True
        path = _first_existing(_EMOJI_CANDIDATES)
        if path:
            try:
                _emoji_font_obj = ImageFont.truetype(path, 109)
            except Exception as exc:
                print(f"[QUOTE] emoji font failed: {exc}", flush=True)
        if _emoji_font_obj is None:
            print("[QUOTE] No emoji font found — emoji will be skipped. "
                  "Install one: apt install fonts-noto-color-emoji", flush=True)
    return _emoji_font_obj


def _emoji_image(cluster: str, px: int) -> Optional[Image.Image]:
    key = (cluster, px)
    if key in _emoji_img_cache:
        return _emoji_img_cache[key]
    font = _emoji_font()
    result = None
    if font is not None:
        try:
            tmp = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
            ImageDraw.Draw(tmp).text((20, 20), cluster, font=font, embedded_color=True)
            box = tmp.getbbox()
            if box:
                glyph = tmp.crop(box)
                scale = px / max(glyph.size)
                glyph = glyph.resize((max(1, int(glyph.width * scale)),
                                      max(1, int(glyph.height * scale))), Image.LANCZOS)
                cell = Image.new("RGBA", (px, px), (0, 0, 0, 0))
                cell.paste(glyph, ((px - glyph.width) // 2, (px - glyph.height) // 2), glyph)
                result = cell
        except Exception:
            result = None
    _emoji_img_cache[key] = result
    return result


# ── Entities ──────────────────────────────────────────────────────────────────
def _entity_type(entity) -> str:
    value = str(getattr(entity, "type", "")).lower()
    for prefix in ("messageentitytype.", "message_entity_type."):
        if value.startswith(prefix):
            value = value[len(prefix):]
    return value


def convert_entities(entities) -> list[dict]:
    """Pyrogram entities → plain dicts (type, offset, length, url)."""
    if not entities:
        return []
    out = []
    for entity in entities:
        etype = _entity_type(entity)
        if etype not in _ENTITY_FLAGS and etype != "custom_emoji":
            continue
        item = {"type": etype, "offset": int(entity.offset), "length": int(entity.length)}
        url = getattr(entity, "url", None)
        if url:
            item["url"] = url
        out.append(item)
    return out


def _u16_map(text: str) -> list[int]:
    """UTF-16 offset (Telegram) → python str index."""
    mapping = []
    for i, ch in enumerate(text):
        mapping.append(i)
        if ord(ch) > 0xFFFF:
            mapping.append(i)
    mapping.append(len(text))
    return mapping


def _style_array(text: str, entities: list[dict]) -> list[int]:
    styles = [0] * len(text)
    if not entities:
        return styles
    mapping = _u16_map(text)
    last = len(mapping) - 1
    for ent in entities:
        flag = _ENTITY_FLAGS.get(ent.get("type"))
        if not flag:
            continue
        a = mapping[min(max(ent["offset"], 0), last)]
        b = mapping[min(ent["offset"] + ent["length"], last)]
        for i in range(a, b):
            styles[i] |= flag
    return styles


# ── Text layout ───────────────────────────────────────────────────────────────
class _Atom:
    __slots__ = ("kind", "text", "flags")

    def __init__(self, kind, text, flags):
        self.kind, self.text, self.flags = kind, text, flags


class _Seg:
    __slots__ = ("kind", "text", "flags", "path", "font", "w")

    def __init__(self, kind, text, flags, path=None):
        self.kind, self.text, self.flags, self.path = kind, text, flags, path
        self.font = None
        self.w = 0


def _atoms(text: str, styles: list[int]) -> list[_Atom]:
    atoms: list[_Atom] = []
    i, n = 0, len(text)
    has_emoji_font = _emoji_font() is not None
    while i < n:
        ch = text[i]
        if ch == "\r":
            i += 1
            continue
        if ch == "\n":
            atoms.append(_Atom("nl", "\n", 0))
            i += 1
            continue
        m = _EMOJI_RE.match(text, i)
        if m and m.end() > i:
            if has_emoji_font:
                atoms.append(_Atom("emoji", m.group(0), styles[i]))
            i = m.end()
            continue
        if ch in (" ", "\t", "\u00a0"):
            atoms.append(_Atom("sp", " ", styles[i]))
        elif ch in ("\ufe0f", "\u200d", "\u200b"):
            pass
        else:
            atoms.append(_Atom("t", ch, styles[i]))
        i += 1
    return atoms


def _build_segs(atoms: list[_Atom], size: int) -> list[_Seg]:
    segs: list[_Seg] = []
    for atom in atoms:
        if atom.kind == "emoji":
            seg = _Seg("emoji", atom.text, atom.flags)
            seg.w = int(size * 1.15)
            segs.append(seg)
            continue
        flags = atom.flags & (B | I | MONO)
        path = _choose_path(atom.text, flags)
        last = segs[-1] if segs else None
        if (last and last.kind == "t" and last.flags == atom.flags
                and last.path == path):
            last.text += atom.text
        else:
            segs.append(_Seg("t", atom.text, atom.flags, path))
    for seg in segs:
        if seg.kind == "t":
            seg.font = _font(seg.path, size)
            seg.w = int(seg.font.getlength(seg.text))
    return segs


class _Line:
    __slots__ = ("segs", "w")

    def __init__(self):
        self.segs: list[_Seg] = []
        self.w = 0


def _layout(atoms: list[_Atom], size: int, max_w: int) -> list[_Line]:
    lines = [_Line()]
    word: list[_Atom] = []

    def new_line():
        # drop trailing spaces of the finished line
        line = lines[-1]
        while line.segs and line.segs[-1].kind == "t" and line.segs[-1].text.strip() == "":
            line.w -= line.segs[-1].w
            line.segs.pop()
        lines.append(_Line())

    def place(segs):
        line = lines[-1]
        for seg in segs:
            line.segs.append(seg)
            line.w += seg.w

    def flush():
        nonlocal word
        if not word:
            return
        segs = _build_segs(word, size)
        width = sum(s.w for s in segs)
        line = lines[-1]
        if line.w + width <= max_w or (line.w == 0 and width <= max_w):
            place(segs)
        elif width <= max_w:
            new_line()
            place(segs)
        else:
            # very long word → break it by characters
            if line.w:
                new_line()
            chunk: list[_Atom] = []
            for atom in word:
                trial = _build_segs(chunk + [atom], size)
                if chunk and sum(s.w for s in trial) > max_w:
                    place(_build_segs(chunk, size))
                    new_line()
                    chunk = [atom]
                else:
                    chunk.append(atom)
            if chunk:
                place(_build_segs(chunk, size))
        word = []

    for atom in atoms:
        if atom.kind == "nl":
            flush()
            new_line()
        elif atom.kind == "sp":
            flush()
            line = lines[-1]
            if line.w == 0:
                continue
            segs = _build_segs([atom], size)
            if line.w + segs[0].w > max_w:
                new_line()
            else:
                place(segs)
        else:
            word.append(atom)
    flush()
    line = lines[-1]
    while line.segs and line.segs[-1].kind == "t" and line.segs[-1].text.strip() == "":
        line.w -= line.segs[-1].w
        line.segs.pop()
    return lines


def _draw_lines(canvas: Image.Image, lines: list[_Line], x: int, y: int,
                size: int, line_h: int, color=TEXT_COLOR):
    draw = ImageDraw.Draw(canvas)
    for line in lines:
        cx = x
        baseline = y + int(size * 1.02)
        for seg in line.segs:
            if seg.kind == "emoji":
                img = _emoji_image(seg.text, int(size * 1.05))
                if img is not None:
                    canvas.alpha_composite(img, (cx + int(size * 0.04),
                                                 baseline - int(size * 0.92)))
                cx += seg.w
                continue
            if seg.flags & SPOILER:
                draw.rounded_rectangle((cx, baseline - int(size * 0.85), cx + seg.w,
                                        baseline + int(size * 0.2)),
                                       radius=int(size * 0.25), fill=(88, 88, 110))
                cx += seg.w
                continue
            if seg.flags & MONO:
                draw.rounded_rectangle((cx - 2, baseline - int(size * 0.9), cx + seg.w + 2,
                                        baseline + int(size * 0.25)),
                                       radius=int(size * 0.2), fill=(255, 255, 255, 34))
            fill = LINK_COLOR if seg.flags & LINK else color
            draw.text((cx, baseline), seg.text, font=seg.font, fill=fill, anchor="ls")
            if seg.flags & UNDER:
                uy = baseline + max(2, int(size * 0.12))
                draw.line((cx, uy, cx + seg.w, uy), fill=fill, width=max(1, S))
            if seg.flags & STRIKE:
                sy = baseline - int(size * 0.3)
                draw.line((cx, sy, cx + seg.w, sy), fill=fill, width=max(1, S))
            cx += seg.w
        y += line_h


def _draw_inline(canvas: Image.Image, text: str, x: int, y: int, size: int,
                 color, flags: int = 0):
    """Single line of text with per-glyph font fallback (names, reply preview)."""
    if not text:
        return
    lines = _layout(_atoms(text, [flags] * len(text)), size, 10 ** 6)
    _draw_lines(canvas, lines, x, y, size, int(size * 1.3), color)


def _text_width(text: str, size: int, flags: int = 0) -> int:
    segs = _build_segs(_atoms(text, [flags] * len(text)), size)
    return sum(s.w for s in segs)


def _ellipsize(text: str, size: int, max_w: int, flags: int = 0) -> str:
    text = text.replace("\n", " ").strip()
    if _text_width(text, size, flags) <= max_w:
        return text
    while text and _text_width(text + "…", size, flags) > max_w:
        text = text[:-1]
    return text.rstrip() + "…"


# ── Images ────────────────────────────────────────────────────────────────────
def _circle_avatar(raw: Optional[bytes], diameter: int, name: str, uid: int) -> Image.Image:
    ss = 4
    big = diameter * ss
    base = None
    if raw:
        try:
            base = ImageOps.fit(Image.open(BytesIO(raw)).convert("RGBA"), (big, big),
                                Image.LANCZOS)
        except Exception:
            base = None
    if base is None:
        color = NAME_COLORS[abs(int(uid)) % len(NAME_COLORS)]
        dark = tuple(int(c * 0.78) for c in color)
        base = Image.new("RGBA", (big, big), dark + (255,))
        d = ImageDraw.Draw(base)
        import unicodedata  # fancy letters -> plain, skip symbols the font lacks
        plain = unicodedata.normalize("NFKC", name or "")
        initial = next((c for c in plain if c.isalnum()), "?").upper()
        font = _font(_primary_path(B), int(big * 0.46))
        d.text((big / 2, big / 2), initial, font=font, fill=(255, 255, 255), anchor="mm")
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big - 1, big - 1), fill=255)
    base.putalpha(mask)
    return base.resize((diameter, diameter), Image.LANCZOS)


def _rounded(img: Image.Image, radius: int) -> Image.Image:
    img = img.convert("RGBA")
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1),
                                           radius=radius, fill=255)
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


# ── Message rendering ─────────────────────────────────────────────────────────
FS = 24 * S          # body text
FS_NAME = 19 * S
FS_REPLY = 17 * S
MAX_TEXT_W = 330 * S
PAD_X = 13 * S
PAD_Y = 9 * S
AVATAR = 46 * S
GAP = 10 * S
MARGIN = 14 * S
ROW_GAP = 6 * S
RADIUS = 17 * S


def _hex_to_rgb(value, default):
    try:
        value = value.lstrip("#")
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return default


def _render_bubble(msg: dict, show_name: bool, bubble_rgb) -> Image.Image:
    uid = int(msg.get("from", {}).get("id") or 0)
    name = msg.get("from", {}).get("name") or "Unknown"
    name_color = NAME_COLORS[abs(uid or sum(map(ord, name))) % len(NAME_COLORS)]

    # text block
    text = msg.get("text") or ""
    label = msg.get("media_label")
    if len(text) > 900:
        text = text[:900].rstrip() + "…"
    max_w = (300 if len(text) <= 160 else 420 if len(text) <= 420 else 560) * S
    atoms: list[_Atom] = []
    if label:
        atoms += _atoms(label, [I] * len(label))
        if text:
            atoms.append(_Atom("nl", "\n", 0))
    if text:
        atoms += _atoms(text, _style_array(text, msg.get("entities") or []))
    lines = _layout(atoms, FS, max_w) if atoms else []
    line_h = int(FS * 1.34)
    text_w = max((ln.w for ln in lines), default=0)
    text_h = len(lines) * line_h

    # media
    media = None
    if msg.get("media_image"):
        try:
            media = Image.open(BytesIO(msg["media_image"])).convert("RGBA")
            scale = min(MAX_TEXT_W / media.width, 420 * S / media.height, 2.0)
            media = media.resize((max(1, int(media.width * scale)),
                                  max(1, int(media.height * scale))), Image.LANCZOS)
            media = _rounded(media, 10 * S)
        except Exception:
            media = None

    # header: name
    name_txt = _ellipsize(name, FS_NAME, MAX_TEXT_W, B) if show_name else ""
    name_w = _text_width(name_txt, FS_NAME, B) if name_txt else 0
    name_h = int(FS_NAME * 1.4) if name_txt else 0

    # reply block
    reply = msg.get("reply")
    reply_h = reply_w = 0
    if reply:
        r_name = _ellipsize(reply.get("name") or "", FS_REPLY, MAX_TEXT_W - 16 * S, B)
        r_text = _ellipsize(reply.get("text") or "", FS_REPLY, MAX_TEXT_W - 16 * S)
        reply_w = max(_text_width(r_name, FS_REPLY, B), _text_width(r_text, FS_REPLY)) + 14 * S
        reply_h = int(FS_REPLY * 2.7)

    content_w = max(text_w, name_w, reply_w, media.width if media else 0, 36 * S)
    gap = 5 * S
    height = PAD_Y * 2 + name_h
    if reply:
        height += reply_h + gap
    if media:
        height += media.height + (gap if lines else 0)
    height += text_h
    if not (name_txt or reply or media or lines):
        height += line_h
    width = content_w + PAD_X * 2

    bubble = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(bubble).rounded_rectangle((0, 0, width - 1, height - 1), radius=RADIUS,
                                             fill=bubble_rgb + (255,))
    draw = ImageDraw.Draw(bubble)
    y = PAD_Y
    if name_txt:
        _draw_inline(bubble, name_txt, PAD_X, y, FS_NAME, name_color, B)
        y += name_h
    if reply:
        bar_h = reply_h - 2 * S
        r_uid = int(reply.get("id") or 0)
        r_color = NAME_COLORS[abs(r_uid or sum(map(ord, reply.get("name") or "?"))) % len(NAME_COLORS)]
        draw.rounded_rectangle((PAD_X, y, PAD_X + 3 * S, y + bar_h), radius=2 * S, fill=r_color)
        _draw_inline(bubble, r_name, PAD_X + 11 * S, y, FS_REPLY, r_color, B)
        _draw_inline(bubble, r_text, PAD_X + 11 * S, y + int(FS_REPLY * 1.1), FS_REPLY, SUB_COLOR)
        y += reply_h + gap
    if media:
        bubble.alpha_composite(media, (PAD_X, y))
        y += media.height + (gap if lines else 0)
    if lines:
        _draw_lines(bubble, lines, PAD_X, y, FS, line_h)
    return bubble


def _compose(messages: list[dict], bubble_rgb) -> Image.Image:
    rows = []
    for idx, msg in enumerate(messages):
        sender = msg.get("from", {})
        key = (sender.get("id"), sender.get("name"))
        prev = messages[idx - 1].get("from", {}) if idx else None
        nxt = messages[idx + 1].get("from", {}) if idx + 1 < len(messages) else None
        first_of_run = prev is None or (prev.get("id"), prev.get("name")) != key
        last_of_run = nxt is None or (nxt.get("id"), nxt.get("name")) != key
        bubble = _render_bubble(msg, first_of_run, bubble_rgb)
        avatar = None
        if last_of_run:
            avatar = _circle_avatar(msg.get("avatar"), AVATAR, sender.get("name") or "",
                                    int(sender.get("id") or 0))
        rows.append((bubble, avatar, last_of_run))

    width = MARGIN * 2 + AVATAR + GAP + max(b.width for b, _, _ in rows)
    height = MARGIN * 2 + sum(b.height for b, _, _ in rows) + ROW_GAP * (len(rows) - 1)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    y = MARGIN
    for bubble, avatar, _ in rows:
        canvas.alpha_composite(bubble, (MARGIN + AVATAR + GAP, y))
        if avatar is not None:
            canvas.alpha_composite(avatar, (MARGIN, y + bubble.height - AVATAR))
        y += bubble.height + ROW_GAP
    return canvas


# ── Telegram message → payload dict ───────────────────────────────────────────
def _user_name(user) -> str:
    if not user:
        return "Unknown"
    first = getattr(user, "first_name", None) or ""
    last = getattr(user, "last_name", None) or ""
    full = f"{first} {last}".strip()
    return full or getattr(user, "username", None) or str(getattr(user, "id", "Unknown"))


async def _download_bytes(target) -> Optional[bytes]:
    try:
        result = await app.download_media(target, in_memory=True)
        if result is None:
            return None
        if hasattr(result, "getvalue"):
            return result.getvalue()
        if isinstance(result, (bytes, bytearray)):
            return bytes(result)
        if isinstance(result, str) and os.path.exists(result):
            try:
                with open(result, "rb") as fh:
                    return fh.read()
            finally:
                try:
                    os.remove(result)
                except OSError:
                    pass
    except Exception as exc:
        print(f"[QUOTE download] {type(exc).__name__}: {exc}", flush=True)
    return None


async def _avatar_bytes(entity_id: int, user=None) -> Optional[bytes]:
    if not entity_id:
        return None

    async def from_message():
        photo = getattr(user, "photo", None)
        return getattr(photo, "big_file_id", None)

    async def from_chat():
        photo = getattr(await app.get_chat(entity_id), "photo", None)
        return getattr(photo, "big_file_id", None)

    async def from_history():
        async for photo in app.get_chat_photos(entity_id, limit=1):
            return photo.file_id

    for source in (from_message, from_chat, from_history):
        try:
            file_id = await source()
            data = await _download_bytes(file_id) if file_id else None
            if data:
                return data
        except Exception as exc:
            print(f"[QUOTE avatar {source.__name__}] {type(exc).__name__}: {exc}", flush=True)
    return None


def _resolve_sender(msg) -> dict:
    """Real author of the message (handles forwards and channel posts)."""
    origin = getattr(msg, "forward_origin", None)
    if origin is not None:
        user = getattr(origin, "sender_user", None)
        if user:
            return {"id": int(user.id), "name": _user_name(user),
                    "username": getattr(user, "username", "") or ""}
        hidden = getattr(origin, "sender_user_name", None)
        if hidden:
            return {"id": 0, "name": hidden, "username": ""}
        chat = getattr(origin, "sender_chat", None) or getattr(origin, "chat", None)
        if chat:
            return {"id": int(chat.id), "name": getattr(chat, "title", None) or "Channel",
                    "username": getattr(chat, "username", "") or ""}
    user = getattr(msg, "from_user", None)
    if user:
        return {"id": int(user.id), "name": _user_name(user),
                "username": getattr(user, "username", "") or ""}
    chat = getattr(msg, "sender_chat", None) or getattr(msg, "chat", None)
    if chat:
        return {"id": int(chat.id), "name": getattr(chat, "title", None) or "Unknown",
                "username": getattr(chat, "username", "") or ""}
    return {"id": 0, "name": "Unknown", "username": ""}


_MEDIA_LABELS = (
    ("video_note", "🎥 Video message"), ("video", "🎬 Video"), ("animation", "🎞 GIF"),
    ("voice", "🎤 Voice message"), ("audio", "🎵 Audio"), ("document", "📄 Document"),
    ("poll", "📊 Poll"), ("location", "📍 Location"), ("venue", "📍 Location"),
    ("contact", "👤 Contact"), ("dice", "🎲 Dice"), ("game", "🎮 Game"),
    ("story", "📖 Story"),
)


async def _media_info(msg) -> tuple[Optional[bytes], Optional[str]]:
    """(image bytes to draw, label text)"""
    if getattr(msg, "photo", None):
        data = await _download_bytes(msg)
        return (data, None) if data else (None, "📷 Photo")
    sticker = getattr(msg, "sticker", None)
    if sticker:
        if not (getattr(sticker, "is_animated", False) or getattr(sticker, "is_video", False)):
            data = await _download_bytes(msg)
            if data:
                return data, None
        return None, f"{getattr(sticker, 'emoji', '') or '🎭'} Sticker"
    for attr, label in _MEDIA_LABELS:
        if getattr(msg, attr, None):
            return None, label
    return None, None


async def build_message_dict(msg, *, include_reply: bool = False) -> dict:
    sender = _resolve_sender(msg)
    author = getattr(msg, "from_user", None)
    avatar = await _avatar_bytes(sender["id"], author if author and author.id == sender["id"] else None)
    text = getattr(msg, "text", None) or getattr(msg, "caption", None) or ""
    entities = getattr(msg, "entities", None) or getattr(msg, "caption_entities", None)
    image, label = await _media_info(msg)

    result = {
        "from": sender,
        "avatar": avatar,
        "text": text,
        "entities": convert_entities(entities),
        "media_image": image,
        "media_label": label,
    }
    if not text and not image and not label:
        result["media_label"] = "Message"

    replied = getattr(msg, "reply_to_message", None) if include_reply else None
    if replied:
        r_sender = _resolve_sender(replied)
        r_text = getattr(replied, "text", None) or getattr(replied, "caption", None) or ""
        if not r_text:
            for attr, lbl in (("photo", "📷 Photo"), ("sticker", "🎭 Sticker")) + _MEDIA_LABELS:
                if getattr(replied, attr, None):
                    r_text = lbl
                    break
        result["reply"] = {"id": r_sender["id"], "name": r_sender["name"],
                           "text": r_text or "Message"}
    return result


# ── Public generation helpers ─────────────────────────────────────────────────
def _render_sync(messages: list[dict], bg_color: str) -> bytes:
    bubble_rgb = _hex_to_rgb(bg_color, (27, 20, 41))
    canvas = _compose(messages, bubble_rgb)
    out = BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()


async def generate_quote_png(messages: list[dict], *, bg_color: str = "#1b1429",
                             **_ignored) -> Optional[bytes]:
    """Render the quote locally (transparent PNG). Never needs the network."""
    if not messages:
        return None
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, _render_sync, messages, bg_color)
    except Exception as exc:
        print(f"[QUOTE render] {type(exc).__name__}: {exc}", flush=True)
        return None


def png_to_webp(png_bytes: bytes) -> Optional[bytes]:
    """Fit to Telegram sticker size (longest side = 512px) and encode as WebP."""
    try:
        with Image.open(BytesIO(png_bytes)) as image:
            image = image.convert("RGBA")
            scale = 512 / max(image.size)
            size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
            image = image.resize(size, Image.LANCZOS)
            for quality in (95, 85, 70, 50):
                output = BytesIO()
                image.save(output, format="WEBP", quality=quality, method=6)
                data = output.getvalue()
                if len(data) <= 500 * 1024:
                    return data
            return data
    except Exception as exc:
        print(f"[QUOTE convert] PNG to WebP failed: {type(exc).__name__}: {exc}", flush=True)
        return None


def flatten_png(png_bytes: bytes, bg=IMAGE_BG, pad: int = 24 * S) -> bytes:
    """Put the transparent quote on a solid background (for /q img as a photo)."""
    try:
        with Image.open(BytesIO(png_bytes)) as image:
            image = image.convert("RGBA")
            canvas = Image.new("RGBA", (image.width + pad * 2, image.height + pad * 2), bg + (255,))
            canvas.alpha_composite(image, (pad, pad))
            output = BytesIO()
            canvas.convert("RGB").save(output, format="PNG")
            return output.getvalue()
    except Exception as exc:
        print(f"[QUOTE flatten] {type(exc).__name__}: {exc}", flush=True)
        return png_bytes


def crop_to_strip(png_bytes: bytes) -> bytes:
    """Crop the center 65% of a quote image, preserving the original on failure."""
    try:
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
