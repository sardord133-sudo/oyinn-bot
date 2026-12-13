"""Talaba AI — Telegram bot + Mini App serveri (admin panel, majburiy obuna, statistika).

Ishga tushirish:  python app.py
Sozlamalar Render'ning Environment bo'limida (QOLLANMA.md ga qarang).
"""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import time
from pathlib import Path
from urllib.parse import parse_qsl

_env = Path(__file__).with_name(".env")
if _env.exists():
    for _line in _env.read_text(encoding="utf-8").splitlines():
        if "=" in _line and not _line.strip().startswith("#"):
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

from aiohttp import web  # noqa: E402
from aiogram import Bot, Dispatcher, F, Router  # noqa: E402
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter  # noqa: E402
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter  # noqa: E402
from aiogram.fsm.context import FSMContext  # noqa: E402
from aiogram.fsm.state import State, StatesGroup  # noqa: E402
from aiogram.types import (  # noqa: E402
    BotCommand, BotCommandScopeChat, BufferedInputFile, CallbackQuery, InlineKeyboardButton,
    InlineKeyboardMarkup, MenuButtonWebApp, Message, WebAppInfo,
)
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application  # noqa: E402

import ai  # noqa: E402
import db  # noqa: E402
import files  # noqa: E402

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
BASE_URL = os.getenv("BASE_URL", "").strip().rstrip("/")
MODE = os.getenv("MODE", "webhook")
PORT = int(os.getenv("PORT", "8080"))
APP_NAME = os.getenv("APP_NAME", "Talaba AI")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "7989726085").replace(" ", "").split(",") if x}
WEBHOOK_SECRET = hashlib.sha256(("wh" + BOT_TOKEN).encode()).hexdigest()[:32]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("talaba")

if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN kiritilmagan.")

bot = Bot(BOT_TOKEN)
dp = Dispatcher()
admin = Router()
admin.message.filter(F.from_user.id.in_(ADMIN_IDS))
admin.callback_query.filter(F.from_user.id.in_(ADMIN_IDS))
users = Router()
dp.include_routers(admin, users)

TOOL_NAMES = {
    "mustaqil": "📝 Mustaqil ish", "referat": "📚 Referat / kurs ishi", "slayd": "📊 Slayd",
    "masala": "🧮 Masala yechish", "malumot": "🔎 Ma'lumot", "konspekt": "📒 Konspekt",
    "test": "✅ Test", "tarjima": "🌐 Tarjima",
}


def tg_user(u) -> dict:
    return {"id": u.id, "first_name": u.first_name, "last_name": u.last_name, "username": u.username}


def open_button() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🎓 Ilovani ochish", web_app=WebAppInfo(url=BASE_URL + "/"))
    ]])


# ---------------------------------------------------------- majburiy obuna

_sub_cache: dict[int, float] = {}


async def required_channel() -> str:
    return (await db.get_setting("channel", "")).strip()


async def is_subscribed(uid: int) -> bool:
    channel = await required_channel()
    if not channel or uid in ADMIN_IDS:
        return True
    if _sub_cache.get(uid, 0) > time.time():
        return True
    try:
        m = await bot.get_chat_member(channel, uid)
        ok = m.status in ("member", "administrator", "creator") or (
            m.status == "restricted" and getattr(m, "is_member", False))
    except Exception as e:  # bot kanalda admin bo'lmasa — botni to'xtatib qo'ymaslik uchun o'tkazib yuboramiz
        log.warning("Obunani tekshirib bo'lmadi (%s): %s", channel, e)
        return True
    if ok:
        _sub_cache[uid] = time.time() + 300
    return ok


def channel_link(channel: str) -> str:
    return "https://t.me/" + channel.lstrip("@")


async def subscribe_prompt(target: Message):
    channel = await required_channel()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Kanalga o'tish", url=channel_link(channel))],
        [InlineKeyboardButton(text="✅ A'zo bo'ldim", callback_data="check_sub")],
    ])
    await target.answer(
        f"Botdan foydalanish uchun avval kanalimizga a'zo bo'ling 👇\n\n{channel}\n\n"
        "A'zo bo'lgach, «✅ A'zo bo'ldim» tugmasini bosing.", reply_markup=kb)


# -------------------------------------------------------------- admin

class Broadcast(StatesGroup):
    waiting = State()


ADMIN_HELP = (
    "🛠 <b>Admin panel</b>\n\n"
    "/stat — statistika\n"
    "/xabar — hammaga xabar yuborish\n"
    "/kanal @username — majburiy obuna kanalini qo'yish\n"
    "/kanal off — majburiy obunani o'chirish\n"
    "/limit 20 — hamma uchun kunlik limit\n"
    "/premium ID 100 — foydalanuvchiga shaxsiy limit\n"
    "/premium ID 0 — shaxsiy limitni olib tashlash\n"
    "/user ID — foydalanuvchi haqida\n\n"
    "Statistikani Mini App'dagi «Profil» bo'limida ham ko'rasiz."
)


@admin.message(Command("admin"))
async def a_help(m: Message):
    await m.answer(ADMIN_HELP, parse_mode="HTML")


@admin.message(Command("stat"))
async def a_stat(m: Message):
    s = await db.stats()
    tools = "\n".join(f"  {TOOL_NAMES.get(t['tool'], t['tool'])}: {t['n']}" for t in s["tools_week"]) or "  —"
    channel = await required_channel() or "o'chirilgan"
    warn = "" if s["persistent"] else "\n\n⚠️ DATABASE_URL ulanmagan — server qayta ishga tushsa statistika o'chadi."
    await m.answer(
        "📊 <b>Statistika</b>\n\n"
        f"👥 Jami foydalanuvchi: <b>{s['users']}</b>\n"
        f"🆕 Bugun qo'shilgan: <b>{s['new_today']}</b>\n"
        f"🟢 Bugun faol: <b>{s['active_today']}</b>\n"
        f"📅 7 kunda faol: <b>{s['active_week']}</b>\n"
        f"🚫 Botni bloklagan: <b>{s['blocked']}</b>\n"
        f"⭐ Premium: <b>{s['premium']}</b>\n\n"
        f"⚡ Bugungi so'rovlar: <b>{s['req_today']}</b>\n"
        f"∑ Jami so'rovlar: <b>{s['req_total']}</b>\n\n"
        f"🔥 7 kunda bo'limlar:\n{tools}\n\n"
        f"📢 Majburiy kanal: {channel}\n"
        f"🎯 Kunlik limit: {await db.default_limit()}" + warn,
        parse_mode="HTML")


@admin.message(Command("kanal"))
async def a_channel(m: Message, command: CommandObject):
    arg = (command.args or "").strip()
    if not arg:
        await m.answer(f"Hozirgi kanal: {await required_channel() or 'yo‘q'}\n\n"
                       "Qo'yish: /kanal @username\nO'chirish: /kanal off")
        return
    if arg.lower() in ("off", "yoq", "o'chir"):
        await db.set_setting("channel", "")
        await m.answer("✅ Majburiy obuna o'chirildi.")
        return
    channel = arg if arg.startswith("@") else "@" + arg.split("/")[-1]
    try:
        me = await bot.me()
        member = await bot.get_chat_member(channel, me.id)
        if member.status != "administrator":
            raise ValueError
    except Exception:
        await m.answer(f"⚠️ {channel} kanalini tekshirib bo'lmadi.\n\n"
                       "Botni kanalga <b>admin</b> qilib qo'shing, keyin qayta urinib ko'ring.", parse_mode="HTML")
        return
    await db.set_setting("channel", channel)
    _sub_cache.clear()
    await m.answer(f"✅ Majburiy obuna yoqildi: {channel}")


@admin.message(Command("limit"))
async def a_limit(m: Message, command: CommandObject):
    try:
        n = int((command.args or "").strip())
        assert 1 <= n <= 10000
    except Exception:
        await m.answer(f"Hozirgi kunlik limit: {await db.default_limit()}\nO'zgartirish: /limit 30")
        return
    await db.set_setting("default_limit", str(n))
    await m.answer(f"✅ Hamma uchun kunlik limit: {n}")


@admin.message(Command("premium"))
async def a_premium(m: Message, command: CommandObject):
    try:
        uid_s, n_s = (command.args or "").split()
        uid, n = int(uid_s), int(n_s)
        assert 0 <= n <= 100000
    except Exception:
        await m.answer("Foydalanish: /premium ID LIMIT\nMasalan: /premium 123456789 100\n"
                       "Olib tashlash: /premium 123456789 0")
        return
    if not await db.set_user_limit(uid, n or None):
        await m.answer("Bu ID li foydalanuvchi topilmadi. U avval botga /start yozishi kerak.")
        return
    if n:
        await m.answer(f"⭐ {uid} ga kunlik {n} ta so'rov berildi.")
        try:
            await bot.send_message(uid, f"🎉 Sizga Premium berildi! Endi kuniga {n} ta so'rov yuborishingiz mumkin.")
        except Exception:
            pass
    else:
        await m.answer(f"✅ {uid} ning shaxsiy limiti olib tashlandi.")


@admin.message(Command("user"))
async def a_user(m: Message, command: CommandObject):
    try:
        uid = int((command.args or "").strip())
    except ValueError:
        await m.answer("Foydalanish: /user ID")
        return
    u = await db.user_info(uid)
    if not u:
        await m.answer("Topilmadi.")
        return
    fmt = lambda t: time.strftime("%d.%m.%Y %H:%M", time.gmtime(int(t) + db.TZ_OFFSET * 3600))  # noqa: E731
    await m.answer(
        f"👤 {u['name']} {('@' + u['username']) if u['username'] else ''}\n"
        f"ID: {uid}\nQo'shilgan: {fmt(u['created'])}\nOxirgi faollik: {fmt(u['last_seen'])}\n"
        f"Limit: {await db.user_limit(uid)} (bugun {await db.used_today(uid)} ta ishlatgan)\n"
        f"Holat: {'🚫 bloklagan' if u['blocked'] else '✅ faol'}")


@admin.message(Command("xabar"))
async def a_broadcast_start(m: Message, state: FSMContext):
    await state.set_state(Broadcast.waiting)
    await m.answer("📨 Hammaga yuboriladigan xabarni yuboring (matn, rasm, video — istalgan).\n\nBekor qilish: /bekor")


@admin.message(Command("bekor"))
async def a_cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Bekor qilindi.")


@admin.message(StateFilter(Broadcast.waiting))
async def a_broadcast_preview(m: Message, state: FSMContext):
    await state.update_data(chat_id=m.chat.id, message_id=m.message_id)
    count = len(await db.active_user_ids())
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=f"✅ Yuborish ({count} kishi)", callback_data="bc_yes"),
        InlineKeyboardButton(text="❌ Bekor", callback_data="bc_no"),
    ]])
    await m.answer("Yuqoridagi xabar hammaga yuborilsinmi?", reply_markup=kb)


@admin.callback_query(F.data == "bc_no")
async def a_broadcast_no(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.message.edit_text("Bekor qilindi.")


@admin.callback_query(F.data == "bc_yes")
async def a_broadcast_yes(c: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    if not data:
        await c.answer("Xabar topilmadi", show_alert=True)
        return
    await c.message.edit_text("⏳ Yuborilmoqda... Tugagach xabar beraman.")
    asyncio.create_task(run_broadcast(c.from_user.id, data["chat_id"], data["message_id"]))


async def run_broadcast(admin_id: int, from_chat: int, message_id: int):
    ok = fail = 0
    for uid in await db.active_user_ids():
        for _ in range(2):
            try:
                await bot.copy_message(uid, from_chat, message_id)
                ok += 1
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after + 1)
            except TelegramForbiddenError:
                await db.set_blocked(uid)
                fail += 1
                break
            except Exception:
                fail += 1
                break
        await asyncio.sleep(0.05)
    await bot.send_message(admin_id, f"✅ Yuborish tugadi.\n\nYetib bordi: {ok}\nYetmadi: {fail}")


# --------------------------------------------------------- foydalanuvchi

@users.message(CommandStart())
async def cmd_start(m: Message):
    await db.touch_user(tg_user(m.from_user))
    if not await is_subscribed(m.from_user.id):
        await subscribe_prompt(m)
        return
    await m.answer(
        f"Assalomu alaykum, {m.from_user.first_name}! 👋\n\n"
        f"Men <b>{APP_NAME}</b> — talabalar uchun aqlli yordamchiman:\n\n"
        "📝 Mustaqil ish · 📚 Referat va kurs ishi\n"
        "📊 Slayd (PowerPoint) · 🧮 Masala yechish\n"
        "🔎 Ma'lumot topish · 📒 Konspekt\n"
        "✅ Test sinovi · 🌐 Tarjima\n\n"
        "Boshlash uchun pastdagi tugmani bosing 👇",
        reply_markup=open_button(), parse_mode="HTML")
    if m.from_user.id in ADMIN_IDS:
        await m.answer("Siz adminsiz. Buyruqlar: /admin")


@users.callback_query(F.data == "check_sub")
async def cb_check_sub(c: CallbackQuery):
    _sub_cache.pop(c.from_user.id, None)
    if await is_subscribed(c.from_user.id):
        await c.message.edit_text("✅ Rahmat! Endi botdan to'liq foydalanishingiz mumkin.", reply_markup=open_button())
    else:
        await c.answer("Siz hali kanalga a'zo bo'lmadingiz", show_alert=True)


@users.message(Command("yordam"))
async def cmd_help(m: Message):
    await m.answer(
        "ℹ️ <b>Qanday foydalaniladi?</b>\n\n"
        "1. «Ilovani ochish» tugmasini bosing.\n"
        "2. Kerakli bo'limni tanlang va mavzuni yozing.\n"
        "3. Word yoki PowerPoint fayl shu chatga keladi.\n\n"
        f"Kuniga {await db.user_limit(m.from_user.id)} ta so'rov.\n"
        "⚠️ AI ba'zan xato qiladi — muhim ma'lumotlarni tekshiring.",
        reply_markup=open_button(), parse_mode="HTML")


@users.message()
async def any_message(m: Message):
    if m.from_user:
        await db.touch_user(tg_user(m.from_user))
    await m.answer("Barcha imkoniyatlar ilova ichida 👇", reply_markup=open_button())


async def on_startup(bot: Bot):
    await db.init()
    await bot.set_my_commands([
        BotCommand(command="start", description="Botni ishga tushirish"),
        BotCommand(command="yordam", description="Yordam"),
    ])
    for aid in ADMIN_IDS:
        try:
            await bot.set_my_commands([
                BotCommand(command="admin", description="Admin panel"),
                BotCommand(command="stat", description="Statistika"),
                BotCommand(command="xabar", description="Hammaga xabar"),
                BotCommand(command="start", description="Boshlash"),
            ], scope=BotCommandScopeChat(chat_id=aid))
        except Exception:
            pass
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="Ochish", web_app=WebAppInfo(url=BASE_URL + "/")))
    if MODE == "webhook":
        await bot.set_webhook(BASE_URL + "/webhook", secret_token=WEBHOOK_SECRET)
        log.info("Webhook o'rnatildi: %s/webhook", BASE_URL)


dp.startup.register(on_startup)


# ------------------------------------------------------------- xavfsizlik

def verify_init_data(init_data: str) -> dict | None:
    try:
        pairs = dict(parse_qsl(init_data, strict_parsing=True))
    except ValueError:
        return None
    received = pairs.pop("hash", None)
    if not received:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        return None
    if time.time() - int(pairs.get("auth_date", "0")) > 86400:
        return None
    try:
        return json.loads(pairs.get("user", "{}")) or None
    except json.JSONDecodeError:
        return None


def err(msg: str, status: int = 400, **extra):
    return web.json_response({"error": msg, **extra}, status=status)


async def read_request(request: web.Request):
    try:
        data = await request.json()
    except Exception:
        return {}, None
    return data, verify_init_data(data.get("initData", ""))


async def sub_error():
    channel = await required_channel()
    return err("Botdan foydalanish uchun kanalga a'zo bo'ling.", 403,
               code="subscribe", channel=channel, link=channel_link(channel))


# ------------------------------------------------------------------- API

async def api_me(request: web.Request):
    data, user = await read_request(request)
    if not user:
        return err("Ilovani Telegram ichidan oching.", 401)
    uid = user["id"]
    await db.touch_user(user)
    limit, used, base = await db.user_limit(uid), await db.used_today(uid), await db.default_limit()
    channel = await required_channel()
    res = {
        "app_name": APP_NAME, "limit": limit, "used": used, "left": max(0, limit - used),
        "premium": limit > base, "is_admin": uid in ADMIN_IDS,
        "subscribed": await is_subscribed(uid), "channel": channel,
        "link": channel_link(channel) if channel else "",
    }
    if uid in ADMIN_IDS:
        res["stats"] = await db.stats()
        res["default_limit"] = base
    return web.json_response(res)


async def api_generate(request: web.Request):
    data, user = await read_request(request)
    if not user:
        return err("Ilovani Telegram ichidan oching.", 401)
    uid = user["id"]
    if not await is_subscribed(uid):
        return await sub_error()
    limit = await db.user_limit(uid)
    if await db.used_today(uid) >= limit:
        return err(f"Bugungi limit ({limit} ta) tugadi. Ertaga yana keling! 🙂", 429)
    tool = data.get("tool", "")
    try:
        result = await ai.run_tool(tool, data.get("params") or {})
    except ai.ToolError as e:
        return err(str(e))
    except Exception:
        log.exception("AI xatosi")
        return err("AI bilan bog'lanib bo'lmadi. Birozdan keyin qayta urinib ko'ring.", 502)
    await db.log_request(uid, tool)
    result["left"] = max(0, limit - await db.used_today(uid))
    return web.json_response(result)


async def api_file(request: web.Request):
    data, user = await read_request(request)
    if not user:
        return err("Ilovani Telegram ichidan oching.", 401)
    kind = data.get("kind")
    try:
        if kind == "docx":
            text = str(data.get("text", ""))[:150000]
            mavzu = str(data.get("mavzu", "Mustaqil ish"))[:300]
            title = str(data.get("doc_title") or "MUSTAQIL ISH")[:40]
            info = {k: str(v)[:150] for k, v in (data.get("info") or {}).items()}
            content = await asyncio.to_thread(files.build_docx, text, mavzu, info, title)
            name = files.safe_filename(mavzu, "docx")
            caption = f"📝 {title.capitalize()} tayyor!\n\nWord'da ochib, kerak bo'lsa tahrirlang."
        elif kind == "pptx":
            deck = data.get("deck") or {}
            content = await asyncio.to_thread(files.build_pptx, deck, data.get("theme", "kok"))
            name = files.safe_filename(deck.get("title", "Taqdimot"), "pptx")
            caption = "📊 Taqdimotingiz tayyor!\n\nPowerPoint yoki Google Slides'da oching."
        else:
            return err("Noma'lum fayl turi.")
        await bot.send_document(user["id"], BufferedInputFile(content, filename=name),
                                caption=caption + f"\n\n🤖 @{(await bot.me()).username}")
    except Exception:
        log.exception("Fayl yuborishda xato")
        return err("Faylni yuborib bo'lmadi. Botga /start yozib, qayta urinib ko'ring.", 500)
    return web.json_response({"ok": True})


def find_index() -> Path:
    for p in (Path(__file__).with_name("index.html"), Path(__file__).with_name("webapp") / "index.html"):
        if p.exists():
            return p
    raise FileNotFoundError("index.html topilmadi")


async def index(request: web.Request):
    return web.FileResponse(find_index(), headers={"Cache-Control": "no-cache"})


async def health(request: web.Request):
    return web.Response(text="ok")


def make_app() -> web.Application:
    app = web.Application(client_max_size=12 * 1024 * 1024)
    app.router.add_get("/", index)
    app.router.add_get("/health", health)
    app.router.add_post("/api/me", api_me)
    app.router.add_post("/api/generate", api_generate)
    app.router.add_post("/api/file", api_file)
    return app


async def run_polling():
    app = make_app()
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    log.info("Mini App: http://localhost:%s", PORT)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


def main():
    if not BASE_URL.startswith("https://"):
        log.warning("BASE_URL https:// bilan boshlanishi kerak.")
    if MODE == "polling":
        asyncio.run(run_polling())
        return
    app = make_app()
    SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=WEBHOOK_SECRET).register(app, path="/webhook")
    setup_application(app, dp, bot=bot)
    web.run_app(app, host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    main()
