"""Reyting: o'yinchilar natijalarini saqlash.

DATABASE_URL berilgan bo'lsa — PostgreSQL (masalan, Neon). Natijalar doimiy saqlanadi.
Berilmagan bo'lsa — SQLite fayl. Render'ning bepul serverida u qayta ishga tushganda o'chib ketadi.

Ochko: odam bilan o'yinda g'alaba +3, bot bilan g'alaba +1, durang +1.
"""
import asyncio
import logging
import os
import sqlite3
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

log = logging.getLogger("oyin.stats")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SQLITE_PATH = os.getenv("SQLITE_PATH", "reyting.db")
GAME_KEYS = ("durak", "bura", "108", "shashka", "pogon", "domino")

_pool = None
_sqlite = None
_lock = asyncio.Lock()

SCHEMA = """CREATE TABLE IF NOT EXISTS oyin_stats(
    user_id BIGINT, game TEXT, name TEXT,
    games INTEGER DEFAULT 0, wins INTEGER DEFAULT 0, draws INTEGER DEFAULT 0, losses INTEGER DEFAULT 0,
    points INTEGER DEFAULT 0, updated BIGINT,
    PRIMARY KEY (user_id, game))"""


def _clean_pg_url(url):
    # Neon ba'zan "psql 'postgresql://...'" ko'rinishida beradi — faqat manzilni ajratib olamiz
    url = url.strip()
    if url.lower().startswith("psql"):
        url = url[4:].strip()
    url = url.strip("'\" ")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    parts = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(parts.query) if k != "channel_binding"]
    return urlunsplit(parts._replace(query=urlencode(q)))


async def init():
    global _pool, _sqlite
    if DATABASE_URL:
        try:
            import asyncpg
            _pool = await asyncio.wait_for(
                asyncpg.create_pool(_clean_pg_url(DATABASE_URL), min_size=1, max_size=3), timeout=20)
            async with _pool.acquire() as con:
                await con.execute(SCHEMA)
            log.info("Reyting: PostgreSQL ulandi")
            return
        except Exception as e:  # noqa: BLE001 — baza ishlamasa ham bot ishlayversin
            _pool = None
            log.error("Reyting: DATABASE_URL ga ulanib bo'lmadi (%s: %s) — vaqtincha SQLite ishlatiladi",
                      type(e).__name__, e)
    if True:
        _sqlite = sqlite3.connect(SQLITE_PATH, check_same_thread=False)
        _sqlite.execute(SCHEMA)
        _sqlite.commit()
        log.warning("Reyting: DATABASE_URL yo'q — SQLite (server qayta yonganda reyting o'chadi)")


async def _exec(sql_pg, sql_lite, args):
    if _pool:
        async with _pool.acquire() as con:
            await con.execute(sql_pg, *args)
    elif _sqlite:
        async with _lock:
            _sqlite.execute(sql_lite, args)
            _sqlite.commit()


async def _fetch(sql_pg, sql_lite, args):
    if _pool:
        async with _pool.acquire() as con:
            return [dict(r) for r in await con.fetch(sql_pg, *args)]
    if _sqlite:
        async with _lock:
            cur = _sqlite.execute(sql_lite, args)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
    return []


async def record(user_id, name, game, result, vs_human):
    """result: 'win' | 'lose' | 'draw'"""
    if game not in GAME_KEYS or result not in ("win", "lose", "draw"):
        return
    w, d, l = int(result == "win"), int(result == "draw"), int(result == "lose")
    p = (3 if vs_human else 1) if w else (1 if d else 0)
    now = int(time.time())
    up = ("games = oyin_stats.games + 1, wins = oyin_stats.wins + {w}, draws = oyin_stats.draws + {d}, "
          "losses = oyin_stats.losses + {l}, points = oyin_stats.points + {p}, name = {nm}, updated = {t}")
    try:
        await _exec(
            "INSERT INTO oyin_stats(user_id, game, name, games, wins, draws, losses, points, updated) "
            "VALUES($1,$2,$3,1,$4,$5,$6,$7,$8) ON CONFLICT (user_id, game) DO UPDATE SET "
            + up.format(w="$4", d="$5", l="$6", p="$7", nm="$3", t="$8"),
            "INSERT INTO oyin_stats(user_id, game, name, games, wins, draws, losses, points, updated) "
            "VALUES(?,?,?,1,?,?,?,?,?) ON CONFLICT (user_id, game) DO UPDATE SET "
            + up.format(w="excluded.wins", d="excluded.draws", l="excluded.losses",
                        p="excluded.points", nm="excluded.name", t="excluded.updated"),
            (int(user_id), game, name, w, d, l, p, now))
    except Exception:  # noqa: BLE001
        log.exception("reytingga yozib bo'lmadi")


def _where(game):
    return ("WHERE game = $1", "WHERE game = ?", (game,)) if game in GAME_KEYS else ("", "", ())


async def top(game="all", limit=50):
    wpg, wl, args = _where(game)
    sel = ("SELECT user_id, MAX(name) AS name, SUM(points) AS points, SUM(wins) AS wins, "
           "SUM(games) AS games FROM oyin_stats {w} GROUP BY user_id "
           "ORDER BY points DESC, wins DESC, games ASC LIMIT {lim}")
    try:
        rows = await _fetch(sel.format(w=wpg, lim=int(limit)), sel.format(w=wl, lim=int(limit)), args)
    except Exception:  # noqa: BLE001
        log.exception("reytingni o'qib bo'lmadi")
        return []
    return [{"id": int(r["user_id"]), "name": r["name"] or "O'yinchi", "points": int(r["points"] or 0),
             "wins": int(r["wins"] or 0), "games": int(r["games"] or 0)} for r in rows]


async def me(user_id, game="all"):
    wpg, wl, args = _where(game)
    base = ("SELECT user_id, SUM(points) AS points, SUM(wins) AS wins, SUM(games) AS games "
            "FROM oyin_stats {w} GROUP BY user_id")
    try:
        rows = await _fetch(base.format(w=wpg), base.format(w=wl), args)
    except Exception:  # noqa: BLE001
        log.exception("reytingni o'qib bo'lmadi")
        rows = []
    rows.sort(key=lambda r: (-(r["points"] or 0), -(r["wins"] or 0), r["games"] or 0))
    for i, r in enumerate(rows):
        if int(r["user_id"]) == int(user_id):
            return {"rank": i + 1, "points": int(r["points"] or 0), "wins": int(r["wins"] or 0),
                    "games": int(r["games"] or 0), "total": len(rows)}
    return {"rank": None, "points": 0, "wins": 0, "games": 0, "total": len(rows)}


async def profile(user_id):
    """Foydalanuvchining har bir o'yin bo'yicha natijalari."""
    sql = "SELECT game, games, wins, draws, losses, points FROM oyin_stats WHERE user_id = {p}"
    try:
        rows = await _fetch(sql.format(p="$1"), sql.format(p="?"), (int(user_id),))
    except Exception:  # noqa: BLE001
        log.exception("profilni o'qib bo'lmadi")
        rows = []
    by = {r["game"]: r for r in rows}
    out = []
    for g in GAME_KEYS:
        r = by.get(g) or {}
        out.append({"game": g, "games": int(r.get("games") or 0), "wins": int(r.get("wins") or 0),
                    "draws": int(r.get("draws") or 0), "losses": int(r.get("losses") or 0),
                    "points": int(r.get("points") or 0)})
    return out
