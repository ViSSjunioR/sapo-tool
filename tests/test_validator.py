from sapo_tool.models import LinkResult, QueueStatus, Reason
from sapo_tool.validator import evaluate

from factories import order, sline, stmt, target

LINE = stmt("08-12-2026 10:00:00", 78000)


def linked(o):
    return LinkResult(LINE.key, o.id, (o.id,), None)


def run(o, mapping, catalog, **kw):
    return evaluate(LINE, linked(o), o, mapping.get, catalog, **kw)


def test_ready_uses_vanlieu_price():
    # Source sold at 25k, vanlieu165 retail 26k: 3 x 26k = 78k = statement.
    o = order(1, "08-12-2026 09:50:00", 78000, (sline(11, "3", 25000),))
    d = run(o, {11: 101}, {101: target(101, 26000)})
    assert d.status == QueueStatus.READY
    assert d.reasons == ()
    assert d.total == 78000
    assert d.lines[0].price == 26000
    assert d.lines[0].target.id == 101


def test_no_source():
    link = LinkResult(LINE.key, None, (), Reason.NO_SOURCE)
    d = evaluate(LINE, link, None, {}.get, {})
    assert d.status == QueueStatus.NEEDS_REVIEW
    assert d.reasons == (Reason.NO_SOURCE,)


def test_multiple_sources_keeps_candidates():
    link = LinkResult(LINE.key, None, (1, 2), Reason.MULTIPLE_SOURCES)
    d = evaluate(LINE, link, None, {}.get, {})
    assert d.reasons == (Reason.MULTIPLE_SOURCES,)
    assert d.candidate_ids == (1, 2)


def test_unmapped_suppresses_amount_mismatch():
    o = order(1, "08-12-2026 09:50:00", 78000, (sline(11, "3"), sline(12)))
    d = run(o, {11: 101}, {101: target(101, 26000)})
    assert d.reasons == (Reason.UNMAPPED,)
    assert d.lines[1].issues == (Reason.UNMAPPED,)


def test_mapping_to_unknown_catalog_variant_is_unmapped():
    o = order(1, "08-12-2026 09:50:00", 78000, (sline(11, "3"),))
    d = run(o, {11: 999}, {})
    assert d.reasons == (Reason.UNMAPPED,)


def test_price_difference_is_amount_mismatch():
    o = order(1, "08-12-2026 09:50:00", 78000, (sline(11, "3", 26000),))
    d = run(o, {11: 101}, {101: target(101, 27000)})
    assert d.status == QueueStatus.NEEDS_REVIEW
    assert d.reasons == (Reason.AMOUNT_MISMATCH,)
    assert d.total == 81000


def test_excluded_by_source_or_target():
    o = order(1, "08-12-2026 09:50:00", 78000, (sline(11, "3"),))
    cat = {101: target(101, 26000)}
    assert run(o, {11: 101}, cat, excluded_source_ids={11}).reasons == (Reason.EXCLUDED,)
    assert run(o, {11: 101}, cat, excluded_target_ids={101}).reasons == (Reason.EXCLUDED,)


def test_stock_is_summed_per_target_variant():
    # Two source items map to the same target; 2 + 2 > 3 available.
    o = order(1, "08-12-2026 09:50:00", 104000, (sline(11, "2"), sline(12, "2")))
    line = stmt("08-12-2026 10:00:00", 104000)
    d = evaluate(
        line,
        LinkResult(line.key, 1, (1,), None),
        o,
        {11: 101, 12: 101}.get,
        {101: target(101, 26000, available="3")},
    )
    assert d.reasons == (Reason.OUT_OF_STOCK,)
    assert all(Reason.OUT_OF_STOCK in dl.issues for dl in d.lines)


def test_multiple_reasons_sorted():
    o = order(1, "08-12-2026 09:50:00", 78000, (sline(11, "3"), sline(12, "1")))
    cat = {101: target(101, 26000, available="1"), 102: target(102, 5000)}
    d = run(o, {11: 101, 12: 102}, cat, excluded_target_ids={102})
    assert d.reasons == (Reason.EXCLUDED, Reason.OUT_OF_STOCK, Reason.AMOUNT_MISMATCH)


def test_order_without_items_needs_review():
    o = order(1, "08-12-2026 09:50:00", 78000, ())
    assert run(o, {}, {}).reasons == (Reason.AMOUNT_MISMATCH,)


def test_stock_counts_cases_in_root_units():
    # 1 case of 24 + 2 bottles, root stock 25 bottles -> short by 1.
    o = order(1, "08-12-2026 09:50:00", 0, (sline(11, "1"), sline(12, "2")))
    line = stmt("08-12-2026 10:00:00", 0)
    cat = {
        201: target(201, 0, available="25", root=200, factor="24"),
        200: target(200, 0, available="25"),
    }
    d = evaluate(line, LinkResult(line.key, 1, (1,), None), o, {11: 201, 12: 200}.get, cat)
    assert Reason.OUT_OF_STOCK in d.reasons
    cat[200] = target(200, 0, available="26")
    cat[201] = target(201, 0, available="26", root=200, factor="24")
    d = evaluate(line, LinkResult(line.key, 1, (1,), None), o, {11: 201, 12: 200}.get, cat)
    assert Reason.OUT_OF_STOCK not in d.reasons


def test_returned_source_order_needs_review():
    from dataclasses import replace

    o = replace(order(1, "08-12-2026 09:50:00", 78000, (sline(11, "3"),)), return_status="partial")
    d = run(o, {11: 101}, {101: target(101, 26000)})
    assert d.reasons == (Reason.SOURCE_RETURNED,)


def test_group_mapping_picks_a_product_whose_stock_covers():
    # Item mapped to 3 colors (decisions #32): 101 is short, 102 and 103 cover 3,
    # 103 has more stock; each keeps its own price.
    o = order(1, "08-12-2026 09:50:00", 78000, (sline(11, "3", 25000),))
    cat = {
        101: target(101, 26000, available="2"),
        102: target(102, 26000, available="5"),
        103: target(103, 26000, available="9"),
    }
    d = run(o, {11: (101, 102, 103)}, cat)
    assert d.lines[0].target.id == 103
    assert d.status == QueueStatus.READY


def test_group_mapping_none_covers_takes_most_stock_and_flags_it():
    o = order(1, "08-12-2026 09:50:00", 78000, (sline(11, "3", 25000),))
    cat = {101: target(101, 26000, available="1"), 102: target(102, 26000, available="2")}
    d = run(o, {11: (101, 102)}, cat)
    assert d.lines[0].target.id == 102
    assert d.reasons == (Reason.OUT_OF_STOCK,)


def test_sale_pick_for_the_order_wins_over_group():
    o = order(1, "08-12-2026 09:50:00", 78000, (sline(11, "3", 25000),))
    cat = {101: target(101, 26000, available="1"), 102: target(102, 26000, available="9")}
    d = run(o, {11: (101, 102)}, cat, line_targets={0: 101})
    assert d.lines[0].target.id == 101
