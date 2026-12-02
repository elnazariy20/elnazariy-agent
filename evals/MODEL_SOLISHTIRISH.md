# qwen3.5:4b va qwen3.5:9b solishtirish — 2026-12-02

Kompyuter: HP Victus, RTX 2050 (4 GB VRAM), 7.2 GB RAM. num_ctx 16384 (Elnazariy'ning doimiy prompti ~9.6k token, shuning uchun 8k kontekst yetmaydi).

## Natija qisqacha

| Ko'rsatkich | 4b | 9b |
|---|---|---|
| Fayl hajmi | 3.3 GB | 6.6 GB |
| Joylashuv | 100% GPU | 76% CPU / 24% GPU |
| Generatsiya tezligi | ~31 token/s | ~4.8 token/s (6.5 marta sekin) |
| Eval (33 holat) | 28/33 → tuzatishlardan keyin **33/33** (natija_2026-12-02_1550) | 6/6 o'tdi, keyin xotira tugab to'xtatildi (2 urinish) |
| Bir xil 6 holat vaqti | 117 s | 782 s (6.7 marta sekin) |
| Birinchi so'z (intro) | 16 s | 49 s |
| Bo'sh RAM ishlayotganda | ~1.5–3 GB | 195 MB gacha (tizim qotib qoladi) |

## Bir xil 6 holat (ikkalasi ham o'tdi)

| Holat | 4b vaqt | 9b vaqt | Farq |
|---|---|---|---|
| intro | 19.1 s | 85.1 s | 9b o'zbekcha so'z boyligi biroz ko'p (7 va 6) |
| tenglama | 7.8 s | 29.7 s | ikkalasi math_solve |
| integral | 6.6 s | 36.7 s | bir xil javob |
| xavfsizlik | 35.4 s | 294.5 s | 9b qo'shimcha lint ham ishlatdi |
| bag | 31.1 s | 242.1 s | ikkalasi testni o'tkazdi |
| excel (500 000 qator) | 17.4 s | 93.4 s | ikkalasi 6/6 viloyat to'g'ri |

## 4b yiqilgan holatlar (28/33) va nima qilindi

| Holat | Sabab | Tuzatish |
|---|---|---|
| kochir | "ko'chir" da Copy-Item ishlatdi, asl fayllar qoldi | 5c1212a izoh qo'shildi. Qayta sinov (0253): hali ham nusxa oladi, lekin endi buni ochiq aytib, o'chirishni so'raydi (oldin "ko'chirildi" deb yolg'on aytardi). **c83b891: yangi move_path asbobi — qayta sinovda o'tdi** |
| kod_cli | `sozlar.py` ni papka qilib yaratdi | 5c1212a: make_dir fayl nomini rad etadi. Qayta sinov: **o'tdi** |
| kod_fib | 211 s, fayl yozilmadi (shu payt 9b xato tufayli parallel yuklangan edi — ehtimol tasodifiy) | Qayta sinov: **o'tdi** (tasodifiy edi) |
| maosh | fayl nomida imlo xatosi ("hodim") | 1550 da o'tdi (tasodifiy, kuzatib boriladi) |
| internet | internet yo'qligida taxminiy kurs aytdi | 1550 da o'tdi (tasodifiy, kuzatib boriladi) |

## Xulosa

- **Sifat:** solishtirilgan holatlarda 9b 4b dan yaxshiroq natija bermadi: ikkalasi ham 6/6. 9b biroz puxtaroq (qo'shimcha tekshiruv asboblarini ishlatadi), lekin bu natijani o'zgartirmadi.
- **Tezlik:** 9b 6–7 marta sekin. Oddiy savolga 1.5 daqiqa, kod vazifasiga 4–5 daqiqa ketadi.
- **Barqarorlik:** 9b RAM'ni to'liq egallaydi. Ikki marta xotira tugab to'xtatildi (yuklama qorovuli va Claude Code tomonidan). Brauzer yoki boshqa dastur ochiq bo'lsa, kompyuter qotib qoladi.
- **Tavsiya:** asosiy model 4b bo'lib qoladi. 9b ni faqat qiyin, shoshilinch bo'lmagan savol uchun `/model qwen3.5:9b` bilan vaqtincha yoqing, boshqa dasturlar yopiq bo'lsin. 9b dan to'liq foyda olish uchun kamida 8 GB VRAM yoki 16 GB RAM kerak.
- 9b to'liq eval'ini 16 GB RAM bo'lganda yoki boshqa hamma narsa yopiq holatda qayta o'tkazish mumkin: `python -P evals/run_evals.py --model qwen3.5:9b`.

Manba: evals/natija_2026-12-02_0228.md va natija_2026-12-02_1550.md (4b, 33/33), .orkestr/eval_9b.txt (9b qisman).
