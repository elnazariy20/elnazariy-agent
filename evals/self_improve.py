"""Oʻz-oʻzini oʻrgatish sikli: evallarni ishlatadi → muvaffaqiyatsizlarini tahlil qiladi → saboq yozadi →
oʻsha holatlarni qayta ishlatadi → yordam bergan saboqni qoldiradi, yordam bermaganini oʻchiradi.

    .venv/Scripts/python.exe -P evals/self_improve.py [--only kod_xato,kod_cli] [--home D:/tmp/h]

Saboqlar <home>/lessons.jsonl ga yoziladi (standart: ~/.elnazariy) — Elnazariy keyingi suhbatlarda ularni
kontekstda koʻradi. Vazn oʻqitilmaydi (4 GB videokartada imkonsiz) — oʻrganish kontekst orqali.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

import dataclasses

from run_evals import CASES, run_case

from elnazariy.agent import lessons
from elnazariy.agent.discipline import EXEC_RUN, FAIL_MARK, MISSING_MOD
from elnazariy.config import load_settings
from elnazariy.runtime import build_registry

CODE_Q = re.compile(r"\.py\b|dastur|kod|test", re.IGNORECASE)


def diagnose(run, question: str, preexisting: set[str]) -> list[str]:
    """Asboblar izidan saboq turlarini aniqlaydi (qoidalar — model emas)."""
    kinds: list[str] = []
    last_write = max((i for i, t in enumerate(run.tools) if t[0] in ("write_file", "edit_file") and t[2]), default=-1)
    execs = [i for i, t in enumerate(run.tools) if t[0] in EXEC_RUN]
    if last_write >= 0 and not any(i > last_write for i in execs):
        kinds.append("verify")
    read = {str(t[1].get("path", "")) for t in run.tools if t[0] == "read_file"}
    for t in run.tools:
        if t[0] == "write_file" and str(t[1].get("path", "")) in preexisting and str(t[1].get("path", "")) not in read:
            kinds.append("read_before_write")
            break
    outs = " ".join(str(t[3]) for t in run.tools)
    if MISSING_MOD.search(outs):
        kinds.append("no_deps")
    if execs and FAIL_MARK.search(str(run.tools[execs[-1]][3])):
        kinds.append("verify_failed")
    if CODE_Q.search(question) and not execs:
        kinds.append("reproduce" if re.search(r"xato|ishlamay", question, re.IGNORECASE) else "verify")
    if re.search(r"FileNotFoundError|No such file", outs):
        kinds.append("missing_file")
    if re.search(r"^\s*(\d+[.)]\s*)?''\s*[-:]", run.text or "", re.MULTILINE):
        kinds.append("empty_values")
    return list(dict.fromkeys(kinds))


async def run_cases(settings, registry, cases, home):
    results = {}
    for cid, question, prepare, check in cases:
        ws = Path(tempfile.mkdtemp(prefix=f"self_{cid}_"))
        (ws / "Desktop").mkdir()
        os.environ["ELNAZARIY_DESKTOP"] = str(ws / "Desktop")
        ctx: dict = {"registry": registry}
        if prepare:
            prepare(ws, ctx)
        pre = {p.name for p in ws.iterdir() if p.is_file()}
        cs = dataclasses.replace(settings, home=ws / "home") if cid == "eslatma" else settings
        run = await run_case(cs, registry, question, ws, home)
        try:
            ok, note = check(run, ws, ctx)
        except Exception as e:  # noqa: BLE001
            ok, note = False, f"tekshiruv xatosi: {e}"
        results[cid] = (ok, note, run, pre, question)
        print(f"  {'✓' if ok else '✗'} {cid:12s} asboblar={[t[0] for t in run.tools]}  {str(note)[:90]}", flush=True)
        shutil.rmtree(ws, ignore_errors=True)
    return results


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--home", default="")
    a = ap.parse_args(argv)
    only = {x for x in a.only.split(",") if x}
    settings = load_settings()
    home = Path(a.home) if a.home else settings.home
    registry = build_registry(settings)
    cases = [c for c in CASES if not only or c[0] in only]

    print("1) Asosiy oʻtish:")
    first = await run_cases(settings, registry, cases, home)
    failed = [c for c in cases if not first[c[0]][0]]
    if not failed:
        print("Hammasi oʻtdi — yangi saboq kerak emas.")
        return 0

    added: dict[str, list[dict]] = {}
    print("\n2) Tahlil va saboqlar:")
    for cid, *_ in failed:
        _ok, _note, run, pre, question = first[cid]
        q = question if isinstance(question, str) else " ".join(question)
        kinds = diagnose(run, q, pre)
        keys = lessons.keywords(q)
        added[cid] = [lessons.add(home, k, keys, source=f"eval:{cid}") for k in kinds]
        print(f"  {cid}: {kinds or 'aniqlanmadi'}")

    print("\n3) Saboqlar bilan qayta oʻtish:")
    second = await run_cases(settings, registry, failed, home)
    fixed = 0
    for cid, rows in added.items():
        if second[cid][0]:
            fixed += 1
        elif rows:
            for r in rows:
                if r.get("hits", 1) <= 1 and r.get("source") == f"eval:{cid}":
                    lessons.remove(home, r)  # yordam bermagan yangi saboq — shovqin boʻlmasin
    print(f"\nNatija: {len(cases) - len(failed)}/{len(cases)} → {len(cases) - len(failed) + fixed}/{len(cases)} "
          f"(saboqlar: {home / 'lessons.jsonl'})")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
