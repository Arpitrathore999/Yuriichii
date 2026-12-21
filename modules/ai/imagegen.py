"""Free image generation: Cloudflare Workers AI (if keys set) → Pollinations fallback (no key)."""
import base64
import urllib.parse

import aiohttp

import config

_TIMEOUT = aiohttp.ClientTimeout(total=120)


class ImageGenError(Exception):
    pass


async def _cloudflare(prompt: str) -> bytes:
    url = (
        f"https://api.cloudflare.com/client/v4/accounts/{config.CF_ACCOUNT_ID}"
        f"/ai/run/{config.CF_IMAGE_MODEL}"
    )
    headers = {"Authorization": f"Bearer {config.CF_API_TOKEN}"}
    async with aiohttp.ClientSession(timeout=_TIMEOUT) as s:
        async with s.post(url, json={"prompt": prompt}, headers=headers) as r:
            ctype = r.headers.get("Content-Type", "")
            if r.status != 200:
                raise ImageGenError(f"Cloudflare HTTP {r.status}: {(await r.text())[:200]}")
            if ctype.startswith("image/"):
                return await r.read()
            data = await r.json(content_type=None)
            b64 = (data.get("result") or {}).get("image")
            if not b64:
                raise ImageGenError(f"Cloudflare: no image in response ({str(data)[:200]})")
            return base64.b64decode(b64)


async def _pollinations(prompt: str) -> bytes:
    url = (
        "https://image.pollinations.ai/prompt/"
        + urllib.parse.quote(prompt)
        + "?width=1024&height=1024&nologo=true"
    )
    async with aiohttp.ClientSession(timeout=_TIMEOUT) as s:
        async with s.get(url) as r:
            if r.status != 200 or not r.headers.get("Content-Type", "").startswith("image/"):
                raise ImageGenError(f"Pollinations HTTP {r.status}")
            return await r.read()


async def generate_image(prompt: str) -> bytes:
    errors = []
    if config.CF_ACCOUNT_ID and config.CF_API_TOKEN:
        try:
            return await _cloudflare(prompt)
        except Exception as e:
            errors.append(str(e))
            print(f"[IMAGEGEN cf] {type(e).__name__}: {e}", flush=True)
    try:
        return await _pollinations(prompt)
    except Exception as e:
        errors.append(str(e))
        print(f"[IMAGEGEN pollinations] {type(e).__name__}: {e}", flush=True)
    raise ImageGenError("; ".join(errors) or "image generation failed")
