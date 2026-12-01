# Sinf nazorat

IT darsida ustozga yordamchi: o'quvchilar notebook ekranini jonli ko'rish, notebookni bloklash/ochish,
taqiqlangan ilova ochilsa Telegramdan xabar olish. Tizim **faqat dars vaqtida** ishlaydi va o'quvchi
ekranida doim "🔴 Dars nazorati yoqilgan" belgisi turadi.

> Hujjat to'ldirilmoqda (10-bosqichda to'liq yo'riqnoma bo'ladi).

## Tarkib
- `server/` — FastAPI + WebSocket + Telegram bot (Railway)
- `agent/` — o'quvchi notebookidagi dastur (Windows, keyin macOS)
- `panel/` — ustoz paneli (Telegram Web App)
- `docs/` — [SPEC](docs/SPEC.md), [ARCHITECTURE](docs/ARCHITECTURE.md)

## Tez boshlash (lokal)
```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q
tools\run_local.bat
```
Panel: http://127.0.0.1:8000/panel/

## Yo'riqnomalar (keyingi bosqichlarda)
- BotFather da bot yaratish va Menu Button / Web App sozlash
- Telegram ID ni bilish (@userinfobot)
- Railway da deploy (Volume bilan) — [docs/RAILWAY.md](docs/RAILWAY.md)
- Notebooklarga o'rnatish — [docs/WINDOWS_INSTALL.md](docs/WINDOWS_INSTALL.md), `docs/MAC_INSTALL.md`
- Cheklovlar — [docs/LIMITATIONS.md](docs/LIMITATIONS.md)
