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
USERS = """CREATE TABLE IF NOT EXISTS oyin_users(
    user_id BIGINT PRIMARY KEY, name TEXT, username TEXT,
    first_seen BIGINT, last_seen BIGINT)"""
GAMES_PG = """CREATE TABLE IF NOT EXISTS oyin_games(
    id BIGSERIAL PRIMARY KEY, game TEXT, humans INTEGER, bots INTEGER, ts BIGINT)"""
GAMES_LITE = """CREATE TABLE IF NOT EXISTS oyin_games(
    id INTEGER PRIMARY KEY AUTOINCREMENT, game TEXT, humans INTEGER, bots INTEGER, ts BIGINT)"""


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
                await con.execute(USERS)
                await con.execute(GAMES_PG)
            log.info("Reyting: PostgreSQL ulandi")
            return
        except Exception as e:  # noqa: BLE001 — baza ishlamasa ham bot ishlayversin
            _pool = None
            log.error("Reyting: DATABASE_URL ga ulanib bo'lmadi (%s: %s) — vaqtincha SQLite ishlatiladi",
                      type(e).__name__, e)
    if True:
        _sqlite = sqlite3.connect(SQLITE_PATH, check_same_thread=False)
        _sqlite.execute(SCHEMA)
        _sqlite.execute(USERS)
        _sqlite.execute(GAMES_LITE)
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


# =================================================================== admin statistikasi
_seen = {}      # user_id -> oxirgi yozilgan vaqt (bazaga har safar yozmaslik uchun)


async def touch_user(user_id, name="", username=""):
    """Foydalanuvchi botga /start bosdi yoki o'yinni ochdi."""
    if not user_id:
        return
    now = int(time.time())
    if now - _seen.get(user_id, 0) < 600:
        return
    _seen[user_id] = now
    if len(_seen) > 20000:
        _seen.clear()
    try:
        await _exec(
            "INSERT INTO oyin_users(user_id, name, username, first_seen, last_seen) VALUES($1,$2,$3,$4,$4) "
            "ON CONFLICT (user_id) DO UPDATE SET name = $2, username = $3, last_seen = $4",
            "INSERT INTO oyin_users(user_id, name, username, first_seen, last_seen) VALUES(?,?,?,?,?) "
            "ON CONFLICT (user_id) DO UPDATE SET name = excluded.name, username = excluded.username, "
            "last_seen = excluded.last_seen",
            (int(user_id), (name or "")[:40], (username or "")[:40], now) if _pool else
            (int(user_id), (name or "")[:40], (username or "")[:40], now, now))
    except Exception:  # noqa: BLE001
        log.exception("foydalanuvchini yozib bo'lmadi")


async def log_game(game, humans, bots):
    try:
        await _exec("INSERT INTO oyin_games(game, humans, bots, ts) VALUES($1,$2,$3,$4)",
                    "INSERT INTO oyin_games(game, humans, bots, ts) VALUES(?,?,?,?)",
                    (game, int(humans), int(bots), int(time.time())))
    except Exception:  # noqa: BLE001
        log.exception("o'yinni yozib bo'lmadi")


async def _one(sql, args=()):
    for i in range(len(args)):
        sql = sql.replace("{%d}" % i, "$%d" % (i + 1) if _pool else "?")
    rows = await _fetch(sql, sql, args)
    return rows[0] if rows else {}


async def admin_summary():
    now = int(time.time())
    day, week, month = now - 86400, now - 7 * 86400, now - 30 * 86400
    out = {"db": "PostgreSQL" if _pool else "SQLite (vaqtinchalik)"}
    try:
        r = await _one("SELECT COUNT(*) AS c FROM oyin_users")
        out["users"] = int(r.get("c") or 0)
        for key, t in (("new_day", day), ("new_week", week)):
            r = await _one("SELECT COUNT(*) AS c FROM oyin_users WHERE first_seen >= {0}", (t,))
            out[key] = int(r.get("c") or 0)
        for key, t in (("act_day", day), ("act_week", week), ("act_month", month)):
            r = await _one("SELECT COUNT(*) AS c FROM oyin_users WHERE last_seen >= {0}", (t,))
            out[key] = int(r.get("c") or 0)
        r = await _one("SELECT COUNT(*) AS c FROM oyin_games")
        out["games"] = int(r.get("c") or 0)
        r = await _one("SELECT COUNT(*) AS c FROM oyin_games WHERE ts >= {0}", (day,))
        out["games_day"] = int(r.get("c") or 0)
        r = await _one("SELECT COUNT(*) AS c FROM oyin_games WHERE humans >= 2")
        out["games_friends"] = int(r.get("c") or 0)
        rows = await _fetch("SELECT game, COUNT(*) AS c FROM oyin_games GROUP BY game",
                            "SELECT game, COUNT(*) AS c FROM oyin_games GROUP BY game", ())
        out["by_game"] = {x["game"]: int(x["c"]) for x in rows}
        out["top"] = await top("all", 5)
    except Exception:  # noqa: BLE001
        log.exception("statistikani o'qib bo'lmadi")
        out["error"] = True
    return out


async def all_user_ids():
    """Xabar tarqatish uchun: botga kirgan barcha foydalanuvchilar."""
    try:
        q = "SELECT user_id FROM oyin_users UNION SELECT DISTINCT user_id FROM oyin_stats"  # o'ynaganlar ham
        rows = await _fetch(q, q, ())
        return [int(r["user_id"]) for r in rows]
    except Exception:  # noqa: BLE001
        log.exception("foydalanuvchilar ro'yxatini o'qib bo'lmadi")
        return []


async def forget_user(user_id):
    """Botni bloklagan foydalanuvchi — ro'yxatdan chiqariladi."""
    try:
        await _exec("DELETE FROM oyin_users WHERE user_id = $1", "DELETE FROM oyin_users WHERE user_id = ?",
                    (int(user_id),))
    except Exception:  # noqa: BLE001
        log.exception("foydalanuvchini o'chirib bo'lmadi")
