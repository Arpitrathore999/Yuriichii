# core/ludo_engine.py - rooms, rules, AI bots, WebSocket. prog: -1 yard, 0..50 track, 51..55 home lane, 56 done
import asyncio, json, random, time, hashlib, hmac, base64
from aiohttp import web, WSMsgType
from core.uno_engine import verify_init, BOT_NAMES, CFG as UNO_CFG  # UNO_CFG holds the bot token

ROOMS, CFG = {}, {"on_finish": None}

def _game_sig(body):
    key = hmac.new(b"LudoGame", UNO_CFG["token"].encode(), hashlib.sha256).digest()
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()

def game_token(uid, name, code):
    """Signed identity for the Telegram Game version: a game page gets no initData."""
    data = {"id": int(uid), "first_name": name, "room": code, "exp": int(time.time()) + 86400}
    body = base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
    return body + "." + _game_sig(body)

def verify_game_token(token, code):
    try:
        body, sig = str(token).split(".", 1)
        if not UNO_CFG["token"] or not hmac.compare_digest(sig, _game_sig(body)): return None
        data = json.loads(base64.urlsafe_b64decode(body))
        return data if data["exp"] >= time.time() and data["room"] == code else None
    except Exception:
        return None

def square(seat, p): return (seat * 13 + p) % 52

class Room:
    def __init__(s, code, chat_id):
        s.code, s.chat_id, s.players, s.ws, s.task = code, chat_id, [], {}, None
        s.watch, s.names, s.who, s.said = set(), {}, 0, {}
        s.touched, s.face, s.n, s.chat = time.time(), 0, 0, []; s.reset()

    def reset(s):
        s.phase, s.turn, s.dice, s.sixes, s.rank, s.log, s.seq, s.deadline = "lobby", 0, 0, 0, [], "", 0, 0
        s.players = [p for p in s.players if not p["gone"]]
        for p in s.players: p["t"] = [-1] * 4

    def find(s, uid): return next((i for i, p in enumerate(s.players) if p["uid"] == uid), -1)
    def host(s): return next((p["uid"] for p in s.players if not p["bot"]), None)

    def add(s, uid, name, bot=False, photo=""):
        seat = next(x for x in (0, 2, 1, 3) if x not in [p["seat"] for p in s.players])
        s.players.append(dict(uid=uid, name=name, bot=bot, photo=photo, seat=seat, t=[-1] * 4, gone=False))
        s.players.sort(key=lambda p: p["seat"])

    def moves(s):
        return [i for i, p in enumerate(s.players[s.turn]["t"])
                if (p == -1 and s.dice == 6) or (0 <= p and p + s.dice <= 56)]

    def nxt(s):
        s.dice = s.sixes = 0
        for _ in s.players:
            s.turn = (s.turn + 1) % len(s.players)
            if s.turn not in s.rank: break

    def roll(s):
        if s.dice: return
        s.dice = s.face = random.randint(1, 6)
        s.n += 1
        s.who = s.turn
        s.sixes += s.dice == 6
        s.log = f'{s.players[s.turn]["name"]} rolled {s.dice}'
        if s.sixes == 3 or not s.moves():
            s.log += " - turn lost" if s.sixes == 3 else " - no move"
            s.nxt()

    def victims(s, seat, new):
        if not 0 <= new <= 50 or square(seat, new) % 13 in (0, 8): return []
        return [(p, i) for p in s.players if p["seat"] != seat
                for i, q in enumerate(p["t"]) if 0 <= q <= 50 and square(p["seat"], q) == square(seat, new)]

    def move(s, i):
        if not s.dice or i not in s.moves(): return
        me = s.players[s.turn]
        new = 0 if me["t"][i] == -1 else me["t"][i] + s.dice
        hit = s.victims(me["seat"], new)
        me["t"][i] = new
        for p, j in hit: p["t"][j] = -1
        if hit: s.log = f'{me["name"]} cut {hit[0][0]["name"]}!'
        if all(q == 56 for q in me["t"]):
            s.rank.append(s.turn)
            if len(s.rank) >= len(s.players) - 1: return s.finish()
            s.nxt()
        elif s.dice == 6 or hit or new == 56: s.dice = 0
        else: s.nxt()

    def finish(s):
        rest = [i for i in range(len(s.players)) if i not in s.rank]
        s.rank += sorted(rest, key=lambda i: (s.players[i]["gone"], -sum(s.players[i]["t"])))
        s.phase = "over"
        ranking = [dict(user_id=max(p["uid"], 0), name=p["name"], bot=p["bot"] and not p["gone"], gone=p["gone"])
                   for p in (s.players[i] for i in s.rank)]
        if CFG["on_finish"]: asyncio.ensure_future(CFG["on_finish"](s.chat_id, s.code, ranking))

    def best(s):
        me = s.players[s.turn]
        def score(i):
            p = me["t"][i]; n = 0 if p == -1 else p + s.dice
            safe = n > 50 or square(me["seat"], n) % 13 in (0, 8)
            danger = not safe and any(0 <= q <= 50 and 1 <= (square(me["seat"], n) - square(o["seat"], q)) % 52 <= 6
                                      for o in s.players if o is not me for q in o["t"])
            return 100 * len(s.victims(me["seat"], n)) + 80 * (n == 56) + 60 * (p == -1) + 30 * safe - 40 * danger + n / 4
        return max(s.moves(), key=score)

    def auto(s):
        if not s.dice: s.roll()
        else: s.move(s.best())

    def push(s):
        s.seq += 1
        base = dict(t="state", app=CFG.get("app", "ludo"), code=s.code, phase=s.phase, turn=s.turn, dice=s.dice, face=s.face, n=s.n, who=s.who,
                    spec=[s.names[u][0] for u in set(s.ws.values()) if s.find(u) < 0 and u in s.names], bot=CFG.get("bot"), rank=s.rank, log=s.log,
                    seq=s.seq, host=s.host(), players=s.players,
                    left=max(0, s.deadline - time.time()), moves=s.moves() if s.phase == "play" and s.dice else [])
        for ws, uid in list(s.ws.items()): send(ws, dict(base, me=s.find(uid), uid=uid))

    def schedule(s):
        if s.task and s.task is not asyncio.current_task(): s.task.cancel()
        s.task = None
        if s.phase == "play" and s.ws:
            p = s.players[s.turn]
            wait = 1.2 if p["bot"] else 30 if p["uid"] in s.ws.values() else 8
            s.deadline = time.time() + wait
            s.task = asyncio.ensure_future(s.tick(wait))

    async def tick(s, wait):
        await asyncio.sleep(wait)
        s.auto(); s.schedule(); s.push()

def send(ws, obj):
    async def go():
        try: await ws.send_str(json.dumps(obj))
        except Exception: pass
    asyncio.ensure_future(go())

def create_room(chat_id=None):
    for c, r in list(ROOMS.items()):
        if time.time() - r.touched > 10800: ROOMS.pop(c)
    code = "".join(random.sample("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", 6))
    ROOMS[code] = Room(code, chat_id)
    return ROOMS[code]

def act(r, uid, d):
    t, i = d.get("t"), r.find(uid)
    if t == "emo":
        for w in r.ws: send(w, dict(t="emo", i=i, e=str(d.get("e"))[:4]))
        return
    if t == "chat":
        p = r.players[i] if i >= 0 else dict(seat=-1, name="👁 " + r.names[uid][0])
        m = str(d.get("m") or "").strip()[:120]
        if m and time.time() - r.said.get(uid, 0) > 0.7:
            r.said[uid] = time.time()
            c = dict(t="chat", i=i, seat=p["seat"], name=p["name"], m=m)
            r.chat = (r.chat + [c])[-30:]
            for w in r.ws: send(w, c)
        return
    mine = r.phase == "play" and i == r.turn
    if t == "roll" and mine: r.roll()
    elif t == "move" and mine: r.move(d.get("i"))
    elif t == "bot" and uid == r.host() and r.phase == "lobby" and len(r.players) < 4:
        name = random.choice([n for n in BOT_NAMES if n not in [p["name"] for p in r.players]])
        r.add(-random.randint(1, 10**12), name, True)
    elif t == "watch" and r.phase == "lobby" and i >= 0:
        r.players.pop(i); r.watch.add(uid)
    elif t == "sit" and r.phase == "lobby" and i < 0 and len(r.players) < 4:
        r.watch.discard(uid); r.add(uid, r.names[uid][0], photo=r.names[uid][1])
    elif t == "start" and uid == r.host() and r.phase == "lobby" and len(r.players) > 1:
        r.phase, r.turn = "play", 0
    elif t == "again" and i >= 0 and r.phase == "over": r.reset()
    elif t == "leave" and i >= 0:
        if r.phase == "lobby": r.players.pop(i)
        else: r.players[i].update(bot=True, gone=True)
    else: return
    r.schedule(); r.push()

def join(ws, d):
    u = verify_init(d.get("init") or "") or verify_game_token(d.get("token") or "", str(d.get("room") or "").upper())
    if u: uid, name, photo = int(u["id"]), u.get("first_name") or "Player", u.get("photo_url") or ""
    else:
        uid = -int(hashlib.md5(str(d.get("gid")).encode()).hexdigest()[:12], 16) - 1
        name, photo = "Guest", ""
    r = ROOMS.get(str(d.get("room") or "").upper()) or create_room()
    r.ws[ws], r.touched, i = uid, time.time(), r.find(uid)
    r.names[uid] = (name[:20], photo)
    if i < 0 and r.phase == "lobby" and len(r.players) < 4 and uid not in r.watch: r.add(uid, name[:20], photo=photo)
    if not r.task: r.schedule()
    r.push()
    send(ws, dict(t="history", c=r.chat))
    return r, uid

async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=8192)
    await ws.prepare(request)
    r = uid = None
    try:
        async for m in ws:
            if m.type != WSMsgType.TEXT: continue
            try:
                d = json.loads(m.data)
                if d.get("t") == "join" and r is None: r, uid = join(ws, d)
                elif r: r.touched = time.time(); act(r, uid, d)
            except Exception as e: print("[LUDO ws]", type(e).__name__, e, flush=True)
    finally:
        if r:
            r.ws.pop(ws, None)
            if not r.ws: r.schedule()
            else: r.push()
    return ws
