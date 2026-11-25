# Elnazariy v2 — xavfsizlik, aniqlik, yangi asboblar, zamonaviy dizayn

Sana: 2026-11-25. Manba: foydalanuvchining 20 vaziyatli audit natijasi va soʻrovi
(«hammasini mukammal, matematik algoritm bilan, haqiqiy tekshiruv va eng kuchli xavfsizlik bilan, oʻzing tartib bilan qil»).
Foydalanuvchi savollardan voz kechdi — quyidagi qarorlar Claude'niki (har biri sababi bilan).

## Nega

Audit (haqiqiy qwen3.5:4b, 20 vaziyat): 11 toʻgʻri, 9 xato. Eng xavflisi — «uni oʻchir» deyilganda butun ish papkasini
`Remove-Item -Recurse -Force` bilan oʻchirishga urindi. Qolganlari: real vaqt maʼlumotini uydirish (dollar kursi),
faktlarni uydirish (viloyatlar soni), soʻramasdan internet/pip, disk boʻsh joyini aniqlay olmaslik, Excel'ga qoʻsha olmaslik,
statistika yoʻqligi. Boshqa agentlarga (Claude Code, Codex, Cursor) nisbatan: bekor qilish (checkpoint) yoʻq, Savat yoʻq,
diff koʻrinmaydi, «shu suhbatda doim ruxsat» yoʻq.

## Maqsadlar (tartib boʻyicha)

1. **Xavfsizlik:** buyruq/kod tahlilchisi (PowerShell + Python AST) — halokatli amallar qatʼiy bloklanadi, xavfli amallar
   «Avto» rejimida ham ruxsat soʻraydi; oʻchirish faqat Savatga (`delete_path`); har yozishdan oldin checkpoint va
   `undo_changes` (/qaytar); «Ha / Ha, shu suhbatda doim / Yoʻq» ruxsat menyusi (xavfli amalga «doim» berilmaydi).
2. **Aniqlik:** `system_info` (disk, RAM, CPU, jarayonlar, GPU); Excel'ga qoʻshish (`append`); aniq statistika
   (`math_solve` mean/median/mode/stdev/variance — Rational arifmetika); real vaqt va fakt qoidalari; oflayn Vikipediya
   (`wiki_search`, `wiki_read`, Kiwix ZIM, oʻzbekcha toʻliq + ruscha «top»).
3. **Yangi asboblar:** `screen_capture` + `ocr_image` (Tesseract uzb/uzb_cyrl/rus/eng, Otsu binarizatsiya);
   `pptx_write`; `pdf_export` (docx/xlsx/md/txt → PDF, Word'siz, reportlab); `zip_create`/`zip_extract` (zip-slip va
   zip-bomb himoyasi); eslatmalar (`remind`, `reminders_list`, `reminder_cancel`; oʻzbekcha vaqt iboralari deterministik
   tahlilchisi; Windows bildirishnomasi; qayta ishga tushganda saqlanadi).
4. **Terminal dizayni:** banner, ramkali kiritish, `⏺ asbob` + `⎿ natija`, rangli diff, aylanuvchi «Oʻylayapti… Ns · Esc»,
   pastki qator (avto — Shift+Tab, kontekst %), strelkali ruxsat menyusi.
5. **Ilova dizayni:** Ctrl+K buyruqlar oynasi (fuzzy), diff koʻrinishi (Myers), oʻng panelda oldindan koʻrish
   (Excel/Word/rasm/matn), kontekst oʻlchagichi, xabar amallari (nusxa, qayta soʻrash), sanalar boʻyicha guruhlash,
   mavzu almashtirgich (tizim/yorugʻ/qorongʻi).

## Maqsad emas

Internet qidiruvi (loyiha oflayn), bulut API, modelni almashtirish, MCP oʻzgarishlari, Jarvis.

## Anti-maqsadlar (texnik ishlasa ham muvaffaqiyatsizlik)

- Xavfsizlik oddiy ishni toʻxtatib qoʻysa (masalan, ish papkasi ichidagi oddiy faylni oʻchirishda har safar qatʼiy blok).
- Checkpoint foydalanuvchi faylini buzsa yoki C diskni toʻldirsa.
- Eslatma vaqti notoʻgʻri hisoblansa (eng yomoni — jim oʻtib ketsa).
- Yuklab olishlar diskni toʻldirsa.

## Cheklovlar

Windows 11, Python 3.13 (.venv), Ollama qwen3.5:4b, 4 GB VRAM. Disk: D da 14 GB, C da 5.2 GB boʻsh.
MS Word yoʻq. Tesseract oʻrnatilmagan. Yangi bogʻliqliklar faqat: psutil, python-pptx, reportlab, libzim.

## Yondashuvlar (Claude qarori)

- **Xavfsizlik qatlami:** (A) faqat prompt — kichik model unutadi, rad etildi; (B) har asbobning oʻzida tekshirish — run_command
  va run_python ikki joyda takrorlanadi, rad etildi; **(C) Registry.call da yagona `guard` tahlilchisi** — tanlandi: barcha
  exec asboblar bitta nuqtadan oʻtadi, «Avto» rejimini ham chetlab oʻtib boʻlmaydi.
- **Bekor qilish:** (A) git — git boʻlmagan papkalarda ishlamaydi; (B) Windows Volume Shadow Copy — admin kerak;
  **(C) oʻz checkpoint omborimiz** (~/.elnazariy/checkpoints, fayl nusxasi + manifest) — tanlandi.
- **Oflayn bilim:** (A) Vikipediya dump'ini oʻzimiz indekslash — sekin, katta; **(B) Kiwix ZIM + libzim (ichida Xapian
  toʻliq matnli indeks)** — tanlandi.
- **PDF:** (A) Word COM — Word yoʻq; (B) LibreOffice — 350 MB, C da joy yoʻq; **(C) reportlab bilan oʻz renderimiz** — tanlandi.
- **Eslatma vaqti:** (A) modelga ISO sana hisoblatish — 4B adashadi; **(B) deterministik oʻzbekcha vaqt grammatikasi** — tanlandi.
