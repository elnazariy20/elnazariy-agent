# Elnazariy v2.1 — Claude Code intizomi (2026-11-27)

**Muammo (dalil):** yangi kod evallari (kod_fib, kod_kop_fayl, kod_xato, kod_cli, bag) — 3/5.
- kod_xato: model main.py ni ishga tushirmay turib Flask ilovasiga qayta yozdi (flask oʻrnatilmagan), tekshirmadi.
- kod_cli: foydalanuvchining matn.txt faylini oʻqimasdan ustidan yozdi; natijada `'' - 15 marta` chiqsa ham «tayyor» dedi.

**Yechim — harness darajasida (4B model aqlli boʻlmaydi, lekin intizomli boʻladi):**

| # | Vazifa | Fayllar |
|---|---|---|
| 1 | Read-before-write: mavjud, oʻqilmagan faylga write_file rad etiladi (Agent.seen_files, delegate bilan umumiy; agent yaratgan fayllar avtomatik «koʻrilgan») | tools/files.py, tools/registry.py, agent/loop.py, tools/planning.py |
| 2 | Xatoni avval koʻrish: «xato beryapti» desa — kod faylini ishga tushirmasdan tahrirlash bir marta rad etiladi | agent/discipline.py, loop.py |
| 3 | Tekshirmasdan «tayyor» demaslik: VERIFY / VERIFY_FAILED (bir martalik, tarixdan oʻchiriladi); server NUDGES ni haqiqiy savol deb sanamaydi | loop.py, server/app.py |
| 4 | Natija ogohlantirishlari: boʻsh kalit (''), oʻrnatilmagan modul, fayl butunlay qayta yozilgani | discipline.py, files.py |
| 5 | Saboqlar xotirasi: ~/.elnazariy/lessons.jsonl, kalit soʻz (≥2 yoki kengaytma) boʻyicha kontekstga; tuzatish ishlab, kod muvaffaqiyatli ishlaganda yoziladi; `evals/self_improve.py` — eval → tahlil → saboq → qayta eval → foydasizini oʻchirish | agent/lessons.py, runtime.py, evals/ |
| 6 | «Jarayon» qatori (UI: spinner + «Yozyapti: write_file — x.py» + N-qadam), terminalda `⏺ bosqich`; Step hodisasi | events.py, ui/src/*, client/terminal.py |

**Natija:** kod evallari 3/5 → 5/5; toʻliq eval 29/30 (python/«uchish» — 4B bilim chegarasi); pytest 1378, vitest 47.
Opus review 9 topilmasi tuzatildi (ERROR_REPORT soxta mosliklari, FAIL_MARK «0 failed», VERIFY_FAILED faqat kod oʻzgarganda,
saboq faqat ishga tushirilgandan keyin, lessons.jsonl buzilishi/parallel yozish, faqat write_file/edit_file).

Qayta ishga tushirish:
```
.venv/Scripts/python.exe -P -m pytest -q -p no:cacheprovider
.venv/Scripts/python.exe -P evals/run_evals.py --no-lessons --only kod_fib,kod_kop_fayl,kod_xato,kod_cli,bag
.venv/Scripts/python.exe -P evals/self_improve.py --only kod_xato,kod_cli
```
