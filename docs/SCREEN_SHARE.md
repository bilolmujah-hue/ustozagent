# Ustoz ekranini ulashish

Ustoz kompyuterdagi brauzerda (Chrome/Edge) panelni ochib, **Ekranimni ulashish** ni bosadi — brauzer qaysi
ekran/oynani ko'rsatishni so'raydi va tanlangan zahoti o'quvchilar notebookida to'liq ekranli "Ustoz ekrani" oynasi
ochiladi (oraliq oyna yo'q). Tepadagi tugma — **darsdagilarning hammasiga**; o'quvchilarni tanlab, pastdagi suzuvchi
paneldagi **Ekranimni ko'rsat** — **faqat tanlanganlarga** (ulashish davom etayotganda bosilsa — kimga ko'rsatilishi
yangilanadi). Telegram ichidagi panelda "Bu funksiya kompyuterdagi brauzerda ishlaydi" va **Kompyuterda ochish** chiqadi.

**Jonli efir paneli** (ulashish paytida tepada): qizil «JONLI EFIR», davomiylik (`03:12`), kimga ko'rsatilayotgani,
**`12/14 ko'rmoqda`** (bosilsa — kim ko'rayotgani / yuklanmoqda / offline ro'yxati), **1-kadr 0.2 s** (o'lchangan
kechikish), o'lcham va trafik (`1920×1080 · ~80 KB/s`), **Matn / Video** sifat almashtirgich, **Kartalar** (ulashish
paytida o'quvchilar ekrani ham kelsin), **To'xtatish** (yoki **Esc**).

## Nega ishlamagan edi (3-bosqich, isbotlangan)

Lokal sinovda haqiqiy agent oynasi (1-kadr 347 ms) va Chrome'dagi haqiqiy panel (`getDisplayMedia`) ishladi —
muammo o'quvchilardagi **v1.2.0 agentida** edi:

1. Server ulashish boshlanishi bilan `share active` va **darhol** birinchi kadrni yuboradi.
2. v1.2.0 dekoderi kadr oyna ochilishidan oldin kelsa uni **tashlab yuborardi** (`if not sizes: continue`)
   va oyna ochilganda qayta uyg'onmasdi.
3. Panel kadrni faqat ustoz ekrani **o'zgarganda** yuboradi → statik slaydda o'quvchi "Ustoz ekrani ochilmoqda…"
   qora ekranida qotib qolardi (sichqoncha qimirlagandagina rasm chiqardi).

Isbot: bir xil ketma-ketlik (avval kadr, keyin oyna) — v1.2.0 dekoderi 0 ta kadr ko'rsatdi, hozirgisi 1 ta.

**Tuzatish:** agent dekoderi v2.0.0+ da kadrni oyna ochilguncha saqlaydi. O'quvchilar yangilanmaguncha ham ishlashi
uchun server 1-kadr ekranda ko'ringanini tasdiqlamagan agentga oxirgi kadrni 1.5 / 3 / 4.5 s da qayta yuboradi
(eng ko'pi 3 marta; tasdiqlagan yangi agentlarga qo'shimcha trafik yo'q).

## Xavfsizlik: o'quvchi qulflanib qolmaydi

| Holat | Natija |
|---|---|
| Ustoz «To'xtatish» / Esc / brauzerning "Ulashishni to'xtatish" | hamma oyna darhol yopiladi, klaviatura ochiladi |
| Ustoz brauzeri yopildi / uzildi | server ulashishni darhol to'xtatadi |
| Ustoz brauzeri javob bermay qoldi | 60 s (ping yo'q) → server ulashishni to'xtatadi |
| Agent ↔ server aloqasi uzildi | oyna darhol yopiladi |
| Server javob bermaydi (yarim ochiq ulanish) | 20 s jimlik → oyna yopiladi; 60 s → bloklash ochiladi, dars rejimi tugaydi |
| `LESSON_MAX_MINUTES` tugadi | server darsni tugatadi; server javob bermasa ham agent o'z muddatida ochiladi |

## Nega `getDisplayMedia` (brauzer), alohida desktop dastur emas

* Ustoz hech narsa o'rnatmaydi — Chrome/Edge/Firefox (Windows, Mac, Linux) da bir bosish; qaysi ekran yoki oyna
  ko'rsatilishini brauzer o'zi so'raydi (maxfiylik: tasodifan boshqa oyna ko'rinmaydi).
* Ekran kadri ustoz brauzerida JPEG ga siqiladi — server faqat uzatadi (qayta siqmaydi, diskka yozmaydi).
* Kamchiligi: Telegram ichidagi panelda ishlamaydi (WebView `getDisplayMedia` bermaydi) — panel "Kompyuterda ochish"
  ni taklif qiladi. Desktop dastur faqat brauzer umuman yo'q bo'lsa kerak bo'lardi.

## Qanday ishlaydi

```
Ustoz brauzeri                      Server (Railway)                    O'quvchi notebooklari
getDisplayMedia → canvas → JPEG ──▶ faqat xotirada oxirgi kadr ──▶ har biriga (darsda, online,
(o'zgarmagan kadr yuborilmaydi)     dars davomida, maqsadlarga       maqsadda) → to'liq ekranli oyna
```

* **Brauzer** (`panel/share.js`): `start()` faqat ekranni oladi; panel `share_start` yuboradi va `go()` — **birinchi
  kadr shu zahoti** yuboriladi. Keyin har **100 ms** da 192×108 nusxa oxirgi *yuborilgan* kadr bilan solishtiriladi:
  piksellarning ≥2% i o'zgarsa (slayd/sahifa almashdi) — **darhol** (≥120 ms oraliq bilan); kichik o'zgarish (kursor,
  yozish) — preset fps bilan; **o'zgarish yo'q — hech narsa yuborilmaydi**. Taymer Worker ichida (fon tabida ham
  sekinlashmaydi), kadr `MediaStreamTrackProcessor` (Chrome) yoki `<video>` dan. Tarmoq sekin bo'lsa
  (`bufferedAmount` > 1.5 MB) kadr keyingi tikka qoladi; kadr 560 KB dan katta bo'lsa sifat pasayadi va asta tiklanadi.
* **Sifat:** **Matn** (standart) — 1920 px gacha (kattalashtirilmaydi), JPEG 0.78, kichik o'zgarishlar 2 kadr/s:
  kod va mayda matn o'qiladi. **Video** — 1280 px, 0.60, 5 kadr/s. Ulashish davomida almashtirsa bo'ladi.
* **Server** (`Hub.teacher_frame`): faqat dars davomida, faqat ulashayotgan ustozdan, ≤600 KB, ≤8 kadr/s (burst 16).
  Oxirgi kadr xotirada (kech ulangan / dars davomida qo'shilgan agent darhol ko'rsin), ulashish tugashi bilan
  o'chiriladi. Har agentga "faqat eng oxirgi kadr" navbati — sekin notebook kadr to'plamaydi. Faqat **darsdagi**
  o'quvchilarga; darsda bo'lmaganlarga hech narsa yuborilmaydi.
* **Agent** (`agent/ui_share.py`): `share` xabari kelishi bilan oyna darhol ochiladi — «Ustoz ekrani yuklanmoqda…»;
  kadr kelishi bilan almashadi. Har monitorda doim tepadagi oyna, tepada kichik "Ustoz ekrani" yorlig'i.
  Bloklashdagi himoya: `overrideredirect`, fokusni qaytarib olish, Win/Alt+Tab/Alt+F4 hook. Bloklash oynasi (va tray
  ishlamasa — zaxira "Dars nazorati yoqilgan" belgisi) uning ustida turadi. Birinchi kadr ekranda chizilgach agent
  `share_status{showing, shown}` yuboradi — server kechikishni hisoblaydi (panelda **1-kadr … s**).
* **Yopilish:** ustoz "To'xtatish"/Esc bosadi, brauzerda "Ulashishni to'xtatish" bosiladi, ustoz brauzeri uziladi
  (tab yopildi, internet), dars tugaydi, o'quvchi darsdan chiqariladi, bot `/ulashish_toxtat`, yoki agentning server
  bilan aloqasi uziladi.
* **Trafik tejash:** ulashish paytida ko'rayotgan agentlar thumbnail yubormaydi (rejim `idle`); ustoz "Kartalar" ni
  yoqsa qaytadi. Katta ko'rinish (bitta o'quvchini ochish) baribir ishlaydi.
* Hech narsa diskka yoki bazaga yozilmaydi.

## Kechikish: sabablar va o'lchovlar (v1.3.0)

**v1.2.0 dagi kechikish sabablari** (kod tahlili + o'lchov):

1. **Agent birinchi kadrni yo'qotardi.** `ShareDecoder` monitor o'lchamlari hali yo'q bo'lsa (oyna Tk oqimida hali
   ochilmagan) kadrni tashlab yuborardi. Kech ulangan yoki dars davomida qo'shilgan agentga server `share` xabari va
   oxirgi kadrni ketma-ket yuboradi — kadr deyarli har doim oynadan oldin kelardi. Brauzer faqat *o'zgargan* kadrni
   yuborgani uchun, ustoz ekrani qimirlamasa o'quvchi «ochilmoqda…» ni **ustoz sichqonchani qimirlatguncha** ko'rardi.
   Endi kadr oyna ochilishini kutadi (`test_share_decoder_keeps_frame_until_window_opens`).
2. **Brauzer birinchi kadrni ~500 ms kutardi:** taymer 2 kadr/s, birinchi tik intervaldan keyin; `share_start` esa
   manba to'liq ochilgandan keyin yuborilardi. Endi `share_start` ekran tanlangan zahoti, 1-kadr birinchi `VideoFrame`
   kelishi bilan.
3. **Agent UI navbati har 100 ms da o'qilardi** (oyna ochilishi va har kadr +0–100 ms). Endi 30 ms (`DRAIN_MS`).

**O'lchovlar** (Windows 11, lokal server; 2026-12-02):

| Qism | v1.2.0 | v1.3.0 | Qanday o'lchandi |
|---|---|---|---|
| Brauzer: ekran tanlandi → 1-kadr yuborildi | **550–606 ms** (1600 px, 128 KB) | **88–257 ms**, odatda ~100 ms (1920 px, 203 KB) | Chrome (Playwright), 1920×1080 sintetik kod sahnasi `captureStream`, 5 marta |
| Panel: tugma bosildi → 10 ta soxta notebookda 1-kadr | — | **118–323 ms**, o'rtacha 180 ms | o'sha + 10 ta `AgentClient` (simulyator), server `latency_max_ms` |
| Haqiqiy agent oynasi: `share_start` → 1920×1080 kadr Tk'da chizildi | 1-kadr yo'qolishi mumkin edi (1-band) | **94–151 ms**, median 122 ms | `tools/measure_share.py` (ShareView: JPEG dekodlash + moslash + chizish, 5 soxta + 1 haqiqiy agent, 7 marta) |

Ya'ni lokal tarmoqda **tugmadan o'quvchi ekranigacha ~0.2–0.4 s**. Railway orqali bunga internet kechikishi qo'shiladi
(ustoz → server va server → maktab, odatda 2 × 50–150 ms). Haqiqiy darsdagi qiymat panelda ko'rinadi (**1-kadr … s**)
va server logida (`ulashish: <ism> da 1-kadr N ms`).

O'lchovni qaytarish: `python tools/measure_share.py --runs 5 --sim 5` (`--visible` — oynani ekranda kichik ko'rsatish).

## Trafik hisobi (20 ta notebook)

Bitta kadr hajmi (JPEG): matnli slayd/kod 1920×1080 ("Matn") ≈ **90–220 KB** (zich kod ~200 KB), video 1280×720 ≈
**60–130 KB**. Server har kadrni har bir ko'rayotgan notebookka alohida yuboradi, shuning uchun
**chiquvchi trafik = kadr hajmi × kadr/s × notebooklar soni**. Ustozdan serverga faqat bitta nusxa keladi.

| Holat | Kadr/s (o'rtacha) | Bitta notebook | 20 notebook (server → sinf) | 45 daqiqa | Railway egress* |
|---|---|---|---|---|---|
| Statik slayd, slayd ~20 s da almashadi, kursor kam | ~0.05 | ~8 KB/s | ~160 KB/s (1.3 Mbit/s) | ~0.4 GB | ~$0.02 |
| Slayd + kursor bilan tushuntirish | ~0.5 | ~75 KB/s | ~1.5 MB/s (12 Mbit/s) | ~4 GB | ~$0.20 |
| Kod yozish (doim o'zgaradi, 2 kadr/s, ~200 KB) | 2 | ~400 KB/s | ~8 MB/s (64 Mbit/s) | ~21 GB | ~$1.05 |
| Video, "Video" rejimi (5 kadr/s, ~90 KB) | 5 | ~450 KB/s | ~9 MB/s (72 Mbit/s) | ~24 GB | ~$1.20 |

\* Railway chiquvchi trafik narxi ~**$0.05/GB** (narxni railway.com/pricing da tekshiring). Kiruvchi trafik
(ustoz → server, agent → server) bepul. Hobby rejadagi $5 oylik kredit server + trafikni qoplaydi: masalan, oyiga
40 dars, har birida 10 daqiqa slayd + 5 daqiqa video ≈ 40 × (0.9 + 2.7) GB ≈ 145 GB ≈ **$7** — ya'ni videoni
ko'p ulashsangiz kredit tugashi mumkin. Faqat slayd/kod (har darsda ~15 daqiqa) ≈ 40 × 1–5 GB ≈ $2–10.

Taqqoslash uchun: oddiy kuzatuv (thumbnail'lar, server → ustoz paneli) ≈ 20 × 6 KB/s = 120 KB/s ≈ 0.3 GB / 45 daq.
Ulashish paytida bu trafik o'chadi (agar ustoz "Kartalar" ni yoqmasa).

**Maktab interneti** — muhimroq cheklov: video rejimi sinfga ~72 Mbit/s (kod yozish ~64 Mbit/s) kiruvchi oqim talab qiladi. Maktab
kanali 20–50 Mbit/s bo'lsa kadrlar kechikadi (server sekin notebook uchun eski kadrlarni tashlaydi, lekin
umumiy kanal to'lib qoladi). Tavsiya: videoni qisqa ko'rsating yoki faqat tanlangan o'quvchilarga ulashing; kanal tor bo'lsa "Video" rejimi
(1280 px) trafikni ~2 marta kamaytiradi;
uzun videoni doskada (proyektorda) ko'rsatish yaxshiroq. Panel ulashish paytida joriy oqimni ko'rsatadi
(`… KB/s`); umumiy chiquvchi trafik ≈ shu son × ko'rayotgan notebooklar soni.

**Keyingi takomillashtirish:** butun kadr o'rniga faqat o'zgargan bo'laklarni (tile) yuborish — kod yozish va
kursor harakatida trafikni 5–20 marta kamaytiradi; WebRTC SFU (masalan, LiveKit) — video uchun H.264/VP8
(10 barobar ixcham), lekin alohida server kerak.

## Sinash

1. Server + 3 soxta agent: `tools/run_local.bat`, panel `http://127.0.0.1:8000/panel/` (DEV bypass).
2. "Dars boshlash" → "Ekranimni ulashish" → brauzer oynasida ekran/oyna tanlang (yoki o'quvchilarni tanlab,
   pastdagi panelda "Ekranimni ko'rsat"). Jonli efir panelida "1-kadr … s" — kechikish.
3. Real notebookda: o'quvchi ekranida to'liq ekranli oyna, tepada "Ustoz ekrani"; Alt+Tab/Win ishlamaydi.
4. "To'xtatish", Esc yoki tabni yopish → notebookda oyna darhol yopiladi. Favqulodda: botda `/ulashish_toxtat`.
5. Agent oynasini serversiz ko'rish: `python tools/preview_agent_ui.py share`.
