# --------------------------------------------------------------------------------
#  core/carrom_engine.py - Carrom: server-side physics, rules, bots, rooms, spectators
#  and chat behind a WebSocket. Pure Python, no extra libs.
#  Wire-up lives in handlers/carrom.py (configure(), create_room(), ws_handler).
#
#  The physics step in simulate() is mirrored 1:1 in webapp/carrom-game.html, so every
#  client animates exactly what the server computed. The server result is the truth.
# --------------------------------------------------------------------------------
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import math
import random
import time
from urllib.parse import parse_qsl

from aiohttp import WSMsgType, web

log = logging.getLogger("carrom")

# ============================== PHYSICS ==============================
W = 700.0                       # playing area (square), origin top-left, y down
C = W / 2
RC, RS, PR = 16.0, 22.0, 33.0   # coin, striker, pocket radius
POCKETS = [(36.0, 36.0), (W - 36.0, 36.0), (36.0, W - 36.0), (W - 36.0, W - 36.0)]   # = the drawn holes
PK2 = PR * PR
DT = 1.0 / 120.0
FR = 0.990                      # per-step velocity damping
STOP2 = 100.0                   # stop below speed 10
VMAX = 2400.0
E_COIN, E_WALL = 0.92, 0.72
BASE_Y = W - 100.0              # striker baseline (local frame: own side is the bottom)
BASE_X0, BASE_X1 = 150.0, W - 150.0
STRIKER = 100
K_FRIC = 1.206                 # -ln(FR) / DT

TURN_SECS = 30
WIN_SCORE = 25
BOT_NAMES = ["Khalid", "Zaid", "Mariam", "Layla", "Omar", "Noor", "Rayan", "Sara"]
NOISE = {"easy": (0.085, 0.18), "medium": (0.04, 0.10), "hard": (0.012, 0.04)}
SIDES = {"1v1": [0, 2], "2v2": [0, 1, 2, 3]}   # 0 bottom, 1 right, 2 top, 3 left (clockwise)


def l2g(sd, x, y):
    """local (own side at the bottom) relative vector -> global relative vector."""
    return ((x, y), (y, -x), (-x, -y), (-y, x))[sd]


def g2l(sd, x, y):
    return ((x, y), (-y, x), (-x, -y), (y, -x))[sd]


def layout():
    """19 coins: [id, kind, x, y, alive]. kind 0 white, 1 black, 2 queen."""
    cs = [[0, 2, C, C, True]]
    r1, r2, r3 = 2 * RC + 0.5, 4 * RC + 1.0, 2 * math.sqrt(3) * RC + 1.0
    for i in range(6):
        a = math.pi / 3 * i - math.pi / 2
        cs.append([len(cs), i % 2, C + r1 * math.cos(a), C + r1 * math.sin(a), True])
        cs.append([len(cs), 1 - i % 2, C + r2 * math.cos(a), C + r2 * math.sin(a), True])
        b = a + math.pi / 6
        cs.append([len(cs), i % 2, C + r3 * math.cos(b), C + r3 * math.sin(b), True])
    return cs


def simulate(bs, max_steps=1800):
    """bs: [x, y, vx, vy, r, mass, alive, id, kind]. Mutates bs. -> (steps, [(step, id), ...])
    Keep in sync with stepSim() in carrom-game.html."""
    ev = []
    n = len(bs)
    for step in range(max_steps):
        for b in bs:
            if b[6]:
                vx = b[2]
                vy = b[3]
                if vx != 0.0 or vy != 0.0:
                    b[0] += vx * DT
                    b[1] += vy * DT
                    vx *= FR
                    vy *= FR
                    if vx * vx + vy * vy < STOP2:
                        vx = 0.0
                        vy = 0.0
                    b[2] = vx
                    b[3] = vy
        for b in bs:
            if b[6]:
                for p in POCKETS:
                    dx = b[0] - p[0]
                    dy = b[1] - p[1]
                    if dx * dx + dy * dy < PK2:
                        b[6] = False
                        b[2] = 0.0
                        b[3] = 0.0
                        ev.append((step, b[7]))
                        break
        for b in bs:
            if b[6]:
                r = b[4]
                if b[0] < r:
                    b[0] = r
                    b[2] = abs(b[2]) * E_WALL
                elif b[0] > W - r:
                    b[0] = W - r
                    b[2] = -abs(b[2]) * E_WALL
                if b[1] < r:
                    b[1] = r
                    b[3] = abs(b[3]) * E_WALL
                elif b[1] > W - r:
                    b[1] = W - r
                    b[3] = -abs(b[3]) * E_WALL
        for i in range(n):
            a = bs[i]
            if not a[6]:
                continue
            for j in range(i + 1, n):
                c = bs[j]
                if not c[6]:
                    continue
                if a[2] == 0.0 and a[3] == 0.0 and c[2] == 0.0 and c[3] == 0.0:
                    continue
                dx = c[0] - a[0]
                dy = c[1] - a[1]
                rr = a[4] + c[4]
                d2 = dx * dx + dy * dy
                if d2 >= rr * rr or d2 == 0.0:
                    continue
                d = math.sqrt(d2)
                nx = dx / d
                ny = dy / d
                ima = 1.0 / a[5]
                imc = 1.0 / c[5]
                k = (rr - d) / (ima + imc)
                a[0] -= nx * k * ima
                a[1] -= ny * k * ima
                c[0] += nx * k * imc
                c[1] += ny * k * imc
                vn = (a[2] - c[2]) * nx + (a[3] - c[3]) * ny
                if vn > 0.0:
                    jm = (1.0 + E_COIN) * vn / (ima + imc)
                    a[2] -= jm * ima * nx
                    a[3] -= jm * ima * ny
                    c[2] += jm * imc * nx
                    c[3] += jm * imc * ny
        moving = False
        for b in bs:
            if b[6] and (b[2] != 0.0 or b[3] != 0.0):
                moving = True
                break
        if not moving:
            return step + 1, ev
    return max_steps, ev


def free_pos(coins, sd, pos):
    """Nearest striker position (0..1) on the baseline that does not overlap a coin."""
    pos = min(1.0, max(0.0, pos))
    pts = []
    for c in coins:
        if c[4]:
            lx, ly = g2l(sd, c[2] - C, c[3] - C)
            pts.append((lx + C, ly + C))

    def ok(p):
        x = BASE_X0 + p * (BASE_X1 - BASE_X0)
        return all((x - px) ** 2 + (BASE_Y - py) ** 2 >= (RS + RC + 1) ** 2 for px, py in pts)

    if ok(pos):
        return pos
    for k in range(1, 101):
        for p in (pos - k / 100.0, pos + k / 100.0):
            if 0.0 <= p <= 1.0 and ok(p):
                return p
    return pos


def blocked(coins, sd, pos):
    """True when a coin lies under the striker at this baseline position."""
    x = BASE_X0 + min(1.0, max(0.0, pos)) * (BASE_X1 - BASE_X0)
    for c in coins:
        if c[4]:
            lx, ly = g2l(sd, c[2] - C, c[3] - C)
            if (x - lx - C) ** 2 + (BASE_Y - ly - C) ** 2 < (RS + RC) ** 2:
                return True
    return False


def make_bodies(coins, sd, pos, ang, pw):
    pos = free_pos(coins, sd, pos)
    gx, gy = l2g(sd, BASE_X0 + pos * (BASE_X1 - BASE_X0) - C, BASE_Y - C)
    sp = VMAX * pw
    vx, vy = l2g(sd, math.cos(ang) * sp, math.sin(ang) * sp)
    bs = [[c[2], c[3], 0.0, 0.0, RC, 1.0, True, c[0], c[1]] for c in coins if c[4]]
    bs.append([gx + C, gy + C, vx, vy, RS, 2.2, True, STRIKER, 3])
    return bs


# ============================== BOTS ==============================
def _blocked(ax, ay, bx, by, rad, pts):
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy or 1.0
    for x, y in pts:
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / l2))
        if (ax + dx * t - x) ** 2 + (ay + dy * t - y) ** 2 < rad * rad:
            return True
    return False


def plan_shot(coins, q, team, sd):
    """Best aims (score, pos, ang, pw) in the shooter's local frame. Noise-free."""
    L = []
    for c in coins:
        if c[4]:
            lx, ly = g2l(sd, c[2] - C, c[3] - C)
            L.append((c[0], c[1], lx + C, ly + C))
    pk = []
    for px, py in POCKETS:
        lx, ly = g2l(sd, px - C, py - C)
        pk.append((lx + C, ly + C))
    pending_mine = bool(q and q[0] == "pending" and q[1] == team)
    queen_free = q is None and any(c[1] == 2 for c in L)
    mine_n = sum(1 for c in L if c[1] == team)
    targets = [c for c in L if c[1] == team or (c[1] == 2 and q is None and not pending_mine)]
    if queen_free and mine_n <= 1:      # never take the last own coin before the queen is covered
        targets = [c for c in L if c[1] == 2]
    cands = []
    for k in range(15):
        pos = k / 14.0
        sx, sy = BASE_X0 + pos * (BASE_X1 - BASE_X0), BASE_Y
        if any(math.hypot(sx - x, sy - y) < RS + RC + 3 for _, _, x, y in L):
            continue
        for cid, kd, x, y in targets:
            others = [(ox, oy) for oid, _, ox, oy in L if oid != cid]
            for px, py in pk:
                ux, uy = px - x, py - y
                dcp = math.hypot(ux, uy)
                if dcp < 1:
                    continue
                ux, uy = ux / dcp, uy / dcp
                tx, ty = x - ux * (RC + RS), y - uy * (RC + RS)
                vx, vy = tx - sx, ty - sy
                dst = math.hypot(vx, vy)
                if vy > -5 or dst < 1 or not (RS < tx < W - RS and RS < ty < W - RS):
                    continue
                cos = (vx * ux + vy * uy) / dst
                if cos < 0.4:
                    continue
                if _blocked(sx, sy, tx, ty, RS + RC - 1, others) or _blocked(x, y, px, py, 2 * RC - 1, others):
                    continue
                score = cos * 100 - dst * 0.04 - dcp * 0.06 + (18 if kd == 2 else 0)
                vimp = (K_FRIC * dcp + 120.0) / (1.3 * cos)
                pw = min(1.0, (vimp + K_FRIC * dst) / VMAX)
                cands.append((score, pos, math.atan2(vy, vx), pw))
    cands.sort(reverse=True)
    if cands:
        return cands[:6]
    mine = [c for c in L if c[1] == team] or L
    if not mine:
        return [(0, 0.5, -math.pi / 2, 0.5)]
    sx = (BASE_X0 + BASE_X1) / 2
    x, y = min(mine, key=lambda c: (c[2] - sx) ** 2 + (c[3] - BASE_Y) ** 2)[2:]
    return [(0, 0.5, math.atan2(min(-5.0, y - BASE_Y), x - sx), 0.55)]


def eval_cands(coins, sd, team, cands):
    """Hard bots: simulate the top candidates and keep the best outcome (runs in a thread)."""
    best, bi = -1e9, 0
    kind = {c[0]: c[1] for c in coins}
    for i, (_, pos, ang, pw) in enumerate(cands[:3]):
        _, ev = simulate(make_bodies(coins, sd, pos, ang, pw))
        val = 0.0
        for _, cid in ev:
            if cid == STRIKER:
                val -= 10
            elif kind[cid] == team:
                val += 3
            elif kind[cid] == 2:
                val += 2
            else:
                val -= 2
        val -= i * 0.1
        if val > best:
            best, bi = val, i
    return bi


# ============================== ROOMS ==============================
CFG = {"token": "", "bot": "", "app": "carrom", "on_finish": None, "charge": None, "refund": None,
       "free_note": ""}
ROOMS = {}


def configure(**kw):
    CFG.update(kw)


def invite_link(code):
    return "https://t.me/%s/%s?startapp=%s" % (CFG["bot"], CFG["app"], code)


def new_code():
    while True:
        c = "".join(random.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
        if c not in ROOMS:
            return c


def create_room(chat_id=None, host_uid=None, bet=0):
    r = Room(new_code(), chat_id, host_uid)
    r.bet = int(bet or 0)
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
    key = hmac.new(b"CarromGame", CFG["token"].encode(), hashlib.sha256).digest()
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
    def __init__(s, uid, name, uname="", photo="", verified=False, bot=False, diff="easy"):
        s.uid, s.name, s.uname, s.photo, s.verified = uid, name, uname, photo, verified
        s.bot, s.diff, s.ws, s.afk = bot, diff, None, 0


class Room:
    def __init__(s, code, chat_id, host_uid):
        s.code, s.chat_id, s.host_uid = code, chat_id, host_uid
        s.phase = "lobby"          # lobby -> play -> over
        s.mode, s.diff = "1v1", "easy"
        s.seats = [None, None]
        s.specs = {}               # ws -> info
        s.chat, s.touched, s.gen = [], time.time(), 0
        s.busy, s.result, s.rmsg = False, None, None
        s.scores, s.round, s.turn, s.turn_end = [0, 0], 1, 0, 0.0
        s.coins, s.down, s.q = layout(), [[], []], None
        s.aim_at = 0.0
        s.host_seen = False
        s.bet, s.paid, s.starting, s.combo = 0, [], False, 0

    # ---------- helpers ----------
    def left(s):
        return [9 - len(s.down[0]), 9 - len(s.down[1])]

    def sides(s):
        return SIDES[s.mode]

    def seat_of(s, uid):
        for i, x in enumerate(s.seats):
            if x and not x.bot and x.uid == uid:
                return i
        return -1

    def targets(s):
        for i, x in enumerate(s.seats):
            if x and not x.bot:
                yield x.ws, i, x.uid
        for ws, v in list(s.specs.items()):
            yield ws, -1, v["uid"]

    def emit(s, obj):
        for ws, _, _ in s.targets():
            _push(ws, obj)

    def err(s, ws, msg):
        _push(ws, {"t": "toast", "text": msg})

    def humans_online(s):
        return bool(s.specs) or any(x and not x.bot and x.ws is not None and not x.ws.closed for x in s.seats)

    def snapshot(s, me, uid):
        pl = []
        for i, x in enumerate(s.seats):
            pl.append(None if x is None else {
                "i": i, "n": x.name, "ph": x.photo, "bot": x.bot, "id": x.uid,
                "on": x.bot or (x.ws is not None and not x.ws.closed)})
        tl = None
        if s.phase == "play" and not s.busy and s.seats[s.turn] and not s.seats[s.turn].bot:
            tl = max(0, int((s.turn_end - time.time()) * 1000))
        return {
            "t": "state", "code": s.code, "link": invite_link(s.code), "phase": s.phase, "me": me,
            "host": uid == s.host_uid, "mode": s.mode, "diff": s.diff, "players": pl,
            "coins": [[c[0], c[1], c[2], c[3]] for c in s.coins if c[4]] if s.phase != "lobby" else [],
            "turn": s.turn, "left": s.left(), "hostId": s.host_uid,
            "q": s.q, "busy": s.busy, "tl": tl, "tsecs": TURN_SECS, "result": s.result, "rmsg": s.rmsg,
            "specs": [{"n": v["name"]} for v in list(s.specs.values())[:40]], "nspecs": len(s.specs),
            "chat": s.chat[-60:], "bet": s.bet,
            "note": ("💰 Bet %d each · winner takes the pot (10%% fee to Elara)" % s.bet) if s.bet else CFG.get("free_note", ""),
        }

    def sync(s):
        for ws, i, uid in s.targets():
            _push(ws, s.snapshot(i, uid))

    # ---------- lobby ----------
    def humans(s):
        return [x for x in s.seats if x and not x.bot]

    def set_mode(s, uid, mode):
        if uid != s.host_uid or s.phase != "lobby" or s.starting or mode not in SIDES or mode == s.mode:
            return
        hs = s.humans()
        s.mode = mode
        s.seats = [None] * len(SIDES[mode])
        for h in hs:
            if None in s.seats:
                s.seats[s.seats.index(None)] = h
            else:
                s.to_spec(h)
        s.sync()

    def set_diff(s, uid, diff):
        if uid == s.host_uid and s.phase == "lobby" and diff in NOISE:
            s.diff = diff
            s.sync()

    def to_spec(s, seat):
        if seat.ws is not None:
            s.specs[seat.ws] = {"uid": seat.uid, "name": seat.name, "uname": seat.uname,
                                "photo": seat.photo, "verified": seat.verified}

    def specs_take(s, uid):
        for ws, v in list(s.specs.items()):
            if v["uid"] == uid:
                del s.specs[ws]
                x = Seat(uid, v["name"], v["uname"], v["photo"], v["verified"])
                x.ws = ws
                return x
        return None

    def auto_seat(s, ws, info):
        """Lobby joiners take a free seat right away (opponent seat first)."""
        if s.phase != "lobby":
            return False
        order = [i for i in (0, 1, 2, 3) if i < len(s.seats)]
        order = ([0] if info["uid"] == s.host_uid else []) + [i for i in order if i != 0] + ([] if info["uid"] == s.host_uid else [0])
        for i in order:
            if s.seats[i] is None:
                x = Seat(info["uid"], info["name"], info["uname"], info["photo"], info["verified"])
                x.ws = ws
                s.seats[i] = x
                return True
        return False

    def sit(s, uid, idx):
        if s.phase != "lobby" or s.starting or not isinstance(idx, int) or not 0 <= idx < len(s.seats) or s.seats[idx] is not None:
            return
        cur = s.seat_of(uid)
        x = s.seats[cur] if cur >= 0 else s.specs_take(uid)
        if x is None:
            return
        if cur >= 0:
            s.seats[cur] = None
        s.seats[idx] = x
        s.sync()

    def stand(s, uid, idx=None):
        """A player leaves a seat; the host can also remove someone (idx)."""
        if s.phase != "lobby" or s.starting:
            return
        i = s.seat_of(uid) if idx is None else idx
        if not isinstance(i, int) or not 0 <= i < len(s.seats) or s.seats[i] is None or s.seats[i].bot:
            return
        if idx is not None and uid != s.host_uid:
            return
        x = s.seats[i]
        s.seats[i] = None
        s.to_spec(x)
        s.sync()

    def start(s, uid):
        if uid != s.host_uid or s.phase != "lobby" or not s.humans() or s.starting:
            return
        if s.bet:
            hs = [(i, x) for i, x in enumerate(s.seats) if x and not x.bot]
            if not (any(i % 2 == 0 for i, _ in hs) and any(i % 2 == 1 for i, _ in hs)):
                return s.emit({"t": "toast", "text": "Bet table: both teams need a real player"})
            if any(not x.verified for _, x in hs):
                return s.emit({"t": "toast", "text": "Bets need Telegram login"})
            s.starting = True
            asyncio.ensure_future(s._start_bet())
            return
        s._begin()

    async def _start_bet(s):
        try:
            ids = [x.uid for x in s.humans()]
            charge = CFG.get("charge")
            failed = await charge(ids, s.bet) if charge else ids
            if failed or s.phase != "lobby":
                names = ", ".join(x.name for x in s.humans() if x.uid in failed)
                return s.emit({"t": "toast", "text": "%s: not enough balance for the %d bet" % (names or "Someone", s.bet)})
            s.paid = ids
            s._begin()
        except Exception as e:
            log.warning("[carrom bet] %s: %s", type(e).__name__, e)
            s.emit({"t": "toast", "text": "Could not start the bet game"})
        finally:
            s.starting = False

    def _begin(s):
        names = [n for n in BOT_NAMES if n not in [x.name for x in s.humans()]]
        random.shuffle(names)
        for i, x in enumerate(s.seats):
            if x is None:
                s.seats[i] = Seat(None, names.pop() if names else "Bot%d" % i, bot=True, diff=s.diff,
                                  verified=False)
        s.phase, s.result, s.rmsg, s.combo = "play", None, None, 0
        s.new_round(0)
        s.emit({"t": "ev", "k": "start"})
        s.begin_turn()

    def new_round(s, first):
        s.coins, s.down, s.q = layout(), [[], []], None
        s.turn, s.busy = first % len(s.seats), False

    def cancel(s, uid):
        if s.phase == "lobby" and uid == s.host_uid:
            s.emit({"t": "closed"})
            ROOMS.pop(s.code, None)

    def to_lobby(s, uid):
        if uid != s.host_uid or s.phase != "over":
            return
        for i, x in enumerate(s.seats):
            if x is not None and x.bot:
                s.seats[i] = None
        s.phase, s.result, s.rmsg, s.busy = "lobby", None, None, False
        s.paid, s.starting, s.combo = [], False, 0
        s.gen += 1
        s.sync()

    # ---------- turns ----------
    def begin_turn(s):
        s.gen += 1
        g = s.gen
        seat = s.seats[s.turn]
        s.turn_end = time.time() + TURN_SECS
        loop = asyncio.get_running_loop()
        if seat.bot or seat.afk >= 2:
            loop.call_later(random.uniform(0.6, 1.0), lambda: asyncio.ensure_future(s._bot_move(g)))
        else:
            loop.call_later(TURN_SECS + 0.3, s._timeout, g)
        s.sync()

    def _timeout(s, g):
        if g != s.gen or s.phase != "play" or s.busy:
            return
        s.seats[s.turn].afk += 1
        asyncio.ensure_future(s._bot_move(g, "easy"))

    async def _bot_move(s, g, diff=None):
        if g != s.gen or s.phase != "play" or s.busy:
            return
        idx = s.turn
        seat = s.seats[idx]
        d = diff or (seat.diff if seat.bot else "easy")
        sd, team = s.sides()[idx], idx % 2
        cands = plan_shot(s.coins, s.q, team, sd)
        pick = 0
        if d == "hard" and len(cands) > 1:
            snap = [c[:] for c in s.coins]
            pick = await asyncio.get_running_loop().run_in_executor(None, eval_cands, snap, sd, team, cands)
        elif d == "medium":
            pick = random.randint(0, min(1, len(cands) - 1))
        elif d == "easy":
            pick = random.randint(0, min(3, len(cands) - 1))
        _, pos, ang, pw = cands[pick]
        pos = free_pos(s.coins, sd, pos)
        sa, sp = NOISE[d]
        ang += random.gauss(0, sa)
        pw = min(1.0, max(0.18, pw * (1 + random.gauss(0, sp))))
        if g != s.gen or s.phase != "play" or s.busy:
            return
        await s._do_shot(idx, pos, ang, pw)

    def shoot(s, uid, ws, d):
        idx = s.seat_of(uid)
        if s.phase != "play" or s.busy or idx < 0 or idx != s.turn:
            _push(ws, {"t": "nak"})
            return s.err(ws, "Not your turn")
        try:
            pos, ang, pw = float(d.get("pos")), float(d.get("ang")), float(d.get("pw"))
        except Exception:
            return
        if not all(math.isfinite(v) for v in (pos, ang, pw)):
            return
        ang = min(-0.1, max(-math.pi + 0.1, ang)) if math.sin(ang) > -0.1 else ang
        s.seats[idx].afk = 0
        pos = min(1.0, max(0.0, pos))
        if blocked(s.coins, s.sides()[idx], pos):
            _push(ws, {"t": "nak"})
            return s.err(ws, "A coin is under the striker. Move it first")
        asyncio.ensure_future(s._do_shot(idx, pos, ang, min(1.0, max(0.05, pw))))

    async def _do_shot(s, idx, pos, ang, pw):
        if s.busy or s.phase != "play":
            return
        s.busy = True
        s.gen += 1
        bodies = make_bodies(s.coins, s.sides()[idx], pos, ang, pw)
        start = [[b[0], b[1], b[2], b[3], b[7]] for b in bodies]
        s.emit({"t": "shot", "by": idx, "b": start})
        s.sync()
        t0 = time.monotonic()
        steps, ev = await asyncio.get_running_loop().run_in_executor(None, simulate, bodies)
        await asyncio.sleep(max(0.0, steps * DT + 0.3 - (time.monotonic() - t0)))
        if s.code not in ROOMS or s.phase != "play":
            return
        for b in bodies:
            if b[7] != STRIKER:
                c = s.coins[b[7]]
                c[2], c[3], c[4] = b[0], b[1], b[6]
        await s.settle(idx, ev)

    # ---------- rules ----------
    def _return(s, cid):
        c = s.coins[cid]
        alive = [(x[2], x[3]) for x in s.coins if x[4] and x[0] != cid]
        spots = [(C, C)] + [(C + k * (2 * RC + 2) * math.cos(a * math.pi / 6), C + k * (2 * RC + 2) * math.sin(a * math.pi / 6))
                            for k in (1, 2, 3) for a in range(12)]
        for x, y in spots:
            if all((x - ax) ** 2 + (y - ay) ** 2 > (2 * RC + 1) ** 2 for ax, ay in alive):
                c[2], c[3], c[4] = x, y, True
                return
        c[2], c[3], c[4] = C, C, True

    async def settle(s, idx, ev):
        t = idx % 2
        ids = [i for _, i in ev]
        sin = STRIKER in ids
        pk = [i for i in ids if i != STRIKER]
        own = [i for i in pk if s.coins[i][1] == t]
        opp = [i for i in pk if s.coins[i][1] == 1 - t]
        cont = False
        was = s.q
        if sin:
            for i in pk:
                s._return(i)
            if not pk and s.down[t]:
                s._return(s.down[t].pop())
            if s.q and s.q[0] == "pending" and s.q[1] == t and not s.coins[0][4]:
                s._return(0)
            if s.q and s.q[0] == "pending":
                s.q = None
        else:
            s.down[t].extend(own)
            s.down[1 - t].extend(opp)
            if 0 in pk and s.q is None:
                if own:
                    s.q = ["covered", t]
                else:
                    s.q, cont = ["pending", t], True
            elif s.q and s.q[0] == "pending" and s.q[1] == t and 0 not in pk:
                if own:
                    s.q = ["covered", t]
                else:
                    s._return(0)
                    s.q = None
            cont = cont or bool(own)
        qev = None
        if s.q and s.q[0] == "covered" and not (was and was[0] == "covered"):
            qev = "covered"
        elif s.q and s.q[0] == "pending" and not was:
            qev = "pending"
        elif s.coins[0][4] and (0 in pk or (was and was[0] == "pending")):
            qev = "returned"
        if qev:
            s.emit({"t": "ev", "k": "queen", "s": qev, "tm": t})
        s.combo = s.combo + 1 if (cont and not sin) else 0
        s.emit({"t": "ev", "k": "foul" if sin else ("pocket" if pk else "miss"), "by": idx})
        if s.combo >= 2:
            s.emit({"t": "ev", "k": "combo", "n": s.combo, "by": idx})
        # single round: the first team to clear all 9 coins wins (queen must be covered)
        for tm in (t, 1 - t):
            if len(s.down[tm]) >= 9:
                covered = bool(s.q and s.q[0] == "covered")
                return s.finish(tm if covered else 1 - tm, "clear" if covered else "queen")
        if not cont:
            s.turn = (idx + 1) % len(s.seats)
        s.busy = False
        s.begin_turn()

    def finish(s, win, reason):
        if s.phase != "play":
            return
        s.phase, s.busy, s.rmsg = "over", False, None
        s.gen += 1
        s.result = {"winner": win, "left": s.left(), "reason": reason}
        s.emit({"t": "ev", "k": "over"})
        s.sync()
        cb = CFG.get("on_finish")
        if cb:
            def info(x):
                return {"uid": x.uid, "name": x.name, "verified": x.verified, "bot": x.bot}
            summary = {"chat_id": s.chat_id, "code": s.code, "mode": s.mode, "winner": win,
                       "left": s.left(), "reason": reason, "bet": s.bet, "paid": list(s.paid),
                       "teams": [[info(x) for i, x in enumerate(s.seats) if x and i % 2 == k] for k in (0, 1)]}
            asyncio.ensure_future(_run(cb, summary))

    def forfeit(s, uid):
        i = s.seat_of(uid)
        if s.phase == "play" and i >= 0:
            s.finish(1 - i % 2, "forfeit")

    # ---------- chat / aim ----------
    def say(s, uid, ws, text):
        text = str(text or "").strip()[:140]
        if not text:
            return
        now = time.time()
        if now - getattr(ws, "_cr_last", 0) < 0.4:
            return
        try:
            ws._cr_last = now
        except Exception:
            pass
        i = s.seat_of(uid)
        name = s.seats[i].name if i >= 0 else s.specs.get(ws, {}).get("name", "Guest")
        s.chat.append({"n": name, "t": text, "id": uid, "r": ("w" if i % 2 == 0 else "b") if i >= 0 else "s"})
        del s.chat[:-80]
        s.emit({"t": "ev", "k": "chat", "id": uid})
        s.sync()

    def aim(s, uid, ws, d):
        i = s.seat_of(uid)
        if s.phase != "play" or s.busy or i != s.turn:
            return
        now = time.time()
        if now - s.aim_at < 0.05:
            return
        s.aim_at = now
        try:
            msg = {"t": "aim", "by": i, "pos": float(d.get("pos")), "ang": float(d.get("ang", -1.57)),
                   "pw": float(d.get("pw", 0)), "on": bool(d.get("on"))}
        except Exception:
            return
        for w, _, u in s.targets():
            if u != uid:
                _push(w, msg)


async def _run(fn, *a):
    try:
        await fn(*a)
    except Exception as e:
        log.warning("[carrom cb] %s: %s", type(e).__name__, e)


# ============================== WEBSOCKET ==============================
async def _join(ws, conn, d):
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
        room = create_room(None, uid)
        if code:
            _push(ws, {"t": "toast", "text": "Room expired, new room created"})
    room.touched = time.time()
    if room.host_uid is None:
        room.host_uid = uid
    elif room.phase == "lobby" and room.host_seen and uid != room.host_uid \
            and room.host_uid not in [u for _, _, u in room.targets()]:
        room.host_uid = uid      # the old host left the lobby: first person in takes over
    if uid == room.host_uid:
        room.host_seen = True
    info = {"uid": uid, "name": name, "uname": uname, "photo": photo, "verified": verified}
    i = room.seat_of(uid)
    if i >= 0:
        x = room.seats[i]
        x.ws, x.afk, x.name, x.photo = ws, 0, name, photo or x.photo
    elif not room.auto_seat(ws, info):
        room.specs[ws] = info
    conn["room"], conn["uid"] = room, uid
    _push(ws, {"t": "hello", "uid": uid, "bot": CFG["bot"], "app": CFG["app"]})
    room.sync()


def _dispatch(ws, conn, d):
    room, uid, t = conn["room"], conn["uid"], d.get("t")
    if room is None:
        return
    room.touched = time.time()
    if t == "mode":
        room.set_mode(uid, d.get("mode"))
    elif t == "diff":
        room.set_diff(uid, d.get("diff"))
    elif t == "sit":
        room.sit(uid, d.get("seat"))
    elif t == "stand":
        room.stand(uid)
    elif t == "kick":
        room.stand(uid, d.get("seat"))
    elif t == "start":
        room.start(uid)
    elif t == "cancel":
        room.cancel(uid)
    elif t == "shoot":
        room.shoot(uid, ws, d)
    elif t == "aim":
        room.aim(uid, ws, d)
    elif t == "resign":
        room.forfeit(uid)
    elif t == "again":
        room.to_lobby(uid)
    elif t == "chat":
        room.say(uid, ws, d.get("text"))


def _drop(ws, conn):
    room, uid = conn.get("room"), conn.get("uid")
    if room is None:
        return
    room.specs.pop(ws, None)
    i = room.seat_of(uid)
    if i >= 0 and room.seats[i].ws is ws:
        if room.phase == "lobby":
            room.seats[i] = None
        else:
            room.seats[i].ws = None
    if room.phase == "lobby" and uid == room.host_uid:
        rest = [u for _, _, u in room.targets() if u != uid]
        if rest:
            room.host_uid = rest[0]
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
                log.warning("[carrom ws] %s: %s", type(e).__name__, e)
    finally:
        _drop(ws, conn)
    return ws


async def cleanup_loop():
    while True:
        await asyncio.sleep(30)
        now = time.time()
        for code, r in list(ROOMS.items()):
            idle = now - r.touched
            if (not r.humans_online() and idle > 900) or idle > 4 * 3600 or (r.phase == "lobby" and idle > 1800):
                ROOMS.pop(code, None)
                if r.paid and r.phase == "play" and CFG.get("refund"):    # abandoned bet table: give the bets back
                    await _run(CFG["refund"], list(r.paid), r.bet)


def compute_payouts(s, free_coins=500, win_xp=100, lose_xp=50, fee_pct=10):
    """Who gets what when a match ends. `s` is the summary dict passed to on_finish.
    Free table : every winning human gets `free_coins`, losers 0.
    Bet table  : pot = bet x humans, fee_pct% goes to Elara, the rest is split between winning humans.
    XP         : winners win_xp, losing humans lose_xp. Only verified Telegram players are paid."""
    def human(p):
        return not p["bot"] and p["verified"] and p["uid"] and p["uid"] > 0
    win = s["winner"]
    winners = [p for p in s["teams"][win] if human(p)]
    losers = [p for p in s["teams"][1 - win] if human(p)]
    xp = {p["uid"]: win_xp for p in winners}
    xp.update({p["uid"]: lose_xp for p in losers})
    coins, fee, pot, prize = {}, 0, 0, 0
    if s.get("bet"):
        paid = list(s.get("paid") or [])
        pot = s["bet"] * len(paid)
        wp = [p for p in winners if p["uid"] in paid]
        if wp:
            fee = pot * fee_pct // 100
            prize = pot - fee
            share, rem = divmod(prize, len(wp))
            for i, p in enumerate(wp):
                coins[p["uid"]] = share + (rem if i == 0 else 0)
        else:                                   # nobody to pay: hand the bets back
            for u in paid:
                coins[u] = s["bet"]
    else:
        coins = {p["uid"]: free_coins for p in winners}
    return {"coins": coins, "xp": xp, "fee": fee, "pot": pot, "prize": prize, "winners": winners, "losers": losers}
