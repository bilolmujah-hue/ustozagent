# Windows notebooklarga o'rnatish

Ikki usul bor. **A usuli** (o'quvchi o'zi, admin shart emas) — asosiy. **B usuli** (administrator, `install.bat`) —
maktab notebooklarida o'quvchi uni o'chira olmasligi kerak bo'lsa.

| | A. O'quvchi o'zi | B. Administrator |
|---|---|---|
| Kim o'rnatadi | O'quvchi, 3 qadam | Ustoz/admin, har notebookda |
| Admin paroli | Kerak emas | Kerak |
| Joyi | `%LOCALAPPDATA%\SinfNazorat\` | `C:\Program Files\SinfNazorat\` |
| Autostart | Joriy foydalanuvchi (`HKCU\…\Run`) | Har qanday foydalanuvchi (Task Scheduler, 5 daq. takror) |
| Ro'yxatdan o'tish | Foydalanuvchi uchun | Kompyuter uchun bitta |
| O'quvchi o'chira oladimi | Ha (lekin dars vaqtida ustozga xabar keladi) | Oddiy hisobda — yo'q |

---

## A. O'quvchi o'zi o'rnatadi (tavsiya etiladi)

### Ustoz: havolani tarqatish
Botda **`/havola`** yuboring (yoki panelda **➕ O'quvchi qo'shish**). QR kod va tayyor matn keladi —
uni sinf guruhiga **forward** qiling. Havola: `https://<server>/download` (qisqasi: `https://<server>/d`).

> Server `.exe` ni GitHub Releases dan oladi — Railway da `GITHUB_TOKEN` bo'lishi kerak ([RAILWAY.md](RAILWAY.md) §5).

### O'quvchi: 3 qadam
1. Notebookda havolani oching — `SinfNazorat.exe` yuklanadi.
2. Faylni ishga tushiring. **"Windows protected your PC"** chiqsa: **More info → Run anyway**.
   Brauzer "kam yuklab olinadigan fayl" desa: **Keep / Saqlash**.
3. Oynada **ism-familiyani** yozing va **Ro'yxatdan o'tish** ni bosing. Kod maydonini bo'sh qoldiring.
   "✅ So'rov yuborildi" chiqadi — oynani yopsa bo'ladi.

Dastur o'zini `%LOCALAPPDATA%\SinfNazorat\` ga ko'chiradi va kompyuter yoqilganda o'zi ishga tushadi.
Yuklab olingan faylni o'chirib yuborsa ham bo'ladi.

### Ustoz: qabul qilish
Botga **"📥 Aliyev Vali ulanmoqchi (Windows, 10:42)"** xabari keladi → **✅ Qabul** yoki **❌ Rad**.
Panelda ham tepada **📥 Kutilayotganlar** bo'limi chiqadi. Qabul qilinmaguncha notebook hech qanday buyruq olmaydi
va ekranini yubormaydi. Rad etilsa o'quvchida "Ustoz so'rovni rad etdi" oynasi chiqadi.
Tasdiqlanmagan so'rovlar 24 soatdan keyin o'zi o'chadi.

> `ENROLL_CODE` berilgan bo'lsa, o'quvchi shu kodni kiritib darhol (tasdiqsiz) qo'shilishi mumkin.

### Yangilash va o'chirish
- **Yangilash:** yangi versiyani havoladan yuklab, ishga tushirish kifoya — eski nusxani o'zi almashtiradi,
  ro'yxatdan o'tish saqlanadi.
- **O'chirish:** `%LOCALAPPDATA%\SinfNazorat\SinfNazorat.exe --uninstall` (Win+R ga yozing), keyin qurilmani
  paneldan o'chiring.

---

## B. Administrator o'rnatadi (`install.bat`)

1. GitHub → **Releases** → oxirgi versiya → `SinfNazorat-windows-X.Y.Z.zip` ni yuklab, fleshkaga oching.
   Ichida: `SinfNazorat.exe`, `install.bat`, `uninstall.bat`, `install.ps1`, `uninstall.ps1`, shu yo'riqnoma.
2. Notebookka **administrator** hisobi bilan kiring va `install.bat` ni ikki marta bosing → UAC: **Ha**.
   SmartScreen chiqsa: **More info → Run anyway**.
3. Skript: `C:\Program Files\SinfNazorat\` ga nusxalaydi (o'quvchi o'zgartira olmaydi), `C:\ProgramData\SinfNazorat\`
   yaratadi (agent `config.json` yozadi), Task Scheduler vazifasi `\SinfNazorat\SinfNazorat` (har qanday foydalanuvchi
   kirganda, oddiy huquq bilan; ikkala jarayon o'ldirilsa — 5 daqiqada qayta) va agentni ishga tushiradi.
4. Ro'yxatdan o'tish oynasida ism (yoki notebook raqami) yozing; kod bo'lsa kiriting, bo'lmasa ustoz qabul qiladi.
5. O'quvchilarga **oddiy (standart) hisob** bering — admin huquqli o'quvchi agentni o'chira oladi.

Server manzili `.exe` ichida (GitHub secret `AGENT_SERVER_URL`). Boshqa server: `install.bat -Server https://…`.
Admin o'rnatilgan kompyuterda o'quvchi havoladan yuklab olgan `.exe` ni ishga tushirsa — u o'zini ko'chirmaydi,
admin nusxasini ishga tushiradi.

- **Yangilash:** yangi zip bilan `install.bat` ni qayta ishga tushiring (ro'yxatdan o'tish saqlanadi).
- **O'chirish:** `uninstall.bat` (admin). Ro'yxat ma'lumotini saqlash: `uninstall.bat -KeepConfig`.

---

## Tekshirish (ikkala usulda)
- Task Manager → Details: 2–4 ta `SinfNazorat.exe` (agent + kuzatuvchi). Bittasini o'chirsangiz, 2–3 soniyada qaytadi.
- Panelda **▶ Dars boshlash** → soat yonidagi Sinf nazorat belgisi qizil bo'ladi va "Dars nazorati yoqildi" bildirishnomasi chiqadi
  (Windows 11 da belgi "^" ostida bo'lishi mumkin).
- Notebookni qayta yoqing → foydalanuvchi kirganda agent o'zi ishga tushadi (dars bo'lmasa ko'rinmaydi).

## Muammolar
| Belgi | Sabab / yechim |
|---|---|
| Havola "Yuklab olish hali sozlanmagan" | Railway da `GITHUB_TOKEN` yo'q ([RAILWAY.md](RAILWAY.md) §5) |
| Brauzer faylni bloklaydi | Edge/Chrome: yuklamalar → "…" → **Keep**. Imzosiz `.exe` uchun odatiy |
| Ro'yxatdan o'tish oynasi chiqmadi | Agent allaqachon ro'yxatdan o'tgan |
| "Ustoz so'rovni rad etdi" | Ismni to'g'ri yozib qayta yuboring |
| "Serverga ulanib bo'lmadi" | Internet; maktab firewalli `https://<server>` (443) ga ruxsat beradimi |
| Antivirus `.exe` ni o'chirdi | PyInstaller dasturlarida false-positive bo'ladi. Papkani istisnoga qo'shing |
| Panelda "offline" | Notebookda loglar: A — `%LOCALAPPDATA%\SinfNazorat\agent.log`, `guard.log`; B — xuddi shu joy (har foydalanuvchida) |

## Dasturchi uchun (repo ichidagi tekshiruv skriptlari)
- `tools\test_selfinstall_exe.py build\dist\SinfNazorat.exe` — A usuli jonli testi (soxta `%LOCALAPPDATA%`, test Run kaliti).
- `tools\test_watchdog.py --exe build\dist\SinfNazorat.exe` — watchdog.
- `tools\test_apps_windows.py`, `tools\test_lock_windows.py --auto`, `SinfNazorat.exe --selftest`.
