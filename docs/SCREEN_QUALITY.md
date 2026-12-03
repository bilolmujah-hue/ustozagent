# O'quvchi ekranini tiniq ko'rsatish (2-bosqich)

## Xiralik sabablari (o'lchangan)

Test: 1920×1080 matnli "IDE" ekrani (Consolas 14px), Pillow bilan chizilgan — haqiqiy ekran olinmagan.
Har variant siqiladi, ochiladi va ustoz ko'radigan o'lchamga (katta ko'rinish ≈ 1700 px) cho'ziladi. O'tkirlik —
qirralar dispersiyasi, asl rasmga nisbatan.

| Variant | Hajm | Siqish | PSNR | O'tkirlik |
|---|---|---|---|---|
| **Eski:** 1024px BILINEAR, JPEG q60 4:2:0 | 30 KB | 43 ms | 28.0 dB | **20%** |
| Faqat sifat: 1024px q85 4:4:4 | 61 KB | 15 ms | 28.6 dB | 22% |
| Faqat o'lcham: 1920px q60 4:2:0 | 114 KB | 5 ms | 35.2 dB | 89% |
| **Yangi:** 1920px JPEG q80 4:4:4 | 198 KB | 9 ms | 37.3 dB | **88%** |
| 1920px WebP q80 | 82 KB | 188 ms | 36.7 dB | 87% |

1. **Asosiy sabab — o'lcham.** Katta ko'rinish 1024px ga kichraytirilib, panelda 1.7–2× cho'zilardi: 14px harf
   7px ga tushib, keyin qayta kattalashtirilardi. Sifatni oshirish deyarli yordam bermaydi (20% → 22%).
2. **Kartochka** 320px q45 va `object-fit: cover` (ekran chetlari kesilardi) → o'tkirlik 23%.
3. **Yangilanmay qolish.** O'zgarishni aniqlash xeshi 32×18 / 16 daraja edi: bitta harf o'zgarishi 200 holatdan
   faqat 24 tasida sezildi, `x * 2 → x * 3` — 0/100. Ustoz 30 s gacha (majburiy yangilanish) eski ekranni ko'rardi.
4. **300 KB kadr chegarasi** 1920px kadrda sifatni majburan pasaytirardi.
5. **Sekin ustoz internetida** brauzer navbatida 48 tagacha kadr to'planardi (katta kadrlarda o'nlab soniya kechikish).

## Yechim

| | Eski | Yangi |
|---|---|---|
| Katta ko'rinish (faqat ustoz ochgan bitta noutbuk) | 1024px q60 4:2:0, ≤0.7 s | **1920px q80 4:4:4**, ≤0.7 s (≈1.4 kadr/s, faqat o'zgarganda) |
| Kartochka (grid) | 320px q45, cover | **480px LANCZOS q60**, `contain` (ekran to'liq ko'rinadi) |
| O'zgarishni aniqlash | 32×18, 16 daraja | **240×135**, kvantlashsiz (199/200 bitta-harf o'zgarishi seziladi, ~5 ms) |
| Kadr chegarasi | 300 KB | 900 KB (oshsa sifat 80→65→50) |
| Ustozga katta kadr navbati | 48 kadrgacha | **faqat eng oxirgisi** (`WsPeer.send_big`) |
| Faol oyna | yo'q | ilova + sarlavha kartochkada, ochiq oynalar ro'yxati katta ko'rinishda |

Kattaroq ekran (2560×1600) 1920 ga BILINEAR bilan (nisbat 1.33 — LANCZOS dan 2× tez, farq sezilmaydi),
kartochka LANCZOS bilan (4× kichraytirishda matn chiziqlari saqlanadi) kichraytiriladi.

**Faol oyna.** Agent dars vaqtida har 2 s faol oynani (ilova nomi + sarlavha), har 10 s ko'rinib turgan oynalar
sarlavhasini o'qiydi (allaqachon ilova nazorati uchun o'qilardi) va **faqat o'zgarganda** `activity` xabarini yuboradi.
Server uni faqat xotirada, faqat dars a'zosi uchun va faqat o'sha sinf ustoziga beradi; dars tugashi yoki darsdan
chiqarish bilan o'chiriladi.

## Nega JPEG, WebP ham, WebRTC ham emas

* **WebP** 2.4× kichik, lekin siqish 20× sekin (188 ms vs 9 ms, kuchli kompyuterda). Zaif o'quvchi noutbukida
  (Celeron) bu ~0.5 s/kadr — katta ko'rinish qotadi va o'quvchi kompyuteri sekinlashadi. Trafik cheklov emas (pastda).
* **WebRTC (H.264/VP8 video)**: (1) maktab NAT/firewall ortida TURN server kerak — Railway UDP bermaydi, alohida
  TURN (coturn) serveri va xarajat; (2) Python agentda `aiortc` + FFmpeg (32-bit Windows wheel muammolari, .exe
  hajmi +40 MB); (3) video kodek past bitreytda matnni "yuvadi" — dasturlash darsida 1–2 kadr/s tiniq JPEG
  (4:4:4) 30 kadr/s xira videodan foydaliroq. Silliq video (YouTube) kuzatish maqsad emas.
  WebRTC kelajakda faqat "jonli silliq ko'rinish" kerak bo'lsa, ixtiyoriy rejim sifatida qo'shilishi mumkin.

## 24 noutbukli sinf uchun yuklama

O'lchangan kadr hajmlari (1920×1080 sahnalar):

| Sahna | Kartochka 480 | Katta 1920 |
|---|---|---|
| IDE / kod | 5 KB | 88–200 KB |
| Brauzer, hujjat, slayd | 9–10 KB | 100–116 KB |
| Rasmli sahifa | 15 KB | 256 KB |

* **Grid (24 kartochka):** har biri ≤ 1 kadr / 2.5 s, faqat ekran o'zgarganda.
  Eng yomoni 24 × 15 KB / 2.5 s ≈ 144 KB/s ≈ **1.2 Mbit/s**; odatda 0.3–0.6 Mbit/s (eski: ≤ 0.4 Mbit/s).
* **Katta ko'rinish (bitta noutbuk):** ≤ 1.4 kadr/s × 100–256 KB ≈ **1.1–2.9 Mbit/s** (yozish paytida),
  statik ekranda ~0 (30 s da bitta majburiy kadr).
* **Jami bitta ustozga:** eng yomoni ≈ 4 Mbit/s, odatda 1.5–2 Mbit/s. Maktab yuklash (upload) kanali ham shuncha
  (har noutbuk faqat o'z kadrini yuboradi). Sekin ustoz internetida eski katta kadrlar tashlanadi — kechikish o'smaydi.
* **Railway trafigi:** 45 daqiqalik dars ≈ 0.5–1.3 GB (eng yomoni), bir nechta parallel darsda ko'paytiriladi.
* **O'quvchi CPU:** thumb rejimida 2.5 s da bir marta: ekran olish + 240×135 xesh (~5 ms) + 480px (~10 ms).
  Katta ko'rinishda 0.7 s da: + 1920px JPEG (~10 ms). Zaif noutbukda 3× hisoblaganda ~7% bitta yadro.
* **Server CPU:** kadrlarni ochmaydi/qayta siqmaydi — faqat header almashtirib uzatadi.

## Cheklovlar

* Ko'p monitorli noutbukda faqat asosiy monitor ko'rsatiladi (avvalgidek).
* Matn tiniqligi o'quvchi ekranining o'z o'lchamiga bog'liq: 1366×768 ekran 1366px da yuboriladi (kattalashtirilmaydi).
* Eski agentlar (v2.0.0 va undan oldingi) yangi .exe o'rnatilguncha eski sifatda yuboradi.
