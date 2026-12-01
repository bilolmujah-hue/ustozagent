# Sinf nazorat

IT darsida ustozga yordamchi: o'quvchilar notebook ekranini jonli ko'rish, notebookni bloklash/ochish,
taqiqlangan ilova (YouTube, o'yinlar, ijtimoiy tarmoqlar…) ochilsa Telegramdan xabar olish.

- Tizim **faqat dars vaqtida** ishlaydi: "Dars boshlash" bosilganda yoqiladi, "Dars tugatish" (yoki 90 daqiqa) bilan
  to'liq o'chadi va hamma notebook ochiladi.
- Dars vaqtida o'quvchi ekranida doim **🔴 "Dars nazorati yoqilgan"** belgisi turadi.
- Ekran rasmlari **hech qachon diskka yoki bazaga yozilmaydi** — faqat xotirada, faqat ulangan ustozga uzatiladi.

## Qanday ishlaydi
```
O'quvchi notebooklari (SinfNazorat.exe) ──WSS──▶ Server (Railway: FastAPI + Telegram bot) ◀──WSS── Ustoz paneli (Telegram Web App)
```
| Qism | Papka | Nima qiladi |
|---|---|---|
| Agent | `agent/` | Ekran (mss), bloklash oynasi, ilova nazorati, watchdog, o'z-o'zini o'rnatish |
| Server | `server/` | WebSocket hub, REST, SQLite, Telegram bot, `/download` |
| Panel | `panel/` | Grid, katta ko'rinish, blokla/och, kutilayotganlar, sozlamalar, lenta |

Batafsil: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), to'liq topshiriq: [docs/SPEC.md](docs/SPEC.md).

---

## O'rnatish (qadam-baqadam)

### 1. Telegram bot yaratish
1. Telegramda **@BotFather** → `/newbot` → bot nomi (masalan "Sinf nazorat") → username (`..._bot` bilan tugaydi).
2. BotFather bergan **token**ni saqlang (`123456789:AA…`). Uni hech kimga bermang va kodga yozmang.
3. Panel tugmasi: bot birinchi `/start` da **Panel** menyu tugmasini o'zi o'rnatadi. Qo'lda qilish kerak bo'lsa:
   BotFather → `/mybots` → bot → **Bot Settings → Menu Button** → URL: `https://<server>/panel/`.

### 2. Telegram ID ni bilish
**@userinfobot** ga istalgan xabar yuboring — `Id: 123456789` qaytaradi. Bu raqam `TEACHER_IDS` ga yoziladi.
Bot faqat shu ID larga javob beradi, begonalarga umuman javob bermaydi.

### 3. GitHub
Kod private repoda: `bilolmujah-hue/ustozagent`. Kerakli sozlamalar (repo → **Settings → Secrets and variables → Actions**):
- `AGENT_SERVER_URL` = server manzili (masalan `https://ustozagent-production.up.railway.app`) — `.exe` ichiga yoziladi.

### 4. Railway (server)
To'liq yo'riqnoma: **[docs/RAILWAY.md](docs/RAILWAY.md)**. Qisqasi:
1. railway.com → **New Project → Deploy from GitHub repo** → `ustozagent` (`Dockerfile` va `railway.json` dan o'zi build qiladi).
2. **Volume** yarating, mount path **`/data`** (majburiy — aks holda har deployda baza o'chadi).
3. **Settings → Networking → Generate Domain** (port 8080).
4. **Variables**:

| O'zgaruvchi | Misol | Izoh |
|---|---|---|
| `BOT_TOKEN` | `123456789:AA…` | 1-qadamdan |
| `TEACHER_IDS` | `123456789,987654321` | 2-qadamdan, vergul bilan |
| `PUBLIC_URL` | `https://ustozagent-production.up.railway.app` | 3-qadamdagi domen |
| `GITHUB_TOKEN` | `github_pat_…` | O'quvchilar yuklab olishi uchun ([RAILWAY.md](docs/RAILWAY.md) §5) |
| `ENROLL_CODE` | *(bo'sh)* | Ixtiyoriy: bo'sh — har notebookni ustoz qabul qiladi |
| `DATABASE_PATH` | `/data/sinf.db` | Standart |
| `LESSON_MAX_MINUTES` | `90` | Dars avtomatik tugashi |
| `TZ`, `LOG_LEVEL` | `Asia/Tashkent`, `INFO` | |

5. Tekshirish: `https://<server>/health` → `{"ok":true}`; botga `/start` → **📺 Panelni ochish**.

### 5. Agent `.exe` (GitHub Releases)
`v*` tag push qilinganda GitHub Actions `.exe` ni yig'ib Releases ga qo'yadi:
```bat
git tag v1.1.0
git push origin v1.1.0
```
Natija: `SinfNazorat.exe`, `SinfNazorat-windows-1.1.0.zip` (admin o'rnatuvchi bilan), `SHA256SUMS.txt`.
Server `/download` 10 daqiqa ichida yangi versiyani o'zi oladi.

### 6. Notebooklarga o'rnatish
To'liq: **[docs/WINDOWS_INSTALL.md](docs/WINDOWS_INSTALL.md)**.

**A. O'quvchi o'zi (admin shart emas):** botda `/havola` → QR + matnni guruhga forward qiling. O'quvchi:
1) havolani ochib yuklab oladi, 2) ishga tushiradi (SmartScreen: **More info → Run anyway**),
3) ismini yozadi. Sizga **📥 Ism ulanmoqchi** keladi → **✅ Qabul**.

**B. Administrator:** Releases dan zip → `install.bat` (admin) → ism yozish → qabul.

### 7. Yangi ustoz qo'shish
1. Yangi ustoz @userinfobot dan ID sini biladi.
2. Railway → Variables → `TEACHER_IDS` ga vergul bilan qo'shing (masalan `111,222`) → server o'zi qayta ishga tushadi.
3. Yangi ustoz botga `/start` yuboradi — panel tugmasi chiqadi. Alertlar hamma ustozga keladi.

---

## Kundalik foydalanish

| Harakat | Panel | Bot |
|---|---|---|
| Darsni boshlash / tugatish | ▶ Dars boshlash / ⏹ Dars tugatish | `/dars_boshla`, `/dars_tugat` |
| Holat | Tepadagi online/offline/bloklangan | `/holat` |
| Bitta notebookni bloklash / ochish | Kartadagi 🔒 Blokla / 🔓 Och | `/blokla ism`, `/och ism` (qisman ism yetadi) |
| Hammasini | 🔒 Hammasini blokla / 🔓 Hammasini och | `/hammasini_blokla`, `/hammasini_och` |
| Ekranni katta ko'rish | Kartani bosing | — |
| O'quvchi qo'shish | ➕ → QR, havola, matn | `/havola` |
| Yangi notebookni qabul qilish | 📥 Kutilayotganlar → ✅ / ❌ | Xabardagi ✅ Qabul / ❌ Rad |
| Taqiqlangan ilovalar | ⚙️ → Ilovalar (blocklist / whitelist) | — |
| Ismni o'zgartirish, qurilmani o'chirish | ⚙️ → O'quvchilar | — |

**Alertlar:** "⚠️ Aliyev Vali: YouTube ochdi (10:42)" + [🔒 Blokla] [E'tibor bermaslik]. Bir xil alert 60 soniyada
bir marta; 1 daqiqada 5 tadan ko'p bo'lsa bitta xabarga yig'iladi. Dars vaqtida agent 30 soniyadan ko'p uzilsa:
"⚠️ Ism: agent o'chdi / aloqa uzildi". Panelda oxirgi 50 voqea (🔔).

**Standart blocklist:** youtube, roblox, minecraft, steam, epic games, tiktok, instagram, telegram, discord, facebook,
vk, twitch, netflix, `.io` o'yinlari. Whitelist rejimida faqat ro'yxatdagilar (va tizim oynalari) ruxsat.

**Xavfsizlik choralari:** dars `LESSON_MAX_MINUTES` dan keyin o'zi tugaydi (ustozga xabar boradi); agent server bilan
aloqa 10 daqiqadan ko'p uzilsa o'zini ochadi; server qayta ishga tushsa dars va bloklashlar tiklanadi.

---

## Dasturchi uchun

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q             :: testlar
.venv\Scripts\python tools\e2e_check.py        :: server + 5 soxta agent + soxta ustoz
tools\run_local.bat                            :: lokal: server + 5 soxta agent, panel http://127.0.0.1:8000/panel/
tools\build_exe.bat [SERVER_URL] [VERSION]     :: .exe → build\dist\SinfNazorat.exe
```
Lokal panel Telegramsiz ochiladi (`DEV_TEACHER_BYPASS=1`, faqat localhost; productionda majburan o'chiq).
Qo'lda tekshiruvlar (Windows): `tools\test_lock_windows.py --auto`, `tools\test_apps_windows.py`,
`tools\test_watchdog.py [--exe …]`, `tools\test_selfinstall_exe.py <exe>`.
CI: `.github/workflows/tests.yml` (har push: pytest + e2e, Linux va Windows), `release.yml` (`v*` tag → Releases).

## Hujjatlar
- [docs/RAILWAY.md](docs/RAILWAY.md) — server deploy, Volume, env, `GITHUB_TOKEN`
- [docs/WINDOWS_INSTALL.md](docs/WINDOWS_INSTALL.md) — notebooklarga o'rnatish (o'quvchi o'zi / admin)
- [docs/LIMITATIONS.md](docs/LIMITATIONS.md) — cheklovlar va takomillashtirish takliflari
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — protokol, ma'lumotlar modeli, ichki tuzilish
- Mac agent — keyingi bosqich (9), hozircha faqat Windows.
