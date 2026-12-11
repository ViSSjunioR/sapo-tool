from datetime import date
from decimal import Decimal

import pytest

from sapo_tool import exclusions, review
from sapo_tool.autofill import Rule, RulesError, fill_amount, load_rules
from sapo_tool.config import PROJECT_ROOT, load_settings
from sapo_tool.db import NameMapping, QueueOrderRow, make_engine, make_session_factory
from sapo_tool.models import make_statement_lines
from sapo_tool.review import ReviewError
from sapo_tool.tool1_prepare import run_prepare

from factories import FakeExclusionSheet, order, sline, target, vn

SETTINGS = load_settings(PROJECT_ROOT / "config" / "settings.example.yaml")
DAY = date(2026, 12, 10)
NOW = vn("10-12-2026 12:00:00")
RULES = [
    Rule(id="don_goc", type="source_order", name="Theo đơn gốc"),
    Rule(id="du_tien", type="fill_amount", name="Đủ số tiền", variety=False),
]


def amounts(res):
    return sorted((p.target.id, p.quantity) for p in res.picks)


# --- fill_amount -------------------------------------------------------------------


def test_one_line_beats_two():
    t = {1: target(1, 50000), 2: target(2, 20000), 3: target(3, 30000)}
    res = fill_amount(100000, t)
    assert res.diff == 0 and len(res.picks) == 1
    assert amounts(res) == [(1, 2)]  # 2 × 50.000, fewer units than 5 × 20.000


def test_one_each_prefers_different_products():
    from sapo_tool.autofill import fill_for_rule

    t = {1: target(1, 50000), 2: target(2, 60000), 3: target(3, 39000), 4: target(4, 51000)}
    rule = Rule(id="r", type="fill_amount", name="r")
    res = fill_for_rule(200000, t, rule)
    assert res.diff == 0 and amounts(res) == [(1, 1), (2, 1), (3, 1), (4, 1)]
    # Fewest lines without one_each: 4 × 50.000.
    res = fill_for_rule(200000, t, rule.model_copy(update={"one_each": False, "strategy": "fewest"}))
    assert amounts(res) == [(1, 4)]
    # One of each cannot reach it: more of one product is allowed.
    res = fill_for_rule(300000, {1: target(1, 50000), 2: target(2, 60000)}, rule)
    assert res.diff == 0


def test_bands_go_from_high_to_low_and_avoid_a_single_product():
    from sapo_tool.autofill import band_of, fill_by_bands

    bands = [50000, 100000, 200000, 300000, 400000]
    assert [band_of(p, bands) for p in (49000, 50000, 199000, 200000, 450000)] == [0, 1, 2, 3, 5]
    t = {
        1: target(1, 200000, "5"),   # the whole amount in one product: only as a last resort
        2: target(2, 150000, "5"),
        3: target(3, 120000, "9"),   # same band as 2, more stock: taken first
        4: target(4, 60000, "5"),
        5: target(5, 30000, "5"),
        6: target(6, 20000, "5"),
    }  # fmt: skip
    res = fill_by_bands(200000, t, bands=bands)
    assert res.diff == 0 and [p.target.id for p in res.picks] == [3, 4, 6]
    assert all(p.quantity == 1 for p in res.picks)
    # Only the single product reaches it: allowed then.
    res = fill_by_bands(200000, {1: t[1], 5: t[5]}, bands=bands)
    assert [p.target.id for p in res.picks] == [1]
    # No exact total: None (the caller falls back to the other search).
    assert fill_by_bands(210000, {1: t[1], 2: t[2]}, bands=bands) is None


def test_stock_limits_quantity_and_needs_two_lines():
    t = {1: target(1, 50000, "1"), 2: target(2, 20000, "2"), 3: target(3, 10000, "0")}
    res = fill_amount(90000, t)
    assert res.diff == 0 and amounts(res) == [(1, 1), (2, 2)]


def test_excluded_used_and_avoided_products_are_skipped():
    t = {1: target(1, 50000), 2: target(2, 25000), 3: target(3, 10000, "3")}
    assert amounts(fill_amount(50000, t, excluded={1})) == [(2, 2)]
    assert amounts(fill_amount(50000, t, avoid_keys={1, 2})) == [(3, 3)]  # stock 3: nearest
    res = fill_amount(30000, t, excluded={1, 2}, used={3: Decimal(1)})
    assert res.diff == -10000 and amounts(res) == [(3, 2)]  # only 2 left: nearest total


def test_packsize_shares_stock_with_its_root():
    # A case of 24 bottles (variant 2) and the bottle (1) draw on the same stock.
    t = {1: target(1, 10000, "30"), 2: target(2, 240000, "30", root=1, factor="24")}
    res = fill_amount(250000, t)
    assert res is not None and res.diff == 0
    assert {p.target.stock_key for p in res.picks} == {1} and len(res.picks) == 1


def test_no_exact_total_gives_nearest():
    t = {1: target(1, 40000), 2: target(2, 70000)}
    res = fill_amount(50000, t)
    assert res.diff == -10000 and amounts(res) == [(1, 1)]
    res = fill_amount(50300, t)  # not a multiple of the price step
    assert res.diff == -10300


def test_nothing_to_pick():
    assert fill_amount(0, {1: target(1, 1000)}) is None
    assert fill_amount(5000, {1: target(1, 1000, "0")}) is None
    assert fill_amount(5000, {1: target(1, 1234)}) is None  # price not a multiple of 500


def test_rules_file(tmp_path):
    rules = load_rules()  # the real config/autofill_rules.yaml
    assert [r.type for r in rules] == ["source_order", "fill_amount"]
    bad = tmp_path / "r.yaml"
    bad.write_text("rules:\n  - {id: a, type: doan_nghia, name: x}\n", encoding="utf-8")
    with pytest.raises(RulesError, match="chưa có trong code"):
        load_rules(bad)
    bad.write_text("rules:\n  - {id: a, type: fill_amount, name: x, enabled: false}\n",
                   encoding="utf-8")  # fmt: skip
    assert load_rules(bad) == []


# --- the button (review.autofill) ----------------------------------------------------

TARGETS = {
    101: target(101, 26000),
    201: target(201, 50000, "10"),
    202: target(202, 4000, "100"),
    203: target(203, 1000, "100"),
}


@pytest.fixture
def session(tmp_path):
    with make_session_factory(make_engine(tmp_path / "app.db"))() as s:
        s.add(NameMapping(source_variant_id=11, target_variant_id=101, status="confirmed"))
        s.flush()
        yield s


def prepare(session, rows, orders):
    stmt = make_statement_lines(
        [(i + 2, vn(t), amt, d, "Chưa tạo") for i, (t, amt, d) in enumerate(rows)]
    )
    run_prepare(session, SETTINGS, DAY, "sheet", stmt, [],
                lambda a, b: [o for o in orders if a <= o.created_on_utc <= b],
                TARGETS, NOW)  # fmt: skip
    return [session.query(QueueOrderRow).filter_by(statement_key=x.key).one() for x in stmt]


def test_no_source_fills_whole_amount_as_typed_items(session):
    (row,) = prepare(session, [("10-12-2026 09:00:00", 100000, "A")], [])
    assert row.reasons == ["no_source"]
    _, msg = review.autofill(session, row, "sale01", TARGETS, RULES)
    assert row.status == "ready" and row.total == 100000
    assert row.overrides["manual"] == [
        {"target_id": 201, "quantity": "2", "price": None, "rule": "du_tien"}
    ]
    assert "Đủ số tiền" in msg and "khớp" in msg
    # Back to "no source" with the usual button: nothing else was changed.
    review.set_manual(session, row, None, "sale01", TARGETS)
    assert row.reasons == ["no_source"]


def test_source_order_gap_is_filled_with_extra_items_and_kept_on_rerun(session):
    # Customer paid 30.000; the source order maps to 26.000 at vanlieu165.
    o1 = order(1, "10-12-2026 08:58:00", 30000, (sline(11),))
    (row,) = prepare(session, [("10-12-2026 09:00:00", 30000, "A")], [o1])
    assert row.reasons == ["amount_mismatch"] and row.total == 26000
    review.autofill(session, row, "sale01", TARGETS, RULES)
    assert row.status == "ready" and row.total == 30000
    assert row.source_order_id == 1
    assert row.overrides["source_order_id"] == 1
    assert row.overrides["extra"] == [{"target_id": 202, "quantity": "1", "price": None, "rule": "du_tien"}]
    assert [li.target_variant_id for li in row.lines] == [101, 202]

    prepare(session, [("10-12-2026 09:00:00", 30000, "A")], [o1])  # "Tải dữ liệu" again
    session.refresh(row)
    assert row.status == "ready" and row.total == 30000

    review.set_extra(session, row, [], "sale01", TARGETS)  # sale removes the added item
    assert row.total == 26000 and "extra" not in row.overrides


def test_rule_order_source_first_then_fill(session):
    # One order, two lines of its amount: A gets it, B has none until A drops it.
    o1 = order(1, "10-12-2026 08:58:00", 26000, (sline(11),))
    a, b = prepare(session, [("10-12-2026 09:00:00", 26000, "A"),
                             ("10-12-2026 09:01:00", 26000, "B")], [o1])  # fmt: skip
    assert a.source_order_id == 1 and b.source_order_id is None
    review.set_manual(session, a, [{"target_id": 202, "quantity": "1"}], "sale01", TARGETS)
    assert a.source_order_id is None  # order 1 is free again
    _, msg = review.autofill(session, b, "sale01", TARGETS, RULES)
    assert b.source_order_id == 1 and b.status == "ready"
    assert "Theo đơn gốc" in msg and "Đủ số tiền" not in msg


def test_keeps_typed_items_and_fills_rest(session):
    (row,) = prepare(session, [("10-12-2026 09:00:00", 55000, "A")], [])
    review.set_manual(session, row, [{"target_id": 201, "quantity": "1"}], "s", TARGETS)
    review.autofill(session, row, "s", TARGETS, RULES)
    items = row.overrides["manual"]
    assert items[0] == {"target_id": 201, "quantity": "1", "price": None}
    assert row.total == 55000
    # 5.000 left: one each of 4.000 + 1.000, not five of 1.000; not 201 again
    assert sorted((it["target_id"], it["quantity"]) for it in items[1:]) == [(202, "1"), (203, "1")]


def test_unmapped_items_are_left_out_then_filled(session):
    o1 = order(1, "10-12-2026 08:58:00", 56000, (sline(12), sline(11)))  # 12 not mapped
    (row,) = prepare(session, [("10-12-2026 09:00:00", 56000, "A")], [o1])
    assert row.reasons == ["unmapped"]
    _, msg = review.autofill(session, row, "s", TARGETS, RULES)
    assert "Đã bỏ 1 món" in msg and "SP 12" in msg
    assert row.overrides["dropped"] == [0] and row.source_order_id == 1
    # Kept: item 11 (26.000) at its source position; 30.000 filled after it.
    assert row.lines[0].position == 1 and row.lines[0].target_variant_id == 101
    assert row.status == "ready" and row.total == 56000
    assert all(li.position >= 2 for li in row.lines[1:])  # extras after the order's items

    # A price edit still targets the right source item (position 1), not the dropped one.
    review.set_line(session, row, 1, "s", TARGETS, price=27000)
    assert row.lines[0].price == 27000

    prepare(session, [("10-12-2026 09:00:00", 56000, "A")], [o1])  # rerun keeps it all
    session.refresh(row)
    assert row.overrides["dropped"] == [0] and row.lines[0].position == 1

    review.set_dropped(session, row, [], "s", TARGETS)  # put the item back
    assert "unmapped" in row.reasons


def test_excluded_products_are_not_picked_and_mismatch_stays(session):
    from dataclasses import replace

    targets = {k: replace(v, unit="Cái") for k, v in TARGETS.items()}
    exclusions.sync(session, FakeExclusionSheet(
        [["Tên sản phẩm", "Đơn vị"], ["VL 201", "Cái"], ["VL 202", "Cái"], ["VL 203", "Cái"]]
    ), NOW)  # fmt: skip
    (row,) = prepare(session, [("10-12-2026 09:00:00", 100000, "A")], [])
    _, msg = review.autofill(session, row, "s", targets, RULES)
    # Only 101 (26.000) is left: 4 × 26.000 = 104.000 is nearest; cannot be approved.
    assert row.total == 104000 and row.reasons == ["amount_mismatch"]
    assert "lệch +4.000" in msg
    with pytest.raises(ReviewError):
        review.approve(session, row, "s", targets)


def test_nothing_to_do_when_amount_already_matches(session):
    o1 = order(1, "10-12-2026 08:58:00", 26000, (sline(11),))
    (row,) = prepare(session, [("10-12-2026 09:00:00", 26000, "A")], [o1])
    _, msg = review.autofill(session, row, "s", TARGETS, RULES)
    assert "không cần điền" in msg and row.overrides is None


def test_returned_source_order_is_not_used(session):
    from dataclasses import replace as dc_replace

    o1 = dc_replace(order(1, "10-12-2026 08:58:00", 26000, (sline(11),)), return_status="returned")
    (row,) = prepare(session, [("10-12-2026 09:00:00", 26000, "A")], [o1])
    assert row.reasons == ["source_returned"]
    _, msg = review.autofill(session, row, "s", TARGETS, RULES)
    assert "đã trả hàng" in msg
    assert row.status == "ready" and row.total == 26000 and row.source_order_id is None
    assert row.overrides["manual"] and row.overrides["before_manual"]["auto"] == 1


def test_out_of_stock_item_is_left_out_then_filled(session):
    targets = {**TARGETS, 102: target(102, 30000, "0")}
    session.add(NameMapping(source_variant_id=12, target_variant_id=102, status="confirmed"))
    o1 = order(1, "10-12-2026 08:58:00", 30000, (sline(12),))
    stmt = make_statement_lines([(2, vn("10-12-2026 09:00:00"), 30000, "A", "Chưa tạo")])
    run_prepare(session, SETTINGS, DAY, "sheet", stmt, [], lambda a, b: [o1], targets, NOW)
    row = session.query(QueueOrderRow).one()
    assert row.reasons == ["out_of_stock"]
    _, msg = review.autofill(session, row, "s", targets, RULES)
    assert "hết hàng" in msg and row.overrides["dropped"] == [0]
    assert row.status == "ready" and row.total == 30000


def test_variety_least_used_first_then_random():
    import random

    from sapo_tool.autofill import fill_by_bands, product_order

    bands = [50000, 100000]
    t = {i: target(i, 20000, str(10 * i)) for i in range(1, 6)}  # same price, stock 10..50
    plain = fill_by_bands(20000, {**t, 9: target(9, 5000)}, bands=bands)
    # Without variety: most stock first (5), and never one product = whole amount
    # when another way exists (here: none, so 5 alone).
    assert [p.target.id for p in plain.picks] == [5]
    # Products used in other orders recently come last.
    uses = {5: 3, 4: 2, 3: 1, 2: 1}
    res = fill_by_bands(20000, t, bands=bands, order=product_order(uses, random.Random(1)))
    assert [p.target.id for p in res.picks] == [1]
    # Ties are drawn at random: different seeds give different products.
    seen = {fill_by_bands(20000, t, bands=bands, order=product_order({}, random.Random(n))).picks[0].target.id
            for n in range(40)}  # fmt: skip
    assert len(seen) >= 3


def test_autofill_rotates_products_between_orders(session):
    import random

    rule = Rule(id="du_tien", type="fill_amount", name="Đủ số tiền")  # variety on
    targets = {i: target(i, 20000, "50") for i in range(301, 306)}
    rows = prepare(session, [(f"10-12-2026 09:0{i}:00", 20000, f"L{i}") for i in range(5)], [])
    picked = []
    for r in rows:
        review.autofill(session, r, "s", targets, [rule], rng=random.Random(7))
        session.flush()
        picked.append(r.lines[0].target_variant_id)
    assert sorted(picked) == [301, 302, 303, 304, 305]  # each product once before any repeat
