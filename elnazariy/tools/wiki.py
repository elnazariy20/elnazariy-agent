"""Oflayn Vikipediya (Kiwix ZIM): wiki_search va wiki_read — faqat oʻqish."""

from __future__ import annotations

import re
from functools import lru_cache
from html.parser import HTMLParser
from itertools import zip_longest
from pathlib import Path

from elnazariy.tools.registry import ToolResult, tool
from elnazariy.tools.uzbek import convert

TOP = 5
SNIPPET = 200
READ_LIMIT = 6000
RRF_K = 60
APOSTROPHES = "ʻ'‘’`"
NOT_INSTALLED = ("Oflayn Vikipediya oʻrnatilmagan: python -P scripts/wiki_download.py <papka> "
                 "(soʻng sozlamada wiki_dir ni koʻrsating)")
_CYRILLIC = re.compile("[Ѐ-ӿ]")


def rrf_merge(lists: list[list[str]], k: int = RRF_K) -> list[str]:
    """Reciprocal Rank Fusion: har roʻyxatdagi oʻrin 1/(k+oʻrin) ball beradi."""
    score: dict[str, float] = {}
    for items in lists:
        for rank, key in enumerate(items, 1):
            score[key] = score.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(score, key=lambda x: -score[x])  # sorted barqaror: teng ballda birinchi uchragani oldin


def query_variants(query: str) -> list[str]:
    """Asl soʻrov, apostrof normallash (ʻ va '), lotin↔kirill."""
    q = query.strip()
    base = [q]
    if any(a in q for a in APOSTROPHES):
        base.append(q.translate({ord(a): "ʻ" for a in APOSTROPHES}))
        base.append(q.translate({ord(a): "'" for a in APOSTROPHES}))
    out = list(base)
    for v in base:
        out.append(convert(v, "lotin" if _CYRILLIC.search(v) else "kirill"))
    return list(dict.fromkeys(v for v in out if v))


def _norm(s: str) -> str:
    return s.translate({ord(a): "'" for a in APOSTROPHES}).casefold().strip()


class _Text(HTMLParser):
    SKIP = frozenset({"script", "style", "head", "noscript"})
    BLOCK = frozenset({"p", "div", "br", "li", "tr", "section", "ul", "ol", "table"})
    HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.HEADINGS:
            self.parts.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in self.HEADINGS or tag in ("p", "div", "li"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    p.close()
    text = re.sub(r"[ \t]+", " ", "".join(p.parts))
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _zim_files(wiki_dir: str, til: str) -> list[Path]:
    if not wiki_dir or not Path(wiki_dir).is_dir():
        return []
    files = sorted(Path(wiki_dir).glob("*.zim"))
    til = (til or "hammasi").strip().lower()
    if til in ("uz", "ru"):
        files = [f for f in files if f"_{til}_" in f.name.lower() or f.name.lower().startswith(f"{til}_")]
    return sorted(files, key=lambda f: ("_uz_" not in f.name.lower(), f.name))


@lru_cache(maxsize=8)
def _open(path: str):
    from libzim.reader import Archive
    return Archive(path)


def _entry(zim, path: str):
    e = zim.get_entry_by_path(path)
    return e.get_redirect_entry() if e.is_redirect else e


def _text_of(entry) -> str:
    return html_to_text(bytes(entry.get_item().content).decode("utf-8", errors="replace"))


def _search_zim(zim, variants: list[str]) -> tuple[list[list[str]], list[str]]:
    """(variantlar boʻyicha natija yoʻllari, aniq sarlavha mosliklari)"""
    from libzim.search import Query, Searcher
    lists: list[list[str]] = []
    exact: list[str] = []
    wanted = {_norm(v) for v in variants}
    for v in variants:
        try:
            res = Searcher(zim).search(Query().set_query(v)).get_results(0, TOP)
            lists.append([getattr(r, "path", r) for r in res])
        except RuntimeError:
            lists.append([])
        if zim.has_entry_by_title(v):
            exact.append(zim.get_entry_by_title(v).path)
    for p in dict.fromkeys(q for lst in lists for q in lst):
        if _norm(_entry(zim, p).title) in wanted:
            exact.append(p)
    return lists, exact


@tool(
    "wiki_search",
    "Oflayn Vikipediya qidiruvi (internetsiz): sarlavha — qisqa parcha, 5 tagacha natija. Fakt soʻralganda ishlating.",
    risk="read",
    params={"query": "qidiruv soʻzi", "til": "uz | ru | hammasi"},
)
def wiki_search(ctx, query: str, til: str = "hammasi") -> ToolResult:
    files = _zim_files(ctx.settings.wiki_dir, til)
    if not files:
        return ToolResult(False, NOT_INSTALLED)
    variants = query_variants(query)
    exact_hits: list[tuple[Path, str]] = []
    other_hits: list[list[tuple[Path, str]]] = []
    for f in files:
        zim = _open(str(f))
        lists, exact = _search_zim(zim, variants)
        exact_hits += [(f, p) for p in exact]
        other_hits.append([(f, p) for p in rrf_merge(lists)])
    # aniq sarlavha mosligi birinchi, soʻng tillar boʻyicha navbatma-navbat (uz oldin)
    candidates = exact_hits + [h for tier in zip_longest(*other_hits) for h in tier if h]
    ranked: list[tuple[Path, str]] = []
    seen: set[tuple[Path, str]] = set()
    for f, p in candidates:
        resolved = _entry(_open(str(f)), p)
        key = (f, resolved.path)
        if key not in seen:
            seen.add(key)
            ranked.append(key)
    ranked = ranked[:TOP]
    if not ranked:
        return ToolResult(True, f"«{query}» boʻyicha hech narsa topilmadi.")
    lines = []
    for f, p in ranked:
        e = _entry(_open(str(f)), p)
        lines.append(f"{e.title} — {_snippet(_text_of(e))}")
    return ToolResult(True, "\n".join(lines))


def _snippet(text: str) -> str:
    """Birinchi mazmunli abzats (sarlavha va qisqa infobox qatorlarisiz), SNIPPET belgigacha."""
    for line in text.splitlines():
        line = line.strip()
        if len(line) >= 60 and not line.startswith("#"):
            return line[:SNIPPET]
    return " ".join(text.split())[:SNIPPET]


def _clip(text: str) -> str:
    return text if len(text) <= READ_LIMIT else text[:READ_LIMIT] + "\n… (davomi bor)"


@tool(
    "wiki_read",
    "Oflayn Vikipediya maqolasini oʻqish (6000 belgigacha). Sarlavha wiki_search dan.",
    risk="read",
    params={"title": "maqola sarlavhasi", "til": "uz | ru"},
)
def wiki_read(ctx, title: str, til: str = "uz") -> ToolResult:
    files = _zim_files(ctx.settings.wiki_dir, til)
    if not files:
        return ToolResult(False, NOT_INSTALLED)
    variants = query_variants(title)
    for f in files:
        zim = _open(str(f))
        _, exact = _search_zim(zim, variants)
        if exact:
            return ToolResult(True, _clip(_text_of(_entry(zim, exact[0]))))
    return ToolResult(False, f"«{title}» maqolasi topilmadi. Avval wiki_search bilan sarlavhani aniqlang.")
