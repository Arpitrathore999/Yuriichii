# --------------------------------------------------------------------------------
#  core/uno_engine.py - server-side UNO: rooms, rules, bots, timers, WebSocket.
#  The server owns the game, so results (and rewards) can't be faked by clients.
#  Wire-up lives in handlers/uno.py (configure(), create_room(), ws_handler).
# --------------------------------------------------------------------------------
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import random
import re
import time
from urllib.parse import parse_qsl

from aiohttp import WSMsgType, web

log = logging.getLogger("uno")

COLORS = ["red", "yellow", "green", "blue"]
TURN_SEC = 30
BOT_NAMES = ["Yuna", "Kaito", "Mira", "Rex", "Nova", "Zoya"]
CFG = {"token": "", "bot": "", "app": "uno", "on_finish": None}
ROOMS = {}
CODES = {}  # code -> (chat_id, owner uid), so an expired room comes back with the same code
CODE_RE = re.compile(r"[A-Z0-9]{6}")


def configure(**kw):
    CFG.update(kw)


def invite_link(code):
    return "https://t.me/%s/%s?startapp=%s" % (CFG["bot"], CFG["app"], code)


def new_code():
    while True:
        c = "".join(random.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
        if c not in ROOMS:
            return c


def create_room(chat_id=None, host_uid=None, code=None):
    if chat_id is not None:  # one fresh lobby per chat: drop older empty lobbies
        for code, r in list(ROOMS.items()):
            if r.chat_id == chat_id and r.phase == "lobby" and not r.humans_online():
                ROOMS.pop(code, None)
    r = Room(code or new_code(), chat_id, host_uid)
    ROOMS[r.code] = r
    CODES[r.code] = (chat_id, host_uid)
    while len(CODES) > 2000:
        CODES.pop(next(iter(CODES)))
    return r


def verify_init(init):
    """Validate Telegram WebApp initData (HMAC). Returns the user dict or None."""
    if not init or not CFG["token"]:
        return None
    try:
        parsed = dict(parse_qsl(init, keep_blank_values=True))
        got = parsed.pop("hash", "")
        check = "\n".join("%s=%s" % (k, v) for k, v in sorted(parsed.items()))
        secret = hmac.new(b"WebAppData", CFG["token"].encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got):
            return None
        if time.time() - int(parsed.get("auth_date", "0")) > 2 * 86400:
            return None
        return json.loads(parsed["user"])
    except Exception:
        return None


def _game_sig(body):
    key = hmac.new(b"UnoGame", CFG["token"].encode(), hashlib.sha256).digest()
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def game_token(uid, name, uname, code):
    """Signed identity for the Telegram Game version: a game page gets no initData."""
    data = {"id": int(uid), "first_name": name, "username": uname or "", "room": code,
            "exp": int(time.time()) + 86400}
    body = base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
    return body + "." + _game_sig(body)


def verify_game_token(token, code):
    try:
        body, sig = str(token).split(".", 1)
        if not CFG["token"] or not hmac.compare_digest(sig, _game_sig(body)):
            return None
        data = json.loads(base64.urlsafe_b64decode(body))
        if data["exp"] < time.time() or data["room"] != code:
            return None
        return data
    except Exception:
        return None


def mk_deck():
    d = []
    for c in COLORS:
        d.append({"c": c, "v": "0"})
        for _ in range(2):
            for n in range(1, 10):
                d.append({"c": c, "v": str(n)})
            d += [{"c": c, "v": "skip"}, {"c": c, "v": "rev"}, {"c": c, "v": "+2"}]
    for _ in range(4):
        d += [{"c": "wild", "v": "wild"}, {"c": "wild", "v": "+4"}]
    random.shuffle(d)
    return d


class P:
    def __init__(s, uid, name, bot=False, uname="", photo="", verified=False):
        s.uid, s.name, s.bot, s.uname, s.photo, s.verified = uid, name, bot, uname, photo, verified
        s.ws = None
        s.off = 0
        s.hand, s.strikes, s.uno, s.rank, s.gone = [], 0, False, 0, False


async def _safe_send(ws, text):
    try:
        await ws.send_str(text)
    except Exception:
        pass


def _push(ws, obj):
    if ws is None or ws.closed:
        return
    asyncio.ensure_future(_safe_send(ws, json.dumps(obj)))


class Room:
    def __init__(s, code, chat_id, host_uid):
        s.code, s.chat_id, s.host_uid = code, chat_id, host_uid
        s.owner_uid = host_uid  # whoever made the room takes the crown back on return
        s.players, s.specs = [], {}
        s.phase, s.gen, s.touched = "lobby", 0, time.time()
        s.log, s.chat, s.chatn = [], [], 0
        s.reset_game()

    def reset_game(s):
        s.dk, s.disc, s.turn, s.dir = [], [], 0, 1
        s.pend, s.pt, s.color, s.drawn = 0, "", "", False
        s.ranks, s.vuln, s.deadline, s.game_id = 0, None, 0, ""
        s.results, s.rewards = None, False

    # ---------- helpers ----------
    def humans_online(s):
        return any((not p.bot) and p.ws is not None and not p.ws.closed for p in s.players) or bool(s.specs)

    def idx(s, uid):
        for i, p in enumerate(s.players):
            if not p.bot and p.uid == uid:
                return i
        return -1

    def inn(s, p):
        return not p.rank and not p.gone

    def active(s):
        return [i for i, p in enumerate(s.players) if s.inn(p)]

    def add_log(s, t):
        s.log.append(t)
        del s.log[:-80]

    def emit(s, obj):
        for p in s.players:
            _push(p.ws, obj)
        for w in list(s.specs):
            _push(w, obj)

    def err(s, uid, msg):
        i = s.idx(uid)
        if i >= 0:
            _push(s.players[i].ws, {"t": "err", "msg": msg})

    def snapshot(s, me):
        now = time.time()
        pl = []
        for i, p in enumerate(s.players):
            pl.append({
                "id": p.uid, "name": p.name, "u": p.uname, "ph": p.photo, "bot": p.bot, "n": len(p.hand),
                "rank": p.rank, "gone": p.gone, "uno": bool(p.uno and len(p.hand) <= 2),
                "vuln": bool(s.vuln and s.vuln["i"] == i and now < s.vuln["until"]),
                "on": bool(p.bot or (p.ws is not None and not p.ws.closed)),
                "host": (not p.bot) and p.uid == s.host_uid,
            })
        return {
            "t": "state", "code": s.code, "link": invite_link(s.code), "phase": s.phase, "me": me, "players": pl,
            "hand": s.players[me].hand if 0 <= me < len(s.players) else [],
            "top": s.disc[-1] if s.disc else None, "color": s.color, "dir": s.dir, "pend": s.pend, "pt": s.pt,
            "turn": s.turn, "left": max(0, int((s.deadline - now) * 1000)) if s.phase == "play" else 0,
            "TL": TURN_SEC * 1000, "drawn": s.drawn, "auto": getattr(s, "auto", False), "deckN": len(s.dk), "log": s.log[-60:], "chat": s.chat[-40:], "chatN": s.chatn,
            "specs": len(s.specs), "results": s.results, "rewards": s.rewards,
        }

    def sync(s):
        for i, p in enumerate(s.players):
            _push(p.ws, s.snapshot(i))
        for w in list(s.specs):
            _push(w, s.snapshot(-1))

    def playable(s, c, hand):
        if s.pend > 0:
            return c["v"] == s.pt
        if c["v"] == "+4":
            return not any(h["c"] == s.color for h in hand)
        return c["c"] == "wild" or c["c"] == s.color or c["v"] == s.disc[-1]["v"]

    def advance(s, f, steps):
        i, n = f, len(s.players)
        for _ in range(steps):
            g = 0
            while True:
                i = (i + s.dir) % n
                g += 1
                if s.inn(s.players[i]) or g > 9:
                    break
        return i

    def draw_n(s, i, n):
        p = s.players[i]
        for _ in range(n):
            if not s.dk:
                t = s.disc.pop()
                s.dk = s.disc
                random.shuffle(s.dk)
                s.disc = [t]
                if not s.dk:
                    break
            p.hand.append(s.dk.pop())
        if len(p.hand) > 2:
            p.uno = False
        if s.vuln and s.vuln["i"] == i:
            s.vuln = None

    # ---------- lobby actions ----------
    def is_host(s, uid):
        return uid == s.host_uid

    def add_bot(s, uid):
        if not s.is_host(uid) or s.phase != "lobby" or len(s.players) >= 4:
            return
        used = [p.name for p in s.players]
        s.players.append(P(0, next((n for n in BOT_NAMES if n not in used), "Bot"), bot=True))
        s.sync()

    def kick(s, uid, i):
        if not s.is_host(uid) or s.phase != "lobby" or not isinstance(i, int) or not 0 <= i < len(s.players):
            return
        p = s.players[i]
        if not p.bot and p.uid == s.host_uid:
            return
        s.players.pop(i)
        _push(p.ws, {"t": "kicked"})
        s.settle()
        s.sync()

    @staticmethod
    def online(p):
        return p.ws is not None and not p.ws.closed

    def ensure_host(s):
        """In the lobby and on the results screen the host must be someone who is actually here."""
        if s.phase == "play":
            return
        humans = [p for p in s.players if not p.bot]
        pool = [p for p in humans if s.online(p)] or humans
        if not pool:
            return
        for want in (s.owner_uid, s.host_uid):
            if any(p.uid == want for p in pool):
                s.host_uid = want
                return
        s.host_uid = pool[0].uid

    def settle(s):
        """Seat waiting spectators in free lobby seats, then make sure there is a host."""
        if s.phase == "lobby":
            for w, p in list(s.specs.items()):
                if len(s.players) >= 4:
                    break
                if s.idx(p.uid) < 0:
                    del s.specs[w]
                    p.ws, p.off = w, 0
                    s.players.append(p)
        s.ensure_host()

    def to_lobby(s):
        s.players = [p for p in s.players if p.bot or s.online(p)]
        for p in s.players:
            p.hand, p.rank, p.gone, p.uno, p.strikes = [], 0, False, False, 0
        s.reset_game()
        s.phase = "lobby"
        s.settle()

    def start(s, uid):
        if not s.is_host(uid) or s.phase != "lobby" or len(s.players) < 2:
            return
        s.reset_game()
        s.log = []
        s.phase = "play"
        s.gen += 1
        s.game_id = "%s-%d" % (s.code, int(time.time()))
        s.dk = mk_deck()
        for p in s.players:
            p.hand, p.strikes, p.uno, p.rank, p.gone = [], 0, False, 0, False
        for p in s.players:
            for _ in range(7):
                p.hand.append(s.dk.pop())
        c = s.dk.pop()
        while c["c"] == "wild":
            s.dk.insert(0, c)
            c = s.dk.pop()
        s.disc, s.color, s.turn, s.dir = [c], c["c"], 0, 1
        if c["v"] == "skip":
            s.turn = s.advance(0, 1)
        elif c["v"] == "rev":
            s.dir = -1
            if len(s.players) == 2:
                s.turn = s.advance(0, 1)
        elif c["v"] == "+2":
            s.pend, s.pt = 2, "+2"
        s.add_log("Game started. First card: %s %s." % (c["c"], c["v"]))
        s.emit({"t": "ev", "k": "start"})
        s.start_turn()

    def again(s, uid):
        if not s.is_host(uid) or s.phase != "over":
            return
        s.to_lobby()
        s.sync()

    def leave(s, uid):
        i = s.idx(uid)
        if i < 0:
            return
        p = s.players[i]
        if s.phase == "lobby" or s.phase == "over":
            # the room stays (cleanup_loop removes idle ones) so coming back works
            s.players.pop(i)
            s.settle()
            s.sync()
        elif s.inn(p):
            s.add_log(p.name + " left the game.")
            s._remove_from_play(i)

    # ---------- turn engine ----------
    def start_turn(s):
        s.gen += 1
        g = s.gen
        s.drawn = s.auto = False
        p = s.players[s.turn]
        s.deadline = time.time() + TURN_SEC
        s.sync()
        loop = asyncio.get_running_loop()
        if s.pend > 0 and not any(c["v"] == s.pt for c in p.hand):
            loop.call_later(1.3, s._auto_pend, g)
        elif p.bot:
            loop.call_later(random.uniform(0.9, 1.7), s._bot, g)
        if not p.bot:
            loop.call_later(TURN_SEC + 0.1, s._timeout, g)

    def take_pending(s, i):
        n = s.pend
        s.draw_n(i, n)
        s.add_log("%s drew %d cards and lost the turn." % (s.players[i].name, n))
        s.emit({"t": "ev", "k": "pend", "p": i, "n": n})
        s.pend, s.pt = 0, ""

    def end_turn(s):
        s.drawn = False
        s.turn = s.advance(s.turn, 1)
        s.start_turn()

    def _auto_pend(s, g):
        if g != s.gen or s.phase != "play":
            return
        s.take_pending(s.turn)
        s.end_turn()

    def _timeout(s, g):
        if g != s.gen or s.phase != "play":
            return
        i = s.turn
        p = s.players[i]
        if p.bot:
            return
        p.strikes += 1
        if s.pend > 0:
            s.take_pending(i)
        elif not s.drawn:
            s.draw_n(i, 1)
        s.add_log("%s timed out and auto-drew. (%d/3 strikes)" % (p.name, p.strikes))
        s.emit({"t": "ev", "k": "timeout", "p": i, "s": p.strikes})
        if p.strikes >= 3:
            s.add_log(p.name + " was kicked for inactivity.")
            _push(p.ws, {"t": "kicked"})
            return s._remove_from_play(i)
        s.end_turn()

    def _remove_from_play(s, i):
        p = s.players[i]
        p.gone = True
        s.dk = s.dk + p.hand
        random.shuffle(s.dk)
        p.hand = []
        if s.vuln and s.vuln["i"] == i:
            s.vuln = None
        if len(s.active()) <= 1 or not any(not s.players[j].bot for j in s.active()):
            return s._finish()
        if s.turn == i:
            s.end_turn()
        else:
            s.sync()

    # ---------- player actions ----------
    def play(s, uid, i, color):
        pi = s.idx(uid)
        if s.phase != "play" or pi < 0 or pi != s.turn:
            return s.err(uid, "Wait for your turn")
        p = s.players[pi]
        if not isinstance(i, int) or not 0 <= i < len(p.hand):
            return
        c = p.hand[i]
        if (s.drawn and i != len(p.hand) - 1) or not s.playable(c, p.hand):
            return s.err(uid, "That card can’t be played")
        if c["c"] == "wild" and color not in COLORS:
            return s.err(uid, "Choose a color")
        s._do_play(pi, i, color)

    def _do_play(s, pi, i, color):
        p = s.players[pi]
        c = p.hand.pop(i)
        s.disc.append(c)
        s.color = color if c["c"] == "wild" else c["c"]
        s.drawn = False
        p.strikes = 0
        s.add_log("%s played %s%s%s." % (p.name, "" if c["c"] == "wild" else c["c"] + " ", c["v"],
                                         " → " + s.color if c["c"] == "wild" else ""))
        s.emit({"t": "ev", "k": "play", "p": pi, "card": c, "color": s.color})
        if not p.hand:
            s.ranks += 1
            p.rank = s.ranks
            s.add_log("%s finished #%d!" % (p.name, p.rank))
            s.emit({"t": "ev", "k": "finish", "p": pi, "rank": p.rank})
            if len(s.active()) <= 1:
                for j in s.active():
                    s.ranks += 1
                    s.players[j].rank = s.ranks
                return s._finish()
        elif len(p.hand) == 1:
            if p.uno or (p.bot and random.random() < 0.88):
                p.uno = True
                s.add_log(p.name + " called UNO.")
                s.emit({"t": "ev", "k": "uno", "p": pi})
            else:
                s.vuln = {"i": pi, "until": time.time() + 3.5}
                s._sched_catch(pi)
        n = len(s.active())
        st = 1
        if c["v"] == "skip":
            st = 2
        elif c["v"] == "rev":
            s.dir *= -1
            st = 2 if n <= 2 else 1
        elif c["v"] in ("+2", "+4"):
            s.pend += int(c["v"][1])
            s.pt = c["v"]
        s.turn = s.advance(pi, st)
        s.start_turn()

    def draw(s, uid):
        pi = s.idx(uid)
        if s.phase != "play" or pi != s.turn:
            return s.err(uid, "Wait for your turn")
        p = s.players[pi]
        if s.drawn:
            return s.err(uid, "Play the drawn card or tap Pass Turn")
        p.strikes = 0
        if s.pend > 0:
            s.take_pending(pi)
            return s.end_turn()
        before = len(p.hand)
        s.draw_n(pi, 1)
        s.drawn = True
        # nothing to play after drawing: the turn passes by itself
        s.auto = len(p.hand) == before or not s.playable(p.hand[-1], p.hand)
        s.add_log(p.name + " drew a card.")
        s.emit({"t": "ev", "k": "draw", "p": pi, "n": 1})
        s.sync()
        if s.auto:
            asyncio.get_running_loop().call_later(1.2, s._auto_pass, s.gen)

    def pass_turn(s, uid):
        pi = s.idx(uid)
        if s.phase != "play" or pi != s.turn or not s.drawn:
            return
        s.players[pi].strikes = 0
        s.add_log(s.players[pi].name + " passed.")
        s.end_turn()

    def _auto_pass(s, g):
        if g != s.gen or s.phase != "play" or not s.drawn:
            return
        s.add_log(s.players[s.turn].name + " passed.")
        s.end_turn()

    def call_uno(s, uid):
        pi = s.idx(uid)
        if s.phase != "play" or pi < 0:
            return
        p = s.players[pi]
        if p.rank or p.gone or p.uno:
            return
        if len(p.hand) in (1, 2):
            p.uno = True
            if s.vuln and s.vuln["i"] == pi:
                s.vuln = None
            s.add_log(p.name + " called UNO.")
            s.emit({"t": "ev", "k": "uno", "p": pi})
        else:
            s.draw_n(pi, 1)
            s.add_log(p.name + " made a false UNO call. +1 card.")
            s.emit({"t": "ev", "k": "false", "p": pi, "msg": "False UNO call! +1 card"})
            s.emit({"t": "ev", "k": "draw", "p": pi, "n": 1})
        s.sync()

    def catch(s, uid, v):
        by = s.idx(uid)
        if s.phase != "play" or by < 0 or not isinstance(v, int) or not 0 <= v < len(s.players) or v == by:
            return
        if s.players[by].rank or s.players[by].gone:
            return
        if s.vuln and s.vuln["i"] == v and time.time() < s.vuln["until"]:
            s._do_catch(v, by)
        else:
            s.draw_n(by, 1)
            s.add_log(s.players[by].name + " falsely accused " + s.players[v].name + ". +1 card.")
            s.emit({"t": "ev", "k": "false", "p": by, "msg": "False alarm! +1 card"})
            s.emit({"t": "ev", "k": "draw", "p": by, "n": 1})
            s.sync()

    def _do_catch(s, v, by):
        s.draw_n(v, 2)
        s.vuln = None
        s.add_log("%s caught %s without UNO! +2 cards." % (s.players[by].name, s.players[v].name))
        s.emit({"t": "ev", "k": "catch", "by": by, "v": v})
        s.emit({"t": "ev", "k": "draw", "p": v, "n": 2})
        s.sync()

    def _sched_catch(s, v):
        loop = asyncio.get_running_loop()
        until = s.vuln["until"]
        for j, q in enumerate(s.players):
            if j != v and q.bot and s.inn(q) and random.random() < 0.55:
                loop.call_later(random.uniform(1.3, 2.6), s._bot_catch, v, j, until)
        loop.call_later(3.6, s.sync)
        s.sync()

    def _bot_catch(s, v, j, until):
        if s.phase == "play" and s.vuln and s.vuln["i"] == v and s.vuln["until"] == until and time.time() < until:
            s._do_catch(v, j)

    def say(s, uid, text):
        text = str(text or "").strip()[:120]
        if not text:
            return
        i = s.idx(uid)
        name = s.players[i].name if i >= 0 else "Spectator"
        s.chatn += 1
        s.chat.append({"n": name, "t": text, "id": uid})
        del s.chat[:-60]
        s.sync()

    # ---------- bots ----------
    def _pick(s, i):
        p = s.players[i]
        ok = [(k, c) for k, c in enumerate(p.hand) if s.playable(c, p.hand)]
        if not ok:
            return -1
        low = any(j != i and s.inn(q) and len(q.hand) <= 2 for j, q in enumerate(s.players))

        def score(kc):
            c = kc[1]
            sc = (-5 if c["c"] == "wild" else 0) + (2 if c["c"] == s.color else 0)
            if c["v"] in ("skip", "rev", "+2"):
                sc += 3 if low else 1
            return sc + (9 if s.pend else 0) + random.random()
        return max(ok, key=score)[0]

    def _bot(s, g):
        if g != s.gen or s.phase != "play":
            return
        i = s.turn
        p = s.players[i]
        if len(p.hand) == 2 and random.random() < 0.5:
            p.uno = True
        k = s._pick(i)
        if k < 0:
            s.draw_n(i, 1)
            s.add_log(p.name + " drew a card.")
            s.emit({"t": "ev", "k": "draw", "p": i, "n": 1})
            s.sync()
            kk = len(p.hand) - 1
            loop = asyncio.get_running_loop()
            if s.playable(p.hand[kk], p.hand) and random.random() < 0.8:
                loop.call_later(0.8, s._bot_play, g, i, kk)
            else:
                loop.call_later(0.8, s._bot_pass, g)
            return
        s._bot_play(g, i, k)

    def _bot_play(s, g, i, k):
        if g != s.gen or s.phase != "play":
            return
        p = s.players[i]
        c = p.hand[k]
        col = None
        if c["c"] == "wild":
            cnt = {}
            for h in p.hand:
                if h["c"] != "wild":
                    cnt[h["c"]] = cnt.get(h["c"], 0) + 1
            col = max(cnt, key=cnt.get) if cnt else random.choice(COLORS)
        s._do_play(i, k, col)

    def _bot_pass(s, g):
        if g != s.gen or s.phase != "play":
            return
        s.add_log(s.players[s.turn].name + " passed.")
        s.end_turn()

    # ---------- finish ----------
    def _finish(s):
        s.phase = "over"
        s.gen += 1
        ranked = sorted([p for p in s.players if p.rank], key=lambda p: p.rank)
        rest = [p for p in s.players if not p.rank]
        order = ranked + rest
        s.rewards = len({p.uid for p in ranked if p.verified and not p.bot}) >= 2
        s.results = [{"id": p.uid, "name": p.name, "bot": p.bot, "gone": p.gone} for p in order]
        s.ensure_host()
        s.sync()
        cb = CFG.get("on_finish")
        if cb:
            ranking = [{"user_id": p.uid if p.verified else 0, "name": p.name, "username": p.uname,
                        "bot": p.bot, "gone": p.gone or not p.rank} for p in order]
            asyncio.ensure_future(_run_cb(cb, s.chat_id, ranking, s.game_id, s.rewards))


async def _run_cb(cb, chat_id, ranking, game_id, rewards):
    try:
        await cb(chat_id, ranking, game_id, rewards)
    except Exception as e:
        log.warning("[UNO finish] %s: %s", type(e).__name__, e)


# ---------- WebSocket plumbing ----------
def _join(ws, conn, d):
    user = verify_init(d.get("init") or "") or verify_game_token(
        d.get("token") or "", str(d.get("room") or "").upper()[:12])
    if user:
        uid = int(user["id"])
        name = (user.get("first_name") or user.get("username") or "Player")[:24]
        uname, photo, verified = user.get("username") or "", user.get("photo_url") or "", True
    else:
        gid = str(d.get("gid") or "guest")[:24]
        uid = -(int(hashlib.md5(gid.encode()).hexdigest()[:8], 16) + 1)
        name = (str(d.get("name") or "Guest").strip() or "Guest")[:20]
        uname, photo, verified = "", "", False
    code = str(d.get("room") or "").upper()[:12]
    room = ROOMS.get(code)
    if room is None:
        if CODE_RE.fullmatch(code):  # same code, so friends with the same link meet again
            chat_id, owner = CODES.get(code, (None, None))
            room = create_room(chat_id, owner or uid, code)
        else:
            room = create_room(None, uid)
        if code:
            _push(ws, {"t": "toast", "text": "Room expired, new room created"})
    room.touched = time.time()
    if room.host_uid is None:
        room.host_uid = room.owner_uid = uid
    # results screen that everybody else has left: go straight back to the lobby
    if room.phase == "over" and not any(not p.bot and p.uid != uid and room.online(p) for p in room.players):
        room.to_lobby()
    i = room.idx(uid)
    if i >= 0:
        p = room.players[i]
        p.ws, p.off = ws, 0
        p.name, p.photo = name, photo or p.photo
    else:
        p = P(uid, name, False, uname, photo, verified)
        p.ws = ws
        if room.phase == "lobby" and len(room.players) < 4:
            room.players.append(p)
        else:
            room.specs[ws] = p
    room.settle()
    conn["room"], conn["uid"] = room, uid
    _push(ws, {"t": "hello", "uid": uid, "bot": CFG["bot"], "app": CFG["app"]})
    room.sync()


def _dispatch(ws, conn, d):
    t = d.get("t")
    if t == "join":
        return _join(ws, conn, d)
    room, uid = conn["room"], conn["uid"]
    if room is None:
        return
    room.touched = time.time()
    if t == "play":
        room.play(uid, d.get("i"), d.get("color"))
    elif t == "draw":
        room.draw(uid)
    elif t == "pass":
        room.pass_turn(uid)
    elif t == "uno":
        room.call_uno(uid)
    elif t == "catch":
        room.catch(uid, d.get("i"))
    elif t == "chat":
        room.say(uid, d.get("text"))
    elif t == "addbot":
        room.add_bot(uid)
    elif t == "kick":
        room.kick(uid, d.get("i"))
    elif t == "start":
        room.start(uid)
    elif t == "again":
        room.again(uid)
    elif t == "leave":
        room.leave(uid)


def _drop(ws, conn):
    room, uid = conn.get("room"), conn.get("uid")
    if room is None:
        return
    room.specs.pop(ws, None)
    i = room.idx(uid)
    if i >= 0 and room.players[i].ws is ws:
        room.players[i].ws = None
        room.players[i].off = time.time()
        room.ensure_host()
        room.sync()


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=64 * 1024)
    await ws.prepare(request)
    conn = {"room": None, "uid": None}
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
                if isinstance(data, dict):
                    _dispatch(ws, conn, data)
            except Exception as e:
                log.warning("[UNO ws] %s: %s", type(e).__name__, e)
    finally:
        _drop(ws, conn)
    return ws


async def cleanup_loop():
    while True:
        await asyncio.sleep(15)
        now = time.time()
        for code, r in list(ROOMS.items()):
            if r.phase == "lobby":  # drop humans who stayed offline
                gone = [p for p in r.players if not p.bot and p.ws is None and p.off and now - p.off > 45]
                if gone:
                    r.players = [p for p in r.players if p not in gone]
                    r.settle()
                    r.sync()
            idle = now - r.touched
            if (not r.humans_online() and idle > 600) or idle > 3 * 3600:
                ROOMS.pop(code, None)
