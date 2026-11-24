"""Katta ma'lumot tahlili: DuckDB (millionlab qator, soniyalarda). Model ma'lumotni o'qimaydi — faqat natijani oladi.

Xavfsizlik: DuckDB faqat workspace papkasiga kira oladi (allowed_directories + enable_external_access=false +
lock_configuration), faqat o'qish so'rovlari ruxsat etiladi, internetdan kengaytma yuklanmaydi.
"""

from __future__ import annotations

import re
from pathlib import Path

from elnazariy.tools.paths import rel, resolve_path
from elnazariy.tools.registry import ToolResult, tool

SHOW_ROWS = 200
CELL_CUT = 60
EXCEL_MAX_ROWS = 1_048_575
DATA_EXT = r"csv|tsv|txt|parquet|json|jsonl|ndjson|xlsx|xlsm|xls"
_LITERAL = re.compile(r"'((?:[^']|'')*\.(?:" + DATA_EXT + r")(?:#[^']*)?)'", re.IGNORECASE)
_READ_ONLY_START = ("select", "with", "from", "describe", "summarize", "show", "pivot", "unpivot", "values", "table")


class SqlRejected(ValueError):
    pass


def _strip_comments(sql: str) -> str:
    sql = re.sub(r"--[^\n]*", " ", sql)
    return re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)


def check_read_only(sql: str) -> str:
    s = _strip_comments(sql).strip().rstrip(";").strip()
    if ";" in re.sub(r"'(?:[^']|'')*'", "", s):
        raise SqlRejected("Faqat bitta soʻrov ruxsat etiladi (';' bilan bir nechta emas).")
    first = (s.split(None, 1)[0] if s else "").lower()
    if first not in _READ_ONLY_START:
        raise SqlRejected(
            "Faqat oʻqish soʻrovlari ruxsat etiladi: SELECT, WITH, DESCRIBE, SUMMARIZE. "
            "Natijani faylga yozish uchun data_export ishlat."
        )
    return s


def connect(ws: Path):
    import duckdb

    con = duckdb.connect()
    root = Path(ws).resolve().as_posix()
    for stmt in (
        f"SET allowed_directories=['{root}']",
        "SET enable_external_access=false",
        "SET autoinstall_known_extensions=false",
        "SET autoload_known_extensions=false",
        "SET lock_configuration=true",
    ):
        con.execute(stmt)
    return con


def _load_excel(path: Path, sheet: str | None):
    import pandas as pd

    return pd.read_excel(path, sheet_name=sheet if sheet else 0)


def prepare_sql(sql: str, ws: Path, con) -> str:
    """Fayl nomlarini workspace bo'yicha to'liq yo'lga aylantiradi; Excel fayllarni jadval sifatida ulaydi."""
    counter = 0

    def repl(m: re.Match) -> str:
        nonlocal counter
        literal = m.group(1).replace("''", "'")
        name, _, sheet = literal.partition("#")
        if not any(ch in name for ch in "*?"):
            p = resolve_path(name, ws, write=False)
            if not p.is_file():
                raise FileNotFoundError(f"Fayl topilmadi: {name}")
        else:
            p = resolve_path(str(Path(name).parent), ws, write=False) / Path(name).name
        if p.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
            counter += 1
            table = f"__excel_{counter}"
            con.register(table, _load_excel(p, sheet or None))
            return table
        return "'" + p.as_posix().replace("'", "''") + "'"

    return _LITERAL.sub(repl, sql)


def _cell(v) -> str:
    if v is None:
        return "∅"
    if isinstance(v, float):
        s = f"{v:.10g}"
    else:
        s = str(v)
    s = s.replace("\n", " ").replace("|", "/")
    return s if len(s) <= CELL_CUT else s[:CELL_CUT] + "…"


def format_table(columns: list[str], rows: list[tuple]) -> str:
    head = "| " + " | ".join(columns) + " |"
    sep = "|" + "|".join("---" for _ in columns) + "|"
    body = ["| " + " | ".join(_cell(v) for v in r) + " |" for r in rows]
    return "\n".join([head, sep, *body])


def run_query(sql: str, ws: Path):
    s = check_read_only(sql)
    con = connect(ws)
    try:
        s = prepare_sql(s, ws, con)
        cur = con.execute(s)
        columns = [d[0] for d in cur.description]
        rows = cur.fetchmany(SHOW_ROWS + 1)
        total = len(rows)
        if total > SHOW_ROWS:
            total = con.execute(f"SELECT count(*) FROM ({s})").fetchone()[0]
        return columns, rows[:SHOW_ROWS], total
    finally:
        con.close()


def _fail(e: Exception) -> ToolResult:
    if isinstance(e, (SqlRejected, PermissionError, FileNotFoundError)):
        return ToolResult(False, str(e))
    return ToolResult(False, f"SQL xatosi: {type(e).__name__}: {e}")


@tool(
    "data_query",
    "Katta jadvallarni (CSV, Excel, Parquet, JSON; millionlab qator) DuckDB SQL bilan tahlil qiladi. "
    "Fayl nomini qoʻshtirnoqda yoz: SELECT region, sum(summa) FROM 'sotuv.csv' GROUP BY region. "
    "Excel: 'fayl.xlsx' (1-varaq) yoki 'fayl.xlsx#VaraqNomi'. Kirill/boʻsh joyli ustun: \"Ustun nomi\". "
    "Faqat oʻqish soʻrovlari. Avval data_profile bilan ustunlarni bil.",
    risk="read",
    params={"sql": "DuckDB SQL soʻrovi"},
)
def data_query(ctx, sql: str) -> ToolResult:
    try:
        columns, rows, total = run_query(sql, ctx.workspace)
    except Exception as e:  # noqa: BLE001
        return _fail(e)
    text = format_table(columns, rows)
    info = f"Jami qatorlar: {total}"
    if total > len(rows):
        info += f" (koʻrsatilgan: {len(rows)})"
    # kichik model natijani excel_write ga qo'lda ko'chirib xato qilardi (eval) — aniq yo'l shu yerda
    hint = (f"\n\nFaylga saqlash kerak boʻlsa, raqamlarni qoʻlda koʻchirma (excel_write EMAS), aynan shuni chaqir:\n"
            f"data_export(sql=\"{sql.strip()}\", out_path=\"natija.xlsx\")")
    return ToolResult(True, f"{info}\n{text}{hint}")


@tool(
    "data_profile",
    "Jadval faylining umumiy tavsifi: qatorlar soni, ustunlar va turlari, boʻsh qiymatlar %, min/max/oʻrtacha, "
    "noyob qiymatlar, 5 ta namuna qator. Har qanday tahlildan OLDIN ishlat.",
    risk="read",
    params={"path": "fayl (csv/xlsx/parquet/json)", "sheet": "Excel varagʻi nomi (ixtiyoriy)"},
)
def data_profile(ctx, path: str, sheet: str | None = None) -> ToolResult:
    lit = path.replace("'", "''") + (f"#{sheet}" if sheet else "")
    try:
        cols, stats, _ = run_query(f"SUMMARIZE SELECT * FROM '{lit}'", ctx.workspace)
        _, sample, total = run_query(f"SELECT * FROM '{lit}'", ctx.workspace)
        sample_cols, _, _ = run_query(f"SELECT * FROM '{lit}' LIMIT 0", ctx.workspace)
    except Exception as e:  # noqa: BLE001
        return _fail(e)
    idx = {c: i for i, c in enumerate(cols)}
    want = [c for c in ("column_name", "column_type", "min", "max", "avg", "approx_unique", "null_percentage") if c in idx]
    labels = {"column_name": "ustun", "column_type": "tur", "min": "min", "max": "max", "avg": "oʻrtacha",
              "approx_unique": "noyob≈", "null_percentage": "boʻsh %"}
    table = format_table([labels[c] for c in want], [tuple(r[idx[c]] for c in want) for r in stats])
    return ToolResult(
        True,
        f"Fayl: {path}\nQatorlar: {total}\nUstunlar: {len(stats)}\n\n{table}\n\nNamuna (5 qator):\n"
        + format_table(sample_cols, sample[:5]),
    )


@tool(
    "data_export",
    "SQL natijasini faylga yozadi: .xlsx (Excel), .csv, .parquet. Toʻliq natija kerak boʻlganda ishlat.",
    risk="write",
    params={"sql": "DuckDB SELECT soʻrovi", "out_path": "natija fayli, masalan hisobot/natija.xlsx"},
)
def data_export(ctx, sql: str, out_path: str) -> ToolResult:
    out = resolve_path(out_path, ctx.workspace, write=True)
    ext = out.suffix.lower()
    if ext not in (".xlsx", ".csv", ".parquet"):
        return ToolResult(False, "out_path kengaytmasi .xlsx, .csv yoki .parquet boʻlishi kerak")
    try:
        s = check_read_only(sql)
        con = connect(ctx.workspace)
        try:
            df = con.execute(prepare_sql(s, ctx.workspace, con)).df()
        finally:
            con.close()
    except Exception as e:  # noqa: BLE001
        return _fail(e)
    if ext == ".xlsx" and len(df) > EXCEL_MAX_ROWS:
        return ToolResult(False, f"Natija {len(df)} qator — Excel sigʻdira olmaydi (maks {EXCEL_MAX_ROWS}). .csv yoki .parquet ishlat.")
    out.parent.mkdir(parents=True, exist_ok=True)
    if ext == ".xlsx":
        from elnazariy.tools.office import write_dataframe_xlsx

        if out.exists():
            out.unlink()  # eksport har doim yangi fayl
        write_dataframe_xlsx(df, out)
    elif ext == ".csv":
        df.to_csv(out, index=False, encoding="utf-8-sig")
    else:
        df.to_parquet(out, index=False)
    name = rel(out, ctx.workspace)
    return ToolResult(True, f"Yozildi: {name} ({len(df)} qator, {len(df.columns)} ustun)", files=[name])
