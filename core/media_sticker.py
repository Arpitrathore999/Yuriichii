"""Turn a photo / sticker / video / GIF message into sticker files."""
import asyncio
import os
import tempfile

import imageio_ffmpeg
from PIL import Image

from core.bot import app


def is_motion(m) -> bool:
    doc = getattr(m, "document", None)
    sticker = getattr(m, "sticker", None)
    return bool(m and (m.video or m.animation or m.video_note
                       or (sticker and sticker.is_video)
                       or (doc and (doc.mime_type or "").startswith("video/"))))


def _temp(suffix):
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    return path


async def video_sticker(m):
    """WebM VP9, max 3 s, 512 px, under 256 KB. Returns a path or None."""
    src = await app.download_media(m, file_name=_temp(".bin"))
    out = _temp(".webm")
    ok = False
    try:
        for rate in ("600k", "350k", "200k"):
            proc = await asyncio.create_subprocess_exec(
                imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", src, "-t", "2.9", "-an",
                "-vf", "scale=512:512:force_original_aspect_ratio=decrease,fps=30",
                "-c:v", "libvpx-vp9", "-b:v", rate, "-pix_fmt", "yuva420p", "-deadline", "good",
                "-cpu-used", "4", out)
            if await asyncio.wait_for(proc.wait(), 90) != 0:
                return None
            if os.path.getsize(out) <= 256 * 1024:
                ok = True
                return out
        return None
    finally:
        if src and os.path.exists(src):
            os.remove(src)
        if not ok and os.path.exists(out):
            os.remove(out)


async def image_sticker(m):
    """Photo / static sticker / image file -> 512 px WebP path."""
    src = await app.download_media(m, file_name=_temp(".bin"))
    out = _temp(".webp")
    try:
        with Image.open(src) as img:
            img = img.convert("RGBA")
            k = 512 / max(img.size)
            img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS).save(out, "WEBP")
        return out
    finally:
        os.remove(src)
