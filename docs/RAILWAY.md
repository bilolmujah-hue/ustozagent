# Railway da serverni ishga tushirish

Server = FastAPI + WebSocket + Telegram bot (polling), **bitta konteyner, bitta instance**.
Build: `Dockerfile` (faqat `server/`, `shared/`, `panel/`), sozlama: `railway.json`.

## 1. Loyiha
1. railway.com → **New Project → Deploy from GitHub repo** → `bilolmujah-hue/ustozagent`, branch `main`.
2. Railway `railway.json` ni o'zi o'qiydi: Dockerfile build, healthcheck `/health`, 1 replica,
   yiqilsa qayta ishga tushirish. `main` ga har push → avtomatik deploy (faqat `server/`, `shared/`, `panel/`,
   `Dockerfile`, `railway.json` o'zgarsa — agent kodi o'zgarsa server qayta deploy qilinmaydi).
3. **Settings → Networking → Generate Domain** → masalan `https://ustozagent-production.up.railway.app`.
   Port: **8080** (server `$PORT` ni o'qiydi; Railway odatda `PORT=8080` beradi).

## 2. Volume (majburiy)
**Service → Volumes → New Volume**, Mount path: **`/data`**.
Volumesiz SQLite (qurilmalar, tokenlar, blocklist, voqealar) har deployda o'chib ketadi va hamma notebook qayta
ro'yxatdan o'tishi kerak bo'ladi. Server ishga tushganda Volume yo'qligini logda `SOZLAMA:` bilan ogohlantiradi.

> Volume ulangan servis redeploy paytida bir necha soniya to'xtaydi (ikki nusxa bir vaqtda ishlamaydi) —
> bu biz uchun to'g'ri: jonli holat xotirada, bot polling ikki nusxada konflikt beradi.
> Agentlar 5 s da qayta ulanadi, panel o'zi qayta ulanadi.

## 3. Variables
| O'zgaruvchi | Qiymat | Izoh |
|---|---|---|
| `BOT_TOKEN` | @BotFather tokeni | Hech qachon commit qilmang |
| `TEACHER_IDS` | `123456789,987654321` | Ustozlar Telegram ID lari (@userinfobot) |
| `PUBLIC_URL` | `https://ustozagent-production.up.railway.app` | Oxirida `/` siz, **https** |
| `ENROLL_CODE` | uzun tasodifiy kod | Notebooklarni ro'yxatdan o'tkazish uchun |
| `DATABASE_PATH` | `/data/sinf.db` | Dockerfile da standart shu |
| `LESSON_MAX_MINUTES` | `90` | Dars avtomatik tugash vaqti |
| `TZ` | `Asia/Tashkent` | |
| `LOG_LEVEL` | `INFO` | |

`DEV_TEACHER_BYPASS` ni Railway ga **qo'ymang** — productionda baribir majburan o'chiq.
`PORT` ni qo'lda qo'yish shart emas.

## 4. Tekshirish
1. Deploy loglarida: `production: https://…, baza: /data/sinf.db` va `Application startup complete`.
   `SOZLAMA:` bilan boshlangan qator bo'lsa — o'sha o'zgaruvchini tuzating.
2. Brauzerda `https://…/health` → `{"ok":true}` (baza ham tekshiriladi; ishlamasa 503).
3. Telegramda botga `/start` → "📺 Panelni ochish" tugmasi va pastki chapda **Panel** menyu tugmasi.
   Bot begona odamlarga umuman javob bermaydi — javob bo'lmasa `TEACHER_IDS` ni tekshiring.
4. `https://…/panel/` ni oddiy brauzerda ochsangiz "Ruxsat yo'q" — bu to'g'ri (panel faqat Telegram ichida).

## 5. Agent `.exe`
GitHub → Settings → Secrets and variables → Actions → `AGENT_SERVER_URL` = Railway domeni.
Keyin: `git tag v0.2.0 && git push origin v0.2.0` → Actions `.exe` ni server manzili bilan yig'ib Releases ga
qo'yadi. O'rnatish: [WINDOWS_INSTALL.md](WINDOWS_INSTALL.md).

## 6. Muammolar
| Belgi | Sabab |
|---|---|
| `Application not found` (404) | Deploy hali tugamagan yoki yiqilgan — Deployments → loglar |
| Healthcheck failed | Loglarda xato; ko'pincha noto'g'ri Variable yoki Volume yo'q |
| Bot javob bermaydi | `BOT_TOKEN` noto'g'ri yoki botni boshqa joyda ham polling qilyapti (`TelegramConflictError`) |
| Panel "Ulanish uzildi..." | WebSocket bloklangan (proksi/VPN) yoki server qayta ishga tushmoqda |
| Notebook ulanmaydi | `config.json` dagi `server_url`, maktab firewalli WSS (443) ga ruxsat beradimi |
