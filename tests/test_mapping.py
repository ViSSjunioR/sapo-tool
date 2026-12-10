import sqlite3
from dataclasses import replace

from sapo_tool.db import NameMapping, make_engine, make_session_factory
from sapo_tool.mapping import (
    Matcher,
    SourceItem,
    apply_decisions,
    normalize,
    sizes,
    source_items,
    unit_key,
)
from sapo_tool.repo import mapping_lookup

from factories import order, sline, target


def test_sizes_and_normalize():
    assert sizes("Dầu hào Maggi chai 1.2kg") == {"1200g"}
    assert sizes("Nước lau sàn 1L") == {"1000ml"}
    assert sizes("SCA VNM 100g x 48") == {"100g"}
    assert normalize("SCA VNM trái cây 100g") == "sua chua an vinamilk trai cay 100g"
    assert unit_key("thùng 48 hộp") == "thung" and unit_key("Lốc 4h") == "loc"


def test_matcher_prefers_same_size_unit_price():
    targets = [
        target(1, 4000, name="Bột canh i ốt Hải Châu 180g"),
        target(2, 185000, name="Bột canh i ốt Hải Châu 180g"),  # case, same name
        target(3, 5000, name="Bột canh Hải Châu 190g"),
    ]
    targets[1] = replace(targets[1], unit="Thùng")
    item = SourceItem(9, "Bột canh I-ốt Hải châu gói 180g", "Cái", 4000, 3)
    cands = Matcher(targets).candidates(item)
    assert cands[0].variant_id == 1


def test_source_items_frequency_and_skip():
    orders = [
        order(1, "10-12-2026 09:00:00", 1000, (sline(11), sline(11), sline(12))),
        order(2, "10-12-2026 09:10:00", 1000, (sline(11),)),
        order(3, "10-12-2026 09:20:00", 0, (sline(13),)),  # no transfer
        order(4, "10-12-2026 09:30:00", 1000, (sline(14),), status="cancelled"),
    ]
    items = source_items(orders)
    assert [(i.variant_id, i.orders) for i in items] == [(11, 2), (12, 1)]
    assert [i.variant_id for i in source_items(orders, skip_ids={11})] == [12]


def test_apply_decisions_and_lookup(tmp_path):
    with make_session_factory(make_engine(tmp_path / "a.db"))() as s:
        s.add(NameMapping(source_variant_id=3, target_variant_id=30, status="confirmed"))
        s.flush()
        r = apply_decisions(s, {"1": 10, "2": 0, "3": 31}, {10: "X", 31: "Y"}, "auto", "claude",
                            {1: "Src 1"})  # fmt: skip
        assert r == {"auto": 1, "no_match": 1, "kept_confirmed": 1}
        lookup = mapping_lookup(s)
        assert lookup(1) == 10 and lookup(2) is None and lookup(3) == 30
        assert s.get(NameMapping, 1).source_name == "Src 1"


def test_old_db_file_gains_new_columns(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE name_mappings (source_variant_id INTEGER PRIMARY KEY, "
        "target_variant_id INTEGER, confidence FLOAT, status VARCHAR(20), by VARCHAR(100), at DATETIME)"
    )
    con.commit()
    con.close()
    make_engine(path)
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(name_mappings)")}
    assert {"source_name", "target_name"} <= cols
