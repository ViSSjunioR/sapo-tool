import sqlite3
from dataclasses import replace

from sapo_tool.db import NameMapping, make_engine, make_session_factory
from sapo_tool.mapping import (
    Matcher,
    SourceItem,
    apply_decisions,
    auto_pick,
    covers,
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


def test_hold_is_not_usable_and_leaves_worklist(tmp_path):
    with make_session_factory(make_engine(tmp_path / "a.db"))() as s:
        r = apply_decisions(s, {"5": None}, {}, "auto", "claude", {5: "Src 5"})
        assert r == {"hold": 1}
        assert s.get(NameMapping, 5).status == "hold"
        assert mapping_lookup(s)(5) is None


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


def _cands(item, *targets):
    return Matcher(targets).candidates(item)


def test_auto_pick_accepts_clear_match_and_prefers_stocked_duplicate():
    item = SourceItem(1, "Bánh gạo Nhật Ichi gói 180g", "gói", 27000, 5)
    a = replace(target(10, 26000, name="Bánh gạo Nhật Ichi 180g", available="0"), unit="Gói")
    b = replace(target(11, 26000, name="Bánh gạo Nhật Ichi 180g", available="9"), unit="Gói")
    c = replace(target(12, 15000, name="Bánh gạo Nhật Ichi 100g"), unit="Gói")
    assert auto_pick(item, _cands(item, a, b, c)).variant_id == 11


def test_auto_pick_refuses_unclear_cases():
    def pick(name, unit, price, *ts):
        item = SourceItem(1, name, unit, price, 1)
        return auto_pick(item, _cands(item, *ts))

    bao = lambda vid, name, price: replace(target(vid, price, name=name), unit="Bao")
    # a source word ("xanh") missing from the target name
    assert pick("Thuốc lá sài gòn xanh", "bao", 18000,
                bao(1, "Thuốc lá Sài Gòn Silver Demi Slim BC", 18000)) is None  # fmt: skip
    # flavours that tie
    vi = lambda vid, flavour: replace(
        target(vid, 14000, name=f"Nước rau câu {flavour} 95gr cốc"), unit="Vỉ"
    )
    assert pick("Thạch rau câu 95g vỉ 5 cốc", "Vỉ 5 cốc", 14000, vi(1, "dưa"), vi(2, "dừa")) is None
    # unit differs (gói vs kg), price too far
    kg = replace(target(1, 92000, name="Xúc xích Vealz 500g"), unit="Kg")
    assert pick("Xúc xích Vealz 500g", "gói", 50000, kg) is None
    # combo listing
    combo = replace(target(1, 470000, name="Combo Sữa bột Nutricare Gold 850g và Yến"), unit="Hộp")
    assert pick("Sữa bột Nutricare Gold hộp 850g", "hộp", 480000, combo) is None


def test_covers_ignores_packaging_and_sizes():
    assert covers("Bột canh I-ốt Hải châu gói 180g", "Bột canh i ốt Hải Châu 180g")
    assert not covers("Thuốc lá sài gòn xanh", "Thuốc lá Sài Gòn Silver")


def test_group_mapping_lookup_and_history(tmp_path):
    from sapo_tool import repo
    from sapo_tool.db import MappingHistory

    with make_session_factory(make_engine(tmp_path / "a.db"))() as s:
        repo.set_mapping(s, 7, 70, "confirmed", "sale01", target_ids=[71, 70, 72, 71])
        s.flush()
        assert s.get(NameMapping, 7).target_ids == [70, 71, 72]
        assert mapping_lookup(s)(7) == (70, 71, 72)
        # Same main product, smaller group: still a change, logged.
        repo.set_mapping(s, 7, 70, "confirmed", "sale01", target_ids=[70])
        s.flush()
        assert s.get(NameMapping, 7).target_ids is None
        assert mapping_lookup(s)(7) == 70
        assert s.query(MappingHistory).filter_by(source_variant_id=7).count() == 2
