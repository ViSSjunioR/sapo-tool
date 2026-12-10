from datetime import date
from decimal import Decimal

import pytest

from sapo_tool.config import StatementColumns
from sapo_tool.sapo_client import BadResponse
from sapo_tool.sheets import col_index, parse_statement_rows
from sapo_tool.source_orders import fetch_window, parse_order, strip_order
from sapo_tool.timeutil import to_sapo_iso

from factories import vn

TRANSFER = {203194, 1813364}

# Synthetic order shaped like docs/sapo-api.md (replace with a real fixture later).
RAW = {
    "id": 900001,
    "code": "SON900001",
    "created_on": "2026-12-08T02:15:00Z",
    "status": "finalized",
    "total": 150000.0,
    "customer_data": {"name": "KHÔNG ĐƯỢC LƯU", "phone": "0900000000"},
    "prepayments": [
        {"payment_method_id": 203193, "amount": 50000.0},  # cash
        {"payment_method_id": 203194, "amount": 100000.0},  # transfer
    ],
    "order_line_items": [
        {"variant_id": 11, "product_name": "Sữa", "variant_name": "Sữa - Lốc", "unit": "Lốc",
         "quantity": 2.0, "price": 30000.0, "line_amount": 60000.0},
        {"variant_id": None, "product_name": "Tùy chọn", "variant_name": None, "unit": None,
         "quantity": 1.5, "price": 60000.0, "line_amount": 90000.0},
    ],
}  # fmt: skip


def test_parse_order():
    o = parse_order(RAW, TRANSFER)
    assert o.id == 900001
    assert o.created_on_utc == vn("08-12-2026 09:15:00")
    assert o.total == 150000
    assert o.transfer_amount == 100000
    assert o.lines[0].quantity == Decimal("2.0")
    assert o.lines[1].variant_id == 0
    assert o.lines[1].quantity == Decimal("1.5")


def test_parse_order_bad_structure():
    with pytest.raises(BadResponse):
        parse_order({"id": 1}, TRANSFER)


def test_strip_order_drops_customer_data():
    s = strip_order(RAW)
    assert "customer_data" not in s
    assert "KHÔNG ĐƯỢC LƯU" not in str(s)
    assert parse_order(s, TRANSFER) == parse_order(RAW, TRANSFER)


# --- fetch window (decisions #15) ---
DAY = date(2026, 12, 8)


def win(fetched_until, now):
    w = fetch_window(DAY, fetched_until, now, 60, 10, 15)
    return w and tuple(to_sapo_iso(x) for x in w)


def test_first_run_starts_60_min_before_day():
    assert win(None, vn("08-12-2026 10:00:00")) == ("2026-12-07T16:00:00Z", "2026-12-08T03:00:00Z")


def test_next_run_continues_with_overlap():
    assert win(vn("08-12-2026 10:00:00"), vn("08-12-2026 15:30:00")) == (
        "2026-12-08T02:45:00Z",
        "2026-12-08T08:30:00Z",
    )


def test_end_capped_10_min_after_day():
    assert win(None, vn("10-12-2026 08:00:00"))[1] == "2026-12-08T17:10:00Z"


def test_nothing_to_fetch():
    assert win(vn("09-12-2026 00:10:00"), vn("10-12-2026 08:00:00")) is not None  # overlap
    assert fetch_window(DAY, vn("09-12-2026 00:30:00"), vn("10-12-2026 08:00:00"), 60, 10, 15) is None


# --- statement sheet ---
COLS = StatementColumns(
    no="A", time="B", description="C", debit="D", credit="E",
    status="F", target_code="G", source_code="H", note="I",
)  # fmt: skip


def test_col_index():
    assert [col_index(c) for c in ("A", "E", "Z", "AA")] == [0, 4, 25, 26]


def test_parse_statement_rows():
    values = [
        ["STT", "Thời gian", "Nội dung", "Ghi nợ", "Ghi có", "Trạng thái"],
        ["1", "08-12-2026 08:15:30", "NGUYEN VAN A CK", "", "276,000.00", ""],
        ["2", "08-12-2026 08:20:00", "Phí", "11,000.00", "", ""],  # outgoing
        ["3", "07-12-2026 23:59:00", "Hôm qua", "", "50,000.00", ""],  # other day
        ["4", "08-12-2026 09:00:00", "Thiếu tiền", "", "abc", ""],
        ["5", "sai giờ", "X", "", "10,000.00", ""],
        [],
        ["6", "08-12-2026 23:59:59", "Cuối ngày", "", "1,000.00"],  # short row
    ]
    lines, problems = parse_statement_rows(values, DAY, COLS)
    assert [(x.row, x.amount) for x in lines] == [(2, 276000), (8, 1000)]
    assert lines[0].time_utc == vn("08-12-2026 08:15:30")
    assert lines[0].sheet_status == ""
    assert [p.row for p in problems] == [5, 6]


# --- real orders (tests/fixtures/source_orders_sample.json, bachoavanlieu 2026-12-08) ---
REAL_TRANSFER = {203194, 3666001, 1813364, 2914874, 3347565, 3347566}


def _real():
    import json
    from pathlib import Path

    path = Path(__file__).parent / "fixtures" / "source_orders_sample.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_real_orders_parse():
    raws = _real()
    orders = [parse_order(r, REAL_TRANSFER) for r in raws]
    assert len(orders) == len(raws)
    for raw, o in zip(raws, orders, strict=True):
        assert o.total == round(raw["total"])
        assert o.transfer_amount <= o.total
        assert len(o.lines) == len(raw["order_line_items"])
        # Sapo invariant seen in real data: prepayments add up to the order total.
        if raw["status"] != "cancelled":
            assert sum(round(p["amount"]) for p in raw["prepayments"]) in (0, o.total)
    assert any(line.quantity % 1 for o in orders for line in o.lines)  # fractional qty kept
    assert any(line.variant_id == 0 for o in orders for line in o.lines)
    assert any(0 < o.transfer_amount < o.total for o in orders)  # mixed cash + transfer


def test_cancelled_prepayment_is_ignored():
    raw = {**RAW, "prepayments": [{**RAW["prepayments"][1], "status": "cancelled"}]}
    assert parse_order(raw, TRANSFER).transfer_amount == 0
