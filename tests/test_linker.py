from dataclasses import replace

from sapo_tool.linker import link
from sapo_tool.models import Reason

from factories import order, stmt


def by_key(results):
    return {r.statement_key: r for r in results}


def test_single_match():
    line = stmt("08-12-2026 10:00:00", 276000)
    res = link([line], [order(1, "08-12-2026 09:30:00", 276000)])
    assert res[0].source_order_id == 1
    assert res[0].reason is None


def test_window_edges():
    line = stmt("08-12-2026 10:00:00", 1000)
    inside = [order(1, "08-12-2026 09:00:00", 1000), order(2, "08-12-2026 10:10:00", 1000)]
    outside = [order(3, "08-12-2026 08:59:59", 1000), order(4, "08-12-2026 10:10:01", 1000)]
    res = link([line], inside + outside)
    assert set(res[0].candidate_ids) == {1, 2}


def test_amount_is_transfer_prepayment_not_total():
    line = stmt("08-12-2026 10:00:00", 100000)
    o = order(1, "08-12-2026 09:50:00", 100000)
    o = replace(o, total=150000)  # 50k paid in cash
    assert link([line], [o])[0].source_order_id == 1


def test_skips_cancelled_and_zero_transfer():
    line = stmt("08-12-2026 10:00:00", 1000)
    res = link([line], [order(1, "08-12-2026 09:50:00", 1000, status="cancelled")])
    assert res[0].source_order_id is None
    assert res[0].reason == Reason.NO_SOURCE
    assert res[0].candidate_ids == ()


def test_nearest_wins_and_keeps_other_candidates():
    line = stmt("08-12-2026 10:00:00", 1000)
    res = link([line], [order(1, "08-12-2026 09:20:00", 1000), order(2, "08-12-2026 09:55:00", 1000)])
    assert res[0].source_order_id == 2
    assert res[0].candidate_ids == (2, 1)


def test_global_assignment_each_order_used_once():
    # Two transfers of the same amount, two orders: each gets its nearest.
    a = stmt("08-12-2026 10:00:00", 5000, "A")
    b = stmt("08-12-2026 10:30:00", 5000, "B")
    o1 = order(1, "08-12-2026 09:58:00", 5000)
    o2 = order(2, "08-12-2026 10:29:00", 5000)
    r = by_key(link([a, b], [o2, o1]))
    assert r[a.key].source_order_id == 1
    assert r[b.key].source_order_id == 2


def test_order_taken_by_nearer_line_leaves_other_without_source():
    a = stmt("08-12-2026 10:00:00", 5000, "A")
    b = stmt("08-12-2026 10:05:00", 5000, "B")
    o1 = order(1, "08-12-2026 10:01:00", 5000)
    r = by_key(link([a, b], [o1]))
    assert r[a.key].source_order_id == 1
    assert r[b.key].source_order_id is None
    assert r[b.key].reason == Reason.NO_SOURCE
    assert r[b.key].candidate_ids == (1,)


def test_exact_tie_goes_to_review():
    line = stmt("08-12-2026 10:00:00", 1000)
    res = link([line], [order(1, "08-12-2026 09:55:00", 1000), order(2, "08-12-2026 10:05:00", 1000)])
    assert res[0].source_order_id is None
    assert res[0].reason == Reason.MULTIPLE_SOURCES
    assert set(res[0].candidate_ids) == {1, 2}


def test_tie_line_does_not_block_others():
    # Line A ties between o1/o2; B is nearest to o2 and should still get it.
    a = stmt("08-12-2026 10:00:00", 1000, "A")
    b = stmt("08-12-2026 10:20:00", 1000, "B")
    o1 = order(1, "08-12-2026 09:55:00", 1000)
    o2 = order(2, "08-12-2026 10:05:00", 1000)
    r = by_key(link([a, b], [o1, o2]))
    assert r[b.key].source_order_id == 2
    # A's pairing is genuinely ambiguous, so it stays for review.
    assert r[a.key].reason == Reason.MULTIPLE_SOURCES


def test_crosses_midnight():
    line = stmt("09-12-2026 00:05:00", 1000)
    res = link([line], [order(1, "08-12-2026 23:30:00", 1000)])
    assert res[0].source_order_id == 1


def test_result_order_matches_input():
    lines = [stmt("08-12-2026 11:00:00", 2, "x"), stmt("08-12-2026 10:00:00", 1, "y")]
    assert [r.statement_key for r in link(lines, [])] == [x.key for x in lines]
