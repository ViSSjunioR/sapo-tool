"""Cash sales tab (decisions #28): rough times, no automatic linking, typed-in items,
payment method per order."""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from sapo_tool import review
from sapo_tool.config import PROJECT_ROOT, load_settings
from sapo_tool.db import NameMapping, QueueOrderRow, make_engine, make_session_factory
from sapo_tool.models import make_statement_lines
from sapo_tool.sheets import parse_statement_rows
from sapo_tool.timeutil import parse_cash_time
from sapo_tool.tool1_prepare import run_prepare
from sapo_tool.tool2_create import run_create

from factories import order, sline, target, vn

SETTINGS = load_settings(PROJECT_ROOT / "config" / "settings.example.yaml")
STORE = SETTINGS.stores.target
DAY = date(2026, 12, 10)
TARGETS = {101: target(101, 26000, "5"), 102: target(102, 30000)}
VARIANTS = {
    v: {"id": v, "product_id": v * 10, "output_vat_id": 1, "output_vat_rate": 0,
        "output_vat_invoice_tax_name": "0%"}
    for v in TARGETS
}  # fmt: skip


def test_cash_time_and_rows():
    assert parse_cash_time("10-12-2026 09:15:00", DAY) == vn("10-12-2026 09:15:00")
    assert parse_cash_time("9:15", DAY) == vn("10-12-2026 09:15:00")
    assert parse_cash_time("14h", DAY) == vn("10-12-2026 14:00:00")
    assert parse_cash_time("", DAY) == vn("10-12-2026 00:00:00")
    with pytest.raises(ValueError):
        parse_cash_time("sáng", DAY)

    cols = SETTINGS.sheets.statement.columns
    values = [
        ["STT", "Giờ", "Ghi chú", "", "Số tiền", "Trạng thái"],
        ["1", "9:15", "chị Lan", "", "26,000", "Chưa tạo"],
        ["2", "", "khách lẻ", "", "30000", ""],
        ["3", "sáng", "?", "", "10000", ""],
        ["4", "02-12-2026 12:16:34", "nhầm ngày", "", "270,000.00", ""],
    ]
    lines, problems = parse_statement_rows(values, DAY, cols, "cash")
    assert [(x.amount, x.kind) for x in lines] == [(26000, "cash"), (30000, "cash")]
    assert problems[0].row == 4 and "Tab Tiền mặt" in problems[0].message
    assert problems[1].row == 5 and "ngày 02-12-2026 khác ngày đang xem 10-12-2026" in problems[1].message
    # A transfer line with the same time/amount/text has another key.
    full = [["1", "10-12-2026 09:15:00", "chị Lan", "", "26,000", ""]]
    (t,), _ = parse_statement_rows(full, DAY, cols)
    (c,), _ = parse_statement_rows(full, DAY, cols, "cash")
    assert t.key != c.key and t.time_utc == c.time_utc == lines[0].time_utc


@pytest.fixture
def session(tmp_path):
    with make_session_factory(make_engine(tmp_path / "app.db"))() as s:
        s.add(NameMapping(source_variant_id=11, target_variant_id=101, status="confirmed"))
        s.add(NameMapping(source_variant_id=12, target_variant_id=102, status="confirmed"))
        s.flush()
        yield s


def cash_order(oid, time_vn, total, items):
    return replace(order(oid, time_vn, 0, items), total=total)


def prepare(session, lines, orders, now="10-12-2026 20:00:00"):
    s = run_prepare(session, SETTINGS, DAY, "sheet", lines, [],
                    lambda a, b: [o for o in orders if a <= o.created_on_utc <= b],
                    TARGETS, vn(now))  # fmt: skip
    session.commit()
    return s


def q(session, key) -> QueueOrderRow:
    return session.query(QueueOrderRow).filter_by(statement_key=key).one()


def test_cash_lines_are_suggested_not_linked(session):
    transfer = make_statement_lines([(2, vn("10-12-2026 09:00:00"), 26000, "CK", "")])
    cash = make_statement_lines(
        [(2, vn("10-12-2026 10:00:00"), 26000, "chợ", ""), (3, vn("10-12-2026 00:00:00"), 30000, "chợ", "")],
        "cash",
    )  # fmt: skip
    orders = [
        order(1, "10-12-2026 08:59:00", 26000, (sline(11),)),  # transfer order
        cash_order(2, "10-12-2026 11:30:00", 26000, (sline(11),)),  # cash, same amount
        cash_order(3, "10-12-2026 07:00:00", 26000, (sline(11),)),
    ]
    s = prepare(session, [*transfer, *cash], orders)
    assert s.cash_lines == 2 and "2 dòng tab Tiền mặt" in s.format_vi()
    assert q(session, transfer[0].key).source_order_id == 1  # transfer unchanged
    c = q(session, cash[0].key)
    assert c.status == "needs_review" and c.reasons == ["cash_pick"]
    assert c.source_order_id is None and c.candidate_ids == [2, 3]  # nearest first
    assert q(session, cash[1].key).candidate_ids == []

    # The sale picks the order: ready, and it survives a rerun.
    review.set_source(session, c, 2, "sale01", TARGETS)
    session.commit()
    assert c.status == "ready" and c.source_order_id == 2
    prepare(session, [*transfer, *cash], orders, "10-12-2026 21:00:00")
    assert q(session, cash[0].key).status == "ready"


def test_manual_items_and_payment(session):
    cash = make_statement_lines([(2, vn("10-12-2026 10:00:00"), 82000, "chợ", "")], "cash")
    prepare(session, cash, [])
    row = q(session, cash[0].key)

    with pytest.raises(review.ReviewError):
        review.set_manual(session, row, [{"target_id": 999, "quantity": "1"}], "s", TARGETS)
    with pytest.raises(review.ReviewError):
        review.set_manual(session, row, [{"target_id": 101, "quantity": "0"}], "s", TARGETS)

    d = review.set_manual(session, row, [{"target_id": 101, "quantity": "2"},
                                         {"target_id": 102, "quantity": "1"}], "s", TARGETS)  # fmt: skip
    assert d.total == 2 * 26000 + 30000 and d.status.value == "ready"
    assert [li.target_name for li in row.lines] == ["VL 101", "VL 102"]
    with pytest.raises(review.ReviewError, match="tự nhập"):
        review.set_line(session, row, 0, "s", TARGETS, price=1000)

    # Payment: cash tab defaults to Tiền mặt; a pick is kept across item edits.
    assert review.payment_method_id(row, "cash", STORE) == 3661212
    assert review.payment_method_id(row, "transfer", STORE) == 3661213
    review.set_payment(session, row, 3661216, "s", STORE)
    review.set_manual(session, row, [{"target_id": 101, "quantity": "1", "price": 82000}], "s", TARGETS)
    assert review.payment_method_id(row, "cash", STORE) == 3661216
    with pytest.raises(review.ReviewError):
        review.set_payment(session, row, 1, "s", STORE)
    review.set_payment(session, row, None, "s", STORE)
    assert review.payment_method_id(row, "cash", STORE) == 3661212

    # Rerun of tool 1 keeps the typed-in items.
    session.commit()
    prepare(session, cash, [], "10-12-2026 21:00:00")
    assert q(session, cash[0].key).status == "ready" and q(session, cash[0].key).total == 82000

    # Back to the source order flow.
    review.set_manual(session, row, None, "s", TARGETS)
    assert row.status == "needs_review" and row.reasons == ["cash_pick"]


class Api:
    def __init__(self):
        self.bodies = []

    def create_order(self, body):
        self.bodies.append(body)
        return {"id": 1, "code": "SON1", "total": body["order"]["prepayments"][0]["amount"]}

    def get_variant(self, vid):
        return {"id": vid, "product_id": vid * 10, "output_vat_id": 1, "output_vat_rate": 8,
                "output_vat_invoice_tax_name": "8%", "full": True}

    def find_by_key(self, key, since):
        return None


class Sheet:
    def __init__(self, lines):
        self.lines = {x.key: x for x in lines}
        self.writes = []

    def find(self, key):
        return self.lines.get(key)

    def write(self, key, cells):
        self.writes.append((key, cells))


def test_tool2_creates_cash_order_with_cash_payment(session):
    cash = make_statement_lines([(2, vn("10-12-2026 10:00:00"), 26000, "chợ", "")], "cash")
    prepare(session, cash, [])
    row = q(session, cash[0].key)
    review.set_manual(session, row, [{"target_id": 101, "quantity": "1"}], "s", TARGETS)
    session.commit()
    asked = []

    def sheet_for(day, kind):
        asked.append(kind)
        return Sheet(cash)

    api = Api()
    s = run_create(session, SETTINGS, [cash[0].key], api, sheet_for, TARGETS, VARIANTS, "s",
                   now=lambda: datetime(2026, 12, 10, 14, tzinfo=UTC))  # fmt: skip
    assert s.outcomes[0].result == "created" and asked == ["cash"]
    body = api.bodies[0]["order"]
    assert body["prepayments"][0]["payment_method_id"] == 3661212
    assert body["prepayments"][0]["payment_method_name"] == "Tiền mặt"
    assert "bán tiền mặt" in body["note"]
    assert body["order_line_items"][0]["variant_id"] == 101
