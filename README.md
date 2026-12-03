# Sinf nazorat

IT darsida ustozga yordamchi: o'quvchilar notebook ekranini jonli ko'rish, notebookni bloklash/ochish,
taqiqlangan ilova (YouTube, o'yinlar, ijtimoiy tarmoqlar…) ochilsa Telegramdan xabar olish.

- Tizim **faqat dars vaqtida** ishlaydi: "Dars boshlash" bosilganda yoqiladi, "Dars tugatish" (yoki 90 daqiqa) bilan
  to'liq o'chadi va hamma notebook ochiladi.
- Shaffoflik: soat yonidagi **Sinf nazorat** belgisi dars vaqtida qizil (ustiga olib borilsa — "Dars nazorati
  yoqilgan — ustoz ekraningizni ko'rishi mumkin"), dars boshlanganda bildirishnoma chiqadi. Tray ishlamasa —
  ekran burchagida "Dars nazorati yoqilgan" belgisi.
- Ekran rasmlari **hech qachon diskka yoki bazaga yozilmaydi** — faqat xotirada, faqat ulangan ustozga uzatiladi.
- Panel ikki joyda: **Telegram ichida** (Web App) va **kompyuter brauzerida** (bir martalik havola → xavfsiz sessiya).
- **Ustoz ekranini ulashish:** kompyuter brauzeridan bir bosishda ekraningiz o'quvchilar notebookida to'liq ekranda.

| Qorong'i mavzu (1440px) | Yorug' mavzu, telefon (390px) |
|---|---|
| ![Panel](docs/screenshots/panel-1440-dark.png) | ![Telefon](docs/screenshots/panel-390-light.png) |

| Bloklash ekrani (o'quvchida) | Ro'yxatdan o'tish (faqat ism) |
|---|---|
| ![Bloklash](docs/screenshots/agent-lock.png) | ![Ism oynasi](docs/screenshots/agent-enroll.png) |

Barcha skrinshotlar (390/768/1440/2560 px, qorong'i/yorug'): [docs/screenshots/](docs/screenshots/).

## Qanday ishlaydi
```
O'quvchi notebooklari (SinfNazorat.exe) ──WSS──▶ Server (Railway: FastAPI + Telegram bot) ◀──WSS── Ustoz paneli (Telegram / Chrome)
```
| Qism | Papka | Nima qiladi |
|---|---|---|
| Agent | `agent/` | Ekran (mss), bloklash oynasi, ilova nazorati, watchdog, o'z-o'zini o'rnatish |
| Server | `server/` | WebSocket hub, REST, SQLite, Telegram bot, `/download` |
| Panel | `panel/` | Grid, katta ko'rinish, blokla/och, kutilayotganlar, sozlamalar, lenta, ekran ulashish |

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
  Secret bo'lmasa repo **variable** `AGENT_SERVER_URL`, u ham bo'lmasa production domeni ishlatiladi; manzil bo'sh yoki
  `https://` emas bo'lsa build to'xtaydi (o'quvchidan hech qachon server manzili so'ralmaydi).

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
git tag v1.2.0
git push origin v1.2.0
```
Natija: `SinfNazorat.exe`, `SinfNazorat-windows-1.2.0.zip` (admin o'rnatuvchi bilan), `SHA256SUMS.txt`.
Server `/download` 10 daqiqa ichida yangi versiyani o'zi oladi. Tekshirish: `https://<server>/download/info` →
`{"version":"v1.2.0","ready":true,...}`.

### 6. Notebooklarga o'rnatish
To'liq: **[docs/WINDOWS_INSTALL.md](docs/WINDOWS_INSTALL.md)**.

**A. O'quvchi o'zi (admin shart emas):** botda `/havola` → QR + matnni guruhga forward qiling. O'quvchi:
1) havolani ochib yuklab oladi, 2) ishga tushiradi (SmartScreen: **More info → Run anyway**),
3) ismini yozadi. Sizga **📥 Ism ulanmoqchi** keladi → **✅ Qabul**.

**B. Administrator:** Releases dan zip → `install.bat` (admin) → ism yozish → qabul.

### 7. Rollar: bosh admin → ustozlar → sinflar → noutbuklar
* **Bosh admin** — `TEACHER_IDS` dagi ID lar. Panelda 🛡 **Bosh admin** tugmasi: statistika, ustozlar, barcha sinflar va
  noutbuklar; ustozni qo'shish / bloklash / o'chirish, sinfni ustozga biriktirish, noutbukni ko'chirish / o'chirish.
* **Ustoz qo'shish:** ustoz @userinfobot dan ID sini biladi → Bosh admin → Ustozlar → ID + ism → «Qo'shish».
  Server qayta ishga tushmaydi. Ustoz botga `/start` yuboradi.
* **Ustoz** faqat o'z sinflarini ko'radi (serverda tekshiriladi): Sozlamalar → Sinflar → «7A» yaratadi. Har sinfning
  o'z kodi va havolasi (`/d/<KOD>`) bor — shu havoladan yuklangan dastur noutbukni avtomatik shu sinfga qo'shadi.
  Botda `/havola` — sinflaringizning havolasi va QR kodi. Ogohlantirishlar faqat sinf egasiga keladi.
* Eski noutbuklar yangilanishdan keyin **«Default»** sinfida (bosh admin) — ularni kerakli sinfga ko'chiring.

---

## Kundalik foydalanish

| Harakat | Panel | Bot |
|---|---|---|
| Panelni kompyuterda ochish | Telegram panelida ↗ (Kompyuterda ochish) | `/panel` → 🖥 Kompyuterda ochish |
| Darsni boshlash / tugatish | ▶ Dars boshlash / ⏹ Darsni tugatish | `/dars_boshla`, `/dars_tugat` |
| Ekranimni ulashish | 📺 Ekranimni ulashish (faqat kompyuter brauzerida) | Favqulodda: `/ulashish_toxtat` |
| Holat | Tepadagi online/offline/bloklangan | `/holat` |
| Bitta notebookni bloklash / ochish | Kartadagi 🔒 Blokla / 🔓 Och | `/blokla ism`, `/och ism` (qisman ism yetadi) |
| Hammasini | 🔒 Hammasini blokla / 🔓 Hammasini och | `/hammasini_blokla`, `/hammasini_och` |
| Ekranni katta ko'rish | Kartani bosing; `←/→` keyingisi, `Esc` yopish | — |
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

### Panel kompyuter brauzerida
Botda `/panel` (yoki `/start` dagi ikkinchi tugma) → **🖥 Kompyuterda ochish**. Havola **5 daqiqa** amal qiladi va
**bir marta** ishlaydi; bosilganda brauzerda 12 soatlik xavfsiz sessiya ochiladi (HttpOnly, Secure cookie).
Panel o'ng yuqorisida **Chiqish** — sessiyani bekor qiladi. Telegram ichidagi panel ham ishlashda davom etadi.

### Ekranimni ulashish
Kompyuter brauzeridagi panelda **📺 Ekranimni ulashish** → hammaga yoki tanlanganlarga, "Slayd/kod" yoki "Video" →
**Ulashishni boshlash** → ekran yoki oynani tanlang. O'quvchilarda to'liq ekranli oyna ochiladi (yopib bo'lmaydi),
tepada "Ustoz ekrani". **To'xtatish**, tabni yopish, internet uzilishi yoki dars tugashi — oyna darhol yopiladi.
Ulashish paytida o'quvchilar thumbnail yubormaydi (trafik tejaladi), istasangiz "Thumbnaillar" ni yoqing.
Trafik va Railway narxi: **[docs/SCREEN_SHARE.md](docs/SCREEN_SHARE.md)** (video — 20 notebookka ~58 Mbit/s!).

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
Agent oynalarini serversiz ko'rish: `tools\preview_agent_ui.py enroll|lock|indicator|share`;
hujjat rasmlari: `tools\render_agent_mockups.py` (faqat Pillow). Panel skrinshotlari — Playwright, `docs/screenshots/`.
Qo'lda tekshiruvlar (Windows): `tools\test_lock_windows.py --auto`, `tools\test_apps_windows.py`,
`tools\test_watchdog.py [--exe …]`, `tools\test_selfinstall_exe.py <exe>`.
CI: `.github/workflows/tests.yml` (har push: pytest + e2e, Linux va Windows), `release.yml` (`v*` tag → Releases).

## Hujjatlar
- [docs/RAILWAY.md](docs/RAILWAY.md) — server deploy, Volume, env, `GITHUB_TOKEN`
- [docs/WINDOWS_INSTALL.md](docs/WINDOWS_INSTALL.md) — notebooklarga o'rnatish (o'quvchi o'zi / admin)
- [docs/LIMITATIONS.md](docs/LIMITATIONS.md) — cheklovlar va takomillashtirish takliflari
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — protokol, ma'lumotlar modeli, ichki tuzilish, dizayn tizimi
- [docs/SCREEN_SHARE.md](docs/SCREEN_SHARE.md) — ekran ulashish: qanday ishlaydi, trafik hisobi, Railway egress
- Mac agent — keyingi bosqich (9), hozircha faqat Windows.
