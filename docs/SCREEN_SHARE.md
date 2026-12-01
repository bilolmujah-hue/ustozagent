# Ustoz ekranini ulashish

Ustoz kompyuterdagi brauzerda (Chrome/Edge) panelni ochib, **📺 Ekranimni ulashish** ni bosadi — o'quvchilar
notebookida to'liq ekranli "Ustoz ekrani" oynasi ochiladi. Telegram ichidagi panelda bu tugma o'rniga
"Bu funksiya kompyuterdagi brauzerda ishlaydi" va **🖥 Kompyuterda ochish** havolasi chiqadi.

## Qanday ishlaydi

```
Ustoz brauzeri                      Server (Railway)                    O'quvchi notebooklari
getDisplayMedia → canvas → JPEG ──▶ faqat xotirada oxirgi kadr ──▶ har biriga (tasdiqlangan, online,
(o'zgarmagan kadr yuborilmaydi)     dars davomida, maqsadlarga       tanlangan) → to'liq ekranli oyna
```

* **Brauzer** (`panel/share.js`): kadr Worker taymeri bilan olinadi (fon tabida ham sekinlashmaydi),
  `MediaStreamTrackProcessor` (Chrome) yoki `<video>` dan. 192×108 nusxada piksel farqi bo'lmasa — kadr
  yuborilmaydi. Tarmoq sekin bo'lsa (`bufferedAmount` > 1.5 MB) kadr tashlanadi; kadr 560 KB dan katta bo'lsa
  sifat pasayadi va keyin asta-sekin tiklanadi.
* **Rejimlar:** "Slayd, kod, matn" — 1600 px gacha, JPEG 0.70, 2 kadr/s. "Video" — 1280 px, 0.60, 4 kadr/s.
* **Server** (`Hub.teacher_frame`): faqat dars davomida, faqat ulashayotgan ustozdan, ≤600 KB, ≤6 kadr/s.
  Oxirgi kadr xotirada (kech ulangan agent darhol ko'rsin), ulashish tugashi bilan o'chiriladi.
  Har agentga "faqat eng oxirgi kadr" navbati — sekin notebook kadr to'plamaydi.
* **Agent** (`agent/ui_share.py`): har monitorda doim tepadagi oyna, tepada kichik "Ustoz ekrani" yorlig'i.
  Bloklashdagi himoya: `overrideredirect`, fokusni qaytarib olish, Win/Alt+Tab/Alt+F4 hook.
  Bloklash oynasi va "Dars nazorati yoqilgan" belgisi uning ustida turadi.
* **Yopilish:** ustoz "To'xtatish" bosadi, brauzerda "Ulashishni to'xtatish" bosiladi, ustoz brauzeri uziladi
  (tab yopildi, internet), dars tugaydi, bot `/ulashish_toxtat`, yoki agentning server bilan aloqasi uziladi.
* **Trafik tejash:** ulashish paytida ko'rayotgan agentlar thumbnail yubormaydi (rejim `idle`); ustoz
  "Thumbnaillar" belgisini yoqsa qaytadi. Katta ko'rinish (bitta o'quvchini ochish) baribir ishlaydi.
* Variantlar: hammaga yoki tanlangan o'quvchilarga; ulashish davomida maqsadni o'zgartirish mumkin.
* Hech narsa diskka yoki bazaga yozilmaydi.

## Trafik hisobi (20 ta notebook)

Bitta kadr hajmi (JPEG): matnli slayd/kod 1600×900 ≈ **60–150 KB** (zich kod ~140 KB), video 1280×720 ≈
**60–130 KB**. Server har kadrni har bir ko'rayotgan notebookka alohida yuboradi, shuning uchun
**chiquvchi trafik = kadr hajmi × kadr/s × notebooklar soni**. Ustozdan serverga faqat bitta nusxa keladi.

| Holat | Kadr/s (o'rtacha) | Bitta notebook | 20 notebook (server → sinf) | 45 daqiqa | Railway egress* |
|---|---|---|---|---|---|
| Statik slayd, slayd ~20 s da almashadi, kursor kam | ~0.05 | ~5 KB/s | ~100 KB/s (0.8 Mbit/s) | ~0.3 GB | ~$0.01 |
| Slayd + kursor bilan tushuntirish | ~0.5 | ~50 KB/s | ~1 MB/s (8 Mbit/s) | ~2.7 GB | ~$0.14 |
| Kod yozish (doim o'zgaradi, 2 kadr/s, ~140 KB) | 2 | ~280 KB/s | ~5.6 MB/s (45 Mbit/s) | ~15 GB | ~$0.76 |
| Video, "Video" rejimi (4 kadr/s, ~90 KB) | 4 | ~360 KB/s | ~7.2 MB/s (58 Mbit/s) | ~19 GB | ~$0.97 |

\* Railway chiquvchi trafik narxi ~**$0.05/GB** (narxni railway.com/pricing da tekshiring). Kiruvchi trafik
(ustoz → server, agent → server) bepul. Hobby rejadagi $5 oylik kredit server + trafikni qoplaydi: masalan, oyiga
40 dars, har birida 10 daqiqa slayd + 5 daqiqa video ≈ 40 × (0.6 + 2.2) GB ≈ 110 GB ≈ **$5.5** — ya'ni videoni
ko'p ulashsangiz kredit tugashi mumkin. Faqat slayd/kod (har darsda ~15 daqiqa) ≈ 40 × 1–5 GB ≈ $2–10.

Taqqoslash uchun: oddiy kuzatuv (thumbnail'lar, server → ustoz paneli) ≈ 20 × 6 KB/s = 120 KB/s ≈ 0.3 GB / 45 daq.
Ulashish paytida bu trafik o'chadi (agar ustoz "Thumbnaillar" ni yoqmasa).

**Maktab interneti** — muhimroq cheklov: video rejimi sinfga ~58 Mbit/s kiruvchi oqim talab qiladi. Maktab
kanali 20–50 Mbit/s bo'lsa kadrlar kechikadi (server sekin notebook uchun eski kadrlarni tashlaydi, lekin
umumiy kanal to'lib qoladi). Tavsiya: videoni qisqa ko'rsating yoki "Tanlangan o'quvchilarga" ulashing;
uzun videoni doskada (proyektorda) ko'rsatish yaxshiroq. Panel ulashish paytida joriy oqimni ko'rsatadi
(`… KB/s`); umumiy chiquvchi trafik ≈ shu son × ko'rayotgan notebooklar soni.

**Keyingi takomillashtirish:** butun kadr o'rniga faqat o'zgargan bo'laklarni (tile) yuborish — kod yozish va
kursor harakatida trafikni 5–20 marta kamaytiradi; WebRTC SFU (masalan, LiveKit) — video uchun H.264/VP8
(10 barobar ixcham), lekin alohida server kerak.

## Sinash

1. Server + 3 soxta agent: `tools/run_local.bat`, panel `http://127.0.0.1:8000/panel/` (DEV bypass).
2. "Dars boshlash" → "📺 Ekranimni ulashish" → "Ulashishni boshlash" → brauzer oynasida ekran/oyna tanlang.
3. Real notebookda: o'quvchi ekranida to'liq ekranli oyna, tepada "Ustoz ekrani"; Alt+Tab/Win ishlamaydi.
4. "To'xtatish" yoki tabni yopish → notebookda oyna darhol yopiladi. Favqulodda: botda `/ulashish_toxtat`.
5. Agent oynasini serversiz ko'rish: `python tools/preview_agent_ui.py share`.
