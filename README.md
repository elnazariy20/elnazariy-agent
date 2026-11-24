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
Ruxsat so'ralganda: `h` — ha, `y` — yo'q. Ishlayotganda `Ctrl+C` — to'xtatish.

## Nimalar qila oladi

| Soha | Asboblar |
|---|---|
| Fayl va papkalar | read_file, list_dir, glob, grep, write_file, edit_file, make_dir |
| Matematika (aniq, SymPy) | math_solve: tenglama/sistema, tengsizlik, hosila, integral, limit, qator, ODE, matritsa, sonlar |
| Katta jadvallar (DuckDB) | data_profile, data_query (SQL, millionlab qator), data_export (xlsx/csv/parquet) |
| Word / Excel | word_read/write/edit, excel_read/write — formatlash saqlanadi, yozilgach tekshiriladi |
| O'zbek tili | uz_convert, word_convert, excel_convert (kirill ↔ lotin) |
| Kod sifati va xavfsizlik | lint (ruff), security_scan (bandit + maxfiy kalit skaneri), deps_audit, run_tests |
| Bajarish | run_command (PowerShell), run_python (pandas, numpy, matplotlib…) |
| Reja va yordamchi | todo, delegate (yordamchi agent) |
| Qidiruv | search_docs / index_folder (ma'no bo'yicha, lokal embedding) |
| Xotira, skilllar, MCP | remember, load_skill, MCP serverlari (`~/.elnazariy/mcp.json`) |

## Xavfsizlik

- Fayl yozish va buyruq bajarish **har safar ruxsat so'raydi** (to'liq argumentlar bilan).
- Agent faqat ochilgan papka ichida yozadi; `~/.claude` faqat o'qiladi; `.credentials.json`, `id_rsa` kabi
  kalit fayllari hech qachon ochilmaydi.
- Server faqat `127.0.0.1` da; begona saytlar ulana olmaydi (Origin/Host tekshiruvi).
- Ilova model javobidagi HTML'ni bajarmaydi; bajariluvchi fayllarni ochmaydi.

## Sozlamalar — `~/.elnazariy/`

- `config.toml` — masalan `model = "qwen3.5:4b"`, `num_ctx = 8192`, `think = true`
- `memory.md` — doimiy xotira · `skills/<nom>/SKILL.md` — o'z skilllaringiz
- `tools/*.py` — o'z asboblaringiz (`@tool` dekoratori bilan) · `mcp.json` — MCP serverlari

## Dasturchi uchun

```powershell
.venv\Scripts\python.exe -m pytest -q          # 332 ta Python testi
cd ui; npm test; npm run build                  # 19 ta vitest + ilova build (React + TypeScript)
.venv\Scripts\python.exe evals\run_evals.py     # haqiqiy model bilan 10 ta sinov
powershell -ExecutionPolicy Bypass -File scripts\install.ps1   # o'rnatish
```
