# Panel dizayni — 3 ta konsepsiya (5a bosqich, tanlash uchun)

Statik HTML (haqiqiy panel kodi emas), 20 ta o'quvchi (7-A: 17, 7-B: 3), 2 bloklangan, 2 ogohlantirish, 2 offline,
3 darsda emas. O'quvchi "ekranlari" brauzerda canvas'da chiziladi — hech qanday haqiqiy ekran rasmi yo'q.
Har sahifa `?s=idle|lesson|select|share` (B da yana `cmdk`) va `&theme=dark|light` oladi.

| | Konsepsiya | Tavsif |
|---|---|---|
| **A** | [Command center](a-command-center.html) | Linear uslubidagi boshqaruv markazi: chapda doimiy sidebar (Dars, O'quvchilar, Guruhlar, Ogohlantirishlar, Sozlamalar + dars kartochkasi taymer bilan), markazda zich grid, o'ngda yig'iladigan voqealar paneli. Ko'p ma'lumot bir qarashda, katta monitor va kunlik og'ir ish uchun; telefonda pastki tab-bar. |
| **B** | [Spotlight](b-spotlight.html) | Vercel/Raycast uslubi: qora fon, deyarli bo'sh tepa panel, katta kartalar (ism rasm ustida), barcha amallar ⌘K buyruq oynasi va suzuvchi panel orqali. Ulashish — tepada "orolcha" (jonli efir, kim ko'rmoqda, To'xtatish/Esc); eng toza va tez, lekin amallar yashirinroq. |
| **C** | [Sinf xaritasi](c-sinf-xaritasi.html) | Mening taklifim: o'quvchilar sinfdagi haqiqiy partalar bo'yicha (4 qator × 3 parta × 2 o'rin) joylashadi, tepada "Doska" — dars holati va ulashish shu yerda (ulashilganda doska binafsha "jonli efir"ga aylanadi). Pastda macOS uslubidagi dock; ustoz "3-qator, chapdan 2-o'quvchi"ni ekrandan bir zumda topadi, yorug' mavzu asosiy. |

## Skrinshotlar (`shots/`)

Nomlash: `<konsepsiya>-<holat>-<kenglik>[-mavzu].png`. Holatlar: `idle` — dars yo'q, `lesson` — dars ketyapti,
`select` — 4 ta tanlangan + suzuvchi panel, `share` — ekran ulashish, `cmdk` — buyruq oynasi (faqat B).
Kengliklar 2560 / 1440 / 390 (telefon, 2×). 1440 da ikkinchi mavzu ham bor (A, B: `-light`; C: `-dark`).

| | Dars yo'q | Dars | Tanlash | Ulashish | Telefon |
|---|---|---|---|---|---|
| A | [1440](shots/a-idle-1440.png) | [1440](shots/a-lesson-1440.png) · [2560](shots/a-lesson-2560.png) · [yorug'](shots/a-lesson-1440-light.png) | [1440](shots/a-select-1440.png) | [1440](shots/a-share-1440.png) · [2560](shots/a-share-2560.png) | [dars](shots/a-lesson-390.png) · [tanlash](shots/a-select-390.png) |
| B | [1440](shots/b-idle-1440.png) | [1440](shots/b-lesson-1440.png) · [2560](shots/b-lesson-2560.png) · [yorug'](shots/b-lesson-1440-light.png) | [1440](shots/b-select-1440.png) · [⌘K](shots/b-cmdk-1440.png) | [1440](shots/b-share-1440.png) · [2560](shots/b-share-2560.png) | [dars](shots/b-lesson-390.png) · [tanlash](shots/b-select-390.png) |
| C | [1440](shots/c-idle-1440.png) | [1440](shots/c-lesson-1440.png) · [2560](shots/c-lesson-2560.png) · [qorong'i](shots/c-lesson-1440-dark.png) | [1440](shots/c-select-1440.png) | [1440](shots/c-share-1440.png) · [2560](shots/c-share-2560.png) | [dars](shots/c-lesson-390.png) · [tanlash](shots/c-select-390.png) |

Qayta olish: repo ildizida `python -m http.server 8765`, keyin `npm i playwright-core` va
`node docs/design/shoot.mjs http://127.0.0.1:8765 [a,b,c]` (o'rnatilgan Chrome ishlatiladi).
