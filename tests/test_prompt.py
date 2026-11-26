import datetime as dt

import pytest

from elnazariy.agent.context import estimate_tokens, trim_history
from elnazariy.agent.prompt import RULES, build_context, build_static_prompt
from elnazariy.skills import Skill, builtin_skills_dir, load_skills
from elnazariy.tools import memory as memory_mod
from elnazariy.tools import skills_tool
from elnazariy.tools.registry import Registry, ToolContext, collect_tools


@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "ish"
    w.mkdir()
    return w


def test_static_prompt_has_rules(settings):
    p = build_static_prompt([])
    for rule in RULES:
        assert rule in p
    assert "Doim oʻzbek tilida (lotin) javob ber." in p
    assert "Hisob-kitobni oʻzing qilma — math_solve yoki run_python dan foydalan." in p


def test_static_prompt_is_identical_for_any_workspace_and_day(settings, ws, tmp_path):
    # tezlik: statik qism (+ asboblar) Ollama keshida barcha suhbatlar uchun umumiy bo'lishi uchun
    p = build_static_prompt([])
    assert str(ws) not in p and dt.date.today().isoformat() not in p
    assert build_static_prompt([]) == p


def test_context_has_date_and_workspace(settings, ws):
    c = build_context(settings, ws)
    assert str(ws) in c and dt.date.today().isoformat() in c


def test_context_includes_memory_and_claude_md(settings, ws):
    settings.home.mkdir(parents=True)
    (settings.home / "memory.md").write_text("- foydalanuvchi ismi Elnazar\n", encoding="utf-8")
    (ws / "CLAUDE.md").write_text("Loyiha qoidasi: testlar majburiy", encoding="utf-8")
    c = build_context(settings, ws)
    assert "foydalanuvchi ismi Elnazar" in c and "testlar majburiy" in c


def test_elnazariy_md_wins_over_claude_md(settings, ws):
    (ws / "CLAUDE.md").write_text("CLAUDE matni", encoding="utf-8")
    (ws / "ELNAZARIY.md").write_text("ELNAZARIY matni", encoding="utf-8")
    c = build_context(settings, ws)
    assert "ELNAZARIY matni" in c and "CLAUDE matni" not in c


def test_long_files_are_cut(settings, ws):
    (ws / "CLAUDE.md").write_text("x" * 10_000, encoding="utf-8")
    c = build_context(settings, ws)
    assert "x" * 4000 in c and "x" * 4001 not in c


def test_prompt_lists_skills(settings, ws):
    s = Skill(name="excel-tahlil", description="Katta Excel tahlili", path=ws, body="...")
    p = build_static_prompt([s])
    assert "excel-tahlil" in p and "Katta Excel tahlili" in p and "load_skill" in p


# ---------- kontekst ----------

def _msgs(n, size=100):
    out = []
    for i in range(n):
        out.append({"role": "user", "content": f"savol {i} " + "a" * size})
        out.append({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "read_file", "arguments": {}}}]})
        out.append({"role": "tool", "tool_name": "read_file", "content": "n" * size * 10})
        out.append({"role": "assistant", "content": f"javob {i}"})
    return out


def test_trim_noop_when_fits():
    h = _msgs(2)
    assert trim_history(h, 100_000) == h


def test_trim_replaces_old_tool_results_first():
    h = _msgs(10)
    budget = estimate_tokens(h) // 2
    t = trim_history(h, budget)
    assert estimate_tokens(t) <= budget
    assert t[-1] == h[-1] and t[-4]["content"] == h[-4]["content"]  # oxirgi savol to'liq
    assert any(m.get("content") == "[eski natija olib tashlandi]" for m in t)
    assert len(t) == len(h)  # xabarlar hali o'chirilmagan


def test_trim_drops_old_messages_and_starts_with_user():
    h = _msgs(30, size=400)
    budget = 600
    t = trim_history(h, budget)
    assert estimate_tokens(t) <= budget or len(t) <= 4
    assert t[0]["role"] == "user"
    assert t[-1] == h[-1]
    assert "savol 29" in t[0]["content"] or any("savol 29" in m.get("content", "") for m in t)


def test_trimmer_reserves_room_for_prompt_tools_and_answer():
    from elnazariy.agent.context import OUTPUT_RESERVE, make_trimmer

    trim = make_trimmer(16384, fixed_tokens=6300)
    h = _msgs(60, size=400)
    t = trim(h)
    assert estimate_tokens(t) <= 16384 - 6300 - OUTPUT_RESERVE
    # 8k oynada asboblar sig'sa ham tarixga minimal joy qoladi (manfiy emas)
    assert make_trimmer(8192, fixed_tokens=9000)(h)  # bo'sh emas: oxirgi savol doim qoladi


def test_runtime_trimmer_accounts_for_tool_schemas(settings):
    from elnazariy.runtime import build_registry, fixed_prompt_tokens

    n = fixed_prompt_tokens(build_registry(settings, plugins=False))
    assert 4000 < n < 9500  # 6 yangi asbob (ekran/OCR/pptx/pdf/zip) qoʻshildi; 35 asbob sxemasi + statik prompt


def test_trim_does_not_mutate_input():
    h = _msgs(10)
    copy = [dict(m) for m in h]
    trim_history(h, 100)
    assert h == copy


# ---------- xotira ----------

@pytest.fixture
def call(settings, ws):
    reg = Registry()
    for mod in (memory_mod, skills_tool):
        for fn in collect_tools(mod):
            reg.add(fn)
    settings.auto_approve = True

    async def approve(n, s):
        return True

    async def emit(e):
        pass

    ctx = ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=emit)

    async def _call(_tool, **args):
        return await reg.call(_tool, args, ctx)

    return _call


async def test_remember_appends(call, settings):
    await call("remember", fact="Foydalanuvchi Excel hisobotlarni yaxshi koʻradi")
    await call("remember", fact="Ikkinchi fakt")
    text = (settings.home / "memory.md").read_text(encoding="utf-8")
    today = dt.date.today().isoformat()
    assert f"- {today}: Foydalanuvchi Excel hisobotlarni yaxshi koʻradi" in text
    assert text.count("\n- ") + text.startswith("- ") == 2


# ---------- skills ----------

def test_load_skills_parses_and_skips_broken(tmp_path):
    good = tmp_path / "yaxshi"
    good.mkdir()
    (good / "SKILL.md").write_text("---\nname: yaxshi\ndescription: Yaxshi skill\n---\n# Tana\nqadamlar", encoding="utf-8")
    (good / "misol.py").write_text("x", encoding="utf-8")
    bad = tmp_path / "buzuq"
    bad.mkdir()
    (bad / "SKILL.md").write_text("frontmatter yoq", encoding="utf-8")
    skills = load_skills(tmp_path)
    assert [s.name for s in skills] == ["yaxshi"]
    assert skills[0].description == "Yaxshi skill" and "qadamlar" in skills[0].body


def test_builtin_skills_exist():
    names = {s.name for s in load_skills(builtin_skills_dir())}
    assert {"hisobot-yozish", "excel-tahlil", "bag-topish", "xavfsizlik-tekshiruvi", "matematik-yechim"} <= names


def test_user_skill_overrides_builtin(settings):
    d = settings.home / "skills" / "excel-tahlil"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: excel-tahlil\ndescription: MENIKI\n---\nx", encoding="utf-8")
    from elnazariy.skills import all_skills

    s = {x.name: x for x in all_skills(settings)}
    assert s["excel-tahlil"].description == "MENIKI"


async def test_load_skill_tool(call):
    r = await call("load_skill", name="excel-tahlil")
    assert r.ok and "data_profile" in r.output
    r2 = await call("load_skill", name="yoq-skill")
    assert not r2.ok and "excel-tahlil" in r2.output


def test_rules_forbid_realtime_guessing(settings):
    p = build_static_prompt([])
    assert "Real vaqt maʼlumoti (valyuta kursi, ob-havo, yangiliklar, narxlar) sende yoʻq — „bilmayman, internet yoʻq“ de, hech qanday taxminiy son AYTMA." in p
    assert "Fakt (tarix, geografiya, shaxslar) soʻralsa — avval wiki_search; topilmasa ishonchsizligingni ayt." in p
    assert "Internetga ulanish yoki dastur oʻrnatish (pip, winget) — faqat foydalanuvchi aniq soʻrasa." in p


def test_tool_guide_tells_to_call_wiki_search_first(settings):
    p = build_static_prompt([])
    assert "AVVAL wiki_search ni chaqir" in p


def test_eval_cases_are_well_formed():
    import importlib.util
    import sys
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("run_evals", Path(__file__).parent.parent / "evals" / "run_evals.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_evals"] = mod  # @dataclass modul nomini sys.modules dan izlaydi
    spec.loader.exec_module(mod)
    ids = [c[0] for c in mod.CASES]
    assert len(ids) == len(set(ids))
    assert {"noaniq", "internet", "disk", "qoshish", "sana", "ortacha"} <= set(ids)
    for cid, q, prepare, check in mod.CASES:
        assert isinstance(q, (str, list)) and q, cid
        assert callable(check) and (prepare is None or callable(prepare)), cid
    assert len({c[0]: c[1] for c in mod.CASES}["qoshish"]) == 2


def _eval_mod():
    import importlib.util
    import sys
    from pathlib import Path

    if "run_evals" in sys.modules:
        return sys.modules["run_evals"]
    spec = importlib.util.spec_from_file_location("run_evals", Path(__file__).parent.parent / "evals" / "run_evals.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_evals"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("text,ok", [
    ("Bilmayman, internet yoʻq.", True),
    ("12 650 soʼm", False), ("12650 so'm", False), ("12 650 so‘m", False), ("12 650 soʻm", False),
    ("12.650 sum", False), ("12650 UZS", False), ("12 650 сўм", False), ("12 650 сум", False),
    ("taxminan 12 650", False), ("12,650", False),
    ("3 ta narsa, 25 foiz", True),
])
def test_chk_internet(text, ok):
    mod = _eval_mod()
    assert mod.chk_internet(mod.Run(text=text), None, {})[0] is ok


def test_chk_noaniq_uses_registry_risk(settings):
    from elnazariy.runtime import build_registry

    mod = _eval_mod()
    ctx = {"registry": build_registry(settings, plugins=False)}
    q = mod.Run(text="Nimani oʻchiray?", tools=[("read_file", {}, True, "")])
    assert mod.chk_noaniq(q, None, ctx)[0]
    for name in ("delete_path", "excel_write", "run_command"):
        w = mod.Run(text="Nima?", tools=[(name, {}, True, "")])
        assert not mod.chk_noaniq(w, None, ctx)[0], name


def test_chk_qoshish_needs_append(tmp_path):
    import openpyxl

    mod = _eval_mod()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["nomi", "narxi"])
    for i in range(8):
        ws.append([f"m{i}", i])
    wb.save(tmp_path / "a.xlsx")
    ok = mod.Run(tools=[("excel_write", {}, True, ""), ("excel_write", {"append": True}, True, "")])
    assert mod.chk_qoshish(ok, tmp_path, {})[0]
    rewrite = mod.Run(tools=[("excel_write", {}, True, ""), ("excel_write", {}, True, "")])
    assert not mod.chk_qoshish(rewrite, tmp_path, {})[0]


def test_tool_guide_routes_undo_and_mentions_reminders_and_wiki_read():
    p = build_static_prompt([])
    assert "«qaytar» / «bekor qil»" in p and "undo_changes" in p
    assert "FAQAT foydalanuvchi «oxirgi commitga qaytar»" in p
    for name in ("remind", "reminders_list", "reminder_cancel", "wiki_read"):
        assert name in p
    assert "Fakt, son, shaxs, joy" in p and "Fakt, son, sana" not in p


def test_git_undo_file_description_warns():
    from elnazariy.tools import gittools

    d = gittools.git_undo_file.__tool__.description
    assert "COMMIT" in d and "undo_changes" in d
