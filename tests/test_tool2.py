import json
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from sapo_tool import review
from sapo_tool.config import PROJECT_ROOT, load_settings
from sapo_tool.db import NameMapping, QueueOrderRow, make_engine, make_session_factory
from sapo_tool.models import make_statement_lines
from sapo_tool.order_builder import OrderLine, build_pos_order, has_key, note_for
from sapo_tool.sapo_client import (
    BadResponse,
    RawResponse,
    SapoStore,
    SessionExpired,
    Throttle,
    UncertainResult,
)
from sapo_tool.sheets import SheetError
from sapo_tool.tool1_prepare import run_prepare
from sapo_tool.tool2_create import run_create

from factories import order, raw_variant, sline, target, vn

SETTINGS = load_settings(PROJECT_ROOT / "config" / "settings.example.yaml")
# The plain flow without the multi-machine claim; claim tests use CLAIM below.
SETTINGS = SETTINGS.model_copy(update={"tool2": SETTINGS.tool2.model_copy(update={"claim_column": ""})})
DAY = date(2026, 12, 10)
FIX = PROJECT_ROOT / "tests" / "fixtures"


def variant(vid, rate=8):
    return {"id": vid, "product_id": vid * 10, "output_vat_id": 2473935,
            "output_vat_rate": rate, "output_vat_invoice_tax_name": f"{rate}%"}  # fmt: skip


TARGETS = {101: target(101, 26000, "3"), 102: target(102, 30000)}


# --- order body -----------------------------------------------------------------


def test_pos_body_matches_real_pos_request():
    real = json.loads((FIX / "pos_create_request.json").read_text(encoding="utf-8"))["order"]
    body = build_pos_order(
        [OrderLine(variant(456581834), Decimal(3), 26000)], 78000, note_for("abc", "SON1", 78000),
        SETTINGS.stores.target,
    )["order"]  # fmt: skip
    assert set(body) == set(real)
    real_line = {k: v for k, v in real["order_line_items"][0].items() if k != "variant"}
    assert set(body["order_line_items"][0]) == set(real_line)
    for k in ("status", "channel", "location_id", "source_id", "price_list_id", "tax_treatment"):
        assert body[k] == real[k], k
    assert body["prepayments"][0]["payment_method_id"] == real["prepayments"][0]["payment_method_id"]
    assert body["order_line_items"][0]["quantity"] == 3 and isinstance(
        body["order_line_items"][0]["quantity"], int
    )
    assert has_key(body["note"], "abc") and not has_key(body["note"], "ab")
    half = build_pos_order([OrderLine(variant(1), Decimal("0.5"), 1000)], 500, "n",
                           SETTINGS.stores.target, send_variant=True)  # fmt: skip
    assert half["order"]["order_line_items"][0]["quantity"] == 0.5
    assert half["order"]["order_line_items"][0]["variant"]["id"] == 1


# --- POST in the client ---------------------------------------------------------------


sent_headers: dict = {}


def _store(resp):
    def post(url, body, headers):
        if isinstance(resp, Exception):
            raise resp
        sent_headers.update(headers)
        return resp

    return SapoStore("vanlieu165", "https://x", lambda u, p: None, Throttle(0), post_transport=post)


def test_post_json_outcomes():
    ok = RawResponse(201, "https://x/a", "application/json", '{"order": {"id": 1}}')
    assert _store(ok).post_json("/a", {})["order"]["id"] == 1
    with pytest.raises(BadResponse, match="variant không tồn tại"):
        _store(RawResponse(422, "u", "application/json",
                           '{"errors": {"variant": ["variant không tồn tại"]}}')).post_json("/a", {})  # fmt: skip
    with pytest.raises(SessionExpired):
        _store(RawResponse(401, "u", "application/json", "{}")).post_json("/a", {})
    with pytest.raises(UncertainResult):
        _store(RawResponse(502, "u", "text/html", "")).post_json("/a", {})
    with pytest.raises(UncertainResult, match="Object reference"):
        _store(RawResponse(500, "u", "application/json",
                           '{"error": "Object reference not set"}')).post_json("/a", {})  # fmt: skip
    with pytest.raises(UncertainResult):
        _store(ConnectionError("reset")).post_json("/a", {})


# --- run_create ---------------------------------------------------------------------


class FakeApi:
    def __init__(self, fail=None, existing=None, stock=None):
        self.bodies = []
        self.reads = []
        self.stock = stock or {}
        self.fail = fail
        self.existing = existing
        self.lookups = 0

    def create_order(self, body):
        if self.fail:
            raise self.fail
        self.bodies.append(body)
        total = body["order"]["prepayments"][0]["amount"]
        return {"id": 900 + len(self.bodies), "code": f"SON{len(self.bodies)}", "total": total}

    def get_variant(self, vid):
        self.reads.append(vid)
        return raw_variant(TARGETS[vid], stock=self.stock.get(vid))

    def find_by_key(self, key, since):
        self.lookups += 1
        return self.existing


class FakeSheet:
    def __init__(self, lines, fail_write=False, other_claim=None):
        self.lines = {x.key: x for x in lines}
        self.writes = []
        self.fail_write = fail_write
        self.cells = {}
        self.other_claim = other_claim

    def find(self, key):
        return self.lines.get(key)

    def write(self, key, cells):
        if self.fail_write:
            raise SheetError("hết quota")
        self.writes.append((key, cells))
        self.cells.setdefault(key, {}).update(cells)
        if self.other_claim and "G" in cells and cells["G"]:
            self.cells[key]["G"] = self.other_claim  # another machine wrote after us

    def read(self, key, letters):
        return {x: self.cells.get(key, {}).get(x, "") for x in letters}


@pytest.fixture
def session(tmp_path):
    with make_session_factory(make_engine(tmp_path / "app.db"))() as s:
        s.add(NameMapping(source_variant_id=11, target_variant_id=101, status="confirmed"))
        s.add(NameMapping(source_variant_id=12, target_variant_id=102, status="confirmed"))
        s.flush()
        yield s


def setup_day(session, *rows):
    """rows: (time, amount, source items). Returns statement lines."""
    stmt = make_statement_lines(
        (i + 2, vn(t), amt, f"CK {i}", "Chưa tạo") for i, (t, amt, _) in enumerate(rows)
    )
    orders = [order(i + 1, t, amt, items) for i, (t, amt, items) in enumerate(rows)]
    run_prepare(session, SETTINGS, DAY, "sheet", stmt, [],
                lambda a, b: [o for o in orders if a <= o.created_on_utc <= b],
                TARGETS, vn("10-12-2026 20:00:00"))  # fmt: skip
    session.commit()
    return stmt


def run(session, keys, api, sheet, dry=False):
    return run_create(session, SETTINGS, keys, api, lambda d, k: sheet, TARGETS,
                      "sale01", dry_run=dry, now=lambda: datetime(2026, 12, 10, 14, tzinfo=UTC))  # fmt: skip


def q(session, key) -> QueueOrderRow:
    return session.query(QueueOrderRow).filter_by(statement_key=key).one()


def test_creates_orders_writes_column_f_and_respects_stock(session):
    stmt = setup_day(
        session,
        ("10-12-2026 09:00:00", 52000, (sline(11, "2"),)),  # 2 of 3 in stock
        ("10-12-2026 10:00:00", 56000, (sline(11), sline(12))),  # 1 left
        ("10-12-2026 11:00:00", 26000, (sline(11),)),  # none left -> back to review
    )
    keys = [x.key for x in stmt]
    sheet = FakeSheet(stmt)

    dry = run(session, keys, FakeApi(), sheet, dry=True)
    assert [o.result for o in dry.outcomes] == ["dry_run", "dry_run", "needs_review"]
    assert q(session, keys[0]).status == "ready" and not sheet.writes

    api = FakeApi()
    s = run(session, keys, api, sheet)
    assert [o.result for o in s.outcomes] == ["created", "created", "needs_review"]
    assert "không đủ tồn" in s.outcomes[2].message
    r0 = q(session, keys[0])
    assert (r0.status, r0.vanlieu_order_code, r0.created_by, r0.sheet_written) == (
        "created", "SON1", "sale01", True)  # fmt: skip
    assert sheet.writes[:2] == [(keys[0], {"F": "Đang tạo"}), (keys[0], {"F": "Đã tạo"})]
    line = api.bodies[0]["order"]["order_line_items"][0]
    assert (line["variant_id"], line["quantity"], line["price"]) == (101, 2, 26000)
    assert line["variant"]["inventories"]  # full variant sent, like the POS screen
    assert line["tax_rate"] == 8 and isinstance(line["tax_rate"], int)
    assert api.bodies[0]["order"]["late_delivery_days"] is None
    assert q(session, keys[2]).status == "needs_review"
    assert "Đã tạo: 2" in s.format_vi()

    # Created lines are never created again.
    again = run(session, keys[:1], FakeApi(), sheet)
    assert again.outcomes[0].result == "skipped"


def test_column_f_set_by_a_person_wins(session):
    stmt = setup_day(session, ("10-12-2026 09:00:00", 26000, (sline(11),)))
    sheet = FakeSheet([replace(stmt[0], sheet_status="Đã tạo")])
    s = run(session, [stmt[0].key], FakeApi(), sheet)
    assert s.outcomes[0].result == "manual" and q(session, stmt[0].key).status == "manual"


def test_rejected_and_uncertain_then_retry_finds_existing(session):
    stmt = setup_day(session, ("10-12-2026 09:00:00", 26000, (sline(11),)))
    key = stmt[0].key
    sheet = FakeSheet(stmt)

    s = run(session, [key], FakeApi(fail=BadResponse("Sapo từ chối (422): thiếu thuế")), sheet)
    row = q(session, key)
    assert s.outcomes[0].result == "error" and row.status == "error" and row.attempted_at is None
    assert sheet.writes[-1] == (key, {"F": "Chưa tạo"})

    logged = []
    s = run_create(session, SETTINGS, [key], FakeApi(fail=UncertainResult("mất mạng")),
                   lambda d, k: sheet, TARGETS, "sale01",
                   log_failure=lambda k, b, e: logged.append((k, e)))  # fmt: skip
    assert logged == [(key, "mất mạng")]
    row = q(session, key)
    assert s.stopped and row.status == "error" and row.attempted_at is not None

    api = FakeApi(existing={"id": 77, "code": "SON77", "total": 26000})
    s = run(session, [key], api, sheet)
    assert s.outcomes[0].result == "found" and api.lookups == 1 and not api.bodies
    assert q(session, key).vanlieu_order_code == "SON77"


def test_session_expired_stops_and_restores(session):
    stmt = setup_day(
        session,
        ("10-12-2026 09:00:00", 26000, (sline(11),)),
        ("10-12-2026 10:00:00", 30000, (sline(12),)),
    )
    keys = [x.key for x in stmt]
    review.approve(session, q(session, keys[0]), "sale01", TARGETS)
    session.commit()
    s = run(session, keys, FakeApi(fail=SessionExpired("hết phiên")), FakeSheet(stmt))
    assert s.stopped == "hết phiên"
    assert q(session, keys[0]).status == "approved"  # back as it was
    assert s.outcomes[1].message == "Chưa làm vì lượt chạy đã dừng."


def test_sheet_write_failure_keeps_the_order(session):
    stmt = setup_day(session, ("10-12-2026 09:00:00", 26000, (sline(11),)))
    s = run(session, [stmt[0].key], FakeApi(), FakeSheet(stmt, fail_write=True))
    row = q(session, stmt[0].key)
    assert s.outcomes[0].result == "created" and row.status == "created"
    assert row.sheet_written is False and "cột F" in row.error


def test_line_gone_from_sheet_is_not_created(session):
    stmt = setup_day(session, ("10-12-2026 09:00:00", 26000, (sline(11),)))
    api = FakeApi()
    s = run(session, [stmt[0].key], api, FakeSheet([]))
    assert s.outcomes[0].result == "error" and not api.bodies
    assert q(session, stmt[0].key).status == "ready"


def test_create_order_sends_location_header():
    from sapo_tool.tool2_create import SapoTargetApi

    ok = RawResponse(201, "https://x/a", "application/json", '{"order": {"id": 1, "code": "SON1"}}')
    sent_headers.clear()
    order = SapoTargetApi(_store(ok), location_id=785056).create_order({"order": {"location_id": 1}})
    assert order["code"] == "SON1" and sent_headers == {"X-Sapo-LocationId": "785056"}


def test_stock_read_fresh_when_creating(session):
    """The screen said 3 in stock (saved catalog); vanlieu165 now has 1."""
    stmt = setup_day(session, ("10-12-2026 09:00:00", 52000, (sline(11, "2"),)))
    key = stmt[0].key
    assert q(session, key).status == "ready"
    api = FakeApi(stock={101: "1"})
    s = run(session, [key], api, FakeSheet(stmt))
    o = s.outcomes[0]
    assert o.result == "needs_review" and not api.bodies and api.reads == [101]
    assert o.message == "Có món không đủ tồn (VL 101: cần 2, còn 1)"
    row = q(session, key)
    assert row.status == "needs_review" and row.error == "Lúc tạo đơn: " + o.message
    assert s.fresh_variants[101]["inventories"][0]["available"] == 1.0


CLAIM = SETTINGS.model_copy(update={"tool2": SETTINGS.tool2.model_copy(update={"claim_column": "G"})})


def run_claim(session, keys, api, sheet):
    return run_create(session, CLAIM, keys, api, lambda d, k: sheet, TARGETS, "sale01",
                      now=lambda: datetime(2026, 12, 10, 14, tzinfo=UTC), sleep=lambda s: None)  # fmt: skip


def test_claim_then_create_clears_the_claim(session):
    stmt = setup_day(session, ("10-12-2026 09:00:00", 26000, (sline(11),)))
    api, sheet = FakeApi(), FakeSheet(stmt)
    s = run_claim(session, [stmt[0].key], api, sheet)
    assert s.outcomes[0].result == "created" and api.lookups == 1
    first, last = sheet.writes[0][1], sheet.writes[-1][1]
    assert first["F"] == "Đang tạo" and first["G"].startswith("Giữ chỗ: sale01@")
    assert last == {"F": "Đã tạo", "G": ""}


def test_claimed_by_another_machine_is_skipped(session):
    stmt = setup_day(session, ("10-12-2026 09:00:00", 26000, (sline(11),)))
    api = FakeApi()
    s = run_claim(session, [stmt[0].key], api, FakeSheet(stmt, other_claim="Giữ chỗ: sale02@may2 #abc"))
    assert s.outcomes[0].result == "manual" and "sale02@may2" in s.outcomes[0].message
    assert not api.bodies and q(session, stmt[0].key).status == "manual"


def test_order_made_by_another_machine_is_found_not_created_again(session):
    stmt = setup_day(session, ("10-12-2026 09:00:00", 26000, (sline(11),)))
    api = FakeApi(existing={"id": 7, "code": "SON77", "total": 26000})
    s = run_claim(session, [stmt[0].key], api, FakeSheet(stmt))
    assert s.outcomes[0].result == "found" and not api.bodies
    assert q(session, stmt[0].key).vanlieu_order_code == "SON77"


def test_claim_fails_when_sheet_cannot_be_written(session):
    stmt = setup_day(session, ("10-12-2026 09:00:00", 26000, (sline(11),)))
    api = FakeApi()
    s = run_claim(session, [stmt[0].key], api, FakeSheet(stmt, fail_write=True))
    assert s.outcomes[0].result == "error" and "giữ chỗ" in s.outcomes[0].message and not api.bodies
