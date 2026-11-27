from elnazariy.agent import lessons as L


def test_add_merge_and_relevant(tmp_path):
    L.add(tmp_path, "verify", L.keywords("sozlar.py dasturini yoz, matn.txt da sinab koʻr"))
    L.add(tmp_path, "verify", L.keywords("sozlar.py dasturini yoz va sinab koʻr"))
    rows = L.load(tmp_path)
    assert len(rows) == 1 and rows[0]["hits"] == 2
    out = L.relevant(tmp_path, "yangi dasturini yoz .py")
    assert out.startswith(L.HEADER) and "ishga tushirib" in out


def test_irrelevant_and_empty_query(tmp_path):
    L.add(tmp_path, "reproduce", ["main", "xato", ".py"])
    assert L.relevant(tmp_path, "") == ""
    assert L.relevant(tmp_path, "bugungi ob-havo qanday") == ""


def test_budget_and_k(tmp_path):
    for kind in ("verify", "reproduce", "no_deps", "read_before_write"):
        L.add(tmp_path, kind, ["dastur", ".py"])
    out = L.relevant(tmp_path, "dastur .py", k=2, max_chars=500)
    assert out.count("\n- ") == 2 and len(out) <= 500


def test_cap(tmp_path):
    for i in range(L.MAX_ROWS + 5):
        L.add(tmp_path, "verify", [f"soz{i}"])
    assert len(L.load(tmp_path)) == L.MAX_ROWS


def test_record_turn_and_remove(tmp_path):
    L.record_turn(tmp_path, "main.py xato beryapti", ["reproduce", "nomaʼlum"])
    rows = L.load(tmp_path)
    assert [r["kind"] for r in rows] == ["reproduce"]
    L.remove(tmp_path, rows[0])
    assert L.load(tmp_path) == []
