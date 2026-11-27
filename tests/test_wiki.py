"""Oflayn Vikipediya: kichik test ZIM testning oʻzida libzim.writer bilan yaratiladi."""

import pytest
from libzim.writer import Creator, Hint, Item, StringProvider

from elnazariy.config import load_settings
from elnazariy.tools import wiki
from elnazariy.tools.registry import ToolContext

ARTICLES = {
    "Toshkent": "<html><head><style>p{color:red}</style><script>alert(1)</script></head><body>"
                "<h1>Toshkent</h1><p>Toshkent — Oʻzbekistonning poytaxti va eng katta shahri.</p>"
                "<h2>Tarix</h2><p>Shahar ikki ming yildan koʻp avval qurilgan.</p></body></html>",
    "Oʻzbekiston": "<html><body><h1>Oʻzbekiston</h1><p>Oʻzbekiston — Markaziy Osiyodagi davlat.</p></body></html>",
    "Samarqand": "<html><body><h1>Samarqand</h1><p>Samarqand — Sharqning qadimiy shahri, Registon shu yerda.</p>"
                 "</body></html>",
}


class _Page(Item):
    def __init__(self, title, html):
        super().__init__()
        self._title, self._html = title, html

    def get_path(self):
        return self._title

    def get_title(self):
        return self._title

    def get_mimetype(self):
        return "text/html"

    def get_contentprovider(self):
        return StringProvider(self._html)

    def get_hints(self):
        return {Hint.FRONT_ARTICLE: True}


def _make_zim(path, articles):
    with Creator(str(path)).config_indexing(True, "uz") as c:
        c.set_mainpath("Toshkent")
        for title, html in articles.items():
            c.add_item(_Page(title, html))
        for k, v in {"Title": "Test", "Language": "uzb", "Creator": "t", "Publisher": "t",
                     "Date": "2026-01-01", "Description": "t", "Name": "wikipedia_uz_test"}.items():
            c.add_metadata(k, v)


@pytest.fixture(scope="session")
def zim_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("wiki")
    _make_zim(d / "wikipedia_uz_test.zim", ARTICLES)
    return d


@pytest.fixture
def ctx(zim_dir, tmp_path):
    s = load_settings(env={}, home=tmp_path / "home")
    s.wiki_dir = str(zim_dir)
    return ToolContext(settings=s, workspace=tmp_path, session_id="s", approve=None, emit=None)


def test_search_finds_title(ctx):
    r = wiki.wiki_search(ctx, "Toshkent")
    assert r.ok
    assert r.output.splitlines()[0].startswith("Toshkent — ")
    assert "poytaxti" in r.output


@pytest.mark.parametrize("q", ["O'zbekiston", "Oʻzbekiston", "O‘zbekiston", "O’zbekiston"])
def test_apostrophe_variants_same_result(ctx, q):
    r = wiki.wiki_search(ctx, q)
    assert r.ok
    assert r.output.splitlines()[0].startswith("Oʻzbekiston — ")


def test_cyrillic_query(ctx):
    r = wiki.wiki_search(ctx, "Тошкент")
    assert r.ok
    assert r.output.splitlines()[0].startswith("Toshkent — ")


def test_read_strips_html(ctx):
    r = wiki.wiki_read(ctx, "Toshkent")
    assert r.ok
    assert "alert" not in r.output and "color:red" not in r.output and "<p>" not in r.output
    assert "# Toshkent" in r.output and "## Tarix" in r.output
    assert "poytaxti" in r.output


def test_read_truncates_long(ctx, tmp_path):
    d = tmp_path / "big"
    d.mkdir()
    _make_zim(d / "wikipedia_uz_big.zim", {"Toshkent": "<p>" + "a" * 9000 + "</p>"})
    ctx.settings.wiki_dir = str(d)
    r = wiki.wiki_read(ctx, "Toshkent")
    assert r.ok and "davomi bor" in r.output and len(r.output) < 6200


def test_read_missing_article(ctx):
    r = wiki.wiki_read(ctx, "Yoʻqmaqola")
    assert not r.ok


def test_missing_zim_message(settings, tmp_path):
    c = ToolContext(settings=settings, workspace=tmp_path, session_id="s", approve=None, emit=None)
    for fn, arg in ((wiki.wiki_search, "Toshkent"), (wiki.wiki_read, "Toshkent")):
        r = fn(c, arg)
        assert not r.ok
        assert "Oflayn Vikipediya oʻrnatilmagan: python -P scripts/wiki_download.py" in r.output


def test_til_filter_no_matching_language(ctx):
    r = wiki.wiki_search(ctx, "Toshkent", "ru")
    assert not r.ok


def test_rrf_merge_order():
    assert wiki.rrf_merge([["a", "b", "c"], ["b", "c"], ["c"]]) == ["c", "b", "a"]
    assert wiki.rrf_merge([["x", "y"], ["y"]]) == ["y", "x"]
    assert wiki.rrf_merge([]) == []


def _script():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("wiki_download", Path(__file__).parent.parent / "scripts" / "wiki_download.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_download_plan_respects_limits():
    m = _script()
    GB = m.GB
    cat = {"uz": {"nopic": ("u1", int(1.3 * GB)), "mini": ("u0", GB // 2)},
           "ru": {"nopic": ("r1", int(1.3 * GB)), "mini": ("r0", GB // 4)}}
    lookup = lambda lang, name: cat["uz" if "_uz_" in name else "ru"]
    plan = m.plan(2 * GB, 100 * GB, lookup)
    assert [u for u, _ in plan] == ["u1", "r0"]  # ru nopic sigʻmaydi → mini
    with pytest.raises(m.WikiDownloadError):
        m.plan(2 * GB, int(5.2 * GB), lookup)  # disk zaxirasi < 5 GB


def test_write_config_inserts_and_replaces(tmp_path):
    m = _script()
    (tmp_path / "config.toml").write_text('model = "x"\n', encoding="utf-8")
    m.write_config(tmp_path / "wiki", home=tmp_path)
    m.write_config(tmp_path / "wiki2", home=tmp_path)
    s = load_settings(env={}, home=tmp_path)
    assert s.model == "x" and s.wiki_dir.endswith("wiki2")


def test_download_script_url_and_target_rules(tmp_path):
    m = _script()
    assert m.check_url("https://download.kiwix.org/zim/x.zim")
    for bad in ("http://download.kiwix.org/x.zim", "https://evil.com/x.zim", "https://kiwix.org.evil.com/x",
                "file:///C:/x", "https://notkiwix.org/x"):
        with pytest.raises(m.WikiDownloadError):
            m.check_url(bad)
    with pytest.raises(m.WikiDownloadError):
        m.check_target(__import__("pathlib").Path("C:/Users/x/wiki"))
    assert m.check_target(__import__("pathlib").Path("D:/Projects/x/wiki"))


def test_download_renames_part_only_after_sha_ok(tmp_path, monkeypatch):
    m = _script()
    calls = []

    def fake_run(cmd, check=False):
        calls.append(cmd)
        part = cmd[cmd.index("-o") + 1]
        open(part, "wb").write(b"abc")
        class R: returncode = 0
        return R()

    monkeypatch.setattr(m.subprocess, "run", fake_run)
    monkeypatch.setattr(m, "fetch", lambda url, timeout=60: b"deadbeef  x.zim")  # notoʻgʻri sha
    dest = tmp_path / "x.zim"
    with pytest.raises(m.WikiDownloadError):
        m.download("https://download.kiwix.org/x.zim", dest, 3)
    assert not dest.exists() and (tmp_path / "x.zim.part").exists()
    cmd = calls[0]
    assert cmd[cmd.index("--proto") + 1] == "=https" and cmd[-2] == "--" and cmd[-1].startswith("https://")
    import hashlib
    monkeypatch.setattr(m, "fetch", lambda url, timeout=60: hashlib.sha256(b"abc").hexdigest().encode())
    m.download("https://download.kiwix.org/x.zim", dest, 3)
    assert dest.read_bytes() == b"abc" and not (tmp_path / "x.zim.part").exists()
