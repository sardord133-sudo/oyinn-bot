# 🎮 O'yinlar boti — alohida bot qilib ishga tushirish

O'yinlar (Durak, Bura, 108, Shashka) endi alohida bot bo'ladi: o'z tokeni, o'z GitHub repozitoriyasi va o'z Render servisi bilan.

## Fayllar (hammasi bitta papkada, ichki papka yo'q)
`bot.py`, `cards.py`, `shashka.py`, `cards_server.py`, `oyin.html`, `requirements.txt`, `render.yaml`

## 1. Yangi bot oching
1. **@BotFather** ga `/newbot` yozing.
2. Bot nomini yozing, masalan: `O'yinlar`.
3. Username yozing, oxiri `bot` bilan tugashi kerak, masalan: `uz_oyinlar_bot`.
4. BotFather bergan **tokenni** saqlab qo'ying. Uni hech kimga yubormang.

## 2. GitHub'da yangi repozitoriya
1. github.com saytida o'ng tepadagi **+** tugmasini bosing va **New repository** ni tanlang.
2. Nom bering, masalan `oyin_bot`, keyin **Create repository** ni bosing.
3. **uploading an existing file** havolasini bosing va 7 ta faylning hammasini yuklang.
   Yuklashdan oldin Yuklamalar (Downloads) papkasidagi eski nusxalarni o'chiring, aks holda fayllar `(1)` qo'shimchasi bilan saqlanib qoladi.
4. **Commit changes** tugmasini bosing.

## 3. Render'da yangi servis
1. render.com saytida **New → Web Service** ni tanlang va `oyin_bot` repozitoriyasini ulang.
2. Sozlamalar:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python bot.py`
   - **Instance type:** Free
3. **Environment Variables** bo'limiga quyidagilarni qo'shing:
   - `BOT_TOKEN` — yangi botning tokeni
   - `PYTHON_VERSION` — `3.12.7`
   - `BASE_URL` — hozircha bo'sh qoldiring
4. **Deploy** tugmasini bosing. Render `https://oyin-bot-xxxx.onrender.com` ko'rinishidagi manzil beradi.
5. **Environment** bo'limiga qaytib, `BASE_URL` ga shu manzilni yozing. Oxirida `/` belgisi bo'lmasin.
   Keyin **Save, rebuild, and deploy** ni bosing.

## 4. Tekshirish
- Yangi botga `/start` deb yozing va **🎮 O'ynash** tugmasini bosing.
- Chap pastdagi menyu tugmasi ham o'yinlarni ochadi.
- Ulashish havolalari (`t.me/<bot>?start=play_12345`) botning username'ini o'zi aniqlaydi, uni qo'lda yozish shart emas.

## Bilish kerak
- Bepul tarifda server faol bo'lmasa "uxlab" qoladi. Shunda birinchi ochilish 50 soniyagacha cho'zilishi mumkin.
- Xonalar server xotirasida saqlanadi. Server qayta ishga tushsa, davom etayotgan o'yinlar o'chadi.
