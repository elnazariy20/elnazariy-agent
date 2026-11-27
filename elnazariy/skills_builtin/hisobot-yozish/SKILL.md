---
name: hisobot-yozish
description: Rasmiy Word hisobot/hujjat tuzish (sarlavha, boʻlimlar, jadval, xulosa) oʻzbek hujjat standartida
---
# Word hisobot yozish

1. `todo`: maʼlumot yigʻish → tuzilma → yozish → tekshirish.
2. Maʼlumotni oldin yigʻ: jadval boʻlsa `data_query`, matn boʻlsa `read_file` / `word_read`.
   Raqamlarni hech qachon oʻylab topma.
3. Tuzilma (odatda):
   - `heading` level 0 — hujjat nomi
   - `heading` level 1 — "1. Kirish", "2. Asosiy qism", "3. Xulosa"
   - `paragraph` align=justify — matn
   - `table` header=true — raqamlar jadvali
   - `bullets` / `numbered` — roʻyxatlar
4. `word_write` bilan BIR chaqiruvda butun hujjatni yoz (blocks roʻyxati).
   Uzun hujjat boʻlsa: birinchi qism `word_write`, keyingilari `append=true`.
5. `word_read` bilan natijani oʻqib tekshir: boʻlimlar tartibi, jadval raqamlari.
6. Matn sifati: oʻzbek adabiy tilida, lotin yozuvida (oʻ, gʻ), qisqa va aniq gaplar.
7. Mavjud hujjatni tahrirlash: `word_edit` (formatlash saqlanadi). Kirilldan lotinga: `word_convert`.
8. Javobda: fayl yoʻli va hujjat tuzilmasining qisqa mazmuni.
