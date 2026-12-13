"""O'yinlar boti — Durak, Bura, 108, Shashka (Telegram bot + Mini App).

Ishga tushirish:  python bot.py
Sozlamalar Render'ning Environment bo'limida:
    BOT_TOKEN — BotFather bergan token
    BASE_URL  — Render bergan manzil, masalan https://oyin-bot.onrender.com
"""
import hashlib
import logging
import os
from pathlib import Path

# .env faylini o'qish (kompyuterda sinash uchun, bo'lmasa shart emas)
_env = Path(__file__).with_name(".env")
if _env.exists():
    for _line in _env.read_text(encoding="utf-8").splitlines():
        if "=" in _line and not _line.strip().startswith("#"):
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

from aiohttp import web  # noqa: E402
from aiogram import Bot, Dispatcher, Router  # noqa: E402
from aiogram.filters import CommandStart  # noqa: E402
from aiogram.types import (  # noqa: E402
    BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp, Message, WebAppInfo,
)
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application  # noqa: E402

import cards_server  # noqa: E402

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
BASE_URL = (os.getenv("BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
MODE = os.getenv("MODE", "webhook")                # webhook yoki polling
PORT = int(os.getenv("PORT", "8080"))
WEBHOOK_SECRET = hashlib.sha256(("wh" + BOT_TOKEN).encode()).hexdigest()[:32]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("oyin_bot")

if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN kiritilmagan. Render → Environment bo'limiga qo'shing.")
if not BASE_URL.startswith("https://"):
    log.warning("BASE_URL https:// bilan boshlanishi kerak (Render bergan manzil).")
cards_server.BASE_URL = BASE_URL

bot = Bot(BOT_TOKEN)
dp = Dispatcher()
main = Router()
# o'yin routeri birinchi: do'st yuborgan "play_12345" havolasini u ushlaydi
dp.include_routers(cards_server.router, main)

GAME_URL = BASE_URL + "/oyin"


def open_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🎮 O'ynash", web_app=WebAppInfo(url=GAME_URL))
    ]])


@main.message(CommandStart())
async def cmd_start(m: Message):
    name = m.from_user.first_name if m.from_user else "do'stim"
    await m.answer(
        f"Salom, {name}! 👋\n\n"
        "🎮 Bu yerda do'stlaringiz bilan yoki bot bilan o'ynashingiz mumkin:\n\n"
        "🃏 <b>Durak</b> — 2–4 kishi\n"
        "🔥 <b>Bura</b> — 31 ochkogacha, 2–4 kishi\n"
        "💯 <b>108</b> — 2–4 kishi\n"
        "⚫ <b>Shashka</b> — rus shashkasi, 2 kishi\n\n"
        "Pastdagi tugmani bosing 👇",
        reply_markup=open_kb(), parse_mode="HTML")


async def on_startup(bot: Bot):
    me = await bot.get_me()
    cards_server.BOT_USERNAME = me.username or ""          # ulashish havolalari uchun
    await bot.set_my_commands([
        BotCommand(command="start", description="Boshlash"),
        BotCommand(command="oyin", description="🎮 O'yinlar"),
    ])
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="🎮 O'ynash", web_app=WebAppInfo(url=GAME_URL)))
    if MODE == "webhook":
        await bot.set_webhook(BASE_URL + "/webhook", secret_token=WEBHOOK_SECRET,
                              drop_pending_updates=True)
        log.info("Webhook o'rnatildi: %s/webhook", BASE_URL)
    log.info("Bot tayyor: @%s  |  O'yinlar: %s", me.username, GAME_URL)


dp.startup.register(on_startup)


async def root(request):
    raise web.HTTPFound("/oyin")


async def health(request):
    return web.Response(text="ok")


def make_app():
    app = web.Application()
    app.router.add_get("/", root)
    app.router.add_get("/health", health)
    cards_server.setup(app)
    return app


async def run_polling():
    app = make_app()
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    log.info("O'yinlar sahifasi: http://localhost:%s/oyin", PORT)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


def run():
    if MODE == "polling":
        import asyncio
        asyncio.run(run_polling())
        return
    app = make_app()
    SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=WEBHOOK_SECRET).register(app, path="/webhook")
    setup_application(app, dp, bot=bot)
    web.run_app(app, host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    run()
