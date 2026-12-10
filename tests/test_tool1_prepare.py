from datetime import date, timedelta
from decimal import Decimal

import pytest

from sapo_tool import repo
from sapo_tool.catalog import build_targets, ensure_catalog
from sapo_tool.config import PROJECT_ROOT, load_settings
from sapo_tool.db import NameMapping, QueueOrderRow, make_engine, make_session_factory
from sapo_tool.models import QueueStatus, make_statement_lines
from sapo_tool.sheets import SheetError, sheet_id_from_link
from sapo_tool.tool1_prepare import PrepareError, run_prepare

from factories import order, sline, target, vn

SETTINGS = load_settings(PROJECT_ROOT / "config" / "settings.example.yaml")
DAY = date(2026, 12, 10)


# --- catalog ---
def _variant(vid, price, avail, packsize=False, root=None, qty=None, status="active"):
    return {
        "id": vid, "product_id": vid * 10, "name": f"V{vid}", "unit": "Chai",
        "packsize": packsize, "packsize_root_id": root, "packsize_quantity": qty,
        "variant_retail_price": float(price), "sellable": True, "status": status,
        "variant_prices": [{"price_list_id": 2374621, "value": float(price)},
                           {"price_list_id": 2374619, "value": 0.0}],
        "inventories": [{"location_id": 785056, "available": avail},
                        {"location_id": 1, "available": 999.0}],
    }  # fmt: skip


def test_build_targets_price_and_root_stock():
    vs = [
        _variant(1, 9000, 24.0),
        _variant(2, 200000, 1.0, packsize=True, root=1, qty=24.0),
        _variant(3, 5000, 5.0, status="inactive"),
        _variant(4, 100000, 2.5, packsize=True, root=999, qty=10.0),  # root not in catalog
    ]
    t = build_targets(vs, 2374621, 785056)
    assert set(t) == {1, 2, 4}
    assert t[1].price == 9000 and t[1].stock_key == 1 and t[1].stock_available == 24
    assert t[2].stock_key == 1 and t[2].stock_factor == 24 and t[2].stock_available == 24
    assert t[4].stock_key == 999 and t[4].stock_available == Decimal("25.0")


def test_ensure_catalog_uses_cache_until_stale(tmp_path):
    path = tmp_path / "c.json"
    calls = []

    def fetch():
        calls.append(1)
        return [_variant(1, 1, 1.0)]

    t0 = vn("10-12-2026 08:00:00")
    assert ensure_catalog(path, fetch, t0, 60)[2] is True
    assert ensure_catalog(path, fetch, t0 + timedelta(minutes=59), 60)[2] is False
    assert ensure_catalog(path, fetch, t0 + timedelta(minutes=61), 60)[2] is True
    assert ensure_catalog(path, fetch, t0 + timedelta(minutes=62), 60, force=True)[2] is True
    assert len(calls) == 3


# --- sheet link ---
def test_sheet_id_from_link():
    sid = "1sfyKiB38xFMOUZV9cb9JnzRP9ftQelUFtzzTIK8Jf-g"
    assert (
        sheet_id_from_link(f"https://docs.google.com/spreadsheets/d/{sid}/edit?gid=0#gid=0") == sid
    )
    assert sheet_id_from_link(f"  {sid} ") == sid
    with pytest.raises(SheetError):
        sheet_id_from_link("https://example.com/x")


# --- run_prepare ---
@pytest.fixture
def session(tmp_path):
    with make_session_factory(make_engine(tmp_path / "app.db"))() as s:
        s.add(NameMapping(source_variant_id=11, target_variant_id=101, status="confirmed"))
        s.flush()
        yield s


TARGETS = {101: target(101, 26000)}


def lines(*rows):
    """rows: (time_vn, amount, desc, column F)"""
    return make_statement_lines(
        (i + 2, vn(t), amt, desc, f) for i, (t, amt, desc, f) in enumerate(rows)
    )


class FakeSapo:
    def __init__(self, orders):
        self.orders = orders
        self.windows = []

    def __call__(self, start, end):
        self.windows.append((start, end))
        return [o for o in self.orders if start <= o.created_on_utc <= end]


def run(session, stmt_lines, sapo, now):
    return run_prepare(session, SETTINGS, DAY, "sheet", stmt_lines, [], sapo, TARGETS, vn(now))


def queue(session):
    return {q.statement_key: q for q in session.query(QueueOrderRow)}


def test_full_day_two_runs(session):
    o1 = order(1, "10-12-2026 08:58:00", 26000, (sline(11),))
    o2 = order(2, "10-12-2026 10:05:00", 52000, (sline(11, "2"),))
    o3 = order(3, "10-12-2026 09:30:00", 26000, (sline(11),))  # done by hand
    sapo = FakeSapo([o1, o2, o3])
    first = lines(
        ("10-12-2026 09:00:00", 26000, "A", "Chưa tạo"),
        ("10-12-2026 09:58:00", 52000, "B", "Chưa tạo"),
        ("10-12-2026 09:31:00", 26000, "C", "Đã tạo"),
    )

    s1 = run(session, first, sapo, "10-12-2026 10:00:00")
    assert s1.orders_fetched == 2  # o2 not created yet
    assert s1.by_status == {"ready": 1, "needs_review": 1, "manual": 1}
    assert s1.by_reason == {"no_source": 1}
    assert s1.ready_amount == 26000
    q = queue(session)
    assert q[first[2].key].source_order_id == 3  # manual line still consumes its order
    assert q[first[0].key].source_order_id == 1

    # Someone approves A; later the sheet gets a new line on top.
    q[first[0].key].status = QueueStatus.APPROVED.value
    session.flush()
    second = lines(("10-12-2026 15:00:00", 99000, "D", ""), *[
        (t, a, d, f) for t, a, d, f in [
            ("10-12-2026 09:00:00", 26000, "A", "Chưa tạo"),
            ("10-12-2026 09:58:00", 52000, "B", "Chưa tạo"),
            ("10-12-2026 09:31:00", 26000, "C", "Đã tạo"),
        ]
    ])  # fmt: skip
    s2 = run(session, second, sapo, "10-12-2026 15:30:00")
    # Second fetch starts 15 min before the previous cursor.
    assert sapo.windows[1][0] == vn("10-12-2026 09:45:00")
    assert s2.new_lines == 1 and s2.locked == 1
    q = queue(session)
    assert len(q) == 4
    assert q[first[0].key].status == "approved"  # untouched
    assert q[first[1].key].status == "ready" and q[first[1].key].source_order_id == 2
    assert repo.get_sheet_id(session, DAY) == "sheet"


def test_unmapped_items_are_listed(session):
    o = order(1, "10-12-2026 08:58:00", 10000, (sline(77),))
    s = run(session, lines(("10-12-2026 09:00:00", 10000, "A", "")), FakeSapo([o]),
            "10-12-2026 10:00:00")  # fmt: skip
    assert s.by_reason == {"unmapped": 1}
    assert s.unmapped == {"SP 77": 1}
    assert "Món chưa ghép" in s.format_vi()


def test_empty_statement_is_an_error(session):
    with pytest.raises(PrepareError, match="Kiểm tra link"):
        run(session, [], FakeSapo([]), "10-12-2026 10:00:00")


def test_sheet_only_and_orders_only(session):
    o1 = order(1, "10-12-2026 08:58:00", 26000, (sline(11),))
    o2 = order(2, "10-12-2026 10:05:00", 26000, (sline(11),))
    sapo = FakeSapo([o1, o2])
    first = lines(("10-12-2026 09:00:00", 26000, "A", "Chưa tạo"))
    run(session, first, sapo, "10-12-2026 09:30:00")
    assert len(sapo.windows) == 1

    # Sheet only: a new line, no Sapo call; o2 is not known yet.
    second = lines(("10-12-2026 10:06:00", 26000, "B", ""), ("10-12-2026 09:00:00", 26000, "A", "Chưa tạo"))
    s = run_prepare(session, SETTINGS, DAY, "sheet", second, [], sapo, TARGETS,
                    vn("10-12-2026 10:10:00"), mode="sheet")  # fmt: skip
    assert len(sapo.windows) == 1 and s.fetch_window is None and s.new_lines == 1
    assert queue(session)[second[0].key].status == "needs_review"
    assert "không tải mới" in s.format_vi()

    # Orders only: the stored statement (minus deleted lines) is linked with new orders.
    stored = repo.current_statement_lines(session, DAY)
    assert {x.key for x in stored} == {x.key for x in second}
    s = run_prepare(session, SETTINGS, DAY, "sheet", stored, [], sapo, TARGETS,
                    vn("10-12-2026 10:20:00"), mode="orders")  # fmt: skip
    assert len(sapo.windows) == 2 and s.new_lines == 0
    q = queue(session)
    assert q[second[0].key].status == "ready" and q[second[0].key].source_order_id == 2
    assert "không đọc lại sheet" in s.format_vi()
    # The sheet read time is not moved by an orders-only run.
    assert repo.get_last_read_at(session, DAY) == vn("10-12-2026 10:10:00")


def test_current_statement_lines_drops_deleted(session):
    a, b = lines(("10-12-2026 09:00:00", 26000, "A", ""), ("10-12-2026 09:10:00", 1000, "B", ""))
    sapo = FakeSapo([])
    run(session, [a, b], sapo, "10-12-2026 10:00:00")
    run(session, [a], sapo, "10-12-2026 11:00:00")  # B deleted from the sheet
    assert [x.key for x in repo.current_statement_lines(session, DAY)] == [a.key]
