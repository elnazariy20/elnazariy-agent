# ORKESTR HOLAT — Elnazariy (branch orkestr/kali-uslub)

Boshlangan: 2026-12-02. Davom ettirish: `C:\Users\VICTUS\.claude\scripts\elnazariy-davom.cmd`.

## Maqsad (foydalanuvchi so'rovi 2026-12-02)
1. Xatolarni tuzatish, mukammal ishlashi.
2. Ishga tushganda Kali Linux uslubidagi chiroyli ASCII banner + chiroyli tovush.
3. qwen3.5:9b modelni ulash, 4b bilan solishtirish (eval) va hisobot.
4. Limit tugaganda davom ettiruvchi skript.
5. Kompyuterni Claude Code kabi boshqara olishi (eval bilan tekshirish).

## Vazifalar
| # | Vazifa | Holat | Commit |
|---|---|---|---|
| 0 | Baho 👍/👎 (avvalgi commitsiz ish) | BAJARILDI | 139f0fb |
| 1 | Kali banner + startup.wav (client/banner.py, sound.py) | BAJARILDI | be13865 |
| 2 | Server xatolari: asyncio 10054 shovqini, 10048 port poygasi, log UTF-8, 9b uchun num_gpu (VRAM) | BAJARILDI | 69c0eb3 |
| 3 | elnazariy-davom.cmd + elnazariy-prompt.txt (~/.claude/scripts) | BAJARILDI | (repo tashqarisida) |
| 3b | Eval: kompyuter boshqaruvi holatlari ram/fayl_top/kochir + --model (evals/run_evals.py, 33 holat); 4b = 28/33 | BAJARILDI | 83dde66 |
| 5 | 'ko'chir'=Move izohi + make_dir fayl nomini rad etadi (4b eval kamchiliklari) | BAJARILDI | 5c1212a |
| 6 | Yuklama qorovuli ~/.claude/scripts/yuklama-qorovul.ps1 (+Startup) | BAJARILDI | (repo tashqarisida) |
| 7 | move_path asbobi ('ko'chir' haqiqiy ko'chirish, undo bilan) + havola himoyasi | BAJARILDI | c83b891, 2307c52 |
| 4 | Eval: 4b va 9b to'liq (evals/run_evals.py, ELNAZARIY_MODEL) + hisobot evals/MODEL_SOLISHTIRISH.md | QISMAN: 4b 28/33 → 33/33 (1550); 9b 6/6 dan keyin xotira tugadi (2 marta) | c0e7b3c |

## Qarorlar
- 9b: 6.6 GB, VRAM 4 GB → 74% CPU, ~4.8 tok/s (4b ~31 tok/s). num_gpu=99 9b uchun yuborilmaydi.
- Eval faqat 1-2 vazifalar tugagach (RAM 7.2 GB, parallel ishlamaydi).

## Ochiq savollar
- fixed prompt 9498 token (chegara 9500 — zaxira yo'q, keyingi asbob uchun prompt qisqartirish kerak)
- Ollama ilovasi sozlamasi (db.sqlite settings.models) OLLAMA_MODELS ni bosib ketardi — D:\ollama\models ga o'zgartirildi
- 9b birinchi urinishda RAM 195 MB gacha tushdi, qorovul yopdi (02:30)
