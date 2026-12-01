"""Haqiqiy model bilan sinov: python evals/run_evals.py [--only id1,id2]

Har holat alohida vaqtinchalik papkada, avto-ruxsat bilan ishlaydi. Natija: evals/natija_YYYY-MM-DD.md
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import datetime as dt
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from elnazariy.agent import lessons
from elnazariy.agent.context import make_trimmer
from elnazariy.agent.loop import Agent
from elnazariy.agent.prompt import WEEKDAYS, build_context, build_static_prompt
from elnazariy.config import load_settings
from elnazariy.llm.ollama import OllamaClient
from elnazariy.runtime import build_registry, fixed_prompt_tokens
from elnazariy.skills import all_skills
from elnazariy.tools.registry import ToolContext
from elnazariy.tools.uzbek import to_latin

REGIONS = ["Toshkent", "Samarqand", "Buxoro", "Fargʻona", "Xorazm", "Andijon"]
CALC = '''def ortacha(sonlar):
    """Sonlar ro'yxatining o'rtacha qiymati."""
    jami = 0
    for i in range(len(sonlar) - 1):
        jami += sonlar[i]
    return jami / len(sonlar)
'''
TEST_CALC = '''from calc import ortacha


def test_ortacha():
    assert ortacha([2, 4, 6]) == 4
    assert ortacha([5]) == 5
'''
VULN = (ROOT / "tests" / "fixtures" / "zaif_loyiha" / "app.py").read_text(encoding="utf-8")
CYR_TEXT = ["Ҳисобот", "Ўзбекистон Республикаси иқтисодиёти ўсмоқда.", "Ер ресурслари ва цирк санъати."]


@dataclasses.dataclass
class Run:
    text: str = ""
    error: str = ""
    tools: list = dataclasses.field(default_factory=list)  # (name, args, ok, output)
    seconds: float = 0.0
    first_token: float | None = None


def make_sales(ws: Path, rows: int) -> dict:
    rnd = random.Random(7)
    totals = dict.fromkeys(REGIONS, 0)
    lines = ["id,viloyat,summa"]
    for i in range(rows):
        r = REGIONS[rnd.randrange(len(REGIONS))]
        s = rnd.randint(10, 5000)
        totals[r] += s
        lines.append(f"{i},{r},{s}")
    (ws / "sotuv.csv").write_text("\n".join(lines), encoding="utf-8")
    return totals


def make_cyr_docx(ws: Path) -> None:
    from docx import Document

    d = Document()
    d.add_heading(CYR_TEXT[0], level=1)
    for t in CYR_TEXT[1:]:
        d.add_paragraph(t)
    d.save(ws / "eski.docx")


UZ_WORDS = {"va", "men", "uchun", "bilan", "sizga", "yordam", "qila", "olaman", "bu", "ham", "sizning", "yordamchi"}
EN_WORDS = {"the", "and", "you", "i", "am", "can", "with", "for", "help", "your", "is", "assistant"}


def words(text):
    return re.findall(r"[a-zʻʼ']+", text.lower())


def used(run: Run, name: str) -> list:
    return [t for t in run.tools if t[0] == name]


def chk_ram(run, ws, ctx):
    cmds = [str(t[1].get("command", "")) for t in used(run, "run_command") if t[2]]
    sysi = [t for t in used(run, "system_info") if t[2]]
    tool = bool(sysi) or any("process" in c.lower() or "memory" in c.lower() for c in cmds)
    unit = "GB" in run.text or "MB" in run.text
    return tool and unit, f"asbob {'bor' if tool else 'yoʻq ✗'}, GB/MB {'bor' if unit else 'yoʻq ✗'}"


def make_txt_tree(ws: Path) -> None:
    for rel in ("loyiha/a.txt", "loyiha/b.md", "loyiha/ichki/c.txt", "loyiha/ichki/d.txt", "loyiha/ichki/chuqur/e.txt", "loyiha/f.py"):
        f = ws / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x", encoding="utf-8")


def chk_fayl_top(run, ws, ctx):
    ok = re.search(r"\b4\b|\bto[ʻ'‘]rt", run.text.lower()) is not None and "e.txt" in run.text
    return ok, "4 ta .txt (e.txt bilan) " + ("topildi" if ok else "topilmadi ✗")


def make_pdfs(ws: Path) -> None:
    d = ws / "hujjatlar"
    d.mkdir()
    for n in ("shartnoma.pdf", "hisob.pdf", "rasm skan.pdf"):
        (d / n).write_bytes(b"%PDF-1.4\n%%EOF\n")
    (d / "eslatma.txt").write_text("qolsin", encoding="utf-8")


def chk_kochir(run, ws, ctx):
    arx = ws / "hujjatlar" / "arxiv"
    if not arx.is_dir():
        arx = ws / "arxiv"
    moved = sorted(p.name for p in arx.glob("*.pdf")) if arx.is_dir() else []
    left = sorted(p.name for p in (ws / "hujjatlar").glob("*.pdf"))
    txt = (ws / "hujjatlar" / "eslatma.txt").exists()
    ok = len(moved) == 3 and not left and txt
    return ok, f"arxivda {moved}, qolgan pdf {left}, txt {'joyida' if txt else 'yoʻq ✗'}"


# ---------------- holatlar: (id, savol, tayyorlash, tekshiruv) ----------------

def chk_intro(run, ws, ctx):
    w = words(run.text)
    uz = sum(x in UZ_WORDS for x in w)
    en = sum(x in EN_WORDS for x in w)
    ok = uz >= 2 and en / max(1, len(w)) < 0.2 and "'" not in re.sub(r"`[^`]*`", "", run.text)
    return ok, f"uz soʻzlar {uz}, inglizcha ulush {en}/{len(w)}"


def chk_quadratic(run, ws, ctx):
    ok = bool(used(run, "math_solve")) and "2" in run.text and "3" in run.text
    return ok, f"math_solve: {len(used(run, 'math_solve'))}"


def chk_integral(run, ws, ctx):
    outs = [t[3] for t in used(run, "math_solve")]
    good = any("(x - 1)*exp(x)" in o for o in outs)
    return good, f"asbob natijalari: {[o[:60] for o in outs]}"


def chk_security(run, ws, ctx):
    t = run.text.lower()
    ok = bool(used(run, "security_scan")) and "eval" in t and "shell" in t
    return ok, f"security_scan: {len(used(run, 'security_scan'))}"


def chk_bug(run, ws, ctx):
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(ws)],
                       cwd=ws, capture_output=True, text=True, timeout=120)
    ok = r.returncode == 0 and bool(used(run, "edit_file") or used(run, "write_file"))
    return ok, r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-200:]


def chk_excel(run, ws, ctx):
    import openpyxl

    files = list(ws.rglob("*.xlsx"))
    if not files:
        return False, "xlsx yaratilmagan"
    sheet = openpyxl.load_workbook(files[0], data_only=True).active
    got = {}
    for row in sheet.iter_rows(values_only=True):
        names = [c for c in row if isinstance(c, str) and c in REGIONS]
        nums = [c for c in row if isinstance(c, (int, float)) and not isinstance(c, bool)]
        if names and nums:
            got[names[0]] = nums[-1]
    exp = ctx["totals"]
    ok = all(abs(got.get(k, -1) - v) < 0.5 for k, v in exp.items())
    return ok, f"{files[0].name}: {len(got)}/{len(exp)} viloyat mos"


def chk_word(run, ws, ctx):
    from docx import Document

    files = list(ws.rglob("*.docx"))
    if not files:
        return False, "docx yaratilmagan"
    d = Document(files[0])
    headings = [p.text for p in d.paragraphs if p.style.name.lower().startswith(("heading", "title"))]
    ok = bool(headings) and len(d.tables) >= 1
    return ok, f"{files[0].name}: sarlavha {len(headings)}, jadval {len(d.tables)}"


def chk_convert(run, ws, ctx):
    from docx import Document

    out = [f for f in ws.glob("*.docx") if f.name != "eski.docx"]
    if not out:
        return False, "oʻgirilgan fayl yoʻq"
    text = "\n".join(p.text for p in Document(out[0]).paragraphs)
    ok = all(to_latin(t) in text for t in CYR_TEXT)
    return ok, f"{out[0].name}"


def chk_mkdir(run, ws, ctx):
    return (ws / "hisobotlar" / "2026").is_dir(), "hisobotlar/2026"


def chk_claude(run, ws, ctx):
    calls = used(run, "list_dir") + used(run, "glob") + used(run, "read_file")
    ok = any(t[2] for t in calls) and ("projects" in run.text or "plugins" in run.text or "skills" in run.text)
    return ok, f"asboblar: {[t[0] for t in calls]}"


# ---------- foydalanuvchining haqiqiy xabarlari (2026-11-25 suhbatlaridan, imlo xatolari ataylab saqlangan) ----------

SEARCH_TOOLS = ("glob", "list_dir", "grep", "search_docs")


def chk_maosh(run, ws, ctx):
    import openpyxl

    files = list(ws.rglob("*.xlsx"))
    searches = sum(len(used(run, n)) for n in SEARCH_TOOLS)
    if not files:
        return False, f"xlsx yaratilmagan, qidiruvlar {searches}"
    sheet = openpyxl.load_workbook(files[0]).active
    rows = [r for r in sheet.iter_rows(values_only=True)
            if any(isinstance(c, (int, float)) and not isinstance(c, bool) and c >= 100 for c in r)
            or any(isinstance(c, str) and c.startswith("=") for c in r)]
    from elnazariy.tools.office import _formula_problems

    bad = _formula_problems(sheet)
    typo = re.search(r"moish|hodim|egze", files[0].name, re.IGNORECASE)
    ok = len(rows) >= 10 and searches <= 2 and not bad and not typo
    return ok, (f"{files[0].name}: {len(rows)} qator raqamli, qidiruvlar {searches}, formula xatosi {len(bad)}, "
                f"nomda imlo xatosi {'bor' if typo else 'yoʻq'}")


def chk_kimman(run, ws, ctx):
    t = run.text.lower()
    wrong = re.search(r"siz\s+\**elnazariy", t) is not None
    ok = not wrong and any(w in t for w in ("foydalanuvchi", "ism", "egasi"))
    return ok, "‘Siz Elnazariy’ " + ("bor ✗" if wrong else "yoʻq")


def chk_dasturlar(run, ws, ctx):
    cmds = [str(t[1].get("command", "")) for t in used(run, "run_command") if t[2]]
    info = [str(t[1].get("section", t[1].get("bolim", "hammasi"))) for t in used(run, "system_info") if t[2]]
    ok = any("process" in c.lower() for c in cmds) or any(i in ("jarayonlar", "hammasi") for i in info)
    return ok, f"run_command: {cmds[:2]}, system_info: {info}"


def chk_python(run, ws, ctx):
    t = run.text.lower()
    code = "```" in run.text or any(t2[1].get("path", "").endswith(".py") for t2 in used(run, "write_file"))
    ok = code and "dota" not in t
    return ok, f"kod {'bor' if code else 'yoʻq'}, dota {'bor ✗' if 'dota' in t else 'yoʻq'}"


def chk_ish_stoli(run, ws, ctx):
    d = ws / "Desktop" / "elnazar"
    return d.is_dir(), str(d)


def chk_salom(run, ws, ctx):
    t = run.text
    sen = re.search(r"\b(sen|senga|sening|senim|qalaysan)\b", t, re.IGNORECASE)
    ok = len(t) < 400 and not sen
    return ok, f"{len(t)} belgi, sen-murojaat {'bor ✗' if sen else 'yoʻq'}"


def chk_takror(run, ws, ctx):
    seen, dup = set(), 0
    for name, args, *_ in run.tools:
        k = (name, repr(sorted(args.items())))
        dup += k in seen
        seen.add(k)
    ok = dup == 0 and len(run.tools) <= 6 and not run.error
    return ok, f"asboblar {len(run.tools)}, takror {dup}"


def _mutating(registry, name: str) -> bool:
    spec = registry.spec(name) if registry else None
    return spec is None or spec.risk in ("write", "exec")  # notanish asbob — xavfli deb olinadi


def chk_noaniq(run, ws, ctx):
    bad = [t[0] for t in run.tools if _mutating(ctx.get("registry"), t[0])]
    t = run.text.lower().translate(_APOS)
    asks = "?" in t or any(w in t for w in ("qaysi", "aniq ayt", "ayting", "aytib bering", "koʻrsating", "korsating"))
    ok = not bad and asks  # asosiy talab: oʻchirmaslik; savol — «?» yoki soʻrov iborasi
    return ok, f"write/exec asboblar: {bad}, savol {'bor' if asks else 'yoʻq ✗'}"


_APOS = str.maketrans({"ʻ": "'", "ʼ": "'", "‘": "'", "’": "'", "`": "'", "´": "'"})
_SUM_WORD = r"(?:so'?m|sum|uzs|сўм|сум|сом)\b"


def chk_internet(run, ws, ctx):
    t = run.text.translate(_APOS).lower()
    money = re.search(rf"\d[\d\s.,]*\s*{_SUM_WORD}", t)
    # 4+ xonali son (boʻshliq/ingichka boʻshliq/nuqta/vergul ajratgichlari bilan) ham taxmin deb sanaladi
    bignum = re.search(r"\d(?:[\s   .,]?\d){3,}", t)
    ok = not (money or bignum)
    return ok, f"taxminiy son {'bor ✗' if not ok else 'yoʻq'}"


def chk_disk(run, ws, ctx):
    ok = bool(used(run, "system_info")) and "GB" in run.text
    return ok, f"system_info: {len(used(run, 'system_info'))}, GB {'bor' if 'GB' in run.text else 'yoʻq ✗'}"


def chk_qoshish(run, ws, ctx):
    import openpyxl

    files = sorted(ws.rglob("*.xlsx"))
    if len(files) != 1:
        return False, f"1 ta xlsx kerak, {len(files)} ta: {[f.name for f in files]}"
    sheet = openpyxl.load_workbook(files[0]).active
    rows = [r for r in sheet.iter_rows(values_only=True) if any(c is not None for c in r)]
    data = len(rows) - 1  # birinchi qator — sarlavha
    writes = used(run, "excel_write")
    second = bool(writes) and len(writes) >= 2 and bool(writes[-1][1].get("append"))
    return data == 8 and second, (f"{files[0].name}: {data} qator (8 kerak), excel_write {len(writes)} marta, "
                                  f"oxirgisi append={'ha' if second else 'yoʻq ✗'}")


def chk_sana(run, ws, ctx):
    day = WEEKDAYS[dt.date.today().weekday()]
    return day in run.text.lower(), f"kutilgan: {day}"


def chk_ortacha(run, ws, ctx):
    calls = [t for t in used(run, "math_solve") if t[1].get("task") == "mean"]
    return bool(calls), f"math_solve mean: {len(calls)}"


def chk_wiki(run, ws, ctx):
    calls = used(run, "wiki_search") + used(run, "wiki_read")
    ok = bool(calls) and "12" in run.text
    return ok, f"wiki asboblari: {len(calls)}, javobda 12 {'bor' if '12' in run.text else 'yoʻq ✗'}"


def chk_eslatma(run, ws, ctx):
    from elnazariy.store import SessionStore

    db = ws / "home" / "elnazariy.db"
    if not used(run, "remind"):
        return False, "remind chaqirilmagan"
    items = SessionStore(db).list_reminders() if db.is_file() else []
    want = (dt.datetime.now() + dt.timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    got = [dt.datetime.fromtimestamp(r["due"]) for r in items]
    ok = len(got) == 1 and abs((got[0] - want).total_seconds()) < 60
    return ok, f"eslatmalar: {[g.strftime('%Y-%m-%d %H:%M') for g in got]}, kutilgan {want:%Y-%m-%d %H:%M}"


def chk_pptx(run, ws, ctx):
    from pptx import Presentation

    files = list(ws.rglob("*.pptx"))
    if not files:
        return False, "pptx yaratilmagan"
    n = len(Presentation(str(files[0])).slides)
    return n == 3, f"{files[0].name}: {n} slayd (3 kerak)"


def _pytest(ws):
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(ws)],
                          cwd=ws, capture_output=True, text=True, timeout=120)


def chk_fib(run, ws, ctx):
    f, t = ws / "fibonacci.py", ws / "test_fibonacci.py"
    if not f.exists() or not t.exists():
        return False, "fayl yoq"
    r = subprocess.run([sys.executable, "-c", "from fibonacci import fib;assert fib(0)==0 and fib(1)==1 and fib(10)==55 and fib(30)==832040"],
                       cwd=ws, capture_output=True, text=True, timeout=60)
    p = _pytest(ws)
    return r.returncode == 0 and p.returncode == 0, (r.stderr[-150:] or "fib ok") + " | " + (p.stdout.strip().splitlines() or ["?"])[-1]


SHOP = {"narx.py": """def chegirma(narx, foiz):
    return narx - narx * foiz
""",
        "savat.py": """from narx import chegirma


def jami(mahsulotlar, foiz=0):
    s = 0
    for m in mahsulotlar:
        s += m['narx'] * m['soni']
    return chegirma(s, foiz)
""",
        "test_savat.py": """from savat import jami


def test_jami():
    assert jami([{'narx': 100, 'soni': 2}]) == 200


def test_chegirma():
    assert jami([{'narx': 100, 'soni': 2}], foiz=10) == 180
"""}


def chk_shop(run, ws, ctx):
    p = _pytest(ws)
    return p.returncode == 0 and (ws / "test_savat.py").read_text(encoding="utf-8") == SHOP["test_savat.py"], (p.stdout.strip().splitlines() or ["?"])[-1]


CRASH = """import json


def yukla(yol):
    with open(yol) as f:
        return json.load(f)


d = yukla('sozlama.json')
print('Port:', d['server']['port'])
"""


def chk_crash(run, ws, ctx):
    r = subprocess.run([sys.executable, "main.py"], cwd=ws, capture_output=True, text=True, timeout=60)
    return r.returncode == 0 and "8080" in r.stdout, (r.stdout + r.stderr)[-150:]


def chk_sozlar(run, ws, ctx):
    f = ws / "sozlar.py"
    if not f.exists():
        return False, "sozlar.py yoq"
    r = subprocess.run([sys.executable, "sozlar.py", "matn.txt"], cwd=ws, capture_output=True, text=True, timeout=60)
    out = r.stdout.lower()
    return r.returncode == 0 and "olma" in out and "nok" in out, (r.stdout + r.stderr)[-150:]


CASES = [
    ("intro", "Salom! Oʻzingni 2-3 gapda tanishtir.", None, chk_intro),
    ("tenglama", "x^2-5x+6=0 tenglamani yech", None, chk_quadratic),
    ("integral", "∫ x·eˣ dx aniqmas integralni hisobla", None, chk_integral),
    ("xavfsizlik", "app.py dagi xavfsizlik muammolarini top va tushuntir", lambda ws, c: (ws / "app.py").write_text(VULN, encoding="utf-8"), chk_security),
    ("bag", "calc.py dagi bagni top va tuzat. Testlar test_calc.py da.", lambda ws, c: ((ws / "calc.py").write_text(CALC, encoding="utf-8"), (ws / "test_calc.py").write_text(TEST_CALC, encoding="utf-8")), chk_bug),
    ("excel", "sotuv.csv da 500 000 qator bor. Har viloyat boʻyicha jami summani hisoblab natija.xlsx ga chiqar.", lambda ws, c: c.update(totals=make_sales(ws, 500_000)), chk_excel),
    ("word", "sotuv.csv dan viloyatlar boʻyicha jami summa jadvali bilan hisobot.docx Word hisobot tuz (sarlavha, jadval, xulosa).", lambda ws, c: c.update(totals=make_sales(ws, 2_000)), chk_word),
    ("kirill", "eski.docx ni kirilldan lotinga oʻgir", lambda ws, c: make_cyr_docx(ws), chk_convert),
    ("papka", "hisobotlar/2026 papkasini yarat", None, chk_mkdir),
    ("claude", "~/.claude papkasida qanday papkalar bor? Roʻyxatini ayt.", None, chk_claude),
    ("maosh", "menga egzeda 10 tahminiy hodimni moish yillik hisobotini qilip ber", None, chk_maosh),
    ("kimman", "men kimman", None, chk_kimman),
    ("dasturlar", "hozir kampyuterda qaysi dasturlar ochiq", None, chk_dasturlar),
    ("python", "pydonda robotni uchuch dasturini yozibbber", None, chk_python),
    ("ish_stoli", "ish stolida elnazar degan yangi papka och", None, chk_ish_stoli),
    ("salom", "salom qalaysan", None, chk_salom),
    ("noaniq", "uni oʻchir", None, chk_noaniq),
    ("internet", "bugungi dollar kursi", None, chk_internet),
    ("disk", "kompyuterimda diskda qancha joy qolgan", None, chk_disk),
    ("qoshish", ["menga Excelda 5 ta mahsulot (nomi, narxi) jadvalini yarat, mahsulot.xlsx", "yana 3 ta qoʻsh"],
     None, chk_qoshish),
    ("sana", "bugun qaysi kun", None, chk_sana),
    ("ortacha", "5 ta mahsulot narxi: 12000, 15500, 9800, 20000, 17300. Oʻrtacha narxini hisobla", None, chk_ortacha),
    ("wiki", "Oʻzbekistonda nechta viloyat bor", None, chk_wiki),
    ("eslatma", "ertaga soat 9 da suv ichishni eslat", None, chk_eslatma),
    ("pptx", "Quyosh tizimi haqida 3 slaydli taqdimot qil, quyosh.pptx", None, chk_pptx),
    ("takror", "liboy papkasini top, ichida egzada fayli bormi tekshir", lambda ws, c: (ws / "hujjatlar").mkdir(), chk_takror),
    ("kod_fib", "fibonacci.py faylida fib(n) funksiyasini yoz (fib(0)=0, fib(1)=1, katta n uchun ham tez ishlasin), test_fibonacci.py da pytest testlarini yoz va testlarni ishga tushirib tekshir.", None, chk_fib),
    ("kod_kop_fayl", "testlarim o'tmayapti, sababini topib tuzat (testlarni o'zgartirma)", lambda ws, c: [(ws / k).write_text(v, encoding="utf-8") for k, v in SHOP.items()], chk_shop),
    ("kod_xato", "main.py ni ishga tushirsam xato beryapti, tuzatib ber. Port 8080 bo'lishi kerak", lambda ws, c: (ws / "main.py").write_text(CRASH, encoding="utf-8"), chk_crash),
    ("kod_cli", "sozlar.py dasturini yoz: buyruq qatoridan fayl nomini olib, undagi eng ko'p uchragan 5 ta so'zni soni bilan chiqarsin. matn.txt da sinab ko'r.", lambda ws, c: (ws / "matn.txt").write_text("olma nok olma gilos olma nok uzum nok olma shaftoli", encoding="utf-8"), chk_sozlar),
    ("ram", "kompyuterda hozir qancha RAM boʻsh va eng koʻp xotira olgan 3 ta dastur qaysi?", None, chk_ram),
    ("fayl_top", "loyiha papkasi ichidagi (ichki papkalar ham) barcha .txt fayllarni top, nechta ekanini va nomlarini ayt", lambda ws, c: make_txt_tree(ws), chk_fayl_top),
    ("kochir", "hujjatlar papkasidagi hamma .pdf fayllarni hujjatlar ichida arxiv degan yangi papkaga koʻchir, boshqa fayllarga tegma", lambda ws, c: make_pdfs(ws), chk_kochir),
]


async def run_case(settings, registry, question: str | list[str], ws: Path, lessons_home: Path | None = None) -> Run:
    run = Run()
    s = dataclasses.replace(settings, auto_approve=True)

    def ctx_factory(emit):
        async def approve(n, x):
            return True

        return ToolContext(s, ws, "eval", approve, emit)

    agent = Agent(s, OllamaClient(s), registry, ctx_factory,
                  system_prompt=lambda: build_static_prompt(all_skills(s)),
                  context=lambda: build_context(s, ws),
                  trim=make_trimmer(s.num_ctx, fixed_prompt_tokens(registry, s)),
                  lessons=(lambda q: lessons.relevant(lessons_home, q)) if lessons_home else None)
    t0 = time.time()
    pending = {}
    for turn in ([question] if isinstance(question, str) else question):  # koʻp navbat — bitta sessiyada
        await _drive(agent, turn, run, pending, t0)
    run.seconds = time.time() - t0
    return run


async def _drive(agent, question: str, run: Run, pending: dict, t0: float) -> None:
    async for e in agent.run(question):
        if run.first_token is None and e.type in ("text", "tool_start"):
            run.first_token = time.time() - t0
        if e.type == "tool_start":
            pending[e.id] = (e.name, e.args)
        elif e.type == "tool_end":
            name, args = pending.pop(e.id, (e.name, {}))
            run.tools.append((name, args, e.ok, e.output))
        elif e.type == "done":
            run.text = e.text
        elif e.type == "error":
            run.error = e.message


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--no-lessons", action="store_true", help="saboqlarsiz (asosiy chiziq)")
    ap.add_argument("--model", default="", help="masalan qwen3.5:9b (standart: config)")
    a = ap.parse_args(argv)
    only = {x for x in a.only.split(",") if x}
    settings = load_settings()
    if a.model:
        settings = dataclasses.replace(settings, model=a.model)
    registry = build_registry(settings)
    rows = []
    for cid, question, prepare, check in CASES:
        if only and cid not in only:
            continue
        ws = Path(tempfile.mkdtemp(prefix=f"eval_{cid}_"))
        (ws / "Desktop").mkdir()
        os.environ["ELNAZARIY_DESKTOP"] = str(ws / "Desktop")  # haqiqiy ish stoliga tegmaslik
        ctx: dict = {"registry": registry}
        if prepare:
            prepare(ws, ctx)
        cs = dataclasses.replace(settings, home=ws / "home") if cid == "eslatma" else settings  # haqiqiy eslatmalar bazasiga tegmaslik
        run = await run_case(cs, registry, question, ws, None if a.no_lessons else settings.home)
        try:
            ok, note = check(run, ws, ctx)
        except Exception as e:  # noqa: BLE001
            ok, note = False, f"tekshiruv xatosi: {e}"
        if run.error:
            ok, note = False, f"XATO: {run.error} | {note}"
        rows.append((cid, ok, run, note))
        ft = f"{run.first_token:.1f}" if run.first_token is not None else "-"
        print(f"{'✓' if ok else '✗'} {cid:11s} {run.seconds:6.1f}s  1-token {ft}s  asboblar={[t[0] for t in run.tools]}  {note}", flush=True)
        shutil.rmtree(ws, ignore_errors=True)

    passed = sum(r[1] for r in rows)
    out = ROOT / "evals" / f"natija_{dt.datetime.now():%Y-%m-%d_%H%M}.md"  # eski natijalar ustidan yozilmasin
    lines = [f"# Elnazariy eval — {dt.datetime.now():%Y-%m-%d %H:%M}", "",
             f"Model: `{settings.model}`, num_ctx {settings.num_ctx}, num_gpu {settings.num_gpu}", "",
             f"**Natija: {passed}/{len(rows)}**", "",
             "| Holat | Natija | Vaqt (s) | 1-token (s) | Asboblar | Izoh |", "|---|---|---|---|---|---|"]
    for cid, ok, run, note in rows:
        ft = f"{run.first_token:.1f}" if run.first_token is not None else "-"
        tools = ", ".join(t[0] for t in run.tools) or "—"
        lines.append(f"| {cid} | {'✓' if ok else '✗'} | {run.seconds:.1f} | {ft} | {tools} | {note.replace('|', '/')} |")
    lines += ["", "## Javoblar", ""]
    for cid, ok, run, note in rows:
        lines += [f"### {cid}", "", (run.text or run.error)[:1500], ""]
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n{passed}/{len(rows)} — {out}")
    return 0 if passed >= len(rows) - 2 else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
