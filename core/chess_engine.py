# --------------------------------------------------------------------------------
#  core/chess_engine.py - full chess rules + server-side rooms (players, spectators,
#  chat, clocks, draw/resign, rating) behind a WebSocket. Pure Python, no extra libs.
#  Wire-up lives in handlers/chess.py (configure(), create_room(), ws_handler).
# --------------------------------------------------------------------------------
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import random
import time
from urllib.parse import parse_qsl

from aiohttp import WSMsgType, web

log = logging.getLogger("chess")

FILES = "abcdefgh"
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def sqname(s):
    return FILES[s & 7] + str(s // 8 + 1)


# ============================== RULES ==============================
def _tbl(deltas):
    t = []
    for s in range(64):
        f, r = s & 7, s >> 3
        t.append([(r + dr) * 8 + f + df for df, dr in deltas if 0 <= f + df < 8 and 0 <= r + dr < 8])
    return t


def _rays(dirs):
    out = []
    for s in range(64):
        f, r = s & 7, s >> 3
        rays = []
        for df, dr in dirs:
            ray, nf, nr = [], f + df, r + dr
            while 0 <= nf < 8 and 0 <= nr < 8:
                ray.append(nr * 8 + nf)
                nf, nr = nf + df, nr + dr
            if ray:
                rays.append(ray)
        out.append(rays)
    return out


KNT = _tbl([(1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2)])
KGT = _tbl([(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)])
RAYB = _rays([(1, 1), (1, -1), (-1, 1), (-1, -1)])
RAYR = _rays([(1, 0), (-1, 0), (0, 1), (0, -1)])


class Pos:
    __slots__ = ("b", "turn", "cast", "ep", "half", "full")

    def __init__(s, fen=START_FEN):
        parts = fen.split()
        b = ["."] * 64
        for ri, row in enumerate(parts[0].split("/")):
            f = 0
            for ch in row:
                if ch.isdigit():
                    f += int(ch)
                else:
                    b[(7 - ri) * 8 + f] = ch
                    f += 1
        s.b, s.turn = b, parts[1]
        s.cast = "" if parts[2] == "-" else parts[2]
        s.ep = -1 if parts[3] == "-" else (int(parts[3][1]) - 1) * 8 + FILES.index(parts[3][0])
        s.half = int(parts[4]) if len(parts) > 4 else 0
        s.full = int(parts[5]) if len(parts) > 5 else 1

    def copy(s):
        n = Pos.__new__(Pos)
        n.b, n.turn, n.cast, n.ep, n.half, n.full = s.b[:], s.turn, s.cast, s.ep, s.half, s.full
        return n

    def ep_key(s):
        if s.ep < 0:
            return -1
        f, r = s.ep & 7, s.ep >> 3
        pr = r - 1 if s.turn == "w" else r + 1
        pp = "P" if s.turn == "w" else "p"
        for df in (-1, 1):
            if 0 <= f + df < 8 and s.b[pr * 8 + f + df] == pp:
                return s.ep
        return -1

    def key(s):
        return "".join(s.b) + s.turn + s.cast + str(s.ep_key())


def attacked(b, s, by):
    white = by == "w"
    f, r = s & 7, s >> 3
    pr = r - 1 if white else r + 1
    if 0 <= pr < 8:
        pp = "P" if white else "p"
        if f > 0 and b[pr * 8 + f - 1] == pp:
            return True
        if f < 7 and b[pr * 8 + f + 1] == pp:
            return True
    n = "N" if white else "n"
    for t in KNT[s]:
        if b[t] == n:
            return True
    k = "K" if white else "k"
    for t in KGT[s]:
        if b[t] == k:
            return True
    bq = ("B", "Q") if white else ("b", "q")
    rq = ("R", "Q") if white else ("r", "q")
    for ray in RAYB[s]:
        for t in ray:
            p = b[t]
            if p != ".":
                if p in bq:
                    return True
                break
    for ray in RAYR[s]:
        for t in ray:
            p = b[t]
            if p != ".":
                if p in rq:
                    return True
                break
    return False


def pseudo(pos):
    b, white, out = pos.b, pos.turn == "w", []
    them = "b" if white else "w"
    for s in range(64):
        p = b[s]
        if p == "." or p.isupper() != white:
            continue
        t = p.upper()
        f, r = s & 7, s >> 3
        if t == "P":
            d = 8 if white else -8
            start, last = (1, 7) if white else (6, 0)
            to = s + d
            if 0 <= to < 64 and b[to] == ".":
                if to >> 3 == last:
                    out += [(s, to, pr, 0) for pr in "qrbn"]
                else:
                    out.append((s, to, "", 0))
                    if r == start and b[to + d] == ".":
                        out.append((s, to + d, "", 1))
            for df in (-1, 1):
                if not 0 <= f + df < 8:
                    continue
                to = s + d + df
                if not 0 <= to < 64:
                    continue
                q = b[to]
                if q != "." and q.islower() == white:
                    if to >> 3 == last:
                        out += [(s, to, pr, 0) for pr in "qrbn"]
                    else:
                        out.append((s, to, "", 0))
                elif to == pos.ep:
                    out.append((s, to, "", 2))
        elif t == "N" or t == "K":
            for to in (KNT[s] if t == "N" else KGT[s]):
                q = b[to]
                if q == "." or q.islower() == white:
                    out.append((s, to, "", 0))
            if t == "K":
                if white and s == 4:
                    if "K" in pos.cast and b[5] == b[6] == "." and b[7] == "R" and not any(attacked(b, x, "b") for x in (4, 5, 6)):
                        out.append((4, 6, "", 3))
                    if "Q" in pos.cast and b[3] == b[2] == b[1] == "." and b[0] == "R" and not any(attacked(b, x, "b") for x in (4, 3, 2)):
                        out.append((4, 2, "", 4))
                if not white and s == 60:
                    if "k" in pos.cast and b[61] == b[62] == "." and b[63] == "r" and not any(attacked(b, x, "w") for x in (60, 61, 62)):
                        out.append((60, 62, "", 3))
                    if "q" in pos.cast and b[59] == b[58] == b[57] == "." and b[56] == "r" and not any(attacked(b, x, "w") for x in (60, 59, 58)):
                        out.append((60, 58, "", 4))
        else:
            rays = (RAYB[s] if t == "B" else RAYR[s] if t == "R" else RAYB[s] + RAYR[s])
            for ray in rays:
                for to in ray:
                    q = b[to]
                    if q == ".":
                        out.append((s, to, "", 0))
                    else:
                        if q.islower() == white:
                            out.append((s, to, "", 0))
                        break
    return out


def make(pos, m):
    n = pos.copy()
    b = n.b
    f, t, pr, fl = m
    p, cap, white = b[f], b[t], pos.turn == "w"
    b[f] = "."
    if fl == 2:
        b[t - 8 if white else t + 8] = "."
    b[t] = (pr.upper() if white else pr) if pr else p
    if fl == 3:
        r1, r2 = (7, 5) if white else (63, 61)
        b[r2], b[r1] = b[r1], "."
    elif fl == 4:
        r1, r2 = (0, 3) if white else (56, 59)
        b[r2], b[r1] = b[r1], "."
    cast = n.cast
    if p == "K":
        cast = cast.replace("K", "").replace("Q", "")
    elif p == "k":
        cast = cast.replace("k", "").replace("q", "")
    for sq, rt in ((0, "Q"), (7, "K"), (56, "q"), (63, "k")):
        if f == sq or t == sq:
            cast = cast.replace(rt, "")
    n.cast = cast
    n.ep = (f + t) // 2 if fl == 1 else -1
    n.half = 0 if (p in "Pp" or cap != "." or fl == 2) else pos.half + 1
    n.turn = "b" if white else "w"
    if not white:
        n.full += 1
    return n


def in_check(pos):
    k = "K" if pos.turn == "w" else "k"
    return attacked(pos.b, pos.b.index(k), "b" if pos.turn == "w" else "w")


def legal(pos):
    us = pos.turn
    them = "b" if us == "w" else "w"
    K = "K" if us == "w" else "k"
    res = []
    for m in pseudo(pos):
        n = make(pos, m)
        if not attacked(n.b, n.b.index(K), them):
            res.append(m)
    return res


def insufficient(pos):
    minors = []
    for s, p in enumerate(pos.b):
        if p in ".Kk":
            continue
        if p in "PpRrQq":
            return False
        minors.append((p.upper(), s))
    if len(minors) <= 1:
        return True
    if all(p == "B" for p, _ in minors):
        return len({((s & 7) + (s >> 3)) % 2 for _, s in minors}) == 1
    return False


def san(pos, m, moves):
    f, t, pr, fl = m
    p = pos.b[f]
    T = p.upper()
    if fl == 3:
        s = "O-O"
    elif fl == 4:
        s = "O-O-O"
    else:
        cap = pos.b[t] != "." or fl == 2
        if T == "P":
            s = (FILES[f & 7] + "x" if cap else "") + sqname(t) + ("=" + pr.upper() if pr else "")
        else:
            others = [x for x in moves if x[1] == t and x != m and pos.b[x[0]] == p]
            dis = ""
            if others:
                if all(x[0] & 7 != f & 7 for x in others):
                    dis = FILES[f & 7]
                elif all(x[0] >> 3 != f >> 3 for x in others):
                    dis = str(f // 8 + 1)
                else:
                    dis = sqname(f)
            s = T + dis + ("x" if cap else "") + sqname(t)
    n = make(pos, m)
    if in_check(n):
        s += "#" if not legal(n) else "+"
    return s


def perft(pos, d):
    if d == 0:
        return 1
    ms = legal(pos)
    if d == 1:
        return len(ms)
    return sum(perft(make(pos, m), d - 1) for m in ms)


# ============================== ROOMS ==============================
CFG = {"token": "", "bot": "", "app": "chess", "on_finish": None, "rating_load": None, "rating_save": None}
ROOMS = {}
RATINGS = {}
DEFAULT_RATING = 1600


def configure(**kw):
    CFG.update(kw)


def invite_link(code):
    return "https://t.me/%s/%s?startapp=%s" % (CFG["bot"], CFG["app"], code)


def new_code():
    while True:
        c = "".join(random.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
        if c not in ROOMS:
            return c


def create_room(chat_id=None, host_uid=None):
    r = Room(new_code(), chat_id, host_uid)
    ROOMS[r.code] = r
    return r


def verify_init(init):
    if not init or not CFG["token"]:
        return None
    try:
        parsed = dict(parse_qsl(init, keep_blank_values=True))
        got = parsed.pop("hash", "")
        check = "\n".join("%s=%s" % (k, v) for k, v in sorted(parsed.items()))
        secret = hmac.new(b"WebAppData", CFG["token"].encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got):
            return None
        if time.time() - int(parsed.get("auth_date", "0")) > 2 * 86400:
            return None
        return json.loads(parsed["user"])
    except Exception:
        return None


def _game_sig(body):
    key = hmac.new(b"ChessGame", CFG["token"].encode(), hashlib.sha256).digest()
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


async def _safe_send(ws, text):
    try:
        await ws.send_str(text)
    except Exception:
        pass


def _push(ws, obj):
    if ws is None or ws.closed:
        return
    asyncio.ensure_future(_safe_send(ws, json.dumps(obj)))


class Seat:
    def __init__(s, uid, name, uname="", photo="", verified=False):
        s.uid, s.name, s.uname, s.photo, s.verified = uid, name, uname, photo, verified
        s.ws, s.off = None, 0

    def rating(s):
        return RATINGS.get(s.uid, DEFAULT_RATING) if s.verified else DEFAULT_RATING


class Room:
    def __init__(s, code, chat_id, host_uid):
        s.code, s.chat_id, s.host_uid = code, chat_id, host_uid
        s.phase = "setup"  # setup -> wait -> play -> over
        s.contract = {"mins": 15, "inc": 0, "color": "white", "rated": True}
        s.host_color = "w"
        s.seats = {"w": None, "b": None}
        s.specs = {}
        s.chat, s.touched, s.gen, s.chatn = [], time.time(), 0, 0
        s.rematch = set()
        s.reset_game()

    def reset_game(s):
        s.pos = Pos()
        s.keys = [s.pos.key()]
        s.sans, s.last, s.plies = [], None, 0
        s.clocks = {"w": s.contract["mins"] * 60000.0, "b": s.contract["mins"] * 60000.0}
        s.turn_at, s.draw_offer, s.result = 0.0, None, None

    # ---------- helpers ----------
    def seat_of(s, uid):
        for c in "wb":
            if s.seats[c] and s.seats[c].uid == uid:
                return c
        return None

    def broadcast_targets(s):
        for c in "wb":
            if s.seats[c]:
                yield s.seats[c].ws, c
        for w in list(s.specs):
            yield w, "s"

    def emit(s, obj):
        for ws, _ in s.broadcast_targets():
            _push(ws, obj)

    def err(s, ws, msg):
        _push(ws, {"t": "err", "msg": msg})
        s.resync(ws)

    def resync(s, ws):
        for w, c in s.broadcast_targets():
            if w is ws:
                uid = s.seats[c].uid if c in "wb" and s.seats.get(c) else s.specs.get(ws, {}).get("uid")
                _push(ws, s.snapshot(ws, c, uid))

    def humans_online(s):
        return bool(s.specs) or any(x and x.ws is not None and not x.ws.closed for x in s.seats.values())

    def clock_now(s, c):
        ms = s.clocks[c]
        if s.phase == "play" and s.pos.turn == c:
            ms -= (time.time() - s.turn_at) * 1000
        return max(0, int(ms))

    def snapshot(s, ws, me, uid):
        def pl(c):
            x = s.seats[c]
            if not x:
                return None
            return {"id": x.uid, "name": x.name, "u": x.uname, "ph": x.photo, "rating": x.rating(),
                    "on": x.ws is not None and not x.ws.closed, "rated_ok": x.verified}
        legal_map = {}
        if s.phase == "play" and me == s.pos.turn:
            for f, t, pr, fl in legal(s.pos):
                legal_map.setdefault(f, [])
                if t not in legal_map[f]:
                    legal_map[f].append(t)
        chk = -1
        if s.phase in ("play", "over") and in_check(s.pos):
            chk = s.pos.b.index("K" if s.pos.turn == "w" else "k")
        return {
            "t": "state", "code": s.code, "link": invite_link(s.code), "phase": s.phase, "me": me,
            "host": uid == s.host_uid, "contract": s.contract, "hostColor": s.host_color,
            "white": pl("w"), "black": pl("b"), "board": "".join(s.pos.b), "turn": s.pos.turn,
            "last": s.last, "check": chk, "legal": legal_map, "moves": s.sans,
            "clock": {"w": s.clock_now("w"), "b": s.clock_now("b"),
                      "run": s.pos.turn if s.phase == "play" else None},
            "plies": s.plies, "result": s.result, "draw": s.draw_offer,
            "specs": [{"n": v["name"]} for v in list(s.specs.values())[:40]], "nspecs": len(s.specs),
            "chat": s.chat[-60:], "chatN": s.chatn, "rematch": sorted(s.rematch),
        }

    def sync(s):
        for ws, c in s.broadcast_targets():
            uid = s.seats[c].uid if c in "wb" and s.seats.get(c) else (s.specs.get(ws, {}).get("uid"))
            _push(ws, s.snapshot(ws, c, uid))

    # ---------- setup / join ----------
    def setup(s, uid, d):
        if uid != s.host_uid or s.phase not in ("setup", "wait"):
            return
        try:
            mins = int(d.get("mins", 15))
        except Exception:
            mins = 15
        color = d.get("color") if d.get("color") in ("white", "black", "random") else "white"
        try:
            inc = int(d.get("inc", 0))
        except Exception:
            inc = 0
        s.contract = {"mins": max(1, min(60, mins)), "inc": max(0, min(30, inc)), "color": color,
                      "rated": bool(d.get("rated", True))}
        s.host_color = random.choice("wb") if color == "random" else ("w" if color == "white" else "b")
        s.reset_game()
        s.phase = "wait"
        x = s.specs_take(uid)
        if x is not None:
            s.seats[s.host_color] = x
            s.seats["b" if s.host_color == "w" else "w"] = None
        s.sync()

    def specs_take(s, uid):
        """Remove a viewer (by uid) from spectators and return it as a Seat."""
        for ws, v in list(s.specs.items()):
            if v["uid"] == uid:
                del s.specs[ws]
                seat = Seat(uid, v["name"], v["uname"], v["photo"], v["verified"])
                seat.ws = ws
                return seat
        return None

    def sit(s, uid):
        if s.phase != "wait" or uid == s.host_uid or s.seat_of(uid):
            return
        other = "b" if s.host_color == "w" else "w"
        if s.seats[other] is not None:
            return
        x = s.specs_take(uid)
        if x is None:
            return
        s.seats[other] = x
        s.start_game()

    def start_game(s):
        s.reset_game()
        s.phase = "play"
        s.rematch = set()
        s.turn_at = time.time()
        s.emit({"t": "ev", "k": "start"})
        s.schedule()
        s.sync()

    def cancel(s, uid, ws):
        if s.phase in ("setup", "wait") and uid == s.host_uid:
            s.emit({"t": "closed"})
            ROOMS.pop(s.code, None)
        elif s.phase == "play" and s.plies < 2 and s.seat_of(uid):
            s.finish(None, "aborted")

    # ---------- clock / timers ----------
    def schedule(s):
        s.gen += 1
        g = s.gen
        rem = s.clock_now(s.pos.turn) / 1000.0
        delay = (min(rem, 90.0) if s.plies < 2 else rem) + 0.05
        asyncio.get_running_loop().call_later(delay, s._timeout, g)

    def _timeout(s, g):
        if g != s.gen or s.phase != "play":
            return
        c = s.pos.turn
        if s.plies < 2:
            return s.finish(None, "aborted")
        o = "b" if c == "w" else "w"
        probe = s.pos.copy()
        # timeout vs insufficient mating material is a draw
        mat = [p for p in probe.b if p.lower() != "k" and p != "." and p.isupper() == (o == "w")]
        if not any(p.upper() in "PRQ" for p in mat) and len([p for p in mat if p.upper() in "BN"]) <= 1:
            return s.finish(None, "timeout_insufficient")
        s.clocks[c] = 0
        s.finish(o, "timeout")

    # ---------- moves ----------
    def move(s, uid, ws, d):
        c = s.seat_of(uid)
        if s.phase != "play" or c is None or c != s.pos.turn:
            return s.err(ws, "Not your turn")
        try:
            f, t = int(d.get("from")), int(d.get("to"))
        except Exception:
            return
        pr = str(d.get("promo") or "").lower()
        ms = legal(s.pos)
        cand = [m for m in ms if m[0] == f and m[1] == t]
        if not cand:
            return s.err(ws, "Illegal move")
        m = None
        for x in cand:
            if (x[2] == "" and not pr) or x[2] == (pr or "q"):
                m = x
                break
        if m is None:
            m = cand[0]
        now = time.time()
        s.clocks[c] -= (now - s.turn_at) * 1000
        if s.clocks[c] <= 0:
            s.clocks[c] = 0
            return s._timeout_force(c)
        s.clocks[c] += s.contract.get("inc", 0) * 1000
        mover_piece, cap = s.pos.b[m[0]], s.pos.b[m[1]] != "." or m[3] == 2
        txt = san(s.pos, m, ms)
        s.pos = make(s.pos, m)
        s.sans.append(txt)
        s.keys.append(s.pos.key())
        s.last = [m[0], m[1]]
        s.plies += 1
        s.draw_offer = None
        s.turn_at = now
        sound = "check" if txt.endswith(("+", "#")) else "castle" if m[3] in (3, 4) else "capture" if cap else "move"
        s.emit({"t": "ev", "k": "move", "s": sound, "by": c})
        nm = legal(s.pos)
        if not nm:
            return s.finish(c if in_check(s.pos) else None, "checkmate" if in_check(s.pos) else "stalemate")
        if insufficient(s.pos):
            return s.finish(None, "insufficient")
        if s.keys.count(s.keys[-1]) >= 3:
            return s.finish(None, "repetition")
        if s.pos.half >= 100:
            return s.finish(None, "fifty")
        s.schedule()
        s.sync()

    def _timeout_force(self, c):
        if self.plies < 2:
            return self.finish(None, "aborted")
        self.finish("b" if c == "w" else "w", "timeout")

    def resign(s, uid):
        c = s.seat_of(uid)
        if s.phase == "play" and c:
            s.finish("b" if c == "w" else "w", "resign")

    def offer_draw(s, uid):
        c = s.seat_of(uid)
        if s.phase != "play" or not c or s.plies < 2 or s.draw_offer:
            return
        s.draw_offer = c
        s.emit({"t": "ev", "k": "draw_offer", "by": c})
        s.sync()

    def answer_draw(s, uid, ok):
        c = s.seat_of(uid)
        if s.phase != "play" or not c or not s.draw_offer or s.draw_offer == c:
            return
        if ok:
            s.finish(None, "agreement")
        else:
            s.draw_offer = None
            s.emit({"t": "ev", "k": "draw_declined"})
            s.sync()

    def rematch_req(s, uid):
        c = s.seat_of(uid)
        if s.phase != "over" or not c:
            return
        s.rematch.add(c)
        if len(s.rematch) == 2:
            s.seats["w"], s.seats["b"] = s.seats["b"], s.seats["w"]
            s.host_color = "b" if s.host_color == "w" else "w"
            s.start_game()
        else:
            s.sync()

    # ---------- finish ----------
    def finish(s, winner, reason):
        if s.phase != "play":
            return
        s.phase = "over"
        s.gen += 1
        s.draw_offer = None
        w, b = s.seats["w"], s.seats["b"]
        rated = (s.contract["rated"] and reason != "aborted" and s.plies >= 2 and w and b
                 and w.verified and b.verified and w.uid != b.uid)
        delta = {"w": 0, "b": 0}
        before = {"w": w.rating() if w else DEFAULT_RATING, "b": b.rating() if b else DEFAULT_RATING}
        if rated:
            sw = 1.0 if winner == "w" else 0.0 if winner == "b" else 0.5
            ew = 1 / (1 + 10 ** ((before["b"] - before["w"]) / 400))
            nw = round(before["w"] + 32 * (sw - ew))
            nb = round(before["b"] + 32 * ((1 - sw) - (1 - ew)))
            delta = {"w": nw - before["w"], "b": nb - before["b"]}
            RATINGS[w.uid], RATINGS[b.uid] = nw, nb
            save = CFG.get("rating_save")
            if save:
                asyncio.ensure_future(_run(save, w.uid, nw))
                asyncio.ensure_future(_run(save, b.uid, nb))
        s.result = {"winner": winner, "reason": reason, "rated": bool(rated), "delta": delta}
        s.emit({"t": "ev", "k": "over"})
        s.sync()
        cb = CFG.get("on_finish")
        if cb and reason != "aborted":
            def info(x, c):
                return {"uid": x.uid, "name": x.name, "uname": x.uname, "verified": x.verified,
                        "before": before[c], "after": before[c] + delta[c]} if x else None
            summary = {"chat_id": s.chat_id, "white": info(w, "w"), "black": info(b, "b"), "winner": winner,
                       "reason": reason, "plies": s.plies, "rated": bool(rated), "mins": s.contract["mins"],
                       "inc": s.contract.get("inc", 0),
                       "code": s.code}
            asyncio.ensure_future(_run(cb, summary))

    # ---------- chat ----------
    def say(s, uid, ws, text):
        text = str(text or "").strip()[:140]
        if not text:
            return
        now = time.time()
        last = getattr(ws, "_chess_last", 0)
        if now - last < 0.4:
            return
        try:
            ws._chess_last = now
        except Exception:
            pass
        c = s.seat_of(uid)
        name = s.seats[c].name if c else s.specs.get(ws, {}).get("name", "Guest")
        s.chatn += 1
        s.chat.append({"n": name, "t": text, "id": uid, "r": c or "s"})
        del s.chat[:-80]
        s.emit({"t": "ev", "k": "chat", "id": uid})
        s.sync()


async def _run(fn, *a):
    try:
        await fn(*a)
    except Exception as e:
        log.warning("[chess cb] %s: %s", type(e).__name__, e)


# ============================== WEBSOCKET ==============================
async def _join(ws, conn, d):
    user = verify_init(d.get("init") or "") or verify_game_token(
        d.get("token") or "", str(d.get("room") or "").upper()[:12])
    if user:
        uid = int(user["id"])
        name = (user.get("first_name") or user.get("username") or "Player")[:24]
        uname, photo, verified = user.get("username") or "", user.get("photo_url") or "", True
        if uid not in RATINGS:
            loader = CFG.get("rating_load")
            try:
                RATINGS[uid] = int(await loader(uid)) if loader else DEFAULT_RATING
            except Exception:
                RATINGS[uid] = DEFAULT_RATING
    else:
        gid = str(d.get("gid") or "guest")[:24]
        uid = -(int(hashlib.md5(gid.encode()).hexdigest()[:8], 16) + 1)
        name = (str(d.get("name") or "Guest").strip() or "Guest")[:20]
        uname, photo, verified = "", "", False
    code = str(d.get("room") or "").upper()[:12]
    room = ROOMS.get(code)
    if room is None:
        room = create_room(None, uid)
        if code:
            _push(ws, {"t": "toast", "text": "Room expired, new room created"})
    room.touched = time.time()
    if room.host_uid is None:
        room.host_uid = uid
    c = room.seat_of(uid)
    if c:
        x = room.seats[c]
        x.ws, x.off, x.name, x.photo = ws, 0, name, photo or x.photo
    else:
        room.specs[ws] = {"uid": uid, "name": name, "uname": uname, "photo": photo, "verified": verified}
    conn["room"], conn["uid"] = room, uid
    _push(ws, {"t": "hello", "uid": uid, "bot": CFG["bot"], "app": CFG["app"]})
    room.sync()


def _dispatch(ws, conn, d):
    room, uid, t = conn["room"], conn["uid"], d.get("t")
    if room is None:
        return
    room.touched = time.time()
    if t == "setup":
        room.setup(uid, d)
    elif t == "sit":
        room.sit(uid)
    elif t == "cancel":
        room.cancel(uid, ws)
    elif t == "move":
        room.move(uid, ws, d)
    elif t == "resign":
        room.resign(uid)
    elif t == "draw":
        room.offer_draw(uid)
    elif t == "draw_yes":
        room.answer_draw(uid, True)
    elif t == "draw_no":
        room.answer_draw(uid, False)
    elif t == "rematch":
        room.rematch_req(uid)
    elif t == "chat":
        room.say(uid, ws, d.get("text"))


def _drop(ws, conn):
    room, uid = conn.get("room"), conn.get("uid")
    if room is None:
        return
    room.specs.pop(ws, None)
    c = room.seat_of(uid)
    if c and room.seats[c].ws is ws:
        room.seats[c].ws, room.seats[c].off = None, time.time()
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
                d = json.loads(msg.data)
                if not isinstance(d, dict):
                    continue
                if d.get("t") == "join":
                    await _join(ws, conn, d)
                else:
                    _dispatch(ws, conn, d)
            except Exception as e:
                log.warning("[chess ws] %s: %s", type(e).__name__, e)
    finally:
        _drop(ws, conn)
    return ws


async def cleanup_loop():
    while True:
        await asyncio.sleep(30)
        now = time.time()
        for code, r in list(ROOMS.items()):
            idle = now - r.touched
            if (not r.humans_online() and idle > 900) or idle > 4 * 3600 or (r.phase in ("setup", "wait") and idle > 1800):
                ROOMS.pop(code, None)
