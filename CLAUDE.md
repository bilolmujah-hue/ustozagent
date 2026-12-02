# CLAUDE.md — Sinf nazorat

Har sessiya boshida avval `docs/SPEC.md` (to'liq topshiriq) va `docs/ARCHITECTURE.md` ni o'qi.

## Tuzilma
- `server/` — FastAPI + WebSocket + aiogram bot (Railway, bitta instance). Kirish: `server.main:app`.
- `agent/` — o'quvchi notebookidagi dastur (Windows; keyin macOS). Kirish: `python -m agent`.
- `panel/` — ustoz Telegram Web App (sof HTML/CSS/JS), server `/panel` da beradi.
- `shared/protocol.py` — server va agent uchun umumiy protokol (kadr headeri, xabar turlari).
- `tools/` — simulyator, e2e tekshiruv, qo'lda test skriptlari. `tests/` — pytest.

## Buyruqlar (Windows, Git Bash yoki PowerShell)
- O'rnatish: `python -m venv .venv` → `.venv/Scripts/pip install -r requirements-dev.txt`
- Testlar: `.venv/Scripts/python -m pytest -q`
- E2E simulyatsiya: `.venv/Scripts/python tools/e2e_check.py` (server + 5 soxta agent + soxta ustoz)
- Lokal ishga tushirish: `tools/run_local.bat` (yoki `tools/run_local.sh`), panel: http://127.0.0.1:8000/panel/
- Agent (dev): `.venv/Scripts/python -m agent --server http://127.0.0.1:8000`
- Bloklash oynasi testi (Windows, 4 s): `.venv/Scripts/python tools/test_lock_windows.py --auto`
- Agent .exe: `tools/build_exe.bat [SERVER_URL] [VERSION]` → `build/dist/SinfNazorat.exe`; tekshiruv: `SinfNazorat.exe --selftest`
- O'z-o'zini o'rnatish jonli testi: `.venv/Scripts/python tools/test_selfinstall_exe.py <exe>` (soxta LOCALAPPDATA, test Run kaliti)
- Watchdog jonli testi: `.venv/Scripts/python tools/test_watchdog.py [--exe build/dist/SinfNazorat.exe]`
- Ilova nazorati qo'lda: `.venv/Scripts/python tools/test_apps_windows.py`
- O'rnatuvchi: `installer/windows/install.bat` / `uninstall.bat` (admin; `install.ps1 -DryRun` tizimga tegmaydi)
- Release: `git tag vX.Y.Z && git push origin vX.Y.Z` → GitHub Actions `.exe` + zip ni Releases ga qo'yadi
- Agent oynalari (serversiz): `.venv/Scripts/python tools/preview_agent_ui.py enroll|lock|indicator|share`; hujjat rasmlari `tools/render_agent_mockups.py` (faqat Pillow, ekran olinmaydi)
- Panel brauzerda: botda `/panel` → bir martalik havola → cookie sessiya (`server/websession.py`). Ekran ulashish: `docs/SCREEN_SHARE.md`
- Real notebook sinovi (LAN): `tools/run_test_server.bat` + `docs/TEST_STAGE5.md`
- Yangi qurilma: kodsiz → ustoz tasdig'i (`pending`), `ENROLL_CODE` → darhol. `/download` — GitHub Releases (GITHUB_TOKEN) dan keshlangan .exe
- Server deploy: `Dockerfile` + `railway.json` (Railway, Volume `/data`), yo'riqnoma `docs/RAILWAY.md`
- Muhit: lokal Python 32-bit; psutil faqat binary wheel (`--only-binary :all:`), VC++ build tools yo'q.

## Qat'iy qoidalar
- **Ekran rasmlarini HECH QACHON diskka yoki bazaga yozma** (serverda ham, agentda ham, testlarda ham). Faqat xotira.
- Token, `.env`, haqiqiy kalitlarni commit qilma. Har commitdan oldin `git status`.
- Commit xabari: `stage N: ...`. Har bosqich: pytest → e2e_check → commit → push → qisqa hisobot.
- 5-bosqichdan keyin real notebook testi natijasisiz 6-bosqichga o'tma.

## Kod uslubi
- Python 3.11+, type hintlar, qisqa funksiyalar, izohlar o'zbekcha bo'lishi mumkin.
- Foydalanuvchiga ko'rinadigan matnlar — o'zbek (lotin). Vaqt — `Asia/Tashkent`.
- Platformaga bog'liq kod (`agent/windows/`, `agent/mac/`) import vaqtida boshqa OS da yiqilmasin.
- Server jonli holati xotirada (`Hub`), doimiy ma'lumot SQLite da.
