import random
import time

import pandas as pd
import pytest

from elnazariy.tools import data
from elnazariy.tools.registry import Registry, ToolContext, collect_tools

REGIONS = ["Toshkent", "Samarqand", "Buxoro", "Fargʻona", "Xorazm"]


@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "ish"
    w.mkdir()
    return w


@pytest.fixture
def call(settings, ws):
    reg = Registry()
    for fn in collect_tools(data):
        reg.add(fn)
    settings.auto_approve = True

    async def approve(n, s):
        return True

    async def emit(e):
        pass

    ctx = ToolContext(settings=settings, workspace=ws, session_id="s", approve=approve, emit=emit)

    async def _call(name, **args):
        return await reg.call(name, args, ctx)

    return _call


@pytest.fixture(scope="module")
def million_csv(tmp_path_factory):
    d = tmp_path_factory.mktemp("katta")
    rnd = random.Random(42)
    totals = dict.fromkeys(REGIONS, 0)
    lines = ["id,region,summa"]
    for i in range(1_000_000):
        r = REGIONS[i % 5]
        s = rnd.randint(1, 1000)
        totals[r] += s
        lines.append(f"{i},{r},{s}")
    p = d / "sotuv.csv"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p, totals


async def test_million_rows_group_by_exact_and_fast(call, ws, million_csv):
    src, totals = million_csv
    (ws / "sotuv.csv").write_bytes(src.read_bytes())
    t0 = time.time()
    r = await call("data_query", sql="SELECT region, sum(summa) AS jami FROM 'sotuv.csv' GROUP BY region ORDER BY region")
    assert time.time() - t0 < 5
    assert r.ok, r.output
    for region, total in totals.items():
        assert region in r.output and str(total) in r.output
    assert "Jami qatorlar: 5" in r.output


async def test_cyrillic_columns(call, ws):
    (ws / "k.csv").write_text("Ҳудуд,Сумма\nТошкент,10\nТошкент,5\n", encoding="utf-8")
    r = await call("data_query", sql='SELECT "Ҳудуд", sum("Сумма") AS s FROM \'k.csv\' GROUP BY 1')
    assert r.ok and "Тошкент" in r.output and "15" in r.output


async def test_query_result_suggests_exact_export_call(call, ws):
    # eval: model natijani excel_write ga qo'lda ko'chirib xato qildi — tayyor chaqiruv shu yerda ko'rsatiladi
    (ws / "s.csv").write_text("r,s\nA,1\n", encoding="utf-8")
    sql = "SELECT r, sum(s) AS jami FROM 's.csv' GROUP BY r"
    r = await call("data_query", sql=sql)
    assert "data_export" in r.output and sql in r.output
    assert "excel_write" in r.output  # nima QILMASLIK kerakligi ham aytiladi


async def test_many_rows_are_limited_but_counted(call, ws):
    (ws / "n.csv").write_text("x\n" + "\n".join(str(i) for i in range(1000)), encoding="utf-8")
    r = await call("data_query", sql="SELECT * FROM 'n.csv'")
    assert "Jami qatorlar: 1000" in r.output and "koʻrsatilgan: 200" in r.output


@pytest.mark.parametrize("sql", [
    "DROP TABLE x",
    "COPY (SELECT 1) TO 'a.csv'",
    "INSTALL excel",
    "SET enable_external_access=true",
    "SELECT 1; DROP TABLE x",
    "ATTACH 'b.db'",
])
async def test_non_select_rejected(call, sql):
    r = await call("data_query", sql=sql)
    assert not r.ok and "faqat" in r.output.lower()


async def test_file_outside_workspace_rejected(call, ws, tmp_path):
    (tmp_path / "sir.csv").write_text("a\n1\n", encoding="utf-8")
    r = await call("data_query", sql=f"SELECT * FROM '{(tmp_path / 'sir.csv').as_posix()}'")
    assert not r.ok
    r2 = await call("data_query", sql="SELECT * FROM read_csv('../sir.csv')")
    assert not r2.ok


async def test_xlsx_via_pandas(call, ws):
    pd.DataFrame({"ism": ["Ali", "Vali"], "ball": [90, 85]}).to_excel(ws / "b.xlsx", index=False, sheet_name="Natija")
    r = await call("data_query", sql="SELECT avg(ball) AS ortacha FROM 'b.xlsx'")
    assert r.ok and "87.5" in r.output
    r2 = await call("data_query", sql="SELECT ism FROM 'b.xlsx#Natija' WHERE ball > 86")
    assert r2.ok and "Ali" in r2.output and "Vali" not in r2.output


async def test_profile(call, ws):
    (ws / "p.csv").write_text("a,b\n1,x\n,y\n3,\n", encoding="utf-8")
    r = await call("data_profile", path="p.csv")
    assert r.ok
    assert "Qatorlar: 3" in r.output
    assert "a" in r.output and "b" in r.output
    assert "33.3" in r.output  # bo'sh qiymat foizi


async def test_profile_xlsx(call, ws):
    # oxirgi qator butunlay bo'sh bo'lsa Excel uni yozmaydi — shuning uchun bo'sh qiymat o'rtada
    pd.DataFrame({"x": [1, None, 3]}).to_excel(ws / "q.xlsx", index=False)
    r = await call("data_profile", path="q.xlsx")
    assert r.ok and "Qatorlar: 3" in r.output and "33.3" in r.output


async def test_export_xlsx_and_csv(call, ws):
    (ws / "s.csv").write_text("r,s\nA,1\nA,2\nB,5\n", encoding="utf-8")
    r = await call("data_export", sql="SELECT r, sum(s) AS jami FROM 's.csv' GROUP BY r ORDER BY r", out_path="hisobot/natija.xlsx")
    assert r.ok and r.files == ["hisobot/natija.xlsx"]
    df = pd.read_excel(ws / "hisobot" / "natija.xlsx")
    assert df.to_dict("records") == [{"r": "A", "jami": 3}, {"r": "B", "jami": 5}]
    r = await call("data_export", sql="SELECT * FROM 's.csv'", out_path="n.csv")
    assert r.ok and (ws / "n.csv").read_text(encoding="utf-8-sig").startswith("r,s")


async def test_sql_error_is_reported(call, ws):
    (ws / "s.csv").write_text("a\n1\n", encoding="utf-8")
    r = await call("data_query", sql="SELECT yoq_ustun FROM 's.csv'")
    assert not r.ok and "yoq_ustun" in r.output
