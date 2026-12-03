# Arxitektura — Sinf nazorat

## 1. Umumiy sxema

```
 O'quvchi notebooklari (agent)            Railway (bitta instance)                 Ustoz
 ┌─────────────────────────┐   WSS    ┌──────────────────────────────┐  WSS   ┌──────────────────┐
 │ agent.exe               │ ───────▶ │ FastAPI (uvicorn)            │ ◀───── │ Telegram Web App │
 │  • ekran olish (mss)    │ JSON +   │  /ws/agent   /ws/teacher     │ JSON + │ (panel/, /panel) │
 │  • bloklash oynasi (tk) │ binary   │  /api/...    /health /panel  │ binary └──────────────────┘
 │  • ilova nazorati       │          │  Hub (xotiradagi jonli holat)│
 │  • tray ikonkasi        │          │  SQLite (DATABASE_PATH)      │  Bot API ┌──────────────┐
 └─────────────────────────┘          │  aiogram bot (polling)       │ ───────▶ │ Telegram bot │
                                      └──────────────────────────────┘          └──────────────┘
```

* **Bitta jarayon**: FastAPI + aiogram polling `lifespan` ichida. Jonli holat (`Hub`) xotirada.
* **Kadrlar hech qachon diskka/bazaga yozilmaydi.** Xotirada har qurilmaning faqat oxirgi
  thumbnaili turadi va dars tugaganda o'chiriladi.

## 2. Fayllar ro'yxati

```
shared/protocol.py        # kadr headeri, xabar turlari, rejimlar (server ham, agent ham ishlatadi)

server/
  config.py               # env → Settings (dataclass), production/dev aniqlash
  db.py                   # aiosqlite: devices, settings, events jadvallari
  auth.py                 # initData HMAC, agent token xeshi, IP ban (FailedAuthTracker)
  ratelimit.py            # TokenBucket
  peers.py                # WsPeer: navbatli yozuvchi (sekin ulanish hammani to'xtatmasin)
  alerts.py               # AlertManager: dedupe (60 s) + yig'ish (1 daqiqada >5 → bitta xabar)
  hub.py                  # Hub: dars, online, lock, rejimlar, kadr marshruti, tick()
  ws.py                   # /ws/agent, /ws/teacher handlerlari
  api.py                  # /api/enroll, /api/devices, /api/policy, /health
  bot.py                  # aiogram router + TelegramNotifier
  main.py                 # create_app(), lifespan, fon vazifalar

agent/
  build_info.py           # SERVER_URL (CI build vaqtida yoziladi)
  config.py               # config.json o'qish/yozish (%PROGRAMDATA%\SinfNazorat)
  capture.py              # mss → Pillow → JPEG, o'zgarishni aniqlash xeshi
  policy.py               # blocklist/whitelist moslash (platformaga bog'liq emas)
  client.py               # asyncio WS klient: hello, heartbeat, rejimlar, qayta ulanish
  ui_tk.py                # Tk: enroll oynasi, bloklash oynalari, zaxira "Dars nazorati" belgisi
  tray.py                 # tray ikonkasi (pystray, Windows): dars — qizil, aks holda kulrang; dars boshida bildirishnoma
  windows/keyhook.py      # low-level keyboard hook (ctypes)
  windows/apps.py         # faol oyna sarlavhasi + jarayon nomi (win32gui + psutil)
  watchdog.py             # agent + kuzatuvchi jarayon (7-bosqich)
  main.py                 # kirish nuqtasi
  mac/                    # 9-bosqich

panel/  index.html, app.css, app.js
tools/  simulate_agents.py, e2e_check.py, run_local.sh/.bat, test_lock_windows.py
tests/  pytest
```

## 3. Ma'lumotlar modeli (SQLite)

| Jadval | Ustunlar | Izoh |
|---|---|---|
| `devices` | `id INTEGER PK`, `name TEXT`, `token_hash TEXT`, `platform TEXT`, `created_at REAL`, `last_seen REAL` | Revoke = qatorni o'chirish (token darhol yaroqsiz) |
| `settings` | `key TEXT PK`, `value TEXT (JSON)` | `policy` = `{"mode":"blocklist","blocklist":[...],"whitelist":[...]}` |
| `events` | `id INTEGER PK`, `ts REAL`, `device_id INTEGER NULL`, `kind TEXT`, `text TEXT` | Lenta uchun; oxirgi 500 tasi saqlanadi |

Token: `secrets.token_urlsafe(32)` → serverda faqat `sha256(token)` hex. Solishtirish `hmac.compare_digest`.

v2.0 (rollar): `teachers(id PK = Telegram ID, name, status active|blocked, created_at, added_by)`,
`classes(id, teacher_id NULL = bosh admin, name, code UNIQUE, is_default, created_at)`, `devices.class_id`,
`events.room`. Batafsil — 16-bo'lim.

Xotiradagi holat (`Hub`): `lesson {started_at, ends_at}`, `agents {device_id → AgentSession}`,
`teachers {TeacherSession}`, `locked set`, `thumbs {device_id → bytes}`, `viewing (teacher → device_id)`,
`offline_since`, `seen_in_lesson`.

## 4. WebSocket protokoli

### 4.1 Binary kadr (ikkala yo'nalishda bir xil header, 10 bayt, big-endian)

```
struct "!BBIHH":  version(1)=1 | kind(1) 1=thumb 2=big | device_id(4) | width(2) | height(2) | JPEG...
```
Agent `device_id=0` yuboradi — server o'zinikini qo'yib ustozlarga uzatadi. Maksimal kadr: 300 KB.

### 4.2 Agent ↔ server (`/ws/agent`)

| Yo'nalish | `type` | Maydonlar | Ma'nosi |
|---|---|---|---|
| A→S | `hello` | `device_id`, `token`, `version`, `platform` | Birinchi xabar (10 s ichida). Xato bo'lsa yopiladi: `4401` |
| S→A | `welcome` | `name`, `lesson{active,remaining_s}`, `locked`, `mode`, `policy` | Muvaffaqiyatli ulanish |
| A→S | `hb` | — | Heartbeat, har 10 s |
| S→A | `hb_ack` | `t` | Heartbeat javobi |
| S→A | `lesson` | `active`, `remaining_s` | Dars boshlandi/tugadi |
| S→A | `mode` | `mode`: `idle`/`thumb`/`big` | Kadr rejimi |
| S→A | `lock` | `locked` | Bloklash/ochish |
| S→A | `policy` | `mode`, `blocklist`, `whitelist` | Ilova nazorati sozlamasi |
| S→A | `name` | `name` | Ism o'zgardi |
| A→S | `status` | `locked` | Agent lock holatini tasdiqlaydi |
| A→S | `alert` | `kind` (`blocked`/`not_allowed`), `match`, `title`, `process` | Taqiqlangan ilova (faqat dars vaqtida qabul qilinadi) |
| A→S | *binary* | header + JPEG | Kadr (faqat dars vaqtida qabul qilinadi) |

Yopilish kodlari: `4401` auth xato / revoke, `4408` heartbeat timeout, `4409` boshqa ulanish bilan almashtirildi,
`4429` IP ban yoki rate limit.

### 4.3 Ustoz ↔ server (`/ws/teacher`)

| Yo'nalish | `type` | Maydonlar | Ma'nosi |
|---|---|---|---|
| T→S | `auth` | `init_data` | Birinchi xabar (Telegram `initData`) |
| S→T | `state` | `lesson{active,started_at,ends_at}`, `devices[{id,name,online,locked,platform}]`, `policy`, `me` | To'liq holat (har o'zgarishda) |
| S→T | `events` | `items[]` | Oxirgi 100 voqea (ulanganda; panel bir xillarini guruhlaydi) |
| S→T | `event` | `item{id,ts,device_id,kind,text}` | Yangi voqea/alert |
| S→T | `frames_clear` | — | Dars tugadi — thumbnail larni tozalash |
| S→T | *binary* | header + JPEG | Kadr (`thumb` hammaga, `big` faqat ko'rayotganga) |
| T→S | `lesson_start` / `lesson_stop` | — | Dars boshlash/tugatish |
| T→S | `lock` / `unlock` | `device_ids: [int]` (eski: `device_id`) | **Faqat ro'yxatdagilar.** Ro'yxat yo'q/bo'sh/noto'g'ri → `error "Hech kim tanlanmagan"`, hech kimga ta'sir yo'q |
| T→S | `lock_all` / `unlock_all` | `confirm: true` | Hammasi; `confirm` siz rad etiladi ("Tasdiq kerak") — panel avval "N ta notebook bloklansinmi?" deb so'raydi |
| S→T | `done` | `message` | Amal bajarildi (toast): "Aliyev Vali bloklandi", "3 ta notebook bloklandi" |
| T→S | `view` | `device_id` yoki `null` | Katta ko'rinish ochish/yopish |
| T→S | `ping` | — | Har 15 s; server `pong` qaytaradi |
| S→T | `error` | `message` | Masalan, "Dars boshlanmagan" |

### 4.4 Rejim qoidasi (`Hub.desired_mode`)

```
dars yo'q                  → (agent hech narsa yubormaydi, rejim = idle)
dars bor, ustoz ulanmagan  → idle
dars bor, ustoz ulangan    → thumb
kimdir shu qurilmani ochgan → big   (big rejimda agent har 2.5 s thumb ham yuboradi)
```
Rejim o'zgarganda agent darhol bitta kadr yuboradi; keyin faqat o'zgarish bo'lsa (32×18 kulrang,
16 darajaga kvantlangan xesh) yoki 30 s o'tganda.

## 5. REST

| Metod | Yo'l | Auth | Izoh |
|---|---|---|---|
| GET | `/health` | — | `{"ok":true}` |
| POST | `/api/enroll` | `ENROLL_CODE` | `{code,name,platform}` → `{device_id,token,name}` |
| PATCH | `/api/devices/{id}` | ustoz | `{name}` |
| DELETE | `/api/devices/{id}` | ustoz | revoke |
| GET/PUT | `/api/policy` | ustoz | blocklist/whitelist |

Ustoz REST so'rovlari `X-Telegram-Init-Data` headeri bilan.

## 6. Xavfsizlik

* initData: `secret = HMAC_SHA256("WebAppData", BOT_TOKEN)`, `hash = HMAC_SHA256(secret, data_check_string)`,
  `auth_date` ≤ 24 soat, `user.id ∈ TEACHER_IDS`.
* `DEV_TEACHER_BYPASS=1` faqat: production emas (`RAILWAY_ENVIRONMENT` yo'q, `PUBLIC_URL` localhost yoki bo'sh)
  **va** so'rov `127.0.0.1/::1` dan kelgan bo'lsa.
* IP ban: 5 daqiqada 20 ta noto'g'ri auth → 10 daqiqa ban. (Sinf bitta NAT IP ortida bo'lgani uchun chegara yuqori.)
  Railway ortida IP = `X-Forwarded-For` ning oxirgi elementi.
* Rate limit (TokenBucket): agent JSON 5/s (burst 20), kadr 6/s (burst 12), ustoz 20/s (burst 40).
  Chegaradan oshganlar tashlanadi, juda ko'p bo'lsa ulanish `4429` bilan yopiladi.
* Dars tashqarisida kadr/alert rad etiladi. Dars `LESSON_MAX_MINUTES` dan keyin avtomatik tugaydi.
* Agent xavfsizligi (v2.2): dars tugasa yoki `remaining_s` o'tsa yoki **serverdan 60 s hech qanday xabar kelmasa**
  (uzilish yoki javobsiz "yarim ochiq" ulanish; sog' ulanishda har 10 s `hb_ack` keladi) — bloklash o'z-o'zidan
  ochiladi; ustoz ekrani oynasi 20 s jimlikda yopiladi (o'quvchi abadiy qulflanib qolmasligi uchun).

## 7. Agent ichki tuzilishi

* Asosiy oqim — Tk (`ui_tk.py`): enroll oynasi, belgi, bloklash oynalari (har monitor uchun bitta `Toplevel`).
* Fon oqimi — asyncio (`client.py`). UI ga buyruqlar `queue.Queue` orqali, Tk `after(100)` bilan o'qiladi.
* Ekran olish alohida bitta ishchi oqimda (mss obyekti oqimga bog'langan).
* Platformaga bog'liq qismlar `Platform` interfeysi orqali — simulyator shu klientni soxta platforma bilan ishlatadi.

## 8. Ilova nazorati (6-bosqich)

* Agent (`agent/policy.py` — platformaga bog'liq emas, `agent/windows/apps.py` — win32gui + psutil):
  * har **2 s** — faol oyna: sarlavha + jarayon nomi (UWP da `ApplicationFrameHost` ortidagi haqiqiy jarayon);
  * har **10 s** — fondagi jarayon nomlari va ko'rinib turgan (cloaked bo'lmagan) oynalar sarlavhalari;
  * faqat **dars vaqtida va serverga ulanganda** tekshiradi; agentning o'z oynalari (bloklash, belgi) e'tiborsiz.
* Moslash: kichik-katta harfga qaramay. ≤3 belgili so'zlar (`vk`, `.io`) faqat alohida so'z sifatida
  (`vk.com` ✓, `vkusno` ✗), uzunlari oddiy substring (`roblox` → `RobloxPlayerBeta.exe` ✓).
* **blocklist**: so'z sarlavhada yoki jarayon nomida → `alert{kind:"blocked", match}`. Fon ham tekshiriladi.
* **whitelist**: faol oyna jarayoni/sarlavhasi ro'yxatda bo'lmasa → `alert{kind:"not_allowed", match:process}`.
  Tizim jarayonlari (`explorer.exe`, `SinfNazorat.exe`, Start menyu, qidiruv va h.k.) doim ruxsat.
  Blocklistdagi so'zlar whitelist rejimida ham ishlaydi (ruxsat etilgan Chrome ichida YouTube → alert),
  agar ustoz o'sha so'zning o'zini whitelistga qo'ymagan bo'lsa. Fon whitelist rejimida tekshirilmaydi.
  Bo'sh whitelist = faqat tizim jarayonlari ruxsat (panel saqlashdan oldin ogohlantiradi).
* Dedupe: agentda `(kind, match)` bo'yicha 60 s (yangi dars boshlanganda tozalanadi), serverda
  `(device_id, kind, match)` bo'yicha 60 s. Serverda yig'ish: 1 daqiqada bir turdagi alert 5 tadan oshsa —
  qolganlari bitta xabarga.
* Offline alert (server): dars vaqtida ulangan qurilma 30 s dan ko'p offline bo'lsa → Telegram
  "⚠️ Ism: agent o'chdi / aloqa uzildi (HH:MM)", qayta ulansa lentaga "qayta ulandi".
* Qo'lda test: `tools/test_apps_windows.py` (serverga hech narsa yubormaydi).

## 9. Windows o'rnatish, watchdog, CI (7-bosqich)

* **Bitta `.exe`, ikki rol.** `SinfNazorat.exe` — agent (UI + tarmoq). U o'zini `--guard` bilan yana ishga
  tushiradi — kuzatuvchi (UI/tarmoq yo'q). Tiriklik nomli mutexlar orqali: `Local\SinfNazoratAgent`,
  `Local\SinfNazoratGuard` (jarayon qanday o'lmasin, yadro mutexni bo'shatadi). Har soniyada tekshiriladi;
  sherik yo'q bo'lsa qayta ishga tushiriladi (`agent/watchdog.py: Keeper`; 60 s da 5 marta yiqilsa — 30 s tanaffus).
* Respawn qilinganda `PYINSTALLER_RESET_ENVIRONMENT=1` — onefile nusxa o'z vaqtinchalik papkasini ochadi.
* **To'xtatish:** `C:\Program Files\SinfNazorat\stop.flag` (faqat admin yoza oladi) — bor bo'lsa agent ishga
  tushmaydi, guard chiqib ketadi. `install/uninstall.ps1` shundan foydalanadi.
* Ro'yxatdan o'tmagan agent oynasi yopilsa guard ham chiqadi (o'quvchini qayta-qayta bezovta qilmaslik uchun).
* **Autostart:** Task Scheduler `\SinfNazorat\SinfNazorat` — AtLogOn (har qanday foydalanuvchi, `BUILTIN\Users`
  guruhi SID orqali), `RunLevel Limited`, `ExecutionTimeLimit 0`, `MultipleInstances IgnoreNew`,
  har 5 daqiqada takror (ikkala jarayon o'ldirilsa ham qaytadi).
* **Fayllar:** `.exe` → `C:\Program Files\SinfNazorat\` (o'quvchi yoza olmaydi); `config.json` →
  `C:\ProgramData\SinfNazorat\` (Users: Modify); loglar → `%LOCALAPPDATA%\SinfNazorat\agent.log`, `guard.log`.
* **CI:** `.github/workflows/tests.yml` (push/PR: pytest + e2e, Linux va Windows, installer skriptlari sintaksisi
  va `-DryRun`), `.github/workflows/release.yml` (`v*` tag: build_info ← `AGENT_SERVER_URL` + versiya,
  PyInstaller, `--selftest`, zip + SHA256 → GitHub Releases).

## 10. Deploy (8-bosqich)

* `Dockerfile` (python:3.12-slim): faqat `server/ shared/ panel/`; `uvicorn --port ${PORT:-8080} --workers 1`.
* `railway.json`: Dockerfile builder, `numReplicas: 1`, healthcheck `/health` (SQLite `SELECT 1`, xato → 503),
  `ON_FAILURE` restart, `watchPatterns` — agent/hujjat o'zgarsa server qayta deploy qilinmaydi.
* Production = `RAILWAY_ENVIRONMENT*` env bor yoki `PUBLIC_URL` localhost emas → DEV bypass majburan o'chiq,
  IP `X-Forwarded-For` dan. Ishga tushishda `Settings.problems()` yetishmayotgan sozlamalarni logga yozadi
  (BOT_TOKEN, TEACHER_IDS, https PUBLIC_URL, ENROLL_CODE uzunligi, Volume va DATABASE_PATH).

## 11. Ustoz tasdig'i va admin'siz o'rnatish

**Ro'yxatdan o'tish.** `POST /api/enroll {name, code?}`:
* `code` to'g'ri `ENROLL_CODE` → `status: approved` (darhol sinfga qo'shiladi);
* `code` noto'g'ri → 403 (IP ban hisoblagichi);
* `code` yo'q → `status: pending`. Cheklovlar: bir vaqtda ≤40 ta kutilayotgan, IP bo'yicha 10 daqiqada ≤40 so'rov,
  24 soatda tasdiqlanmasa o'chiriladi.

`devices.status` (`pending`/`approved`; eski bazalarga `ALTER TABLE` bilan qo'shiladi — hammasi `approved`).
Hub ularni alohida saqlaydi: `devices`/`agents` — faqat tasdiqlanganlar (barcha buyruq, rejim, policy, kadr
marshruti shular bo'yicha), `pending`/`waiting` — kutayotganlar. Shuning uchun tasdiqlanmagan agentga hech qanday
buyruq yetib bormaydi va undan faqat heartbeat qabul qilinadi (kadr → `"pending"`, alert → e'tiborsiz).

| Yo'nalish | `type` | Maydonlar | Ma'nosi |
|---|---|---|---|
| S→A | `welcome` | `pending: true`, `name` | Tasdiqlanmagan: dars/lock/rejim/policy yo'q |
| S→A | `approved` | `welcome` bilan bir xil | Ustoz qabul qildi — agent to'liq ishlay boshlaydi |
| — | yopilish `4403` | | Ustoz rad etdi (qator o'chirildi, token yaroqsiz) |
| S→T | `state.pending[]` | `id,name,platform,created_at,online` | Panel "Kutilayotganlar" |
| T→S | `approve` / `reject` | `device_id` | Qabul / rad |

Telegram: `📥 Ism ulanmoqchi (Windows, 10:42)` + `[✅ Qabul] [❌ Rad]` (`approve:<id>` / `reject:<id>`).
REST: `POST /api/devices/{id}/approve`, rad = `DELETE /api/devices/{id}`.

**Yuklab olish.** `GET /download` (ochiq; `/d` → redirect): server `GITHUB_TOKEN` bilan
`/repos/{repo}/releases/latest` → `SinfNazorat.exe` asset → `DATABASE_PATH/../agent/SinfNazorat-<tag>.exe`
(Volume) ga keshlaydi; 10 daqiqada bir marta tekshiradi, GitHub ishlamasa keshdagisini beradi. IP bo'yicha soatiga
60 ta. `GET /download/qr.png` — havola QR kodi (segno). `GET /api/invite` (ustoz) — havola, QR, guruhga yuborish
matni, versiya. Bot `/havola` — QR rasm + o'sha matn (caption).
Muqobillar rad etildi: public repo/Releases (kodni ochish kerak), panel orqali qo'lda yuklash (har release da
qo'lda ish), `.exe` ni Docker image ga qo'shish (Windows build Linux image da yo'q).

**Admin'siz o'rnatish** (`agent/selfinstall.py`), rejim `.exe` joylashuviga qarab:
* `C:\Program Files\SinfNazorat\` → **admin** (install.bat; config `%PROGRAMDATA%`, Task Scheduler);
* `%LOCALAPPDATA%\SinfNazorat\` → **user** (config shu papkada, autostart `HKCU\...\Run\SinfNazorat`,
  har ishga tushganda tekshirib tiklanadi);
* boshqa joy (Downloads) → **portable**: admin o'rnatish bo'lsa o'shani ishga tushiradi; aks holda o'zini user
  papkasiga ko'chiradi (eski versiya bo'lsa `stop.flag` → jarayonlarni to'xtatib almashtiradi), Zone.Identifier ni
  o'chiradi, Run ga yozadi, o'rnatilgan nusxani ishga tushirib chiqadi. `--portable` — o'rnatmasdan ishlash (test),
  `--uninstall` — user o'rnatishni o'chirish.
* Testlarda `SINF_INSTANCE` o'rnatilsa Run qiymati `HKCU\Software\SinfNazoratTest\Run` ga yoziladi.

## 12. Panelni kompyuter brauzerida ochish (`server/websession.py`)

Bitta panel (`/panel/`) ikki joyda: Telegram Web App (`initData`) va oddiy brauzer (cookie sessiya).

* Bot `/panel` va `/start` dagi **🖥 Kompyuterda ochish** — URL tugma, `PUBLIC_URL/auth/login?t=<token>`.
  Token: `secrets.token_urlsafe(32)`, xotirada (sha256), **5 daqiqa, bir marta**, ustozga ≤5 ta faol.
  Telegram ichidagi paneldan ham olinadi: `POST /api/browser-link` → `tg.openLink(url)`.
* `GET /auth/login` tokenni **sarflamaydi** (havolani oldindan ochadigan botlar yeb qo'ymasin) — sahifa JS bilan
  `POST /auth/login` qiladi → token sarflanadi → `Set-Cookie: sn_session=…; HttpOnly; Secure; SameSite=Strict;
  Max-Age=43200` → `303 /panel/`. Sahifalarda `Referrer-Policy: no-referrer`, `Cache-Control: no-store`.
* Sessiya: `web_sessions(sid_hash, teacher_id, name, created_at, expires_at)` — faqat xesh; server qayta ishga
  tushsa ham saqlanadi. Har foydalanishda `teacher_id ∈ TEACHER_IDS` tekshiriladi.
* Auth tartibi (`auth.resolve_teacher`): initData → cookie → DEV bypass (localhost). Cookie bilan kelganda
  `Origin` bizning domen bo'lishi (WebSocket, POST) yoki `Sec-Fetch-Site: same-origin` bo'lishi shart.
* `POST /auth/logout` — sessiya o'chiriladi, shu sessiyaning ochiq WebSocket'lari `error{fatal, reason:"logout"}`
  bilan yopiladi. `GET /api/me` → `{id, name, via: telegram|browser|dev}`; `state.me.via` ham shu.

## 13. Ustoz ekranini ulashish (batafsil: `docs/SCREEN_SHARE.md`)

Binary kadr `kind=3` (`KIND_SHARE`), `device_id=0`, ≤600 KB. Bitta vaqtda bitta ustoz ulashadi.

| Yo'nalish | `type` | Maydonlar | Ma'nosi |
|---|---|---|---|
| T→S | `share_start` | `targets: "all" \| [device_id]` (majburiy), `thumbs` | Boshlash (davom etayotganda — maqsadlarni yangilash). `targets` yo'q → rad |
| T→S | `share_stop` / `share_thumbs` | — / `on` | To'xtatish / ulashish paytida thumbnail yoqish |
| T→S | *binary* | header(kind=3) + JPEG | Ekran kadri (faqat o'zgarganda) |
| S→T | `state.share` | `active, mine, owner, targets, thumbs, started_at, online, viewers, target_ids, viewer_ids, shown, latency_ms, latency_max_ms` | Panel holati; `latency_*` — `share` yuborilganidan agentda 1-kadr chizilguncha (ms) |
| S→A | `share` | `active` | Oynani ochish/yopish |
| S→A | *binary* | header(kind=3) + JPEG | Kadr ("faqat oxirgisi" navbati) |
| A→S | `share_status` | `showing`, `shown?` | "Nechta notebook ko'rmoqda"; `shown: true` — 1-kadr ekranda chizildi (kechikish o'lchovi) |

Rejim: ulashish maqsadidagi agent `idle` (thumbnail yo'q), ustoz `share_thumbs on` qilsa `thumb`; `view` (big) ustun.
To'xtash sabablari: `teacher`, `teacher_left` (ustoz WebSocket'i uzildi/timeout), `lesson_end`, `bot`
(`/ulashish_toxtat`). Agent o'zi ham yopadi: dars tugasa, server bilan aloqa uzilsa.

## 14. Dizayn tizimi (panel + agent oynalari)

* **Tokenlar** (`panel/app.css` `:root`, `[data-theme]`): bitta urg'u rangi `#4361EE` (oq matn bilan 4.8:1),
  holat ranglari (online yashil, bloklangan qizil, taqiqlangan ilova sariq, kutilmoqda — urg'u), oraliq 4/8/12/16/20/24/32,
  radius 8–20, soyalar; harakat 150/200/250 ms, `prefers-reduced-motion` da o'chadi. Matn kontrasti WCAG AA,
  tugmalar ≥44px, `:focus-visible` halqa.
* **Shrift:** Inter (variable, lokal `panel/fonts/`, latin + latin-ext — `oʻ gʻ` va apostrof to'g'ri; OFL litsenziya).
  Ikonlar — inline SVG sprite (`#i-*`), emoji emas.
* **Mavzu:** Telegram ichida `tg.colorScheme` (+ `themeChanged`), brauzerda almashtirgich (`localStorage sn-theme`,
  standart — tizim), `?theme=dark|light` (skrinshotlar uchun).
* **Grid** — container query (yon panel hisobga olinadi): 2 → 3 (≥560) → 4 (≥820) → 5 (≥1000) → 6 (≥1280) → 7 → 8 (≥1900px).
  Karta 16:9, `object-fit: cover`, holat belgilari, bloklanganda qizil ramka + qulf, alertda sariq ramka (3 daqiqa).
  `device_list[].alert = {ts, label}` (dars boshlanishi/tugashida tozalanadi).
* **Holatlar:** skeleton (birinchi `state` gacha va thumbnail kelguncha), "Dars boshlanmagan" (SVG + tugma + notebooklar),
  "Hali notebook ulanmagan", toast'lar, ulanish uzilganda banner.
* **Katta ko'rinish:** deyarli to'liq ekran modal, `←/→` almashtirish, `Esc` yopish, qaysi biri (`3 / 20`).
* **Lenta:** ≥1280px da o'ng yon panel, kichik ekranda pastki varaq (qo'ng'iroqda o'qilmaganlar soni).
* **Agent** (`agent/ui_theme.py`): o'sha palitra; Tk chizig'i silliqlanmagani uchun ikon/yumaloq shakllar Pillow'da
  4× chizilib kichraytiriladi (4K/retina tiniq). Bloklash ekrani — qizil emas, tinch ko'k-kulrang, markazda yumshoq nur
  (dithering bilan), qulf belgisi, "Notebook bloklandi". Zaxira belgi (faqat tray ishlamasa) — yumaloq "pill" (`-transparentcolor`), qizil nuqta
  yonib-o'chadi, aloqa yo'q bo'lsa "· aloqa yo'q". Ro'yxatdan o'tish oynasi — faqat ism.
* **Tekshiruv:** Playwright (Chrome) bilan 390/768/1440/2560 px × qorong'i/yorug' — `docs/screenshots/`.
  Agent oynalari rasmlari `tools/render_agent_mockups.py` (faqat Pillow — ekran rasmga olinmaydi).

## 15. Tanlab boshqarish, dars a'zolari va guruhlar (v1.3.0)

**Qoida:** o'quvchiga ta'sir qiladigan har bir buyruq aniq ro'yxat oladi. Ro'yxat yo'q / bo'sh / noto'g'ri bo'lsa —
`error`, hech kimga ta'sir yo'q (jim holatda "hammaga" degan xatti-harakat yo'q). "Hammasi" faqat aniq so'ralganda:
`lock_all` + `confirm: true`, `share_start targets: "all"`, `lesson_start members: "all"`.

**Dars a'zolari** (`Hub.members`). Faqat a'zo `in_lesson`: unga `lesson active`, rejim, lock, ulashish, kadr/alert qabul
qilinadi. A'zo bo'lmagan agent darsni umuman bilmaydi — belgi chiqmaydi, ekran olinmaydi, alert yo'q; server undan
kelgan kadrni `not_member` bilan tashlaydi; dars tugaganda ham unga xabar yuborilmaydi. "Hammasi" bilan boshlangan
darsga dars paytida qabul qilingan yangi qurilma ham qo'shiladi (`lesson_all`), tanlab/guruh bilan boshlanganiga — yo'q.
A'zolar, sarlavha va `lesson_all` `settings.live` da saqlanadi (server qayta ishga tushsa tiklanadi).

| Yo'nalish | `type` | Maydonlar | Ma'nosi |
|---|---|---|---|
| T→S | `lesson_start` | `members: "all" \| [id]` yoki `group_id` | `group_id` — guruh a'zolari, sarlavha = guruh nomi. Maydonsiz (eski panel) = hammasi |
| T→S | `lesson_add` / `lesson_remove` | `device_ids` | Dars davomida qo'shish (dars xabari, rejim, ulashish + oxirgi kadr) / chiqarish (agentga `lesson false` — ochiladi, oyna yopiladi; kadri tozalanadi) |
| S→T | `state.lesson` | `+ title, members` | "Dars · 7-A · 12:34 · 14 o'quvchi" |
| S→T | `state.devices[]` | `+ in_lesson, group_id` | Panel "Darsda" / "Darsda emas" bo'limlari |
| S→T | `state.groups[]` | `id, name, count` | Guruhlar |
| S→T | `frames_clear` | `device_ids?` | Ro'yxat bo'lsa — faqat o'shalarning thumbnaillari tozalanadi |

**Guruhlar:** `groups(id, name UNIQUE NOCASE, created_at)`, `devices.group_id` (bitta o'quvchi — bitta guruh; eski
bazaga `ALTER TABLE`). REST: `GET/POST /api/groups`, `PATCH/DELETE /api/groups/{id}`, `PUT /api/device-group
{device_ids, group_id|null}`. Bot: `/dars_boshla 7-A` (nom bo'yicha), `/holat` da "darsda emas" belgisi,
`/blokla` faqat a'zolarni taklif qiladi, `/hammasini_blokla` inline tasdiq so'raydi.

## 16. Rollar: bosh admin → ustozlar → sinflar → noutbuklar (v2.0)

**Rollar** (`Hub.role_of`): `admin` — env `TEACHER_IDS`; `teacher` — `teachers` jadvalidagi faol ustoz; boshqalar — hech
narsa (bot jim, REST 401, WS fatal). Ruxsat har so'rovda tekshiriladi: bloklangan ustozning ochiq paneli darhol
yopiladi (`CLOSE_AUTH`), brauzer sessiyalari o'chiriladi, darsi tugaydi (o'quvchilar ochiladi).

**Xonalar** (`Room`). Darsning jonli holati (dars, a'zolar, bloklanganlar, ekran ulashish, panel ulanishlari, policy)
endi global emas — har ustozning o'z xonasi (`room = teacher_id`), bosh adminlar umumiy `ADMIN_ROOM = 0` da.
Qurilmaning xonasi = sinfi egasining xonasi (`class_room_key`: egasiz / egasi admin / egasi o'chirilgan → `ADMIN_ROOM`).
Hamma narsa xona chegarasida: `state` (faqat o'z qurilmalari va sinflari; `pending` faqat admin xonasida), kadrlar,
lenta (`events.room`), alertlar (`notifier.alert(..., to=[ustoz])`; admin xonasi — `to=None` → `TEACHER_IDS`),
buyruqlar (`teacher_command` begona `device_id` ni "Qurilma topilmadi" bilan rad etadi; `view` jim e'tiborsiz),
bot buyruqlari (`commands.*(key=...)`). Ikki ustozning darsi bir vaqtda, mustaqil ishlaydi. Policy ham xonaga xos
(`settings["policy:<teacher_id>"]`, yo'q bo'lsa admin policy nusxasi). `settings.live = {"rooms": {key: {...}}}`
(eski bitta-dars formati admin xonasiga tiklanadi).

**Sinflar.** Har sinfda 8 belgili kod (`ABCDEFGHJKMNPQRSTUVWXYZ23456789`, 0/O/1/I yo'q). Nom ustoz ichida unikal.
«Default» (`is_default`) — bosh adminniki, o'chmaydi; o'chirilgan sinf noutbuklari shu yerga o'tadi.
Noutbuk boshqa ustozga ko'chirilsa eski darsdan chiqadi (agentga `lesson false`, qotib qolmaydi) va yangi policy oladi.

**Ro'yxatdan o'tish:** `code` = sinf kodi → darhol shu sinfga; = `ENROLL_CODE` → darhol «Default»; bo'sh → bosh admin
tasdig'i (`pending`); noto'g'ri → 403 + IP limit. Sinf havolasi `/d/<KOD>` → `.exe` `SinfNazorat-<KOD>.exe` nomi bilan;
agent kodni fayl nomidan o'qiydi (`agent/joincode.py`) va o'rnatilgan nusxaga `--join KOD` bilan uzatadi —
ro'yxatdan o'tish oynasida kod ko'rinib turadi. Kod tarqalsa — «Yangi kod» (`POST /api/groups/{id}/code`).

**REST** (egalik serverda; begona obyekt — 404, mavjudligi ham oshkor emas):

| Endpoint | Kim | Izoh |
|---|---|---|
| `GET/POST /api/groups`, `PATCH/DELETE /api/groups/{id}`, `POST /api/groups/{id}/code` | ustoz — o'zinikini | admin yaratgan sinf egasiz |
| `PUT /api/device-group` | ustoz — o'z sinflari orasida | `group_id: null` faqat admin (= «Default») |
| `PATCH/DELETE /api/devices/{id}`, `GET/PUT /api/policy`, `GET /api/invite?group_id=` | o'z xonasi | |
| `POST /api/devices/{id}/approve?group_id=` | bosh admin | |
| `GET /api/admin/overview` | bosh admin | stats, admins, teachers, classes, devices, pending |
| `POST /api/admin/teachers`, `PATCH/DELETE /api/admin/teachers/{id}` | bosh admin | o'chirilgan ustoz sinflari adminga o'tadi |
| `PATCH /api/admin/classes/{id}` `{teacher_id}` | bosh admin | sinfni ustozga biriktirish |

**Migratsiya** (`PRAGMA user_version` 1 → 2, ma'lumot yo'qolmaydi): `groups` → `classes` (o'sha `id`, egasiz, yangi kod),
`devices.class_id = group_id`, guruhsiz tasdiqlangan qurilmalar → «Default». Takroriy ochilish xavfsiz (idempotent).

**DEV_TEACHER_BYPASS.** Faqat lokal: production (`RAILWAY_ENVIRONMENT*` yoki tashqi `PUBLIC_URL`) da berilsa ham
majburan o'chiriladi, logga `XAVFSIZLIK` xatosi va `problems()` ga ogohlantirish yoziladi; bundan tashqari faqat
loopback IP dan ishlaydi.

## 17. Tiniq ekran (v2.1, batafsil: `docs/SCREEN_QUALITY.md`)

`thumb` — 480px LANCZOS JPEG q60 4:2:0, `big` — 1920px JPEG q80 4:4:4 (faqat ustoz ochgan bitta noutbuk).
O'zgarishni aniqlash — 240×135 kulrang xesh (bitta harf o'zgarishi ham seziladi). `MAX_FRAME_BYTES = 900 KB`.
Ustozga katta kadr `WsPeer.send_big` orqali — navbatda faqat eng oxirgisi. Yangi agent xabari
`{"type":"activity","app","title","windows"}` (faqat dars vaqtida, o'zgarganda) → server xotirasida
`Hub.activity` → o'sha xona ustozlariga `{"type":"activity","device_id",...}`, `state.devices[].activity`.

