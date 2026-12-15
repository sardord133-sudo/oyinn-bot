"""O'yinlar boti — Durak, Bura, 108, Shashka (Telegram bot + Mini App).

Ishga tushirish:  python bot.py
Sozlamalar Render'ning Environment bo'limida:
    BOT_TOKEN — BotFather bergan token
    BASE_URL  — Render bergan manzil, masalan https://oyin-bot.onrender.com
"""
import asyncio
import hashlib
import html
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
from aiogram import Bot, Dispatcher, F, Router  # noqa: E402
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter  # noqa: E402
from aiogram.filters import Command, CommandStart  # noqa: E402
from aiogram.types import (  # noqa: E402
    BotCommand, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp, Message,
    WebAppInfo,
)
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application  # noqa: E402

import cards_server  # noqa: E402
import stats  # noqa: E402

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
BASE_URL = (os.getenv("BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
MODE = os.getenv("MODE", "webhook")                # webhook yoki polling
PORT = int(os.getenv("PORT", "8080"))
# Statistikani faqat admin ko'radi: Telegram username yoki ADMIN_IDS (vergul bilan raqamlar)
ADMIN_USERNAMES = {u.strip().lstrip("@").lower() for u in os.getenv("ADMIN_USERNAMES", "sardor_swr").split(",") if u.strip()}
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}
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
    # bitta qatorda yonma-yon: [🎮 O'ynash] [👥 Guruh] [📢 Kanal]
    row = [InlineKeyboardButton(text="🎮 O'ynash", web_app=WebAppInfo(url=GAME_URL))]
    if cards_server.COMMUNITY["group"]:
        row.append(InlineKeyboardButton(text="👥 Guruh", url="https://t.me/" + cards_server.COMMUNITY["group"]))
    if cards_server.COMMUNITY["channel"]:
        row.append(InlineKeyboardButton(text="📢 Kanal", url="https://t.me/" + cards_server.COMMUNITY["channel"]))
    return InlineKeyboardMarkup(inline_keyboard=[row])


@main.message(CommandStart())
async def cmd_start(m: Message):
    name = m.from_user.first_name if m.from_user else "do'stim"
    if m.from_user:
        await stats.touch_user(m.from_user.id, m.from_user.first_name or "", m.from_user.username or "")
    await m.answer(
        f"Salom, {name}! 👋\n\n"
        "🎮 Bu yerda do'stlaringiz bilan yoki bot bilan o'ynashingiz mumkin:\n\n"
        "🔥 <b>Bura</b> — 2–4 kishi\n"
        "🃏 <b>Durak</b> — 2–4 kishi\n"
        "🏁 <b>Pogon</b> — 2–4 kishi\n"
        "💯 <b>108</b> — 2–4 kishi\n"
        "🁣 <b>Domino</b> — 2–4 kishi\n"
        "⚫ <b>Shashka</b> — 2 kishi\n\n"
        "Pastdagi tugmani bosing 👇",
        reply_markup=open_kb(), parse_mode="HTML")


def is_admin(u):
    return bool(u) and (u.id in ADMIN_IDS or (u.username or "").lower() in ADMIN_USERNAMES)


GAME_NAMES = {"bura": "🔥 Bura", "durak": "🃏 Durak", "pogon": "🏁 Pogon", "108": "💯 108",
              "domino": "🁣 Domino", "shashka": "⚫ Shashka"}


@main.message(Command("stats", "stat", "statistika"))
async def cmd_stats(m: Message):
    if not is_admin(m.from_user):
        return          # oddiy foydalanuvchiga hech narsa ko'rsatilmaydi
    s = await stats.admin_summary()
    lv = cards_server.live()
    if s.get("error"):
        await m.answer("⚠️ Statistikani o'qib bo'lmadi — Render loglarini qarang.")
        return
    lines = [
        "📊 <b>Bot statistikasi</b>", "",
        "🟢 <b>Hozir</b>",
        f"• O'yin sahifasini ochib turganlar: <b>{lv['online']}</b>",
        f"• Ketayotgan o'yinlar: <b>{lv['playing']}</b> (do'stlar bilan: {lv['friends']})",
        f"• Faol xonalar: <b>{lv['rooms']}</b>", "",
        "👥 <b>Foydalanuvchilar</b>",
        f"• Jami: <b>{s['users']}</b>",
        f"• Yangi: bugun <b>{s['new_day']}</b> · 7 kunda <b>{s['new_week']}</b>",
        f"• Faol: bugun <b>{s['act_day']}</b> · 7 kunda <b>{s['act_week']}</b> · 30 kunda <b>{s['act_month']}</b>", "",
        "🎮 <b>O'yinlar</b>",
        f"• Jami tugagan: <b>{s['games']}</b> (bugun: {s['games_day']})",
        f"• Do'stlar bilan: <b>{s['games_friends']}</b> · bot bilan: <b>{s['games'] - s['games_friends']}</b>",
    ]
    for k, v in sorted(s["by_game"].items(), key=lambda x: -x[1]):
        lines.append(f"   {GAME_NAMES.get(k, k)}: {v}")
    if s["top"]:
        lines += ["", "🏆 <b>Top-5</b>"]
        for i, r in enumerate(s["top"], 1):
            lines.append(f"{i}. {html.escape(r['name'])} — {r['points']} ochko ({r['wins']}/{r['games']})")
    lines += ["", f"<i>Baza: {s['db']}</i>"]
    await m.answer("\n".join(lines), parse_mode="HTML")


# =================================================================== hammaga xabar (faqat admin)
_pending = {}          # admin_id -> (chat_id, message_id) — yuboriladigan xabar
_sending = {"on": False}

HELP_XABAR = ("📣 <b>Hammaga xabar yuborish</b>\n\n"
              "1-usul: <code>/xabar Salom! Yangi o'yin qo'shildi</code>\n"
              "2-usul: istalgan xabarni (rasm, video, matn) botga yuboring, "
              "so'ng o'sha xabarga <b>javob (reply)</b> qilib <code>/xabar</code> deb yozing.\n\n"
              "Yuborishdan oldin bot so'raydi — tasdiqlasangizgina ketadi.")


@main.message(Command("xabar", "reklama", "broadcast"))
async def cmd_xabar(m: Message):
    if not is_admin(m.from_user):
        return
    text = (m.text or "").split(maxsplit=1)
    if m.reply_to_message:
        src = (m.chat.id, m.reply_to_message.message_id)
    elif len(text) > 1:
        sent = await m.answer(text[1])            # ko'rinishi shunday bo'ladi
        src = (m.chat.id, sent.message_id)
    else:
        await m.answer(HELP_XABAR, parse_mode="HTML")
        return
    if _sending["on"]:
        await m.answer("⏳ Oldingi xabar hali tarqatilyapti, tugashini kuting.")
        return
    users = await stats.all_user_ids()
    _pending[m.from_user.id] = src
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=f"✅ Yuborish ({len(users)} kishi)", callback_data="bc:go"),
        InlineKeyboardButton(text="❌ Bekor", callback_data="bc:no"),
    ]])
    await m.answer(f"Yuqoridagi xabar <b>{len(users)}</b> ta foydalanuvchiga yuboriladi. Tasdiqlaysizmi?",
                   reply_markup=kb, parse_mode="HTML", reply_to_message_id=src[1])


@main.callback_query(F.data.startswith("bc:"))
async def cb_xabar(c: CallbackQuery):
    if not is_admin(c.from_user):
        await c.answer()
        return
    src = _pending.pop(c.from_user.id, None)
    if c.data == "bc:no" or not src:
        await c.message.edit_text("❌ Bekor qilindi.")
        await c.answer()
        return
    if _sending["on"]:
        await c.answer("Oldingi xabar hali tarqatilyapti", show_alert=True)
        return
    await c.answer("Yuborilmoqda…")
    status = await c.message.edit_text("📤 Yuborilmoqda… 0%")
    asyncio.create_task(_broadcast(src, status))


async def _broadcast(src, status):
    _sending["on"] = True
    ok = blocked = failed = 0
    try:
        users = await stats.all_user_ids()
        total = len(users) or 1
        for i, uid in enumerate(users, 1):
            for _try in range(2):
                try:
                    await bot.copy_message(chat_id=uid, from_chat_id=src[0], message_id=src[1])
                    ok += 1
                    break
                except TelegramRetryAfter as e:          # Telegram "sekinroq" desa — kutamiz
                    await asyncio.sleep(e.retry_after + 1)
                except TelegramForbiddenError:           # botni bloklagan
                    blocked += 1
                    await stats.forget_user(uid)
                    break
                except Exception:  # noqa: BLE001
                    failed += 1
                    break
            await asyncio.sleep(0.05)                    # sekundiga ~20 ta — Telegram limiti ichida
            if i % 50 == 0:
                try:
                    await status.edit_text(f"📤 Yuborilmoqda… {i * 100 // total}% ({i}/{len(users)})")
                except Exception:  # noqa: BLE001
                    pass
    finally:
        _sending["on"] = False
    try:
        await status.edit_text(f"✅ Tayyor!\n\nYetkazildi: <b>{ok}</b>\nBotni bloklagan: <b>{blocked}</b>\n"
                               f"Boshqa xato: <b>{failed}</b>", parse_mode="HTML")
    except Exception:  # noqa: BLE001
        pass


async def on_startup(bot: Bot):
    me = await bot.get_me()
    cards_server.BOT_USERNAME = me.username or ""          # ulashish havolalari uchun
    cards_server.BOT = bot                                  # o'yinchilarning profil rasmlari uchun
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
