---
name: xavfsizlik-tekshiruvi
description: Loyiha xavfsizlik auditi — zaifliklar, ochiq parollar/kalitlar, xavfli bogʻliqliklar, tuzatish tavsiyalari
---
# Xavfsizlik tekshiruvi

1. `todo`: skaner → tasdiqlash → bogʻliqliklar → hisobot.
2. `security_scan` — bandit + maxfiy kalit skaneri. Natija HIGH → LOW tartibida.
3. Har bir HIGH/MEDIUM topilmani `read_file` bilan kodda TASDIQLA. Soxta signalni (test fayli,
   namuna) ajrat. Tasdiqlanmaganini "ehtimol" deb belgila.
4. Qoʻlda qidirish (`grep`), skaner topmaydiganlar:
   - SQL: `execute(f"` yoki `execute("..." +` — SQL injection → parametrlangan soʻrov
   - buyruq: `shell=True`, `os.system(` — command injection → roʻyxat argumentlar
   - `eval(`, `exec(`, `pickle.loads(`, `yaml.load(` (Loader'siz) — kod bajarish
   - `verify=False`, `ssl._create_unverified_context` — TLS oʻchirilgan
   - parol/token kodda yoki `.env` gitda (`.gitignore` ni tekshir)
   - `debug=True` ishlab chiqarishda, `0.0.0.0` ga ochiq server
   - yoʻl birlashtirish foydalanuvchi kiritmasi bilan — path traversal (`..`)
5. `deps_audit` — bogʻliqliklardagi maʼlum zaifliklar (internet kerak; boʻlmasa ayt).
6. Hisobot jadvali: Daraja | Fayl:qator | Muammo | Xavf (nima boʻlishi mumkin) | Tuzatish.
   Avval eng xavflilari. Maxfiy qiymatlarni hisobotda HECH QACHON toʻliq yozma.
7. Foydalanuvchi soʻrasa tuzat (`edit_file`), keyin `security_scan` ni qayta ishga tushir.
