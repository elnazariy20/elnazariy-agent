---
name: bag-topish
description: Loyihada bag (xato) topish va tuzatish — tizimli, sababni topib, test bilan tasdiqlab
---
# Bag topish va tuzatish

Qoida: SABABNI toʻpmasdan tuzatma. Taxminiy "tuzatish" — yangi bag.

1. `todo` bilan reja: koʻrinish → takrorlash → sabab → tuzatish → tekshirish.
2. Tuzilmani bil: `list_dir` (depth=2), README / ELNAZARIY.md ni oʻqi.
3. Avtomatik tekshiruv: `lint` — aniqlanmagan nomlar (F821), ishlatilmagan importlar, B-xatolar (mutable default, ...).
4. Testlar bor boʻlsa: `run_tests` — qaysi test yiqilayotganini va xato matnini koʻr.
5. Xato matni / traceback'dagi fayl va qatorni `read_file` (offset bilan) oʻqi.
   Funksiya qayerda ishlatilishini `grep` bilan top.
6. Sababni bir gap bilan yoz: "X funksiya Y holatda Z qiladi, chunki ...".
7. Tuzatish: `edit_file` bilan eng kichik oʻzgarish. Bir vaqtda bitta oʻzgarish.
8. TEKSHIR: `run_tests` (yoki `run_python` bilan kichik sinov). Oʻtmasa — 5-qadamga qayt.
9. Hisobot: bag nima edi, sababi, qaysi fayl:qator oʻzgardi, tekshiruv natijasi.

Tez-tez uchraydigan baglar: off-by-one (range, <=), None tekshiruvi, mutable default argument,
butun son boʻlish (//), satr/son aralash, fayl kodlash (utf-8), istisnoni jim yutish (except: pass).
