"""Claude Code uslubidagi ish intizomi — kichik model uchun harness darajasida majburlanadi.

Eval topilmalari (2026-11-27): model xatoni ishga tushirib koʻrmasdan tuzatardi (main.py ni Flask ga qayta
yozdi), foydalanuvchining matn.txt faylini oʻqimasdan ustidan yozdi, natijada boʻsh soʻz ('' - 15 marta)
chiqsa ham «tayyor» dedi. Bu yerdagi yordamchilar sof funksiyalar — loop.py va files.py ishlatadi.
"""

from __future__ import annotations

import ast
import difflib
import importlib.util
import os
import re
import sys
from pathlib import Path

# Faqat «xato yuz beryapti» xabari. Opus review: «error handling qoʻsh», «xato bormi tekshir»,
# «ishga tushmasin deb sozla» avval mos kelardi va oddiy tahrir bloklanardi.
ERROR_REPORT = re.compile(
    r"xato(lik)?\s*(ber(yap|di|ad)|chiq(yap|di|ad|ar)|kel(yap|di))|ishlama(yap|di|y\s*qol)|"
    r"ishga\s*tushma(yap|di)|buzil(di|ib)|ochilma(yap|di)|\bcrash|\btraceback\b|"
    r"\b(error|exception)\b(?!\s*(handling|handler|qoʻsh|qo'sh|qosh))\s*(ber|chiq|:)|"
    r"(oʻt|o't|o‘t|\bot)ma(yap|di)", re.IGNORECASE)
CODE_EXT = {".py", ".js", ".ts", ".mjs", ".cjs", ".ps1", ".bat", ".cmd", ".sh"}
EXEC_RUN = {"run_python", "run_command", "run_tests"}
# «Error rate: 0.1», «0 failed», «no Error found» — muvaffaqiyat; faqat haqiqiy xato belgilari
FAIL_MARK = re.compile(r"Traceback \(most recent|\bFAILED\b|\b[1-9]\d* failed|ModuleNotFoundError|SyntaxError|"
                       r"^\w*(Error|Exception): ", re.MULTILINE)
EMPTY_KEY = re.compile(r"^\s*(\d+[.)]\s*)?(''|\"\")\s*[-:—]", re.MULTILINE)

REPRODUCE = ("[Bajarilmadi: avval xatoni oʻz koʻzing bilan koʻr. run_command bilan dasturni ishga tushir "
             "(masalan `python main.py` yoki run_tests), xato matnini oʻqi, keyin faqat oʻsha sababni minimal "
             "tuzat (edit_file). Butun faylni qayta yozma, yangi kutubxona qoʻshma.]")
VERIFY = ("Kod yozding/oʻzgartirding, lekin ishga tushirib tekshirmading. Hozir run_tests yoki run_command bilan "
          "haqiqiy maʼlumotda ishga tushir; natija kutilganga mosligini (boʻsh qiymatlar, notoʻgʻri sonlar) koʻr, "
          "xato boʻlsa tuzat. Keyin qisqa hisobot ber.")
VERIFY_FAILED = ("Oxirgi ishga tushirishda xato chiqdi. Sababini oʻqib tuzat va qayta ishga tushir; "
                 "tuzatolmasang, xato qolganini rostini ayt — «tayyor» dema.")
EMPTY_KEY_NOTE = ("\n\n[Diqqat: natijada boʻsh satr ('') kalit sifatida bor — bu bag. Soʻzlarga boʻlishda "
                  "split() ni argumentsiz ishlat va boʻsh qiymatlarni tashla, keyin qayta ishga tushir.]")
NO_DEPS = ("\n\n[Diqqat: {mods} oʻrnatilmagan va internet yoʻq. Faqat standart kutubxona bilan yoz "
           "(json, argparse, http.server, collections, pathlib, sqlite3 ...).]")
REWRITE_NOTE = ("\n\n[Fayl deyarli butunlay qayta yozildi. Kichik tuzatish uchun edit_file afzal; "
                "foydalanuvchi soʻramagan oʻzgarish (yangi freymvork, boshqa vazifa) qilma.]")
MISSING_MOD = re.compile(r"No module named '([\w.]+)'")


def file_key(p: Path) -> str:
    return os.path.normcase(str(p))


def is_code(path: Path | None) -> bool:
    return path is not None and path.suffix.lower() in CODE_EXT


def run_failed(ok: bool, output: str) -> bool:
    return (not ok) or bool(FAIL_MARK.search(output or "")) or bool(EMPTY_KEY.search(output or ""))


def output_notes(output: str) -> str:
    """Ishga tushirish natijasiga qoʻshimcha ogohlantirishlar (boʻsh kalit, oʻrnatilmagan modul)."""
    note = ""
    if EMPTY_KEY.search(output or ""):
        note += EMPTY_KEY_NOTE
    mods = sorted(set(MISSING_MOD.findall(output or "")))
    if mods:
        note += NO_DEPS.format(mods=", ".join(mods))
    return note


def missing_imports(content: str, workspace: Path) -> list[str]:
    """Python kodidagi oʻrnatilmagan (va loyihada ham yoʻq) yuqori darajadagi importlar."""
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split(".")[0])
    out = []
    for n in sorted(names):
        if n in sys.stdlib_module_names or (workspace / f"{n}.py").exists() or (workspace / n).is_dir():
            continue
        try:
            if importlib.util.find_spec(n) is not None:
                continue
        except (ImportError, ValueError):
            pass
        out.append(n)
    return out


def mostly_rewritten(old: str, new: str) -> bool:
    if len(old.strip()) < 40:
        return False
    return difflib.SequenceMatcher(None, old, new).quick_ratio() < 0.4 or \
        difflib.SequenceMatcher(None, old, new).ratio() < 0.4
