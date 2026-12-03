# Ma'lum cheklovlar va takomillashtirish takliflari

## Bloklash
- **Ctrl+Alt+Del** ni oddiy dastur bloklay olmaydi (Windows xavfsizlik ketma-ketligi). Undan Task Manager, foydalanuvchini
  almashtirish yoki chiqish mumkin. Bloklash oynasi doim tepada qoladi va fokusni qaytarib oladi, lekin Task Manager
  orqali agentni o'ldirish mumkin (watchdog 1–3 s da tiklaydi va qayta bloklaydi).
- Agent serverdan **60 soniya** xabar olmasa o'zini ochadi (o'quvchi abadiy qulflanib qolmasligi uchun; talab).
  O'quvchi Wi-Fi ni o'chirib 1 daqiqa kutsa — ochiladi; ustozga "aloqa uzildi" xabari boradi va Wi-Fi qaytishi
  bilan server agentni yana bloklaydi.
- UAC oynalari va "Secure Desktop" ustiga bloklash oynasi chiqa olmaydi.

## Shaffoflik belgisi
- Dars holati soat yonidagi tray ikonkasida (ekrandagi doimiy yozuv o'quvchilarni bezovta qilgani uchun olib tashlandi).
  Windows 11 yangi ikonkalarni odatda "^" ostiga yashiradi — shuning uchun dars boshida bildirishnoma ham chiqadi.
  O'quvchi "Fokus"/"Bezovta qilmang" rejimini yoqsa bildirishnoma ko'rinmasligi mumkin.
- Tray ishga tushmasa (explorer ishlamayapti, Mac) — avtomatik ravishda eski ekrandagi belgi ko'rsatiladi.

## O'rnatish va barqarorlik
- **Admin huquqli o'quvchi** agentni butunlay o'chira oladi (har ikkala usulda). O'quvchilarga standart hisob bering.
- **A usuli (o'quvchi o'zi o'rnatgan):** hamma narsa o'quvchi papkasida (`%LOCALAPPDATA%`) — u autostartni (`HKCU\…\Run`)
  o'chira oladi, `stop.flag` yarata oladi yoki faylni o'chira oladi. Bu usul **ishonchga asoslangan**; himoya —
  dars vaqtida agent 30 soniya uzilsa ustozga xabar keladi va qurilma panelda "offline" bo'ladi.
  Qat'iy nazorat kerak bo'lsa — B usuli (administrator, Program Files + Task Scheduler).
- A usulida autostart faqat o'rnatgan foydalanuvchi uchun; notebookda boshqa hisob bo'lsa — u ham o'rnatishi kerak.
  Ikkala jarayon bir vaqtda o'ldirilsa (`taskkill /f /im SinfNazorat.exe`), A usulida keyingi kirishgacha qaytmaydi,
  B usulida Task Scheduler 5 daqiqada qaytaradi.
- B usulida `C:\ProgramData\SinfNazorat\config.json` ni o'quvchi o'chira oladi (agent unga yozishi kerak). O'chirilsa agent
  ro'yxatdan o'tish oynasini ko'rsatadi; qayta so'rov ustoz tasdig'isiz o'tmaydi.
- Agent Windows xizmati emas — faqat foydalanuvchi tizimga kirganda ishlaydi (ekranni ko'rish uchun shunday bo'lishi shart).
- Server bitta instance (jonli holat xotirada). Redeploy paytida bir necha soniya uzilish bo'ladi; dars va bloklashlar
  tiklanadi, oxirgi thumbnaillar esa (diskka yozilmagani uchun) yo'qoladi va keyingi kadr bilan qaytadi.

## Ustoz tasdig'i
- Havola ochiq (`/download`) — `.exe` ni istalgan odam yuklab olishi va so'rov yuborishi mumkin. Himoya: so'rov ustoz
  qabul qilmaguncha hech narsa olmaydi va yubormaydi; bir vaqtda ≤40 ta kutilayotgan so'rov, IP bo'yicha 10 daqiqada
  ≤40 ta, 24 soatda tasdiqlanmasa o'chadi. Begona ism ko'rsangiz — ❌ Rad.
- Ism o'quvchi tomonidan yoziladi; noto'g'ri bo'lsa ⚙️ → O'quvchilar da tuzating.
- Sinf bitta NAT IP ortida: kimdir `ENROLL_CODE` ni 20 marta noto'g'ri tersa, shu IP dan yangi ro'yxatdan o'tish (kodli ham, kodsiz ham)
  10 daqiqaga bloklanadi (allaqachon ulangan agentlar va ustoz paneli ishlayveradi).

## Ilova nazorati
- Brauzerdagi saytlar faqat **oyna sarlavhasi** (faol tab nomi) orqali aniqlanadi. Fondagi tabdagi YouTube ko'rinmaydi,
  sarlavhasida sayt nomi bo'lmagan o'yinlar aniqlanmaydi.
- Qisqa so'zlar (`vk`, `.io`) faqat alohida so'z sifatida mos keladi.
- Jarayon nomini o'zgartirib (masalan, `roblox.exe` → `calc.exe`) jarayon tekshiruvini chetlab o'tish mumkin; sarlavha baribir tekshiriladi.
- Whitelist rejimida fon jarayonlari tekshirilmaydi (faqat faol oyna).

## Ekran
- DRM himoyalangan video (Netflix va h.k.) kadrda qora bo'lishi mumkin.
- Trafik: thumb ~15–30 KB / 2.5 s, faqat ekran o'zgarganda (22 notebook ≈ 0.1–0.3 MB/s); big ~60–150 KB / 0.7 s
  faqat ochilgan bitta notebookdan. Sekin internetda panel kechikadi (eski kadrlar tashlanadi).

## Tarmoq
- VPN/proksi yoki maktab firewall i WebSocket (WSS, 443) ni bloklasa agent ulanmaydi.

## Antivirus va imzo
- PyInstaller bilan yig'ilgan, imzosiz `.exe` ni ba'zi antiviruslar shubhali deb topadi; SmartScreen va brauzer
  "kam yuklanadigan fayl" deb ogohlantiradi. Yechim: istisno; uzoq muddatda — kod imzolash sertifikati.

## Mac
- Mac agent (9-bosqich) hali yo'q. Ulashish oynasi (Tk) Mac'da ham ochiladi, lekin klaviatura ushlagichi faqat Windows'da:
  Mac'da o'quvchi Cmd+Tab bilan oynadan chiqishi mumkin (oyna har soniyada qayta tepaga chiqariladi).

---

## Takomillashtirish takliflari
1. **Kod imzolash** (OV/EV sertifikat yoki Azure Trusted Signing) — SmartScreen va antivirus ogohlantirishlarini kamaytiradi.
2. **Mac agent** (9-bosqich): `screencapture`/`mss`, LaunchAgent, Screen Recording/Accessibility ruxsatlari.
3. **Sinflar/guruhlar**: bir nechta sinf, har ustozga o'z qurilmalari, jadval bo'yicha avtomatik dars boshlash.
4. **Brauzer kengaytmasi** — URL bo'yicha aniq aniqlash (fondagi tablar ham), faqat dars vaqtida.
5. **Windows xizmati + foydalanuvchi sessiya yordamchisi** — B usulida agentni oddiy foydalanuvchi o'ldira olmasligi uchun.
6. **Ustozdan o'quvchiga xabar** ("Diqqat, doskaga qarang") va ekranni hammaga namoyish qilish.
7. **Dars hisobotlari** — alertlar statistikasi (kadrlarsiz), CSV eksport.
8. **Qurilmani ism + sinf bo'yicha guruhlash** va panelda qidiruv.

## Ekran ulashish va brauzer paneli (v1.2.0)
- Ekran ulashish faqat kompyuterdagi Chrome/Edge/Firefox'da (`getDisplayMedia`); telefon va Telegram ichida yo'q.
- Butun kadr JPEG sifatida har notebookka alohida yuboriladi: video rejimi 20 notebookka ~58 Mbit/s talab qiladi,
  maktab interneti yetmasligi mumkin (batafsil `docs/SCREEN_SHARE.md`). Keyingi qadam: faqat o'zgargan bo'laklar (tile)
  yoki WebRTC SFU.
- Ovoz uzatilmaydi. Bir vaqtda faqat bitta ustoz ulasha oladi.
- Windows tizim panellari (masalan, oldindan ochilgan tezkor sozlamalar yoki bildirishnoma) bloklash/ulashish oynasi ustida
  qisqa vaqt ko'rinishi mumkin — oddiy dastur ularni yopa olmaydi.
- Brauzer sessiyasi 12 soat; ustoz `TEACHER_IDS` dan olib tashlansa darhol ishlamay qoladi. Kirish havolasini boshqalarga
  yubormang (5 daqiqa, bir marta).
