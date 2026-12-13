"""O'yinlar serveri (Durak, Bura, 108, Shashka) — bot.py ichidan ulanadi.

Manzillar:
    /oyin        — o'yinlar sahifasi (Mini App)
    /oyin/ws     — real vaqtdagi aloqa (WebSocket)

Alohida sinab ko'rish:  python cards_server.py   → http://localhost:8080/oyin
"""
import asyncio
import json
import logging
import os
import random
import string
import time
from pathlib import Path

from aiohttp import WSMsgType, web

import cards
from cards import GameError
from shashka import Shashka

log = logging.getLogger("oyin")
_HERE = Path(__file__).parent
PAGE = next((p for p in (_HERE / "oyin.html", _HERE / "webapp" / "oyin.html") if p.exists()),
            _HERE / "oyin.html")
BASE_URL = os.getenv("BASE_URL", "").strip().rstrip("/")
BOT_DELAY = 0.9          # bot har yurishdan oldin shuncha soniya "o'ylaydi"
ROOM_TTL = 30 * 60       # hech kim ulanmagan xona 30 daqiqadan keyin o'chadi

GAMES = dict(cards.GAMES, shashka=Shashka)
rooms = {}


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
        self.game = GAMES[self.kind]([p["name"] for p in self.seats])

    def online(self):
        return any(p["ws"] is not None and not p["ws"].closed for p in self.seats)

    async def send(self, p, data):
        ws = p.get("ws")
        if ws is not None and not ws.closed:
            try:
                await ws.send_json(data)
            except Exception:  # noqa: BLE001
                pass

    async def broadcast(self):
        bots = any(p["bot"] for p in self.seats)
        for seat, p in enumerate(self.seats):
            if not p["bot"]:
                await self.send(p, {"t": "state", "code": self.code, "kind": self.kind,
                                    "bots": bots, "state": self.game.view(seat)})

    async def lobby(self):
        for i, p in enumerate(self.seats):
            await self.send(p, {"t": "waiting", "code": self.code, "game": self.kind, "size": self.size,
                                "names": [x["name"] for x in self.seats], "host": i == 0})

    async def notify_others(self, me, text):
        for p in self.seats:
            if p is not me:
                await self.send(p, {"t": "info", "msg": text})


async def _run_bots(room):
    g = room.game
    while True:
        await asyncio.sleep(BOT_DELAY)
        if room.game is not g or g.finished:
            return
        async with room.lock:
            moved = False
            for seat, p in enumerate(room.seats):
                if not p["bot"]:
                    continue
                a = g.bot_action(seat)
                if a is None:
                    continue
                try:
                    g.act(seat, a)
                    moved = True
                    break
                except GameError as e:
                    log.warning("bot xatosi: %s %s", e, a)
            if not moved:
                # faqat botlar qolgan 108 raundi tugasa — keyingisini o'zi boshlaydi
                if getattr(g, "phase", "") == "round_end" and not g.finished and not room.online():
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
    await room.broadcast()
    _kick_bots(room)


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=25)
    await ws.prepare(request)
    room, me = None, None

    async for msg in ws:
        if msg.type != WSMsgType.TEXT:
            continue
        try:
            data = json.loads(msg.data)
        except ValueError:
            continue
        t = data.get("t")
        pid = str(data.get("pid") or "")[:64]
        name = str(data.get("name") or "").strip()[:20] or "O'yinchi"
        if room:
            room.touched = time.time()
        try:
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
                rooms[room.code] = room
                me = {"pid": pid, "name": name, "ws": ws, "bot": False}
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
                    me = {"pid": pid, "name": name, "ws": ws, "bot": False}
                    r.seats.append(me)
                    room = r
                    await r.notify_others(me, f"{name} qo'shildi")
                room.touched = time.time()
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
                async with room.lock:
                    room.game.act(seat, data.get("action") or {})
                await room.broadcast()
                _kick_bots(room)

            elif t == "rematch":
                if room and room.game and room.game.finished:
                    await _begin(room)

            elif t == "leave":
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
        if room.game and not room.game.finished:
            await room.notify_others(me, f"{me['name']} uzildi, kutyapmiz…")
    return ws


BOT_USERNAME = os.getenv("BOT_USERNAME", "").strip().lstrip("@")   # bot ishga tushganda o'zi aniqlanadi


async def page(request):
    html = PAGE.read_text(encoding="utf-8")
    if BOT_USERNAME:
        html = html.replace('const BOT_USERNAME = "talababot_ai";', f'const BOT_USERNAME = "{BOT_USERNAME}";')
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


def setup(app):
    app.router.add_get("/oyin", page)
    app.router.add_get("/oyin/", page)
    app.router.add_get("/oyin/ws", ws_handler)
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
