# Ma'lum cheklovlar

> 10-bosqichda to'ldiriladi. Hozircha 5–7-bosqichlarda aniqlanganlar.

## Bloklash
- **Ctrl+Alt+Del** ni oddiy dastur bloklay olmaydi (Windows xavfsizlik ketma-ketligi). Undan Task Manager ochilishi
  mumkin, lekin bloklash oynasi doim tepada qoladi va fokusni qaytarib oladi.
- Administrator huquqli o'quvchi agentni butunlay o'chira oladi. O'quvchilarga **oddiy (standart) hisob** bering.

## Watchdog va autostart
- Agent o'quvchi huquqi bilan ishlaydi, shuning uchun o'quvchi ikkala jarayonni bir vaqtda o'ldira oladi
  (`taskkill /f /im SinfNazorat.exe`). Bunda: Task Scheduler 5 daqiqada qayta ishga tushiradi, dars vaqtida esa
  30 soniyadan keyin ustozga "⚠️ … agent o'chdi / aloqa uzildi" xabari keladi.
- `C:\ProgramData\SinfNazorat\config.json` ni o'quvchi o'chira oladi (agent unga yozishi kerak). O'chirilsa agent
  ro'yxatdan o'tish oynasini ko'rsatadi va kodsiz ulanmaydi — panelda qurilma offline bo'ladi.
- Agent faqat foydalanuvchi tizimga kirganda ishlaydi (Windows xizmati emas) — ekranni ko'rish uchun shunday bo'lishi shart.

## Ilova nazorati
- Brauzerdagi saytlar faqat **oyna sarlavhasi** (faol tab nomi) orqali aniqlanadi. Fondagi tabdagi YouTube ko'rinmaydi.
- Qisqa so'zlar (`vk`, `.io`) faqat alohida so'z sifatida mos keladi; sarlavhasida sayt nomi bo'lmagan o'yinlar aniqlanmaydi.
- Jarayon nomini o'zgartirib (masalan, `roblox.exe` → `calc.exe`) blocklistni chetlab o'tish mumkin, lekin sarlavha baribir tekshiriladi.
- Whitelist rejimida fon jarayonlari tekshirilmaydi (faqat faol oyna).

## Tarmoq
- VPN/proksi yoki maktab firewall i WebSocket (WSS) ni bloklasa agent ulanmaydi.

## Antivirus
- PyInstaller bilan yig'ilgan, imzosiz `.exe` ni ba'zi antiviruslar shubhali deb topadi va SmartScreen ogohlantiradi.
  Yechim: istisnoga qo'shish; uzoq muddatda — kod imzolash sertifikati.
