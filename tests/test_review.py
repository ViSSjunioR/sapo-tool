from datetime import date

import pytest

from sapo_tool import repo, review
from sapo_tool.config import PROJECT_ROOT, load_settings
from sapo_tool.db import NameMapping, QueueOrderRow, make_engine, make_session_factory
from sapo_tool.models import QueueStatus, make_statement_lines
from sapo_tool.review import ReviewError
from sapo_tool.search import NameIndex, Product
from sapo_tool.tool1_prepare import run_prepare

from factories import order, sline, target, vn

SETTINGS = load_settings(PROJECT_ROOT / "config" / "settings.example.yaml")
DAY = date(2026, 12, 10)
TARGETS = {101: target(101, 26000), 102: target(102, 30000), 103: target(103, 5000, "0")}


@pytest.fixture
def session(tmp_path):
    with make_session_factory(make_engine(tmp_path / "app.db"))() as s:
        s.add(NameMapping(source_variant_id=11, target_variant_id=101, status="confirmed"))
        s.flush()
        yield s


def lines(*rows):
    return make_statement_lines(
        (i + 2, vn(t), amt, desc, "Chưa tạo") for i, (t, amt, desc) in enumerate(rows)
    )


def prepare(session, stmt, orders, now="10-12-2026 12:00:00"):
    def sapo(start, end):
        return [o for o in orders if start <= o.created_on_utc <= end]

    return run_prepare(session, SETTINGS, DAY, "sheet", stmt, [], sapo, TARGETS, vn(now))


def row_of(session, key) -> QueueOrderRow:
    return session.query(QueueOrderRow).filter_by(statement_key=key).one()


def test_price_edit_makes_line_approvable_and_survives_rerun(session):
    # vanlieu165 price 26.000 but the customer paid 25.000.
    o1 = order(1, "10-12-2026 08:58:00", 25000, (sline(11),))
    stmt = lines(("10-12-2026 09:00:00", 25000, "A"))
    prepare(session, stmt, [o1])
    row = row_of(session, stmt[0].key)
    assert row.status == "needs_review" and row.reasons == ["amount_mismatch"]

    with pytest.raises(ReviewError, match="lệch"):
        review.approve(session, row, "sale01", TARGETS)
    review.set_line(session, row, 0, "sale01", TARGETS, price=25000)
    assert row.status == "ready" and row.total == 25000 and row.edited_by == "sale01"

    prepare(session, stmt, [o1], now="10-12-2026 15:00:00")  # "Tải dữ liệu" again
    row = row_of(session, stmt[0].key)
    assert row.status == "ready" and row.total == 25000

    review.approve(session, row, "sale01", TARGETS)
    assert row.status == "approved" and row.approved_by == "sale01"
    review.unapprove(session, row, "sale01", TARGETS)
    assert row.status == "ready"


def test_target_edit_unmapped_item_and_reset(session):
    o1 = order(1, "10-12-2026 08:58:00", 30000, (sline(12),))  # item 12 not mapped
    stmt = lines(("10-12-2026 09:00:00", 30000, "A"))
    prepare(session, stmt, [o1])
    row = row_of(session, stmt[0].key)
    assert row.reasons == ["unmapped"]
    with pytest.raises(ReviewError):
        review.set_line(session, row, 0, "s", TARGETS, target_id=999)
    review.set_line(session, row, 0, "s", TARGETS, target_id=102)
    assert row.status == "ready" and row.lines[0].target_variant_id == 102
    # not saved to the mapping table (decisions #22)
    assert session.get(NameMapping, 12) is None
    review.reset(session, row, "s", TARGETS)
    assert row.reasons == ["unmapped"] and row.overrides is None


def test_pick_source_for_tie_is_kept_on_rerun(session):
    o1 = order(1, "10-12-2026 08:55:00", 26000, (sline(11),))
    o2 = order(2, "10-12-2026 09:05:00", 26000, (sline(11),))
    stmt = lines(("10-12-2026 09:00:00", 26000, "A"))
    prepare(session, stmt, [o1, o2])
    row = row_of(session, stmt[0].key)
    assert row.reasons == ["multiple_sources"] and set(row.candidate_ids) == {1, 2}

    review.set_source(session, row, 2, "s", TARGETS)
    assert row.status == "ready" and row.source_order_id == 2
    prepare(session, stmt, [o1, o2], now="10-12-2026 15:00:00")
    row = row_of(session, stmt[0].key)
    assert row.status == "ready" and row.source_order_id == 2


def test_source_used_by_approved_line_is_refused(session):
    o1 = order(1, "10-12-2026 08:58:00", 26000, (sline(11),))
    stmt = lines(("10-12-2026 09:00:00", 26000, "A"), ("10-12-2026 09:01:00", 26000, "B"))
    prepare(session, stmt, [o1])
    a, b = row_of(session, stmt[0].key), row_of(session, stmt[1].key)
    taken, other = (a, b) if a.source_order_id == 1 else (b, a)
    review.approve(session, taken, "s", TARGETS)
    with pytest.raises(ReviewError, match="đã dùng"):
        review.set_source(session, other, 1, "s", TARGETS)


def test_skip_and_mapping_revalidation(session):
    o1 = order(1, "10-12-2026 08:58:00", 30000, (sline(12),))
    stmt = lines(("10-12-2026 09:00:00", 30000, "A"))
    prepare(session, stmt, [o1])
    row = row_of(session, stmt[0].key)
    repo.set_mapping(session, 12, 102, "confirmed", "sale01")
    assert review.revalidate_with_item(session, 12, TARGETS) == 1
    assert row.status == "ready"
    review.skip(session, row, "s", "khách hủy")
    assert row.status == QueueStatus.SKIPPED and row.note == "khách hủy"
    with pytest.raises(ReviewError):
        review.set_line(session, row, 0, "s", TARGETS, price=1)
    review.unskip(session, row, "s", TARGETS)
    assert row.status == "ready"


def test_name_index_search():
    idx = NameIndex([
        Product(1, "Sữa chua Vinamilk ít đường 100g", "Lốc", 24000),
        Product(2, "Sữa tươi TH true milk 180ml", "Lốc", 38000),
        Product(3, "Mì Hảo Hảo tôm chua cay", "Gói", 4500),
    ])  # fmt: skip
    assert idx.search("sua chua")[0].id == 1
    assert idx.search("hảo hảo")[0].id == 3
    assert [p.id for p in idx.search("2")] == [2]
    assert idx.search("  ") == []


def test_search_prefers_word_starts():
    from sapo_tool.search import NameIndex, Product

    idx = NameIndex([Product(1, "Chân gà bách thảo", "Gói", 9000),
                     Product(2, "Mì Hảo Hảo tôm chua cay gói 75g", "Gói", 4500)])  # fmt: skip
    assert idx.search("hảo hảo")[0].id == 2
    assert idx.search("thảo")[0].id == 1
