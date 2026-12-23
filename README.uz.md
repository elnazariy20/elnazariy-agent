# Elnazariy — shaxsiy oflayn AI agent

Internetsiz ishlaydigan shaxsiy yordamchi: `qwen3.5:4b` (Ollama) + kuchli asboblar.
PowerShell'dan ham, ilova oynasidan ham ishlatiladi; suhbatlar ikkalasida bir xil saqlanadi.

## Ishga tushirish

```powershell
cd D:\Projects\biror-papka
elnazariy            # shu papkada yangi suhbat: ilova oynasi + terminal
elnazariy app        # faqat ilova oynasi (yoki ish stolidagi "Elnazariy" yorlig'i)
elnazariy --no-gui   # faqat terminal
```

Terminal buyruqlari: `/yordam`, `/yangi`, `/avto`, `/model NOM`, `/skill NOM`, `/xotira`, `/papka`, `/chiqish`.
Tugmalar: `Esc` yoki `Ctrl+C` — javobni toʻxtatish, `Shift+Tab` — avto-ruxsatni almashtirish, `Tab` — toʻldirish,
`Alt+Enter` — yangi qator, `@fayl` — fayl/rasm biriktirish.
Ruxsat menyusi: `1` — ha, `2` — shu suhbatda doim, `3` — yoʻq (yoki ↑↓ + Enter).

Ilova oynasida: `Ctrl+K` — buyruqlar palitrasi, oʻng panelda fayllarni oldindan koʻrish (Excel/Word/rasm/matn),
oʻzgarishlar diff koʻrinishida, kontekst oʻlchagichi, mavzu (tizim/yorugʻ/qorongʻi).

## Nimalar qila oladi

| Soha | Asboblar |
|---|---|
| Fayl va papkalar | read_file, list_dir, glob, grep, write_file, edit_file, make_dir, delete_path (Savatga), undo_changes |
| Kompyuter holati | system_info: disk, RAM, jarayonlar/ochiq oynalar, GPU |
| Oflayn Vikipediya | wiki_search, wiki_read (oʻzbekcha toʻliq + ruscha «top», Kiwix ZIM) |
| Ekran va rasm | screen_capture, view_image, ocr_image (Tesseract) |
| Taqdimot, PDF, arxiv | pptx_write, pdf_export (docx/xlsx/md/txt → PDF), zip_create, zip_extract |
| Eslatmalar | remind, reminders_list, reminder_cancel («ertaga soat 9 da», «30 daqiqadan keyin») |
| Matematika (aniq, SymPy) | math_solve: tenglama/sistema, tengsizlik, hosila, integral, limit, qator, ODE, matritsa, sonlar, statistika (mean/median/mode/stdev/variance — aniq arifmetika) |
| Katta jadvallar (DuckDB) | data_profile, data_query (SQL, millionlab qator), data_export (xlsx/csv/parquet) |
| Word / Excel | word_read/write/edit, excel_read/write (`append` — mavjud jadvalga qoʻshish) — formatlash saqlanadi, yozilgach tekshiriladi |
| O'zbek tili | uz_convert, word_convert, excel_convert (kirill ↔ lotin) |
| Kod sifati va xavfsizlik | lint (ruff), security_scan (bandit + maxfiy kalit skaneri), deps_audit, run_tests |
| Bajarish | run_command (PowerShell), run_python (pandas, numpy, matplotlib…) |
| Reja va yordamchi | todo, delegate (yordamchi agent) |
| Qidiruv | search_docs / index_folder (ma'no bo'yicha, lokal embedding) |
| Xotira, skilllar, MCP | remember, load_skill, MCP serverlari (`~/.elnazariy/mcp.json`) |

## Xavfsizlik

- Fayl yozish va buyruq bajarish **ruxsat so'raydi** (to'liq argumentlar bilan): «ha», «shu suhbatda doim» yoki «yo'q».
  Xavfli amallarga (oʻchirish, internet, oʻrnatish, tizim buyruqlari) «doim» berilmaydi, «Avto» rejimida ham soʻraladi.
- **Guard**: har buyruq va Python kodi bajarishdan oldin tahlil qilinadi (PowerShell + Python AST); halokatli amallar
  (butun papkani `Remove-Item -Recurse`, diskni formatlash va h.k.) qat'iy bloklanadi.
- **Savat**: oʻchirish faqat `delete_path` orqali — fayl Windows Savatiga tushadi, ish papkasi ildizi va himoyalangan papkalar tegilmaydi.
- **Checkpoint va qaytarish**: har yozish/oʻchirishdan oldin nusxa olinadi (`~/.elnazariy/checkpoints`, ≤ 1 GB).
  Xato boʻlsa «qaytar» deb yozing — `undo_changes` oxirgi navbat oʻzgarishlarini tiklaydi.
- Internetga ulanish va dastur oʻrnatish (pip, winget) faqat foydalanuvchi aniq soʻrasa; real vaqt ma'lumotini (kurs, ob-havo) model uydirmaydi.
- Agent faqat ochilgan papka ichida yozadi; `~/.claude` faqat o'qiladi; `.credentials.json`, `id_rsa` kabi
  kalit fayllari hech qachon ochilmaydi.
- Server faqat `127.0.0.1` da; begona saytlar ulana olmaydi (Origin/Host tekshiruvi).
- Ilova model javobidagi HTML'ni bajarmaydi; bajariluvchi fayllarni ochmaydi.

## Qoʻshimcha oʻrnatish

- **Oflayn Vikipediya**: `.venv\Scripts\python.exe -P scripts\wiki_download.py D:\Projects\elnazariy-voice-data\wiki --max-gb 2`
  (Kiwix ZIM yuklaydi, `sha256` tekshiradi, `config.toml` ga `wiki_dir` yozadi).
- **OCR**: `winget install -e --id UB-Mannheim.TesseractOCR --silent` va `uzb`, `uzb_cyrl`, `rus`, `eng` tessdata fayllari.
- **Eslatmalar**: vaqti kelganda ilovada va Windows bildirishnomasida chiqadi; ilova qayta yoqilganda saqlanib qoladi.

## Sozlamalar — `~/.elnazariy/`

- `config.toml` — masalan `model = "qwen3.5:4b"`, `num_ctx = 8192`, `think = true`
- `memory.md` — doimiy xotira · `skills/<nom>/SKILL.md` — o'z skilllaringiz
- `tools/*.py` — o'z asboblaringiz (`@tool` dekoratori bilan) · `mcp.json` — MCP serverlari

## Dasturchi uchun

```powershell
.venv\Scripts\python.exe -m pytest -q          # ~1300 ta Python testi
cd ui; npm test; npm run build                  # 45 ta vitest + ilova build (React + TypeScript)
.venv\Scripts\python.exe evals\run_evals.py     # haqiqiy model bilan 26 ta sinov (Ollama kerak)
powershell -ExecutionPolicy Bypass -File scripts\install.ps1   # o'rnatish
```
