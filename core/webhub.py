# --------------------------------------------------------------------------------
#  core/webhub.py - ONE aiohttp server shared by all Mini Apps (UNO, Chess, ...).
#  Each handler registers routes at import time; the server starts once, right
#  after all handlers finished loading (Railway gives it a single PORT).
# --------------------------------------------------------------------------------
import asyncio
import logging
import os

from aiohttp import web

logger = logging.getLogger(__name__)

_routes = []        # (path, handler)
_posts = []         # (path, handler)
_startups = []      # async callables started together with the server
_scheduled = False


def get(path, handler):
    _routes.append((path, handler))


def post(path, handler):
    _posts.append((path, handler))


def on_start(fn):
    _startups.append(fn)


def start_soon():
    """Idempotent. Call from any handler module at import time."""
    global _scheduled
    if _scheduled:
        return
    try:
        asyncio.get_running_loop().create_task(_start())
        _scheduled = True
    except RuntimeError:
        pass


async def _start():
    await asyncio.sleep(1.0)  # let every handler module finish registering its routes
    port = int(os.getenv("PORT", "8080"))
    try:
        site = web.Application()
        seen = set()
        for path, handler in _routes:
            if path in seen:
                continue
            seen.add(path)
            site.router.add_get(path, handler)
        for path, handler in _posts:
            site.router.add_post(path, handler)
        runner = web.AppRunner(site)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", port).start()
        for fn in _startups:
            asyncio.ensure_future(fn())
        print(f"[WEB] serving on port {port}: {', '.join(sorted(seen))}", flush=True)
    except Exception as e:
        logger.warning("[WEB] could not start: %s: %s", type(e).__name__, e)
