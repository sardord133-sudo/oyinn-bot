"""O'yinlar serveri (Durak, Bura, 108, Shashka) — bot.py ichidan ulanadi.

Manzillar:
    /oyin        — o'yinlar sahifasi (Mini App)
    /oyin/ws     — real vaqtdagi aloqa (WebSocket)

Alohida sinab ko'rish:  python cards_server.py   → http://localhost:8080/oyin
"""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import random
import string
import time
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import WSMsgType, web

import cards
import stats
from cards import GameError
from domino import Domino
from shashka import Shashka

log = logging.getLogger("oyin")
_HERE = Path(__file__).parent
PAGE = next((p for p in (_HERE / "oyin.html", _HERE / "webapp" / "oyin.html") if p.exists()),
            _HERE / "oyin.html")
BASE_URL = os.getenv("BASE_URL", "").strip().rstrip("/")
BOT_DELAY = 1.3          # bot har yurishdan oldin shuncha soniya "o'ylaydi" (animatsiya ulgursin)
TRICK_PAUSE = 3.4       # Bura: yurish yakunlangach kartalar g'olibga suzib borguncha kutish
ROOM_TTL = 30 * 60       # hech kim ulanmagan xona 30 daqiqadan keyin o'chadi

GAMES = dict(cards.GAMES, shashka=Shashka, domino=Domino)
rooms = {}


def verify_init(init_data):
    """Telegram Mini App initData imzosini tekshiradi. To'g'ri bo'lsa — foydalanuvchi (dict)."""
    token = os.getenv("BOT_TOKEN", "").strip()
    if not init_data or not token:
        return None
    try:
        data = dict(parse_qsl(init_data, keep_blank_values=True))
        got = data.pop("hash", "")
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got):
            return None
        if time.time() - int(data.get("auth_date", "0")) > 7 * 86400:
            return None
        return json.loads(data.get("user", "{}")) or None
    except Exception:  # noqa: BLE001
        return None


class Room:
    def __init__(self, kind, size):
        self.code = self._new_code()
        self.kind = kind
        self.size = size
        self.seats = []        # {"pid", "name", "ws", "bot"}
        self.game = None
        self.lock = asyncio.Lock()
        self.bot_task = None
        self.touched = time.time()
        self.created = time.time()
        self.gen = 0
        self.opts = {}         # o'yin sozlamalari: hand (karta soni), target (Bura jarima chegarasi)
        self.public = True     # True — Xonalar ro'yxatida ko'rinadi, False — faqat kod bilan
        self.level = 2         # bot darajasi: 1 oson, 2 o'rta, 3 qiyin
        self.chat = []         # oxirgi xabarlar
        self.voice = set()     # ovozli chatdagi o'rinlar (pid)
        self.hold = 0.0
        self.recorded = None

    @staticmethod
    def _new_code():
        while True:
            c = "".join(random.choices(string.digits, k=5))
            if c not in rooms:
                return c

    def humans(self):
        return [p for p in self.seats if not p["bot"]]

    def fill_bots(self):
        k = 1
        while len(self.seats) < self.size:
            name = "🤖 Bot" if k == 1 else f"🤖 Bot {k}"
            self.seats.append({"pid": None, "name": name, "ws": None, "bot": True})
            k += 1

    def start(self):
        self.game = GAMES[self.kind]([p["name"] for p in self.seats], **self.opts)
        self.gen += 1          # har yangi o'yin — tarqatish animatsiyasi uchun

    def online(self):
        return any(p["ws"] is not None and not p["ws"].closed for p in self.seats)

    async def send(self, p, data):
        ws = p.get("ws")
        if ws is not None and not ws.closed:
            try:
                await ws.send_json(data)
            except Exception:  # noqa: BLE001
                pass

    async def record(self):
        g = self.game
        if not g or not g.finished or self.recorded is g or not getattr(g, "outcome", None):
            return
        self.recorded = g
        humans = sum(1 for p in self.seats if not p["bot"])
        await stats.log_game(self.kind, humans, len(self.seats) - humans)
        vs_human = sum(1 for p in self.seats if p.get("uid")) >= 2
        for seat, p in enumerate(self.seats):
            if p.get("uid") and not p["bot"]:
                await stats.record(p["uid"], p["name"], self.kind, g.outcome[seat], vs_human)

    async def broadcast(self):
        await self.record()
        bots = any(p["bot"] for p in self.seats)
        for seat, p in enumerate(self.seats):
            if not p["bot"]:
                await self.send(p, {"t": "state", "code": self.code, "kind": self.kind,
                                    "bots": bots, "gen": self.gen, "level": self.level,
                                    "humans": len(self.humans()), "state": self.game.view(seat),
                                    "avas": [ava_token(x.get("uid")) for x in self.seats]})

    async def lobby(self):
        for i, p in enumerate(self.seats):
            await self.send(p, {"t": "waiting", "code": self.code, "game": self.kind, "size": self.size,
                                "opts": self.opts, "public": self.public,
                                "names": [x["name"] for x in self.seats], "host": i == 0,
                                "avas": [ava_token(x.get("uid")) for x in self.seats]})

    async def voice_update(self):
        members = [{"pid": p["pid"], "name": p["name"]} for p in self.seats
                   if p["pid"] in self.voice and p.get("ws") is not None and not p["ws"].closed]
        self.voice = {m["pid"] for m in members}
        for p in self.seats:
            await self.send(p, {"t": "voice", "me": p["pid"], "members": members})

    async def notify_others(self, me, text):
        for p in self.seats:
            if p is not me:
                await self.send(p, {"t": "info", "msg": text})


# ------------------------------------------------------------ Telegram profil rasmlari
# Rasm bot orqali olinadi (Telegram ID ochiq ko'rsatilmaydi — o'rniga maxfiy belgi "token").
BOT = None                                   # bot.py ishga tushganda o'rnatadi
_AVA_KEY = (os.getenv("BOT_TOKEN") or os.urandom(16).hex()).encode()
_ava_uid = {}                                # token -> uid
_ava_cache = {}                              # token -> (vaqt, baytlar yoki None)
AVA_TTL, AVA_MAX = 6 * 3600, 500


def ava_token(uid):
    if not uid:
        return None
    tok = hmac.new(_AVA_KEY, b"ava:" + str(uid).encode(), hashlib.sha256).hexdigest()[:20]
    if len(_ava_uid) > 20000:
        _ava_uid.clear()
    _ava_uid[tok] = int(uid)
    return tok


async def _load_photo(uid):
    photos = await BOT.get_user_profile_photos(uid, limit=1)
    if not photos or not photos.total_count or not photos.photos:
        return None
    sizes = sorted(photos.photos[0], key=lambda x: x.width)
    ph = next((x for x in sizes if x.width >= 160), sizes[-1])
    f = await BOT.get_file(ph.file_id)
    buf = await BOT.download_file(f.file_path)
    return buf.read() if buf else None


async def ava_handler(request):
    tok = request.match_info.get("tok", "")
    uid = _ava_uid.get(tok)
    if not uid or BOT is None:
        raise web.HTTPNotFound()
    hit = _ava_cache.get(tok)
    if not hit or time.time() - hit[0] > AVA_TTL:
        try:
            data = await asyncio.wait_for(_load_photo(uid), 10)
        except Exception:  # noqa: BLE001 — rasm yo'q yoki maxfiy: harf ko'rsatiladi
            data = None
        if len(_ava_cache) >= AVA_MAX:
            for k in sorted(_ava_cache, key=lambda k: _ava_cache[k][0])[:AVA_MAX // 5]:
                _ava_cache.pop(k, None)
        hit = (time.time(), data)
        _ava_cache[tok] = hit
    if not hit[1]:
        raise web.HTTPNotFound(headers={"Cache-Control": "max-age=1800"})
    return web.Response(body=hit[1], content_type="image/jpeg", headers={"Cache-Control": "public, max-age=21600"})


LEVEL_RANDOM = {1: 0.5, 2: 0.15, 3: 0.0}     # bot darajasi: tasodifiy yurish ehtimoli
SHASHKA_DEPTH = {1: 2, 2: 3, 3: 5}


def _random_action(g, seat):
    """Darajasi past bot uchun: istalgan to'g'ri yurishdan bittasi."""
    v = g.view(seat)
    kind = v.get("game")
    if kind == "shashka":
        mv = v.get("moves") or []
        return {"type": "move", "path": random.choice(mv)} if mv else None
    if kind == "domino":
        mv = v.get("moves") or []
        if mv:
            t, side = random.choice(mv)
            return {"type": "play", "tile": t, "side": side}
        return None
    if kind == "bura":
        if not v.get("my_turn"):
            return None
        h = v["hand"]
        if v["mode"] == "lead":
            return {"type": "lead", "cards": [random.choice(h)]}
        if v.get("must_beat"):
            return None          # urish majburiy — tasodifiy javob noto'g'ri bo'lishi mumkin
        return {"type": "respond", "cards": random.sample(h, v["need"])}
    acts = [{"type": b["id"]} for b in v.get("buttons", []) if b["id"] != "next"]
    for c in v.get("playable", []):
        acts.append({"type": "play", "card": c, "suit": random.choice("SHDC")})
    return random.choice(acts) if acts else None


def _bot_move(g, seat, level):
    if g.kind == "shashka":
        if level == 1 and random.random() < 0.35:
            return _random_action(g, seat)
        return g.bot_action(seat, depth=SHASHKA_DEPTH.get(level, 3))
    smart = g.bot_action(seat)
    if smart is not None and random.random() < LEVEL_RANDOM.get(level, 0.15):
        return _random_action(g, seat) or smart
    return smart


async def _run_bots(room):
    g = room.game
    while True:
        await asyncio.sleep(max(BOT_DELAY, room.hold - time.time()))
        if room.game is not g or g.finished:
            return
        async with room.lock:
            moved = False
            for seat, p in enumerate(room.seats):
                if not p["bot"]:
                    continue
                a = await asyncio.to_thread(_bot_move, g, seat, room.level)
                if a is None:
                    continue
                try:
                    tn = getattr(g, "trick_no", None)
                    g.act(seat, a)
                    if tn is not None and getattr(g, "trick_no", None) != tn:
                        room.hold = time.time() + TRICK_PAUSE
                    moved = True
                    break
                except GameError as e:
                    log.warning("bot xatosi: %s %s", e, a)
            if not moved:
                # faqat botlar qolgan 108 raundi tugasa — keyingisini o'zi boshlaydi
                if getattr(g, "phase", "") in ("round_end", "hand_end") and not g.finished and not room.online():
                    g.act(0, {"type": "next"})
                    moved = True
            if not moved:
                return
        await room.broadcast()


def _kick_bots(room):
    if room.game and not room.game.finished and any(p["bot"] for p in room.seats):
        if room.bot_task is None or room.bot_task.done():
            room.bot_task = asyncio.create_task(_run_bots(room))


async def _begin(room):
    room.start()
    # kartalar tarqatilayotganda botlar kutib turadi
    room.hold = time.time() + (1.2 + 0.2 * room.size * room.opts.get("hand", 7 if room.kind == "domino" else 3) if room.kind != "shashka" else 0.5)
    await room.broadcast()
    _kick_bots(room)


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=25)
    await ws.prepare(request)
    sockets.add(ws)
    try:
        await _ws_loop(ws, request)
    finally:
        sockets.discard(ws)
    return ws


def live():
    """Hozir onlayn: ochiq sahifalar, xonalar, ketayotgan o'yinlar."""
    act = [r for r in rooms.values() if r.online()]
    playing = [r for r in act if r.game and not r.game.finished]
    return {"online": len(sockets), "rooms": len(act), "playing": len(playing),
            "friends": sum(1 for r in playing if len(r.humans()) >= 2)}


sockets = set()


async def _ws_loop(ws, request):
    room, me = None, None
    user = None          # tekshirilgan Telegram foydalanuvchisi
    last_chat = 0.0

    async for msg in ws:
        if msg.type != WSMsgType.TEXT:
            continue
        try:
            data = json.loads(msg.data)
        except ValueError:
            continue
        t = data.get("t")
        if user:
            pid = f"tg{user['id']}"
            name = (user.get("first_name") or "O'yinchi").strip()[:20]
        else:
            pid = "g" + str(data.get("pid") or "")[:60]          # mehmon (Telegram'siz)
            name = str(data.get("name") or "").strip()[:20] or "O'yinchi"
        uid = user["id"] if user else None
        if room:
            room.touched = time.time()
        try:
            if t == "auth":
                u = verify_init(str(data.get("init") or ""))
                if u and u.get("id"):
                    user = u
                    await stats.touch_user(u["id"], u.get("first_name") or "", u.get("username") or "")
                    await ws.send_json({"t": "me", "auth": True, "stats": await stats.me(u["id"]),
                                        "av": ava_token(u["id"])})
                else:
                    await ws.send_json({"t": "me", "auth": False, "stats": None})
                continue

            if t == "chat":
                if not room or me not in room.seats:
                    continue
                text = " ".join(str(data.get("text") or "").split())[:200]
                if not text or time.time() - last_chat < 0.7:
                    continue
                last_chat = time.time()
                item = {"name": me["name"], "seat": room.seats.index(me), "text": text, "ts": int(time.time())}
                room.chat = (room.chat + [item])[-40:]
                for p in room.seats:
                    await room.send(p, {"t": "chat", **item, "mine": p is me})
                continue

            if t == "voice":
                if not room or me not in room.seats:
                    continue
                if data.get("on"):
                    room.voice.add(me["pid"])
                else:
                    room.voice.discard(me["pid"])
                await room.voice_update()
                continue

            if t == "rtc":                       # WebRTC signal: faqat shu xonadagi o'yinchiga uzatiladi
                if not room or me not in room.seats:
                    continue
                target = next((p for p in room.seats if p["pid"] == data.get("to") and not p["bot"]), None)
                if target and me["pid"] in room.voice:
                    await room.send(target, {"t": "rtc", "from": me["pid"], "name": me["name"],
                                             "data": data.get("data")})
                continue

            if t == "me":
                await ws.send_json({"t": "me", "auth": bool(user), "stats": await stats.me(uid) if uid else None})
                continue

            if t == "profile":
                await ws.send_json({"t": "profile", "auth": bool(user),
                                    "user": {"name": user.get("first_name"), "username": user.get("username")} if user else None,
                                    "games": await stats.profile(uid) if uid else [],
                                    "me": await stats.me(uid) if uid else None})
                continue

            if t == "rooms":
                lst = []
                for r in sorted(rooms.values(), key=lambda r: -r.created):
                    mine = any(p["pid"] == pid for p in r.seats)
                    if r.game is None and len(r.seats) < r.size and r.online() and (r.public or mine):
                        lst.append({"code": r.code, "game": r.kind, "host": r.seats[0]["name"],
                                    "players": len(r.seats), "size": r.size, "opts": r.opts,
                                    "public": r.public, "mine": mine})
                await ws.send_json({"t": "rooms", "list": lst[:30]})
                continue

            if t == "top":
                game = str(data.get("game") or "all")
                lst = await stats.top(game)
                for r in lst:
                    r["av"] = ava_token(r["id"])
                await ws.send_json({"t": "top", "game": game, "list": lst,
                                    "me": await stats.me(uid, game) if uid else None, "my_id": uid,
                                    "my_av": ava_token(uid)})
                continue

            if t == "create":
                kind = data.get("game")
                if kind not in GAMES:
                    raise GameError("Noma'lum o'yin")
                G = GAMES[kind]
                try:
                    size = int(data.get("size") or 2)
                except (TypeError, ValueError):
                    size = 2
                size = max(G.MIN, min(G.MAX, size))
                room = Room(kind, size)
                for key, allowed in (("hand", getattr(G, "HANDS", None)), ("target", getattr(G, "TARGETS", None))):
                    if allowed:
                        try:
                            v = int(data.get(key))
                        except (TypeError, ValueError):
                            v = allowed[0] if key == "target" else allowed[-1]
                        room.opts[key] = v if v in allowed else (allowed[0] if key == "target" else allowed[-1])
                variants = getattr(G, "VARIANTS", None)
                if variants:
                    room.opts["variant"] = data.get("variant") if data.get("variant") in variants else variants[0]
                    if room.opts["variant"] == "kozyol":
                        size = room.size = 4
                if data.get("teams") and size == 4 and kind in ("bura", "durak", "pogon"):
                    room.opts["teams"] = True            # 2 ga 2: 1- va 3-o'rin, 2- va 4-o'rin sheriklar
                if kind == "bura" and isinstance(data.get("rules"), dict):
                    room.opts["rules"] = {k: bool(data["rules"][k]) for k in cards.BURA_RULES if k in data["rules"]}
                room.public = data.get("public", True) is not False
                try:
                    room.level = max(1, min(3, int(data.get("level") or 2)))
                except (TypeError, ValueError):
                    room.level = 2
                rooms[room.code] = room
                me = {"pid": pid, "name": name, "ws": ws, "bot": False, "uid": uid}
                room.seats.append(me)
                if data.get("mode") == "bot":
                    room.fill_bots()
                    await _begin(room)
                else:
                    await room.lobby()

            elif t == "join":
                code = str(data.get("code") or "").strip()
                r = rooms.get(code)
                if not r:
                    raise GameError("Xona topilmadi yoki eskirgan")
                old = next((p for p in r.seats if pid and p["pid"] == pid), None)
                if old:                                     # qayta ulanish
                    old["ws"] = ws
                    old["bot"] = False
                    me, room = old, r
                    if r.game:
                        await r.notify_others(me, f"{me['name']} qaytdi")
                else:
                    if r.game or len(r.seats) >= r.size:
                        raise GameError("Xona to'lgan yoki o'yin boshlangan")
                    me = {"pid": pid, "name": name, "ws": ws, "bot": False, "uid": uid}
                    r.seats.append(me)
                    room = r
                    await r.notify_others(me, f"{name} qo'shildi")
                room.touched = time.time()
                await ws.send_json({"t": "chat_hist", "list": room.chat})
                await room.voice_update()
                if room.game:
                    await room.broadcast()
                    _kick_bots(room)
                elif len(room.seats) >= room.size:
                    await _begin(room)
                else:
                    await room.lobby()

            elif t == "fill_bots":
                if not room or room.game:
                    raise GameError("Hozir bo'lmaydi")
                room.fill_bots()
                await _begin(room)

            elif t == "act":
                if not room or not room.game or me not in room.seats:
                    raise GameError("O'yin topilmadi")
                seat = room.seats.index(me)
                action = data.get("action") or {}
                async with room.lock:
                    tn = getattr(room.game, "trick_no", None)
                    room.game.act(seat, action)
                    if tn is not None and getattr(room.game, "trick_no", None) != tn:
                        room.hold = time.time() + TRICK_PAUSE      # olingan kartalar suzib borishini kutish
                if action.get("type") == "next":          # yangi qo'l — tarqatish animatsiyasi
                    room.hold = time.time() + 1.2 + 0.2 * room.size * room.opts.get("hand", 3)
                await room.broadcast()
                _kick_bots(room)

            elif t == "rematch":
                if room and room.game and room.game.finished:
                    await _begin(room)

            elif t == "leave":
                if room and me in room.seats and me["pid"] in room.voice:
                    room.voice.discard(me["pid"])
                    await room.voice_update()
                if room and me in room.seats:
                    if room.game is None:
                        room.seats.remove(me)
                        if not room.humans():
                            rooms.pop(room.code, None)
                        else:
                            await room.lobby()
                    elif not room.game.finished:
                        me["bot"] = True                    # chiqib ketgan o'rniga bot o'ynaydi
                        me["ws"] = None
                        await room.notify_others(me, f"{me['name']} chiqdi — o'rniga bot o'ynaydi")
                        _kick_bots(room)
                    else:
                        me["ws"] = None
                room, me = None, None

        except GameError as e:
            await ws.send_json({"t": "error", "msg": str(e)})
        except Exception:  # noqa: BLE001
            log.exception("o'yin xatosi")
            await ws.send_json({"t": "error", "msg": "Serverda xatolik"})

    if room and me and me.get("ws") is ws:
        me["ws"] = None
        if me["pid"] in room.voice:
            room.voice.discard(me["pid"])
            await room.voice_update()
        if room.game and not room.game.finished:
            await room.notify_others(me, f"{me['name']} uzildi, kutyapmiz…")
    return ws


BOT_USERNAME = os.getenv("BOT_USERNAME", "").strip().lstrip("@")   # bot ishga tushganda o'zi aniqlanadi


def _tg_user(v):
    v = (v or "").strip()
    for pre in ("https://t.me/", "http://t.me/", "t.me/", "@"):
        if v.lower().startswith(pre):
            v = v[len(pre):]
    return "".join(ch for ch in v if ch.isalnum() or ch == "_")[:40]


# Kanal va guruh: Render → Environment'da CHANNEL va GROUP bilan o'zgartirsa bo'ladi
COMMUNITY = {"channel": _tg_user(os.getenv("CHANNEL", "")),
             "group": _tg_user(os.getenv("GROUP", "davra_chat"))}


async def page(request):
    html = PAGE.read_text(encoding="utf-8")
    if BOT_USERNAME:
        html = html.replace('const BOT_USERNAME = "talababot_ai";', f'const BOT_USERNAME = "{BOT_USERNAME}";')
    html = html.replace('const COMMUNITY = {"channel": "", "group": "davra_chat"};',
                        "const COMMUNITY = " + json.dumps(COMMUNITY) + ";")
    turn = os.getenv("TURN_URL", "").strip()
    if turn:      # ixtiyoriy TURN-server (mobil internetda ovoz ulanishi uchun)
        ice = {"urls": [u.strip() for u in turn.split(",") if u.strip()],
               "username": os.getenv("TURN_USER", ""), "credential": os.getenv("TURN_PASS", "")}
        html = html.replace("const ICE_EXTRA = null;", "const ICE_EXTRA = " + json.dumps(ice) + ";")
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-cache"})


async def _cleanup(app):
    async def loop():
        while True:
            await asyncio.sleep(300)
            now = time.time()
            for code, r in list(rooms.items()):
                if not r.online() and now - r.touched > ROOM_TTL:
                    rooms.pop(code, None)
    task = asyncio.create_task(loop())
    yield
    task.cancel()


async def _init_stats(app):
    await stats.init()


def setup(app):
    app.on_startup.append(_init_stats)
    app.router.add_get("/oyin", page)
    app.router.add_get("/oyin/", page)
    app.router.add_get("/oyin/ws", ws_handler)
    app.router.add_get("/oyin/ava/{tok}", ava_handler)
    app.cleanup_ctx.append(_cleanup)


# ------------------------------------------------------------ bot buyruqlari
try:
    from aiogram import F, Router
    from aiogram.filters import Command, CommandObject, CommandStart
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

    router = Router()

    def _games_kb(room=None):
        url = BASE_URL + "/oyin" + (f"?room={room}" if room else "")
        text = "🎮 Xonaga kirish" if room else "🎮 O'yinlarni ochish"
        return InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=text, web_app=WebAppInfo(url=url))
        ]])

    @router.message(CommandStart(deep_link=True, magic=F.args.regexp(r"^play_\d{5}$")))
    async def start_with_room(m: Message, command: CommandObject):
        code = command.args.split("_", 1)[1]
        await m.answer(f"🎮 Do'stingiz sizni o'yinga chaqiryapti!\nXona kodi: <b>{code}</b>",
                       reply_markup=_games_kb(code), parse_mode="HTML")

    @router.message(Command("oyin"))
    async def cmd_oyin(m: Message):
        await m.answer("🎮 Durak, Bura, 108 va Shashka — bot bilan yoki do'stlaringiz bilan o'ynang!",
                       reply_markup=_games_kb())
except ImportError:          # aiogram'siz alohida sinash uchun
    router = None


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    application = web.Application()
    setup(application)
    web.run_app(application, port=int(os.getenv("PORT", "8080")))
