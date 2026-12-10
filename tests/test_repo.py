from datetime import date, timedelta
from decimal import Decimal

import pytest

from sapo_tool import repo
from sapo_tool.db import Exclusion, NameMapping, QueueOrderRow, make_engine, make_session_factory
from sapo_tool.linker import link
from sapo_tool.models import QueueStatus
from sapo_tool.validator import evaluate

from factories import order, sline, stmt, target, vn

DAY = date(2026, 12, 8)


@pytest.fixture
def session(tmp_path):
    engine = make_engine(tmp_path / "app.db")
    with make_session_factory(engine)() as s:
        yield s


def prepare(session, lines, orders, catalog):
    """Minimal tool-1 pass over what is in the DB (the real CLI comes later)."""
    repo.upsert_statement_lines(session, DAY, "sheet", lines)
    repo.upsert_source_orders(session, orders)
    locked_keys = repo.locked_statement_keys(session)
    used = repo.locked_source_order_ids(session)
    day_lines = [x for x in repo.statement_lines_for_day(session, DAY) if x.key not in locked_keys]
    pool = [o for o in repo.source_orders_between(session, vn("07-12-2026 23:00:00"),
                                                   vn("09-12-2026 00:10:00")) if o.id not in used]
    by_id = {o.id: o for o in pool}
    lookup = repo.mapping_lookup(session)
    ex_src, ex_tgt = repo.excluded_ids(session)
    results = []
    for line, lk in zip(day_lines, link(day_lines, pool), strict=True):
        o = by_id.get(lk.source_order_id)
        d = evaluate(line, lk, o, lookup, catalog, ex_src, ex_tgt)
        results.append(repo.save_draft(session, d, o.code if o else None))
    session.commit()
    return results


def queue(session):
    return {r.statement_key: r for r in session.query(QueueOrderRow).all()}


def test_statement_upsert_is_idempotent(session):
    lines = [stmt("08-12-2026 10:00:00", 1000, "A", row=2)]
    assert repo.upsert_statement_lines(session, DAY, "s", lines) == 1
    moved = [stmt("08-12-2026 10:00:00", 1000, "A", row=7)]
    assert repo.upsert_statement_lines(session, DAY, "s", moved) == 0
    (only,) = repo.statement_lines_for_day(session, DAY)
    assert only.row == 7
    assert only.time_utc.tzinfo is not None


def test_source_order_roundtrip_keeps_decimal_and_updates_status(session):
    o = order(1, "08-12-2026 09:00:00", 5000, (sline(11, "1.5", 2000),))
    assert repo.upsert_source_orders(session, [o]) == 1
    cancelled = order(1, "08-12-2026 09:00:00", 5000, (sline(11, "1.5", 2000),), status="cancelled")
    assert repo.upsert_source_orders(session, [cancelled]) == 0
    (back,) = repo.source_orders_between(session, vn("08-12-2026 00:00:00"), vn("09-12-2026 00:00:00"))
    assert back.status == "cancelled"
    assert back.lines[0].quantity == Decimal("1.5")


def test_fetch_cursor_only_moves_forward(session):
    t = vn("08-12-2026 10:00:00")
    assert repo.get_fetched_until(session, DAY) is None
    repo.set_fetched_until(session, DAY, t)
    repo.set_fetched_until(session, DAY, t - timedelta(hours=1))
    assert repo.get_fetched_until(session, DAY) == t


def test_rerun_does_not_duplicate_and_picks_up_new_orders(session):
    session.add(NameMapping(source_variant_id=11, target_variant_id=101, status="auto"))
    catalog = {101: target(101, 26000)}
    line = stmt("08-12-2026 09:58:00", 26000)

    # Run 1 at 10:00: the order is not created yet.
    assert prepare(session, [line], [], catalog) == ["inserted"]
    assert queue(session)[line.key].reasons == ["no_source"]

    # Run 2: the order (created 10:05) arrived; same line is updated, not duplicated.
    o = order(1, "08-12-2026 10:05:00", 26000, (sline(11),))
    assert prepare(session, [line], [o], catalog) == ["updated"]
    q = queue(session)
    assert len(q) == 1
    assert q[line.key].status == QueueStatus.READY
    assert q[line.key].source_order_code == "SON1"
    assert len(q[line.key].lines) == 1


def test_locked_entries_are_untouched_and_their_order_not_reused(session):
    session.add(NameMapping(source_variant_id=11, target_variant_id=101, status="confirmed"))
    catalog = {101: target(101, 26000)}
    a = stmt("08-12-2026 10:00:00", 26000, "A")
    o = order(1, "08-12-2026 09:59:00", 26000, (sline(11),))
    prepare(session, [a], [o], catalog)
    queue(session)[a.key].status = QueueStatus.CREATED.value
    session.commit()

    b = stmt("08-12-2026 10:01:00", 26000, "B")
    assert prepare(session, [a, b], [o], catalog) == ["inserted"]  # only B processed
    q = queue(session)
    assert q[a.key].status == "created"
    assert q[b.key].source_order_id is None


def test_rejected_mapping_and_confirmed_exclusion(session):
    session.add_all(
        [
            NameMapping(source_variant_id=11, target_variant_id=101, status="rejected"),
            NameMapping(source_variant_id=12, target_variant_id=102, status="auto"),
            Exclusion(rule_text="x", store="target", variant_id=102, confirmed=True),
            Exclusion(rule_text="y", store="source", variant_id=13, confirmed=False),
        ]
    )
    session.flush()
    lookup = repo.mapping_lookup(session)
    assert lookup(11) is None
    assert lookup(12) == 102
    assert repo.excluded_ids(session) == (set(), {102})
