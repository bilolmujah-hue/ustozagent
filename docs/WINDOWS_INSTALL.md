# Windows notebooklarga o'rnatish

## 1. Dasturni olish
GitHub → **Releases** → oxirgi versiya → `SinfNazorat-windows-X.Y.Z.zip` ni yuklab oling va fleshkaga oching.
Ichida: `SinfNazorat.exe`, `install.bat`, `uninstall.bat`, `install.ps1`, `uninstall.ps1`, shu yo'riqnoma.

> Server manzili `.exe` ichiga build vaqtida yozilgan (GitHub secret `AGENT_SERVER_URL`).
> Agar secret qo'yilmagan bo'lsa: `install.bat -Server https://sizning-server.up.railway.app`.

## 2. O'rnatish (har bir notebookda, ~1 daqiqa)
1. Notebookka **administrator** hisobi bilan kiring (yoki admin parolini biling).
2. Papkadagi `install.bat` ni ikki marta bosing → "Ha" (UAC).
   - SmartScreen "Windows protected your PC" desa: **More info → Run anyway** (dastur imzolanmagan).
3. Skript quyidagilarni qiladi:
   - `C:\Program Files\SinfNazorat\SinfNazorat.exe` ga nusxalaydi (o'quvchi o'zgartira olmaydi);
   - `C:\ProgramData\SinfNazorat\` yaratadi (agent shu yerga `config.json` yozadi);
   - Task Scheduler vazifasi `\SinfNazorat\SinfNazorat`: **har qanday foydalanuvchi tizimga kirganda**,
     oddiy huquq bilan (admin emas), ikkala jarayon ham o'chirilsa — har 5 daqiqada qayta ishga tushiradi;
   - agentni darhol ishga tushiradi.
4. **Ro'yxatdan o'tish oynasi** chiqadi: o'quvchi ism-familiyasi (yoki notebook raqami) va ustoz bergan
   ro'yxatdan o'tish kodi (`ENROLL_CODE`). Panelda yangi karta paydo bo'ladi.
   - Oyna administrator hisobida ochilgan bo'lsa ham bo'ladi: `config.json` kompyuter uchun bitta,
     o'quvchi hisobida qayta so'ralmaydi.

## 3. Tekshirish
- Task Manager → Details: ikkita (yoki to'rtta) `SinfNazorat.exe` — agent va kuzatuvchi (watchdog).
  Bittasini o'chirsangiz, ikkinchisi 1–3 soniyada qayta ishga tushiradi.
- Panelda **▶ Dars boshlash** → notebook ekranining pastki o'ng burchagida qizil ● "Dars nazorati yoqilgan".
- Notebookni qayta yoqing → o'quvchi hisobiga kirganda agent o'zi ishga tushadi (dars bo'lmasa ko'rinmaydi).

## 4. Yangilash
Yangi versiya zip ini oching va `install.bat` ni qayta ishga tushiring. Ro'yxatdan o'tish ma'lumotlari saqlanadi.

## 5. O'chirish
`uninstall.bat` (admin) — vazifa, jarayonlar, `C:\Program Files\SinfNazorat` va `C:\ProgramData\SinfNazorat`
o'chiriladi. Ro'yxatdan o'tish ma'lumotini saqlab qolish: `uninstall.bat -KeepConfig`.
Keyin ustoz panelida (Sozlamalar → O'quvchilar) qurilmani o'chiring.

## 6. Muammolar
| Belgi | Sabab / yechim |
|---|---|
| Ro'yxatdan o'tish oynasi chiqmadi | Agent allaqachon ro'yxatdan o'tgan. Qayta o'tkazish: `uninstall.bat` → `install.bat` |
| "Serverga ulanib bo'lmadi" | Internet, server manzili (`C:\ProgramData\SinfNazorat\config.json` → `server_url`) |
| Antivirus `.exe` ni o'chirdi | PyInstaller dasturlarida false-positive bo'ladi. `C:\Program Files\SinfNazorat` ni istisnoga qo'shing |
| Panelda "offline" | Notebookda `%LOCALAPPDATA%\SinfNazorat\agent.log` va `guard.log` ni ko'ring |

## Qo'lda tekshiruv skriptlari (dasturchi uchun, repo ichida)
- `tools\test_watchdog.py --exe build\dist\SinfNazorat.exe` — watchdog (agent/guard qayta tiklanishi, stop.flag).
- `tools\test_apps_windows.py` — ilova nazorati (faol oyna, fon jarayonlari).
- `tools\test_lock_windows.py --auto` — bloklash oynasi.
- `SinfNazorat.exe --selftest` — `.exe` ichidagi modullar (log: `%LOCALAPPDATA%\SinfNazorat\agent.log`).
