# 5-bosqich: real notebookda sinov

Maqsad: haqiqiy Windows notebookda **ekran ko'rinishi**, **bloklash** va **ochish** ishlashini tekshirish.
Telegram va Railway hali shart emas — sizning kompyuteringiz server bo'ladi, notebook Wi-Fi/LAN orqali ulanadi.

## Kerak
- Sizning kompyuteringiz (repo shu yerda, `.venv` o'rnatilgan) — **server + panel**.
- Bitta Windows notebook — **agent**. Ikkalasi bitta tarmoqda (bir xil Wi-Fi).
- `build\dist\SinfNazorat.exe` (yig'ilgan; qayta yig'ish: `tools\build_exe.bat`).

## Qadamlar
1. Kompyuteringizda: `tools\run_test_server.bat` ni ishga tushiring.
   - Oynada `http://192.168.x.x:8000` ko'rinishidagi manzil chiqadi — yozib oling.
   - Windows Firewall so'rasa — **Private networks** ga ruxsat bering.
   - Brauzerda panel ochiladi (http://127.0.0.1:8000/panel/).
2. `SinfNazorat.exe` ni fleshka orqali notebookka ko'chiring va ishga tushiring.
   - SmartScreen ogohlantirsa: **More info → Run anyway** (imzo yo'q — 7-bosqichda hujjatlanadi).
3. Notebookda ro'yxatdan o'tish oynasi chiqadi:
   - Server manzili: 1-qadamdagi `http://192.168.x.x:8000`
   - Ism: masalan `Test notebook`
   - Kod: `test-kod`
4. Panelda karta paydo bo'ladi (yashil nuqta = online). **▶ Dars boshlash** ni bosing.

## Tekshiriladigan narsalar (natijani menga yozing)
| # | Harakat | Kutilgan natija |
|---|---|---|
| 1 | Dars boshlandi | Soat yonidagi Sinf nazorat belgisi qizil bo'ladi, "Dars nazorati yoqildi" bildirishnomasi chiqadi |
| 2 | Panelda karta | 2–3 s ichida notebook ekrani thumbnail ko'rinadi, ekranda biror narsa o'zgarsa yangilanadi |
| 3 | Kartani bosing | Katta ko'rinish, ~1 s da yangilanadi; yopilganda kartaga qaytadi |
| 4 | **🔒 Blokla** | Notebookda butun ekran (barcha monitorlar) qora: "Notebook bloklandi. Ustoz ruxsat bergunicha kuting." |
| 5 | Bloklangan paytda notebookda bosing: Win, Alt+Tab, Alt+F4, Alt+Esc, Ctrl+Esc, Ctrl+Shift+Esc | Hech biri ishlamasligi kerak |
| 6 | Ctrl+Alt+Del | Ishlaydi — bu Windows cheklovi (oddiy dastur bloklay olmaydi) |
| 7 | **🔓 Och** | Bloklash darhol yo'qoladi |
| 8 | Bloklab, notebookda Task Manager orqali `SinfNazorat.exe` ni o'chirib, qayta ishga tushiring | Qayta ulanganda darhol yana bloklanadi (watchdog 7-bosqichda) |
| 9 | Bloklab turib **⏹ Dars tugatish** | Notebook ochiladi, qizil belgi yo'qoladi, panelda kadrlar to'xtaydi |
| 10 | Yuqori DPI (125–150%) yoki 2 monitor bo'lsa | Bloklash oynasi butun ekranni to'liq qoplaydimi? |

Menga yuboring: har bir band uchun ✅/❌, notebook modeli/Windows versiyasi, ekran masshtabi (Display → Scale),
va muammo bo'lsa `%LOCALAPPDATA%\SinfNazorat\agent.log` fayli.

## Sinovdan keyin tozalash
- Notebookda: `SinfNazorat.exe` ni yoping (Task Manager) va `C:\ProgramData\SinfNazorat` papkasini o'chiring.
- Kompyuterda: `data\test.db` ni o'chirishingiz mumkin.
