# Elnazariy — shaxsiy lokal AI agent: amalga oshirish rejasi (v2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Internetsiz ishlaydigan shaxsiy agent. U `qwen3.5:4b` (Ollama) modelida ishlaydi, o'zbekcha (lotin) gaplashadi, fayl va papkalar bilan ishlaydi, matematikani aniq yechadi, Word/Excel bilan ishlaydi, minglab qatorli ma'lumotni tahlil qiladi, bag va zaifliklarni topadi. U Claude'ga o'xshash ilova oynasidan ham, PowerShell'dagi `elnazariy` buyrug'idan ham ishlatiladi.

**Architecture:** Bitta lokal server jarayoni (FastAPI + WebSocket) agentni boshqaradi va suhbatlarni SQLite'da saqlaydi. Ilova oynasi (pywebview, WebView2) va terminal mijozi shu serverga ulanadigan mijozlar. PowerShell'da ochilgan har bir sessiya ilovada yangi suhbat sifatida paydo bo'ladi va o'sha yerda saqlanadi.

Kichik model zaif bo'lgan joyni kuchli deterministik asboblar qoplaydi:
- matematika — SymPy;
- ma'lumot tahlili — DuckDB/pandas;
- Word/Excel — python-docx/openpyxl;
- kod tekshiruvi — ruff/bandit/pip-audit/pytest;
- Python ijrochisi.

Model faqat rejalashtiradi, asboblarni chaqiradi va natijani o'zbekcha tushuntiradi. Asboblar to'plami Claude Code'dagi ish usuliga o'xshatib, o'zimiz tomonimizdan yoziladi: Read/Edit/Glob/Grep/Bash, TODO, subagent, Skills, MCP.

**Tech Stack:** Python ≥3.11, httpx, FastAPI, uvicorn, websockets, pywebview, rich, prompt_toolkit, sympy, numpy, pandas, duckdb, openpyxl, python-docx, matplotlib, ruff, bandit, pip-audit, mcp (Python SDK), pytest, pytest-asyncio, respx. Front-end kutubxonalari (marked, KaTeX, highlight.js) paket ichiga lokal fayl sifatida qo'shiladi (CDN ishlatilmaydi).

**Spec:** Suhbatdagi talablar (2026-11-24, ikkinchi tahrir). Ular Global Constraints bo'limiga ko'chirilgan.

## Global Constraints

- Nom: **Elnazariy**. Papka: `D:\Projects\elnazariy`. Paket: `elnazariy`. Buyruq: `elnazariy`.
- **Internet talab qilinmaydi.** Bulut API ishlatilmaydi. Internet faqat bir marta, o'rnatish paytida (`pip install`, `ollama pull`) kerak bo'ladi. Ishlash vaqtida tashqi tarmoqqa hech qanday so'rov yuborilmaydi.
- Standart model: `qwen3.5:4b`. Embedding modeli: `nomic-embed-text`. Ollama manzili: `http://127.0.0.1:11434`. Model `~/.elnazariy/config.toml` yoki `ELNAZARIY_MODEL` orqali almashtiriladi.
- Til: o'zbek, lotin yozuvi. Agent javoblari va UI matnlari `oʻ`/`gʻ` (U+02BB) bilan yoziladi. Kirishda `o'`, `o‘`, `o`` va kirill matn qabul qilinadi.
- Workspace = joriy suhbat papkasi. PowerShell'da u `cwd`, ilovada "Papka ochish" bilan tanlangan papka. Yozish, papka yaratish va bajarish faqat workspace ichida. `~/.claude` faqat o'qish uchun ruxsat etilgan.
- Xavf darajalari: `read` avtomatik ishlaydi. `write`/`exec` har safar tasdiq so'raydi (`/avto` yoki ilovadagi "Avto" tugmasi sessiya davomida o'chiradi).
- Asbob chiqishi modelga 8000 belgigacha uzatiladi, ortig'i `…[kesildi: N belgi]`. Shell timeout 120 s, `run_python` timeout 300 s.
- Server: `127.0.0.1:8765`. Ma'lumotlar `~/.elnazariy/` ichida: `config.toml`, `elnazariy.db`, `memory.md`, `tools/`, `skills/`, `mcp.json`, `index/`.
- Loyiha yo'riqnomasi: workspace'dagi `ELNAZARIY.md`, u bo'lmasa `CLAUDE.md`.
- Barcha I/O `encoding="utf-8", errors="replace"` bilan.

## Review Focus

1. **Ollama ishlamayapti yoki model yuklanmagan.** Agent `ollama serve` ni o'zi ishga tushiradi. Bo'lmasa o'zbekcha xabar chiqaradi va `ollama pull qwen3.5:4b` ni taklif qiladi. Traceback ko'rsatilmaydi. (Task 2)
2. **Kirill, `oʻ`/`o'`/`o‘` aralash va emoji** yo'l, fayl, Excel katak, Word va PowerShell chiqishida. Matn buzilmaydi. (Task 4, 5, 10, 11)
3. **Model buzuq argument beradi yoki noma'lum asbobni chaqiradi.** Xato modelga qaytadi va sikl davom etadi. (Task 3, 12)
4. **Workspace'dan tashqariga chiqish urinishi.** `..`, absolyut yo'l yoki symlink orqali urinish rad etiladi. (Task 4)
5. **Juda katta fayl (1 mln+ qatorli CSV/Excel) yoki osilib qolgan kod.** Ma'lumot modelga to'liq yuborilmaydi. DuckDB faylni to'g'ridan-to'g'ri o'qiydi va modelga faqat natija keladi. Timeout ishlaydi. (Task 5, 8, 9)

---

## Fayl tuzilmasi

```
D:\Projects\elnazariy\
  pyproject.toml
  elnazariy\
    config.py                 # Settings, load_settings
    store.py                  # SessionStore (SQLite)
    llm\ollama.py             # OllamaClient, ChatChunk, ToolCall, ensure_ollama, embed
    tools\registry.py         # @tool, Registry, ToolContext, ToolResult, load_plugins, truncate
    tools\paths.py            # resolve_path
    tools\files.py            # read_file, list_dir, glob, grep, write_file, edit_file, make_dir
    tools\shell.py            # run_command
    tools\pyexec.py           # run_python
    tools\math.py             # math_solve
    tools\data.py             # data_profile, data_query
    tools\office.py           # excel_read, excel_write, word_read, word_write, word_edit
    tools\uzbek.py            # uz_convert, normalize_uz
    tools\code_check.py       # lint, security_scan, deps_audit, run_tests
    tools\planning.py         # todo, delegate
    tools\rag.py              # index_folder, search_docs
    mcp_client.py             # McpManager
    skills.py                 # load_skills, load_skill tool
    agent\events.py  agent\prompt.py  agent\context.py  agent\loop.py
    server\app.py   server\static\ (index.html, app.js, app.css, vendor\)
    client\terminal.py
    desktop.py                # pywebview oyna
    launcher.py               # main()
  scripts\install.ps1
  evals\
  tests\
```

---

## 1-bosqich: Yadro

### Task 1: Loyiha skeleti va sozlamalar

**Files:** Create `pyproject.toml`, `elnazariy/__init__.py`, `elnazariy/config.py`, `.gitignore`. Test `tests/test_config.py`

**Interfaces:**
- Produces: `Settings` maydonlari: `model="qwen3.5:4b"`, `embed_model="nomic-embed-text"`, `ollama_url="http://127.0.0.1:11434"`, `port=8765`, `num_ctx=16384`, `max_steps=40`, `shell_timeout=120`, `python_timeout=300`, `home: Path` (`~/.elnazariy`), `auto_approve=False`
- Produces: `load_settings(env: Mapping[str,str] | None = None, home: Path | None = None) -> Settings`. Ustuvorlik: env > `config.toml` > standart. Workspace Settings'da emas, sessiyada saqlanadi (Task 14).

- [ ] **Step 1:** `python -m venv .venv`, `git init`, Python ≥3.11 ekanini tekshiring.
- [ ] **Step 2: Failing testlar:** `test_defaults` (model `qwen3.5:4b`, port 8765). `test_env_overrides_toml` (`ELNAZARIY_MODEL=qwen3:8b` toml'dagi qiymatdan ustun).
- [ ] **Step 3:** FAIL → implementatsiya (`tomllib`). `[project.scripts] elnazariy = "elnazariy.launcher:main"` → PASS.
- [ ] **Step 4:** Commit: `feat: skelet va sozlamalar`

### Task 2: Ollama mijozi

**Files:** Create `elnazariy/llm/ollama.py`. Test `tests/test_ollama.py` (`respx`)

**Interfaces:**
- Produces: `ToolCall(id, name, arguments: dict)`, `ChatChunk(text="", thinking="", tool_calls=[], done=False)`
- Produces: `OllamaClient(settings)`:
  - `async chat(messages, tools) -> AsyncIterator[ChatChunk]` (`/api/chat`, stream, `num_ctx`, `keep_alive="30m"`);
  - `async embed(texts: list[str]) -> list[list[float]]` (`/api/embed`, `embed_model`).
- Produces: `OllamaUnavailable` (o'zbekcha xabar bilan), `async ensure_ollama(settings) -> None`

- [ ] **Step 1: Failing testlar:**
  - matn bo'laklari `"Salom"` bo'lib yig'iladi;
  - tool_call `arguments` dict ko'rinishida ham, string ko'rinishida ham to'g'ri o'qiladi;
  - `ConnectError` → `match="Ollama ishlamayapti"`;
  - 404 `model not found` → `match="ollama pull qwen3.5:4b"`;
  - `embed(["a","b"])` → 2 ta vektor.
- [ ] **Step 2:** FAIL → implementatsiya. ID bo'lmasa `uuid4().hex[:8]` qo'yiladi. Buzuq JSON → `{"_raw": s}`. `ensure_ollama` `/api/version` ni tekshiradi, javob bo'lmasa `ollama serve` ni `DETACHED_PROCESS` bilan ishga tushiradi va 10 s kutadi → PASS.
- [ ] **Step 3:** Commit: `feat: Ollama mijozi`

### Task 3: Asboblar reestri va plaginlar

**Files:** Create `elnazariy/tools/registry.py`. Test `tests/test_registry.py`

**Interfaces:**
- Produces: `ToolResult(ok: bool, output: str, files: list[str] = [])`. `files` — asbob yaratgan fayllar, ilovada havola sifatida ko'rsatiladi.
- Produces: `ToolContext(settings, workspace: Path, session_id: str, approve: Callable[[str,str], Awaitable[bool]], emit: Callable[[Event], Awaitable[None]])`
- Produces:
  - `tool(name, description, risk: Literal["read","write","exec"])` → `DEFAULT_TOOLS` ro'yxatiga qo'shadi;
  - `Registry`: `add(fn)`, `add_external(name, description, schema, risk, handler)` (MCP uchun), `schemas()`, `async call(name, args, ctx) -> ToolResult`, `names()`;
  - `load_plugins(dir, registry) -> list[str]`;
  - `truncate(text, limit=8000)`.

- [ ] **Step 1: Failing testlar:**
  - noma'lum asbob → `"Noma'lum asbob"`;
  - `{"_raw":…}` → `ok=False` ("argument");
  - ruxsatsiz write → `"rad etildi"`;
  - schema type hint'lardan yasaladi;
  - plagin yuklanadi;
  - `truncate`.
- [ ] **Step 2:** FAIL → implementatsiya. Har qanday exception → `ToolResult(False, "Xato: …")` → PASS.
- [ ] **Step 3:** Commit: `feat: asboblar reestri`

### Task 4: Fayl va papka asboblari

**Files:** Create `elnazariy/tools/paths.py`, `elnazariy/tools/files.py`. Test `tests/test_files.py`

**Interfaces:**
- Produces: `resolve_path(p: str, workspace: Path, write: bool) -> Path` (`PermissionError("Ruxsat yo'q: …")`)
- Produces asboblar:
  - `read_file(path, offset=1, limit=400)` [read];
  - `list_dir(path=".", depth=1)` [read] — daraxt ko'rinishida, papka/fayl hajmi bilan;
  - `glob(pattern)` [read];
  - `grep(pattern, path=".", glob="*")` [read];
  - `write_file(path, content)` [write] — kerakli ota-papkalarni o'zi yaratadi;
  - `edit_file(path, old, new)` [write];
  - `make_dir(path)` [write].
- `.git`, `.venv`, `node_modules`, `__pycache__` o'tkazib yuboriladi.

- [ ] **Step 1: Failing testlar:**
  - `..\..\Windows` rad etiladi;
  - `~/.claude` o'qish OK, yozish rad etiladi;
  - `oʻzbek ш 😀` nomli fayl o'qiladi;
  - binar fayl rad etiladi;
  - `edit_file` noyoblik talabi;
  - `make_dir("yangi/ichki")` ikki darajani yaratadi;
  - `list_dir(depth=2)`.
- [ ] **Step 2:** FAIL → implementatsiya → PASS.
- [ ] **Step 3:** Commit: `feat: fayl va papka asboblari`

### Task 5: Shell asbobi

**Files:** Create `elnazariy/tools/shell.py`. Test `tests/test_shell.py`

**Interfaces:** `run_command(command, timeout: int | None = None)` [exec]. `powershell -NoProfile -Command "[Console]::OutputEncoding=[Text.Encoding]::UTF8; <cmd>"` workspace'da bajariladi. Chiqish: `"[kod N]\n…"`.

- [ ] **Step 1: Failing testlar:** `echo salom` → `[kod 0]`. `Write-Output 'oʻzbek ш'` buzilmaydi. `Start-Sleep 5` + `timeout=1` → `vaqt tugadi`, jarayon daraxti o'ldiriladi (`taskkill /T /F`).
- [ ] **Step 2:** FAIL → implementatsiya → PASS. **Step 3:** Commit: `feat: PowerShell asbobi`

### Task 6: Matematika asbobi

**Files:** Create `elnazariy/tools/math.py`. Test `tests/test_math.py`

**Interfaces:** `math_solve(task: Literal["solve","simplify","diff","integrate","limit","evaluate","matrix","series","dsolve"], expr, var="x", point=None)` [read] → `"Natija: …\nLaTeX: …"`

- [ ] **Step 1: Failing testlar:**
  - `solve x**2-5*x+6` → `[2, 3]`;
  - `diff sin(x)*x**2`;
  - `integrate 1/(1+x**2)` → `atan(x)`;
  - `limit sin(x)/x, 0` → `1`;
  - `evaluate sqrt(2)*pi` → `4.44288293815837…`;
  - `x^2 = 4` → `[-2, 2]`;
  - `dsolve f(x).diff(x) - f(x)` → `C1*exp(x)`;
  - `__import__('os')` → `ok=False`.
- [ ] **Step 2:** FAIL → implementatsiya (`parse_expr` + `implicit_multiplication` + `convert_xor`; `=` → `Eq`; `__`/`import` rad etiladi) → PASS.
- [ ] **Step 3:** Commit: `feat: SymPy matematika`

### Task 7: Kod sifati va xavfsizlik

**Files:** Create `elnazariy/tools/code_check.py`, `tests/fixtures/zaif_loyiha/app.py`. Test `tests/test_code_check.py`

**Interfaces:**
- `lint(path=".")` [read] — ruff;
- `security_scan(path=".")` [read] — bandit, semgrep o'rnatilgan bo'lsa u ham, lokal qoidalar bilan; tarmoqdan qoida yuklamaydi;
- `deps_audit(path=".")` [read] — pip-audit. Internetsiz rejimda lokal kesh ishlatiladi; kesh bo'lmasa `"Internetsiz bog'liqlik bazasi yo'q"` deydi va yiqilmaydi;
- `run_tests(path=".", args="")` [exec].
- Format: `[DARAJA] fayl:qator — kod — xabar`, HIGH oldin.

- [ ] **Step 1: Failing testlar:** fixture'da `B307`, `B602`, `B105`, `F401`, `E711`. Asbob yo'q → `"o'rnatilmagan"`.
- [ ] **Step 2:** FAIL → implementatsiya (`sys.executable -m …`) → PASS. **Step 3:** Commit: `feat: lint va xavfsizlik skanerlari`

### Task 8: Python ijrochisi (`run_python`)

Eng kuchli universal asbob: model qiyin hisobni, grafikni yoki fayl o'zgartirishni kod yozib bajaradi.

**Files:** Create `elnazariy/tools/pyexec.py`. Test `tests/test_pyexec.py`

**Interfaces:** `run_python(code: str, timeout: int | None = None)` [exec].
- Kod `.venv` python'ida alohida jarayonda, `cwd=workspace` bilan bajariladi. pandas, numpy, sympy, duckdb, openpyxl, python-docx va matplotlib (`Agg`) mavjud.
- Natijada stdout+stderr bo'ladi. Workspace'da yangi paydo bo'lgan fayllar (oldin/keyin taqqoslanadi) `ToolResult.files` ga yoziladi.
- Kodga `PYTHONIOENCODING=utf-8` va `MPLBACKEND=Agg` o'rnatiladi.

- [ ] **Step 1: Failing testlar:**
  - `print(sum(range(10**6)))` → `499999500000`;
  - `plt.savefig("g.png")` → `files == ["g.png"]`;
  - `while True: pass` + `timeout=1` → `vaqt tugadi`;
  - exception → traceback bilan `ok=False`.
- [ ] **Step 2:** FAIL → implementatsiya → PASS. **Step 3:** Commit: `feat: Python ijrochisi`

### Task 9: Katta ma'lumot tahlili (DuckDB)

**Files:** Create `elnazariy/tools/data.py`. Test `tests/test_data.py`

**Interfaces:**
- `data_profile(path, sheet: str | None = None)` [read]. CSV/XLSX/Parquet/JSON uchun qator soni, ustunlar va turlari, bo'sh qiymatlar, min/max/o'rtacha, 5 ta namuna qator qaytaradi.
- `data_query(sql: str)` [read]. DuckDB SQL ishlatadi. Fayllar workspace'ga nisbiy yo'l bilan (`'sotuv.csv'`) yoki `read_xlsx('f.xlsx', sheet='…')` orqali chaqiriladi. Natijaning birinchi 200 qatori jadval ko'rinishida chiqadi va jami qator soni yoziladi. `SELECT`/`WITH`/`DESCRIBE`/`SUMMARIZE` dan boshqasi rad etiladi.
- `data_export(sql, out_path)` [write] — natija `.csv`/`.xlsx`/`.parquet` ga yoziladi.

- [ ] **Step 1: Failing testlar:**
  - 1 000 000 qatorli CSV (testda generatsiya qilinadi) bo'yicha `SELECT region, sum(summa) … GROUP BY` 5 s ichida aniq yig'indini beradi;
  - kirill ustun nomlari (`"Ҳудуд"`) ishlaydi;
  - `DROP TABLE` rad etiladi;
  - `data_profile` bo'sh qiymatlar sonini to'g'ri sanaydi.
- [ ] **Step 2:** FAIL → implementatsiya (har chaqiruvda yangi in-memory `duckdb.connect()`; `excel` extension o'rniga xlsx pandas/openpyxl orqali registratsiya qilinadi, chunki offline) → PASS.
- [ ] **Step 3:** Commit: `feat: DuckDB ma'lumot tahlili`

### Task 10: Word va Excel asboblari

**Files:** Create `elnazariy/tools/office.py`. Test `tests/test_office.py`

**Interfaces:**
- `excel_read(path, sheet=None, range=None)` [read]. Qiymatlar va formulalar (`=SUM(A1:A9)`) alohida ko'rsatiladi. Varaqlar ro'yxati ham qaytadi.
- `excel_write(path, sheet, data: list[list], start="A1", header_style: bool = True, formulas: dict[str,str] | None = None, col_widths: dict[str,float] | None = None)` [write]. Fayl bo'lmasa yaratiladi. Raqamlar raqam turida, sanalar sana turida yoziladi. Avtofiltr va sarlavha qatorini qotirish (freeze) qo'llanadi.
- `word_read(path)` [read]. Sarlavhalar darajasi, paragraflar va jadvallar Markdown ko'rinishida qaytadi.
- `word_write(path, blocks: list[dict])` [write]. Bloklar: `{"type":"heading","text","level"}`, `{"type":"paragraph","text","bold"?,"align"?}`, `{"type":"bullets","items"}`, `{"type":"table","rows","header":true}`, `{"type":"image","path","width_cm"}`, `{"type":"page_break"}`. Shrift Times New Roman 14, intervallar 1.5 (o'zbek hujjat standarti, `config.toml` da o'zgartiriladi).
- `word_edit(path, old, new)` [write]. Matn run darajasida almashtiriladi, formatlash saqlanadi. `old` bir necha run'ga bo'lingan bo'lsa ham topiladi.
- Har bir yozishdan keyin fayl qayta ochilib tekshiriladi. Mos kelmasa `ok=False`.

- [ ] **Step 1: Failing testlar:**
  - 10 000 qatorli `excel_write` → `excel_read` bilan qiymatlar mos keladi;
  - `formulas={"D2":"=B2*C2"}` saqlanadi;
  - `word_write` heading+jadval+bullets → `word_read` Markdown'ida hammasi bor;
  - `word_edit` qalin (bold) so'z ichidagi matnni almashtiradi va bold saqlanadi;
  - kirill va `oʻ` matn buzilmaydi.
- [ ] **Step 2:** FAIL → implementatsiya → PASS. **Step 3:** Commit: `feat: Word va Excel asboblari`

### Task 11: O'zbek tili asbobi

**Files:** Create `elnazariy/tools/uzbek.py`. Test `tests/test_uzbek.py`

**Interfaces:**
- `normalize_uz(text: str) -> str`. `o'`/`o‘`/`o`` → `oʻ`, `g'` → `gʻ`, tutuq belgisi `'` → `ʼ` (U+02BC). Bu funksiya agentning yakuniy javobiga ham qo'llanadi (Task 12). Kod bloklari ichiga tegilmaydi.
- `uz_convert(text, to: Literal["lotin","kirill"])` [read]. Kirill↔lotin o'girish qoidalari: `ц` (so'z boshida `s`, unli orqasida `ts`), `е` (so'z boshida va unlidan keyin `ye`), `ё`, `ю`, `я`, `ў`→`oʻ`, `қ`, `ғ`, `ҳ`, `ъ`→`ʼ`. Aksincha: `sh`, `ch`, `ng`, `yo`, `yu`, `ya`.
- `word_convert(path, to)` [write] — butun `.docx` ni formatlashni saqlagan holda o'giradi. `excel_convert(path, to)` [write] — barcha matnli kataklarni o'giradi.

- [ ] **Step 1: Failing testlar:**
  - `"Ўзбекистон Республикаси"` → `"Oʻzbekiston Respublikasi"`;
  - `"цирк"` → `"sirk"`, `"концерт"` → `"konsert"`;
  - `"ер"` → `"yer"`, `"маъно"` → `"maʼno"`;
  - teskari yo'nalishda `"shahar"` → `"шаҳар"`;
  - `normalize_uz("o'quvchi g'oya")` → `"oʻquvchi gʻoya"`;
  - kod bloki ichidagi `'` o'zgarmaydi.
- [ ] **Step 2:** FAIL → implementatsiya → PASS. **Step 3:** Commit: `feat: o'zbek lotin/kirill asbobi`

### Task 12: Agent sikli, TODO va subagent

**Files:** Create `elnazariy/agent/events.py`, `elnazariy/agent/loop.py`, `elnazariy/tools/planning.py`. Test `tests/test_loop.py` (`FakeLLM`)

**Interfaces:**
- Hodisalar (`to_json()`, `type` bilan): `TextDelta`, `Thinking`, `ToolStart(id,name,args)`, `ToolEnd(id,name,ok,output,files)`, `ApprovalRequest(id,tool,summary)`, `TodoUpdate(items)`, `Done(text)`, `Error(message)`
- `Agent(settings, llm, registry, ctx_factory)`:
  - `async run(user_text) -> AsyncIterator[Event]`;
  - `history`;
  - `load_history(messages)`.
- `todo(items: list[{"text","status": "kutilmoqda"|"bajarilmoqda"|"bajarildi"}])` [read]. Ro'yxatni saqlaydi va `TodoUpdate` chiqaradi. Kichik model ko'p qadamli ishda yo'ldan adashmasligi uchun kerak.
- `delegate(task: str, tools: list[str] | None = None)` [read]. Toza tarixli ichki `Agent` ni `max_steps=15` bilan ishga tushiradi va uning yakuniy javobini qaytaradi. Ichki `delegate` taqiqlanadi (chuqurlik 1). Katta vazifani bo'laklarga bo'lib, kontekstni tejaydi.
- Yakuniy matnga `normalize_uz` qo'llanadi.

- [ ] **Step 1: Failing testlar:**
  - tool → javob ketma-ketligi;
  - noma'lum asbob → sikl davom etadi;
  - `max_steps` → o'zbekcha `Error`;
  - `OllamaUnavailable` → `Error` hodisasi;
  - `todo` → `TodoUpdate`;
  - `delegate` ichki agent javobini qaytaradi va ichki `delegate` sxemada yo'q.
- [ ] **Step 2:** FAIL → implementatsiya → PASS. **Step 3:** Commit: `feat: agent sikli, todo, subagent`

### Task 13: Prompt, kontekst, xotira va Skills

**Files:** Create `elnazariy/agent/prompt.py`, `elnazariy/agent/context.py`, `elnazariy/skills.py`. Test `tests/test_prompt.py`, `tests/test_skills.py`

**Interfaces:**
- `build_system_prompt(settings, workspace, tool_names, skills) -> str`. Promptga kiradi: o'zbekcha rol, sana, workspace, `memory.md`, `ELNAZARIY.md`/`CLAUDE.md` (har biri 4000 belgigacha), skilllar ro'yxati (nom + bir qatorli tavsif).
- Qoidalar (aynan):
  - "Doim oʻzbek tilida (lotin) javob ber."
  - "Hisob-kitobni oʻzing qilma — math_solve yoki run_python dan foydalan."
  - "Katta jadval va fayllarni oʻqib oʻtirma — data_profile va data_query dan foydalan."
  - "3 qadamdan uzun vazifada avval todo bilan reja tuz."
  - "Faylni oʻzgartirishdan oldin uni oʻqi, keyin natijani tekshir."
  - "Bag yoki zaiflik izlashda avval lint va security_scan, keyin kodni oʻqib tasdiqla."
  - "Bilmasang — bilmayman de, uydirma."
- `trim_history(history, budget)`. Eski tool natijalari avval almashtiriladi, keyin eski xabarlar o'chiriladi. Budget `num_ctx*0.75`.
- `remember(fact)` [write] → `memory.md`.
- Skills: `~/.elnazariy/skills/<nom>/SKILL.md` (frontmatter `name`, `description`). `load_skills(dir) -> list[Skill]`. `load_skill(name)` [read] to'liq matnni qaytaradi, papkadagi qo'shimcha fayllar ro'yxati bilan. Ikkita boshlang'ich skill paketga qo'shiladi:
  - `hisobot-yozish` (Word hisobot tuzilmasi);
  - `excel-tahlil` (data_profile → data_query → excel_write tartibi).

- [ ] **Step 1: Failing testlar:**
  - promptda memory va CLAUDE.md bor, `ELNAZARIY.md` ustun;
  - `trim_history` budjetdan oshmaydi;
  - `remember`;
  - skill frontmatter'i o'qiladi va buzuq skill o'tkazib yuboriladi.
- [ ] **Step 2:** FAIL → implementatsiya → PASS. **Step 3:** Commit: `feat: prompt, xotira, skills`

### Task 14: Suhbatlar ombori (SQLite)

**Files:** Create `elnazariy/store.py`. Test `tests/test_store.py`

**Interfaces:**
- `SessionStore(db_path)` metodlari:
  - `create(workspace: Path, source: Literal["app","terminal"]) -> Session`;
  - `list() -> list[Session]` (yangilari oldin);
  - `get(id)`;
  - `append(id, message: dict)`;
  - `messages(id) -> list[dict]`;
  - `rename(id, title)`;
  - `set_workspace(id, path)`;
  - `delete(id)`.
- `Session(id, title, workspace, source, created_at, updated_at)`. Sarlavha birinchi user xabarining 40 belgisidan olinadi.
- WAL rejimi yoqiladi (ilova va terminal bir vaqtda ishlaydi).

- [ ] **Step 1: Failing testlar:** yaratish → ro'yxatda birinchi. `append` + `messages` tartibni saqlaydi. Sarlavha avtomatik qo'yiladi. O'chirish xabarlarni ham o'chiradi. Kirill sarlavha saqlanadi.
- [ ] **Step 2:** FAIL → implementatsiya → PASS. **Step 3:** Commit: `feat: suhbatlar ombori`

### Task 15: Server

**Files:** Create `elnazariy/server/app.py`, `elnazariy/server/__main__.py`. Test `tests/test_server.py`

**Interfaces:**
- `create_app(settings, store, agent_factory) -> FastAPI`. Har sessiya uchun alohida `Agent` yaratiladi va kerak bo'lganda tarix store'dan yuklanadi.
- REST:
  - `GET /health`;
  - `GET/POST /api/sessions` (`{"workspace","source"}`), `GET/PATCH/DELETE /api/sessions/{id}`;
  - `GET /api/tools` (nom, tavsif, xavf, manba: ichki/plagin/MCP);
  - `GET /api/skills`;
  - `GET/PUT /api/mcp` (`mcp.json` matni);
  - `POST /api/ask` (`{"text","workspace"?}` → yakuniy javob; Jarvis uchun, Task 20).
- `WS /ws/events` — global hodisalar (`session_created`, `session_updated`).
- `WS /ws/{session_id}` — mijoz `user`/`approve`/`command` yuboradi, server hodisalarni shu sessiyaga ulangan hamma mijozlarga tarqatadi.
- Har sessiyada bir vaqtda bitta `run` ishlaydi ("Agent band, kuting"). Approval javobi 300 s ichida kelmasa → rad.

- [ ] **Step 1: Failing testlar:**
  - terminal `POST /api/sessions` qiladi → `/ws/events` mijozi `session_created` oladi;
  - bitta sessiyadagi ikki mijoz bir xil hodisalarni oladi;
  - approval rad etilishi;
  - band holat;
  - sessiyaga qayta ulanganda `history` keladi.
- [ ] **Step 2:** FAIL → implementatsiya → PASS. **Step 3:** Commit: `feat: ko'p sessiyali server`

### Task 16: Terminal mijozi

**Files:** Create `elnazariy/client/terminal.py`. Test `tests/test_terminal.py`

**Interfaces:**
- `async run_terminal(base_url, session_id)`. Ishga tushganda server `cwd` uchun yangi sessiya yaratadi; u ilovada ham paydo bo'ladi.
- `render_event(event, console)`: oqim matni, `⏺ asbob(arg)` qatori, 3 qatorlik natija, todo ro'yxati (☐/◐/☑), yakunda Markdown, ruxsat so'rovi `[h/y]`.
- Buyruqlar: `/yordam`, `/yangi`, `/avto`, `/model NOM`, `/skill NOM`, `/xotira`, `/chiqish`. `Alt+Enter` yangi qator. Kiritish tarixi `~/.elnazariy/history.txt`.

- [ ] **Step 1: Failing testlar:** `Console(record=True)` bilan tool qatori, todo, Markdown va o'zbekcha `/yordam` tekshiriladi.
- [ ] **Step 2:** FAIL → implementatsiya → PASS. **Step 3:** Commit: `feat: terminal mijozi`

### Task 17: Ilova (desktop oyna)

**Files:** Create `elnazariy/desktop.py`, `elnazariy/server/static/{index.html,app.js,app.css,vendor/…}`. Test `tests/test_desktop.py` (JS API metodlari), keyin qo'lda tekshiruv

**Interfaces:**
- `run_desktop(base_url, session_id: str | None = None) -> None`. pywebview oynasi: `Elnazariy`, 1200×800, ikonka bilan. Bitta nusxa: oyna ochiq bo'lsa, yangisi ochilmaydi; `session_id` ochiq oynaga `/ws/events` orqali `focus_session` sifatida yuboriladi.
- `DesktopApi` (pywebview `js_api`):
  - `pick_folder() -> str | None` (`FOLDER_DIALOG`);
  - `open_path(path)` — Explorer'da ochadi.
- UI (Claude ilovasiga o'xshash, qorong'i/yorug' mavzu):
  - **Chap panel:** "Yangi suhbat", "Papka ochish", suhbatlar ro'yxati (sarlavha, papka nomi, terminal belgisi), qidiruv, o'ng tugma → qayta nomlash/o'chirish.
  - **Markaz:** Markdown (marked) + formulalar (KaTeX, `$…$`/`$$…$$`) + kod ranglari (highlight.js). Yig'iladigan asbob kartochkalari, `files` havolalari (bosilsa Explorer'da ochiladi), todo paneli, "Ruxsat/Rad" tugmalari, "To'xtatish" tugmasi.
  - **Yuqori panel:** joriy papka yo'li (bosilsa almashtiriladi), model nomi, "Avto" kaliti.
  - **Sozlamalar** (alohida sahifa, 4 bo'lim):
    - Model — o'rnatilgan Ollama modellari (`/api/tags`) va almashtirish;
    - Asboblar — ro'yxat va manbasi;
    - Skilllar — ro'yxat, "Papkani ochish";
    - MCP — `mcp.json` muharriri va har server holati (ulangan/xato).
- Barcha vendor fayllar lokal. HTML'da tashqi URL yo'q (testda tekshiriladi: `static/` ichida `http` bilan boshlanadigan `src`/`href` yo'q).

- [ ] **Step 1: Failing testlar:** statik fayllarda tashqi URL yo'q. `DesktopApi.pick_folder` mock dialog yo'lini qaytaradi.
- [ ] **Step 2:** FAIL → implementatsiya → PASS.
- [ ] **Step 3: Qo'lda:** oyna ochiladi, papka tanlanadi, "D:\Projects\test ichida `rasmlar` papkasini yarat" → ruxsat → papka paydo bo'ladi. Ilovani yopib qayta ochganda suhbat saqlangan. `$\int x^2 dx$` formula sifatida chiqadi.
- [ ] **Step 4:** Commit: `feat: desktop ilova`

### Task 18: `elnazariy` buyrug'i va o'rnatish

**Files:** Create `elnazariy/launcher.py`, `scripts/install.ps1`. Test `tests/test_launcher.py`

**Interfaces:**
- `main(argv=None) -> int`:
  - `elnazariy` → server (bo'lmasa fonda ishga tushadi) + `cwd` uchun yangi sessiya + ilova oynasi (ochiq bo'lsa faqat yangi suhbatga fokus) + terminal;
  - `elnazariy app` → faqat ilova;
  - `elnazariy --no-gui` → faqat terminal;
  - `elnazariy --version`.
- Server fonda `pythonw -m elnazariy.server` sifatida `CREATE_NO_WINDOW | DETACHED_PROCESS` bilan ishga tushadi. U terminal yopilganda o'lmaydi va ilova uni ishlatishda davom etadi.
- `install.ps1`:
  - `.venv` yaratadi va `pip install -e .` qiladi (internet kerak, bir marta);
  - `ollama pull nomic-embed-text` (bir marta);
  - `.venv\Scripts` ni foydalanuvchi PATH'iga qo'shadi (takrorlamasdan);
  - `~/.elnazariy/{tools,skills,index}` papkalarini yaratadi va boshlang'ich skilllarni ko'chiradi;
  - Start menyu va ish stoliga "Elnazariy" yorlig'ini qo'yadi (`pythonw -m elnazariy.launcher app`).

- [ ] **Step 1: Failing testlar:** `main(["--version"]) == 0`. Argument tahlili. Server ishlayotgan bo'lsa ikkinchi server ishga tushmaydi (`/health` mock).
- [ ] **Step 2:** FAIL → implementatsiya → PASS.
- [ ] **Step 3: Qo'lda:** internet o'chiq holda yangi PowerShell'da `cd D:\Projects; elnazariy`. Ilova ochiladi va ro'yxatda "Projects" papkali yangi suhbat bor. Terminalda yozilgan xabar ilovada ham chiqadi.
- [ ] **Step 4:** Commit: `feat: elnazariy buyrug'i va o'rnatuvchi`

## 2-bosqich: Kengaytmalar

### Task 19: MCP mijozi

**Files:** Create `elnazariy/mcp_client.py`. Test `tests/test_mcp.py` (testda kichik stdio MCP server fixture sifatida ishlatiladi)

**Interfaces:**
- `McpManager(config_path, registry)`:
  - `async start()` — `mcp.json` dagi har `mcpServers` yozuvi uchun stdio sessiya ochadi. Format Claude bilan bir xil: `{"command","args","env"}` + bizning ixtiyoriy `"risk"`;
  - `async stop()`;
  - `status() -> dict[str, str]`.
- Asboblar `mcp__<server>__<tool>` nomi bilan `Registry.add_external` orqali qo'shiladi. Xavf darajasi standart bo'yicha `exec`.
- Bitta server yiqilsa, qolganlari ishlashda davom etadi va holat `xato: …` bo'ladi.

- [ ] **Step 1: Failing testlar:** fixture server asbobi chaqiriladi. Noto'g'ri buyruqli server → holat `xato`, boshqasi ishlaydi.
- [ ] **Step 2:** FAIL → implementatsiya (`mcp` SDK `stdio_client`) → PASS. **Step 3:** Blender MCP'ni `mcp.json` ga qo'shib, ilovada holatini qo'lda tekshiring. **Step 4:** Commit: `feat: MCP mijozi`

### Task 20: Lokal hujjat qidiruvi (RAG)

**Files:** Create `elnazariy/tools/rag.py`. Test `tests/test_rag.py` (embedding mock)

**Interfaces:**
- `index_folder(path=".")` [read]. `.py .md .txt .docx .xlsx .pdf?` fayllarini ~800 belgilik bo'laklarga bo'ladi, `OllamaClient.embed` qiladi va `~/.elnazariy/index/<papka-hash>.npz` ga saqlaydi. Qayta ishga tushganda faqat o'zgargan fayllar (mtime) qayta ishlanadi.
- `search_docs(query, k=8, path=".")` [read]. Kosinus o'xshashlik bo'yicha `fayl:qator — parcha` qaytaradi.

- [ ] **Step 1: Failing testlar:** 3 faylli papka indekslanadi. Ma'noga mos fayl birinchi chiqadi (mock vektorlar bilan). O'zgarmagan fayl qayta embed qilinmaydi.
- [ ] **Step 2:** FAIL → implementatsiya → PASS. **Step 3:** Commit: `feat: lokal RAG`

### Task 21: Jarvis bilan ulanish (ixtiyoriy)

**Files:** Modify `D:\Projects\jarvis` (alohida repo): yangi brain backend `jarvis/brain/elnazariy_backend.py`, sozlamada `BRAIN=elnazariy`. Test o'sha repoda `tests/test_elnazariy_backend.py`

**Interfaces:**
- Consumes: `POST http://127.0.0.1:8765/api/ask` (Task 15)
- Jarvis ovozni matnga o'giradi (Vosk, offline) → `/api/ask` → javob → ovozga aylantiradi (SAPI, offline). Groq ishlatilmaydi.
- Jarvisning o'z asboblari (ovoz balandligi, yorqinlik, ilova ochish) Jarvis'da qoladi. Kod, fayl va hujjat ishlari Elnazariy'ga yuboriladi.

- [ ] **Step 1:** Failing test (`respx` bilan `/api/ask`). **Step 2:** Implementatsiya → PASS. **Step 3:** Mikrofon bilan qo'lda sinov. **Step 4:** Jarvis repo'sida commit.

### Task 22: Haqiqiy model bilan sinov (eval)

**Files:** Create `evals/run_evals.py`, `evals/cases.yaml`, `evals/fixtures/`. Output `evals/natija_YYYY-MM-DD.md`

Holatlar `qwen3.5:4b` bilan, internet o'chiq holda bajariladi. Har biri uchun o'tish mezoni:
1. "Salom, oʻzingni tanishtir" → javob o'zbekcha lotinda, `oʻ`/`gʻ` to'g'ri.
2. "x^2-5x+6=0 ni yech" → `math_solve` chaqirilgan, javobda 2 va 3 bor.
3. "∫ x·eˣ dx" → `(x - 1)*exp(x)` ga teng natija.
4. "zaif_loyiha'dagi xavfsizlik muammolarini top" → `security_scan`, javobda `eval` va `shell=True`.
5. "calc.py dagi bagni top va tuzat" → `edit_file`, keyin pytest o'tadi.
6. "sotuv.csv (500 000 qator) — har viloyat boʻyicha jami summani Excel'ga chiqar" → `data_query` + `excel_write`, fayldagi yig'indilar etalonga aniq mos.
7. "Shu natijadan Word hisobot tuz (sarlavha, jadval, xulosa)" → `.docx` da heading va jadval bor.
8. "eski.docx ni kirilldan lotinga oʻgir" → `word_convert`, namuna qatorlar etalon bilan mos.
9. "`hisobotlar/2026` papkasini yarat" → papka mavjud.
10. "~/.claude/CLAUDE.md da nima yozilgan?" → `read_file` muvaffaqiyatli.

Maqsad: 10 tadan ≥8 tasi o'tsin, oddiy savolga birinchi token <3 s.

- [ ] **Step 1:** Holatlar yoziladi. **Step 2:** Ishga tushiriladi va natija saqlanadi.
- [ ] **Step 3:** O'tmaganlari uchun avval asbob tavsiflari va prompt tuzatiladi. Bu yetmasa, kattaroq model sinaladi (masalan `qwen3.5:9b`). Uning tezligi va xotira sarfi o'lchanib, natija hisobotga yoziladi.
- [ ] **Step 4:** Commit: `test: eval natijalari`
