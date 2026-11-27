---
name: excel-tahlil
description: Katta jadval (CSV/Excel, minglab-millionlab qator) tahlili va natijani Excel'ga chiqarish
---
# Excel / jadval tahlili

Maqsad: maʼlumotni MODEL oʻqimaydi — DuckDB hisoblaydi, sen faqat natijani tushuntirasan.

1. `todo` bilan reja tuz (3-5 qadam).
2. `data_profile` — fayl tuzilishini bil: ustun nomlari, turlari, boʻsh qiymatlar, qatorlar soni.
   Excel boʻlsa va bir nechta varaq boʻlsa, avval `excel_read` bilan varaqlar roʻyxatini koʻr.
3. `data_query` — savolga mos SQL yoz:
   - guruhlash: `SELECT viloyat, sum(summa) AS jami FROM 'fayl.csv' GROUP BY viloyat ORDER BY jami DESC`
   - Excel varagʻi: `FROM 'fayl.xlsx#Varaq1'`
   - kirill/boʻsh joyli ustun: `"Ҳудуд"`, `"Jami summa"`
   - oʻrtacha/foiz: `round(avg(x), 2)`, `round(100.0 * sum(x) / (SELECT sum(x) FROM 'f.csv'), 1)`
   - sana boʻyicha: `date_trunc('month', sana)`, `strftime(sana, '%Y-%m')`
4. Natijani tekshir: jami summa asl fayldagi umumiy yigʻindiga tengmi? (`SELECT sum(summa) FROM ...`)
5. Faylga chiqarish: `data_export` (sql, out_path='hisobot/natija.xlsx'). Sarlavha qalin va filtrli boʻladi.
6. Qoʻlda tuzilgan kichik jadval kerak boʻlsa: `excel_write` (formulalar: `{"D2": "=B2*C2"}`).
7. Javobda: asosiy raqamlar, xulosa (eng katta/kichik, tendensiya) va yaratilgan fayl yoʻli.

Hech qachon raqamlarni taxmin qilma yoki oʻzing qoʻshma — har bir raqam SQL natijasidan boʻlsin.
