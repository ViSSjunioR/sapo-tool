from datetime import date

import pytest

from sapo_tool import exclusions, review
from sapo_tool.config import PROJECT_ROOT, load_settings
from sapo_tool.db import NameMapping, QueueOrderRow, make_engine, make_session_factory
from sapo_tool.exclusions import ExclusionError, parse_rows, product_key
from sapo_tool.models import make_statement_lines
from sapo_tool.tool1_prepare import run_prepare

from factories import FakeExclusionSheet, order, sline, target, vn

SETTINGS = load_settings(PROJECT_ROOT / "config" / "settings.example.yaml")
DAY = date(2026, 12, 10)
NOW = vn("10-12-2026 12:00:00")
HEADER = ["No", "SKU", "Tên sản phẩm", "Đơn vị", "Lý do", "Người thêm", "Ngày thêm"]


def tgt(vid, name, unit, price=10000, stock="50"):
    from dataclasses import replace

    return replace(target(vid, price, stock, name), unit=unit)


TARGETS = {
    101: tgt(101, "Túi nilon", "Cái"),
    102: tgt(102, "Túi nilon", "Kg"),
    103: tgt(103, "Mì Hảo Hảo", "Gói"),
}


@pytest.fixture
def session(tmp_path):
    with make_session_factory(make_engine(tmp_path / "app.db"))() as s:
        yield s


def test_key_is_name_and_unit():
    assert product_key(" Túi  nilon ", "cái") == product_key("túi nilon", "Cái")
    assert product_key("Túi nilon", "Cái") != product_key("Túi nilon", "Kg")


def test_parse_finds_header_and_columns_in_any_order():
    values = [
        ["Danh sách loại trừ"],
        ["Đơn vị", "Tên sản phẩm", "Lý do", "No"],
        ["Cái", "Túi nilon", "hàng tặng", "1"],
        ["", "", "", ""],
        ["Gói", "", "", "2"],
        ["", "Hộp quà", "", "3"],
        ["cái", "túi NILON", "", "4"],
    ]
    rows, problems = parse_rows(values)
    assert [(r.row, r.name, r.unit) for r in rows] == [
        (3, "Túi nilon", "Cái"), (6, "Hộp quà", ""), (7, "túi NILON", "cái"),
    ]  # fmt: skip
    assert rows[0].reason == "hàng tặng" and rows[0].no == "1"
    assert any("Dòng 5" in p for p in problems)  # unit but no name
    assert any("Dòng 6" in p and "thiếu đơn vị" in p for p in problems)
    assert any("Dòng 7" in p and "trùng" in p for p in problems)


def test_parse_without_header():
    assert parse_rows([]) == ([], [])
    rows, problems = parse_rows([["chỉ ghi chung chung: không bán túi nilon"]])
    assert rows == [] and "Tên sản phẩm" in problems[0]


def test_sync_add_remove_and_match(session):
    sheet = FakeExclusionSheet()
    assert exclusions.sync(session, sheet, NOW) == []
    assert exclusions.excluded_target_ids(session, TARGETS) == set()

    exclusions.add(session, sheet, name="Túi nilon", unit="Cái", sku="TN01", reason="",
                   by=None, now=NOW)  # fmt: skip
    assert sheet.rows[0] == HEADER
    assert sheet.rows[1] == ["1", "TN01", "Túi nilon", "Cái", "", "tool", "10-12-2026"]
    # Same name, other unit: another product, not excluded.
    assert exclusions.excluded_target_ids(session, TARGETS) == {101}

    with pytest.raises(ExclusionError, match="đã có"):
        exclusions.add(session, sheet, name="túi  nilon", unit="cái", sku=None, reason=None,
                       by="sale01", now=NOW)  # fmt: skip
    exclusions.add(session, sheet, name="Túi nilon", unit="Kg", sku=None, reason="bao bì",
                   by="sale01", now=NOW)  # fmt: skip
    assert sheet.rows[2][0] == "2" and sheet.rows[2][5] == "sale01"
    assert exclusions.excluded_target_ids(session, TARGETS) == {101, 102}

    # Someone inserts a row above in the sheet: removal finds the row again by name + unit.
    sheet.rows.insert(1, ["", "", "Hộp quà", "Hộp", "", "", ""])
    assert exclusions.remove(session, sheet, product_key("Túi nilon", "Cái"), NOW) == 1
    assert [r[2] for r in sheet.rows[1:]] == ["Hộp quà", "Túi nilon"]
    assert exclusions.excluded_target_ids(session, TARGETS) == {102}
    with pytest.raises(ExclusionError):
        exclusions.remove(session, sheet, product_key("Túi nilon", "Cái"), NOW)
    assert exclusions.sync_info(session)["read_at"].startswith("2026-12-10")


def test_excluded_product_sends_order_to_review(session):
    """Tool 1 and the detail screen both use the name + unit list (decisions #3, #30)."""
    session.add(NameMapping(source_variant_id=11, target_variant_id=101, status="confirmed"))
    exclusions.sync(session, FakeExclusionSheet([HEADER, ["1", "", "Túi nilon", "Cái"]]), NOW)
    stmt = make_statement_lines([(2, vn("10-12-2026 09:00:00"), 10000, "A", "Chưa tạo")])
    o1 = order(1, "10-12-2026 08:58:00", 10000, (sline(11),))
    run_prepare(session, SETTINGS, DAY, "sheet", stmt, [],
                lambda a, b: [o1], TARGETS, NOW)  # fmt: skip
    row = session.query(QueueOrderRow).one()
    assert row.status == "needs_review" and row.reasons == ["excluded"]

    exclusions.sync(session, FakeExclusionSheet([HEADER]), NOW)
    review.reevaluate(session, row, TARGETS)
    assert row.status == "ready"
