# "Sinf nazorat" — Claude Code uchun to'liq topshiriq

Sen tajribali full-stack dasturchisan. Vazifang: "Sinf nazorat" loyihasini 0 dan 100% gacha, to'liq ishlaydigan holda yozish. Kod, fayllar, testlar, README, GitHub Actions va Railway deploy sozlamalarini o'zing yarat. Har bosqichdan keyin o'zing tekshir, xatolarni o'zing tuzat. Men faqat ishga tushiraman, tokenlarni kiritaman va real notebookda sinab ko'raman.

---

## 0. KONTEKST

- GitHub repo: `bilolmujah-hue/ustozagent` (private). Remote: `https://github.com/bilolmujah-hue/ustozagent.git`, branch `main`.
- Server: Railway (Hobby plan), GitHub repodan avtomatik deploy.
- Men Windows kompyuterda ishlayman. Agentning Windowsga xos qismlari (pywin32, bloklash oynasi) real Windowsda sinaladi. Sen ular uchun ham kod, ham `tools/` ichida qo'lda test qilish skriptlarini yoz.
- Vaqt zonasi: `Asia/Tashkent`. Interfeys va xabarlar o'zbek tilida (lotin yozuvi).

## 1. ISH TARTIBI (Claude Code uchun qat'iy qoidalar)

1. Birinchi ish: shu topshiriqni `docs/SPEC.md` ga to'liq saqla va qisqa `CLAUDE.md` yarat (loyiha tuzilmasi, buyruqlar: test, lokal ishga tushirish, kod uslubi, "ekran rasmlarini hech qachon diskka yozma" qoidasi). Keyingi sessiyalarda har doim avval shu ikki faylni o'qi.
2. Kod yozishdan oldin umumiy reja tuz (fayllar ro'yxati, WebSocket protokoli, ma'lumotlar modeli) va uni `docs/ARCHITECTURE.md` ga yoz.
3. Bosqichlarni (6-bo'lim) tartib bilan bajar. Har bosqich oxirida:
   - `pytest` ishga tushir, hammasi o'tishi shart;
   - lokal simulyatsiya bilan tekshir (`tools/simulate_agents.py`);
   - `git commit` qil (xabar: `stage N: ...`) va push qil;
   - 3–6 qatorlik hisobot yoz: nima qilindi, qanday tekshirildi, men nima qilishim kerak (bo'lsa), keyingi qadam.
4. Faqat menga bog'liq narsa kerak bo'lganda to'xta: BotFather tokeni, Railway URL, Telegram ID, real notebookda test. Qolgan hamma joyda oqilona qaror qabul qil va sababini bir qatorda yoz.
5. 5-bosqichdan keyin to'xta va mendan bitta real Windows notebookda sinovni so'ra (ekran ko'rinishi, bloklash, ochish). Natijani olmaguncha 6-bosqichga o'tma.
6. Hech qachon tokenni, `.env` ni yoki haqiqiy kalitlarni commit qilma. Har commitdan oldin `git status` ni tekshir.

## 2. LOYIHA MAQSADI

Maktabda IT darsi elektron doskada o'tadi, o'quvchilar esa notebookda boshqa narsa bilan band bo'lib qolishadi. Ustozga yordamchi tizim kerak:

- Ustoz dars vaqtida barcha o'quvchilarning notebook ekranini jonli ko'radi.
- Ustoz istalgan notebookni bloklaydi (ekranda "Notebook bloklandi" yozuvi chiqadi) va qayta ochadi.
- O'quvchi dars vaqtida taqiqlangan narsani (o'yin, YouTube, ijtimoiy tarmoq va h.k.) ochsa, ustozga Telegramdan xabar keladi.
- Tizim FAQAT dars vaqtida ishlaydi: "Dars boshlandi" bosilganda yoqiladi, "Dars tugadi" bosilganda to'liq o'chadi.

Qurilmalar: 20 ta Windows notebook (birinchi navbatda), 2 ta Mac (keyingi bosqich).

## 3. ARXITEKTURA

```
agent/      # o'quvchi notebookidagi dastur (Windows, keyin macOS)
server/     # FastAPI + WebSocket + aiogram bot (Railway)
panel/      # ustoz uchun Telegram Web App (HTML/CSS/JS, frameworksiz)
tools/      # simulyator, qo'lda test skriptlari
tests/      # pytest
docs/       # SPEC, ARCHITECTURE, o'rnatish yo'riqnomalari
.github/workflows/  # .exe build + release
```

Texnologiyalar:
- **Server:** Python 3.11+, FastAPI, uvicorn, websockets, aiogram 3, SQLite (`aiosqlite`).
- **Agent (Windows):** Python, `mss`, `Pillow`, `websockets`, `pywin32`, `psutil`, `tkinter`. PyInstaller bilan bitta `.exe`.
- **Panel:** oddiy HTML + CSS + JS, `telegram-web-app.js`. Telefon va kompyuterda chiroyli, qorong'i/yorug' Telegram mavzusiga mos.

Biror texnologiyani almashtirish kerak bo'lsa, sababini yoz.

## 4. ANIQ TEXNIK QARORLAR (shu bo'yicha qil)

### 4.1 Server
- **Bitta instance.** Jonli holat (online, bloklangan, dars holati, kim kimni ko'ryapti) xotirada. Doimiy ma'lumot (qurilmalar, ismlar, token xeshlari, blocklist/whitelist, oxirgi alertlar) SQLite da. SQLite yo'li `DATABASE_PATH` env dan olinadi (Railway Volume `/data` ga ulanadi). README da Railway Volume yaratishni yoz.
- Panel FastAPI orqali `/panel` manzilida static sifatida beriladi. Bot Web App tugmasi `PUBLIC_URL + /panel` ga ochiladi.
- Bot **polling** rejimida, FastAPI `lifespan` ichida bitta jarayonda ishlaydi (webhook shart emas).
- Endpointlar: `/ws/agent`, `/ws/teacher`, `/health`, `/panel`, kerakli REST (`/api/...`).

### 4.2 Agent ro'yxatdan o'tishi (token boshqaruvi)
- Env da bitta `ENROLL_CODE` bor. Agent birinchi ishga tushganda kichik oyna ochadi: o'quvchi ismi/familiyasi yoki notebook raqami + ro'yxatdan o'tish kodi.
- Server kodni tekshiradi, yangi `device_id` va qurilmaga xos tasodifiy `agent_token` beradi. Agent ularni `config.json` ga saqlaydi. Serverda faqat token xeshi saqlanadi.
- Ustoz panelda qurilmani o'chirishi (revoke) yoki ismini tahrirlashi mumkin.
- Server manzili `.exe` ichiga build vaqtida beriladi (GitHub secret `AGENT_SERVER_URL`). `config.json` dagi qiymat uni almashtirishi mumkin.

### 4.3 WebSocket protokoli
- Boshqaruv xabarlari JSON: `{"type": "...", ...}`. Barcha turlarni `docs/ARCHITECTURE.md` da jadval qilib yoz.
- Ekran kadrlari **binary** xabar sifatida yuboriladi (kichik header + JPEG baytlari), base64 ishlatilmaydi.
- Server har bir agentga rejim yuboradi: `idle` (faqat heartbeat), `thumb` (har 2–3 s, ~320px kenglik, JPEG sifat 40–50), `big` (har 0.5–1 s, ~1024px kenglik). *(v2.1: thumb 480px q60, big 1920px q80 4:4:4 — `docs/SCREEN_QUALITY.md`)*
  - Hech bir ustoz panelni ochmagan bo'lsa → hamma agent `idle`.
  - Panel ochiq bo'lsa → hamma `thumb`.
  - Ustoz bitta o'quvchini ochsa → o'sha agent `big`, qolganlari `thumb`.
  - Dars bo'lmasa → agent hech narsa yubormaydi, faqat dars boshlanishini kutadi.
- O'zgarishni aniqlash: kadrni kichraytirib xesh qil. Oldingisi bilan bir xil bo'lsa yuborma (har 30 soniyada bir marta majburiy yangilash mumkin).
- Server kadrni faqat shu paytda ulangan ustozlarga uzatadi. Diskka va bazaga hech qachon yozmaydi. Xotirada faqat har qurilmaning oxirgi thumbnaili saqlanadi, dars tugaganda o'chiriladi.
- Heartbeat har 10 soniyada. 30 soniya javob bo'lmasa qurilma offline hisoblanadi.

### 4.4 Autentifikatsiya va xavfsizlik
- Ustoz: Telegram WebApp `initData` ni HMAC-SHA256 bilan Telegram hujjatidagi algoritm bo'yicha tekshir, `auth_date` 24 soatdan eski bo'lmasin, `user.id` `TEACHER_IDS` ichida bo'lishi shart.
- Agent: `device_id` + `agent_token` (xesh bilan solishtirish, `hmac.compare_digest`).
- Rate limiting: har ulanish uchun xabar chastotasi va kadr hajmi chegarasi (masalan, maksimal 300 KB). Noto'g'ri tokenlar ko'paysa IP vaqtincha bloklanadi.
- Faqat HTTPS/WSS (Railway TLS beradi). Barcha kalitlar faqat env da.
- Dars tashqarisida agentdan kelgan kadr yoki alert qabul qilinmaydi.
- **Xavfsizlik chorasi:** ustoz "Dars tugadi" ni bosishni unutsa, dars `LESSON_MAX_MINUTES` (standart 90) dan keyin avtomatik tugaydi va ustozga Telegramdan xabar boradi. Dars tugaganda hamma qurilma avtomatik ochiladi (unlock).

### 4.5 Bloklash (Windows)
- `tkinter` oyna: barcha monitorlarni qoplaydi, `overrideredirect`, `topmost`, fokusni qaytarib oladi. Yozuv: "Notebook bloklandi. Ustoz ruxsat bergunicha kuting."
- Bloklangan paytda pywin32 orqali low-level keyboard hook qo'y: Win, Alt+Tab, Alt+F4, Alt+Esc, Ctrl+Esc bloklansin.
- Ctrl+Alt+Del ni oddiy dastur bloklay olmaydi. Buni cheklovlar ro'yxatiga yoz.
- Agent qayta ishga tushsa va server qurilma bloklangan desa, darhol qayta bloklaydi.

### 4.6 Ilova nazorati
- Har 2 soniyada faol oyna sarlavhasi va jarayon nomini tekshiradi (`win32gui` + `psutil`). Fondagi jarayonlarni ham sekinroq tekshiradi (har 10 soniyada).
- Blocklist rejimi: ro'yxatdagi so'zlardan biri sarlavhada yoki jarayon nomida (kichik-katta harfga qaramay) bo'lsa alert. Brauzerdagi YouTube sarlavha orqali aniqlanadi.
- Whitelist rejimi: ruxsat etilgan ilovalardan boshqasi faol bo'lsa alert. Tizim jarayonlari (explorer, agentning o'zi va h.k.) doim ruxsat etilgan.
- Bir xil alert 60 soniya ichida qayta yuborilmaydi (dedupe agentda ham, serverda ham).
- Standart blocklist: youtube, roblox, minecraft, steam, epic games, tiktok, instagram, telegram, discord, facebook, vk, twitch, netflix, `.io` o'yinlari.

### 4.7 Ko'rinadigan belgi va barqarorlik
- Dars vaqtida ekranning pastki o'ng burchagida kichik, doim tepada turadigan va yopib bo'lmaydigan belgi: "🔴 Dars nazorati yoqilgan". Bu majburiy.
- Qayta ulanish: uzilsa har 5 soniyada urinadi.
- Autostart: Task Scheduler vazifasi ("har qanday foydalanuvchi tizimga kirganda", eng yuqori huquqlar shart emas). O'rnatuvchi skript (`install.bat` yoki PowerShell) administrator huquqi bilan dasturni `C:\Program Files\SinfNazorat\` ga qo'yadi.
- Watchdog: `.exe` ichida ikki jarayon (agent + kuzatuvchi). Biri o'chirilsa ikkinchisi uni qayta ishga tushiradi.
- Dars vaqtida qurilma 30 soniyadan ko'p offline bo'lsa, serverdan ustozga Telegram xabar: "⚠️ Aliyev Vali: agent o'chdi / aloqa uzildi (10:42)".

### 4.8 Telegram bot
- `/start` faqat `TEACHER_IDS` dagilarga javob beradi va panelni ochuvchi Web App tugmasini chiqaradi. Begonalarga umuman javob bermaydi.
- Komandalar: `/dars_boshla`, `/dars_tugat`, `/holat`, `/blokla <ism>`, `/och <ism>`, `/hammasini_blokla`, `/hammasini_och`. Ism qisman mos kelsa ham topadi. Bir nechta mos kelsa, inline tugmalar bilan tanlash taklif qilinadi.
- Alert xabari: "⚠️ Aliyev Vali: YouTube ochdi (10:42)" + inline tugmalar [🔒 Blokla] [E'tibor bermaslik].
- Bir xil turdagi alertlar ko'payib ketsa (masalan, 1 daqiqada 5 tadan ortiq), ularni bitta xabarga yig'.

### 4.9 Ustoz paneli
- Tepada: "Dars boshlash / Dars tugatish" tugmasi, online/offline soni, "Hammasini blokla / Hammasini och".
- Grid (22 tagacha karta): ism, online nuqtasi, thumbnail, Blokla/Och tugmasi, bloklangan bo'lsa qizil ramka va 🔒 belgisi.
- Karta bosilsa katta ko'rinish ochiladi (`big` rejim), ichida Blokla/Och tugmasi. Yopilganda agent `thumb` ga qaytadi.
- Sozlamalar: blocklist (qo'shish/o'chirish), whitelist rejimi va ro'yxati, o'quvchi ismlarini tahrirlash, qurilmani o'chirish.
- Ogohlantirishlar lentasi (oxirgi 50 ta voqea).
- Avtomatik qayta ulanish va "Ulanish uzildi..." ko'rsatkichi.
- Thumbnail uchun `URL.createObjectURL` ishlat va eski URL larni `revokeObjectURL` bilan tozala (xotira oqib ketmasin).

## 5. ENV O'ZGARUVCHILAR (`.env.example` da izoh bilan)

`BOT_TOKEN`, `TEACHER_IDS` (vergul bilan), `PUBLIC_URL`, `ENROLL_CODE`, `DATABASE_PATH=/data/sinf.db`, `LESSON_MAX_MINUTES=90`, `TZ=Asia/Tashkent`, `LOG_LEVEL=INFO`.
GitHub Actions secret: `AGENT_SERVER_URL`.

## 6. BOSQICHLAR

1. Tuzilma, `docs/SPEC.md`, `CLAUDE.md`, `docs/ARCHITECTURE.md`, README skeleti, `.env.example`, `.gitignore`, `requirements` fayllari (server va agent uchun alohida).
2. Server: WebSocket, holat, autentifikatsiya (initData HMAC, agent token, enroll), Telegram bot. Testlar.
3. Windows agent: enroll oynasi, ulanish, ekran olish, `idle/thumb/big` rejimlari, o'zgarishni aniqlash, ko'rinadigan belgi. `tools/simulate_agents.py` (3–5 soxta agent, sintetik rasm yuboradi).
4. Panel: grid, katta ko'rinish, dars boshlash/tugatish, qayta ulanish.
5. Bloklash/ochish: agent + panel + bot. → **To'xta, real notebookda test so'ra.**
6. Ilova nazorati, alertlar, blocklist/whitelist, offline alert, dedupe.
7. PyInstaller `.exe`, watchdog, autostart, `install.bat`/`uninstall.bat`, `docs/WINDOWS_INSTALL.md`. GitHub Actions (`windows-latest`): `v*` tag push qilinganda `.exe` yig'ib Releases ga qo'yadi.
8. Railway: `Dockerfile` (yoki `railway.json`), `/health` healthcheck, Volume, env ro'yxati, `docs/RAILWAY.md`.
9. Mac agent: `screencapture`/`mss`, pyobjc, LaunchAgent plist, Screen Recording va Accessibility ruxsatlari uchun aniq yo'riqnoma (`docs/MAC_INSTALL.md`).
10. Yakuniy test, xatolarni tuzatish, to'liq README, cheklovlar va takliflar ro'yxati.

## 7. TEST

- `tests/` (pytest + pytest-asyncio): initData HMAC (to'g'ri, buzilgan, eskirgan, begona ID), agent token/enroll, buyruqlar marshruti, lock holati (qayta ulanganda saqlanishi), dars tugaganda hammasi ochilishi va kadrlar to'xtashi, dars tashqarisida kadr rad etilishi, alert dedupe, rate limit.
- `tools/run_local.sh` va `tools/run_local.bat`: serverni + 5 ta soxta agentni bitta kompyuterda ishga tushiradi. Panelni lokal ochish uchun dev rejimda `DEV_TEACHER_BYPASS=1` (faqat localhostda ishlaydi, productionda majburan o'chiq).
- `tools/test_lock_windows.py`: bloklash oynasini 15 soniyaga ochib, o'zi yopiladigan qo'lda test.

## 8. NATIJA

- Ishlaydigan `agent/`, `server/`, `panel/`.
- O'zbek tilida qadam-baqadam README: BotFather da bot yaratish va Menu Button/Web App sozlash, o'z Telegram ID ni bilish (@userinfobot), GitHub ga yuklash, Railway da deploy (Volume bilan), env larni kiritish, `.exe` ni Releases dan olib notebooklarga o'rnatish, qurilmani ro'yxatdan o'tkazish, yangi ustoz qo'shish.
- `docs/LIMITATIONS.md`: ma'lum cheklovlar (Ctrl+Alt+Del, admin huquqli o'quvchi, antivirus false-positive, VPN/proksi va h.k.) va keyingi takomillashtirish takliflari.

## ISH USLUBI

- Savollarni ko'paytirma, oqilona qaror qabul qil va sababini qisqa yoz.
- Kod qisqa, tushunarli, izohli bo'lsin (izohlar o'zbekcha bo'lishi mumkin).
- Har bosqichdan keyin: nima qilindi, qanday tekshirildi, mendan nima kerak, keyingi qadam.
