from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from sapo_tool import repo
from sapo_tool.db import (
    FetchState,
    MappingHistory,
    NameMapping,
    QueueLineRow,
    QueueOrderRow,
    SourceOrderRow,
    StatementLineRow,
    make_engine,
    make_session_factory,
)
from sapo_tool.maintenance import backup_db, export_mappings, import_mappings, purge_old

TODAY = date(2026, 12, 20)


@pytest.fixture
def session(tmp_path):
    with make_session_factory(make_engine(tmp_path / "app.db"))() as s:
        yield s


def _day_data(s, day: date, n: int):
    t = datetime(day.year, day.month, day.day, 3, tzinfo=UTC)  # 10:00 VN
    s.add(StatementLineRow(key=f"k{n}", day=day, sheet_id="x", row=n, time_utc=t, amount=1000,
                           description="ck"))  # fmt: skip
    s.add(SourceOrderRow(id=n, code=f"SON{n}", created_on_utc=t, status="completed", total=1000,
                         transfer_amount=1000, lines_json=[]))  # fmt: skip
    s.flush()
    q = QueueOrderRow(statement_key=f"k{n}", status="ready")
    q.lines.append(QueueLineRow(position=0, source_variant_id=1, source_name="a",
                                quantity=Decimal(1), source_price=1000, price=1000,
                                line_amount=1000))  # fmt: skip
    s.add(q)
    s.add(FetchState(day=day))
    s.add(NameMapping(source_variant_id=n, target_variant_id=9, status="confirmed"))
    s.flush()


def _count(s, model):
    return s.scalar(select(func.count()).select_from(model))


def test_purge_keeps_last_n_days_and_all_mappings(session):
    _day_data(session, TODAY, 1)
    _day_data(session, TODAY - timedelta(days=9), 2)  # 10th day: kept
    _day_data(session, TODAY - timedelta(days=10), 3)  # 11th day: deleted
    counts = purge_old(session, TODAY, keep_days=10)
    assert counts["statement_lines"] == 1 and counts["source_orders"] == 1
    assert counts["queue_orders"] == 1 and counts["queue_lines"] == 1
    assert {r.key for r in session.scalars(select(StatementLineRow))} == {"k1", "k2"}
    assert _count(session, SourceOrderRow) == 2
    assert _count(session, QueueLineRow) == 2
    assert _count(session, FetchState) == 2
    assert _count(session, NameMapping) == 3


def test_set_and_remove_mapping_write_history(session):
    repo.set_mapping(session, 5, 50, "auto", "claude", "Src", "Tgt")
    repo.set_mapping(session, 5, 50, "auto", "claude")  # no change: no new history row
    repo.set_mapping(session, 5, 51, "confirmed", "sale01")
    assert repo.remove_mapping(session, 5, "sale01")
    session.flush()
    hist = session.scalars(select(MappingHistory).order_by(MappingHistory.id)).all()
    assert [(h.old_target_variant_id, h.new_target_variant_id, h.by) for h in hist] == [
        (None, 50, "claude"),
        (50, 51, "sale01"),
        (51, None, "sale01"),
    ]
    assert session.get(NameMapping, 5) is None


def test_export_import_roundtrip_keeps_confirmed(session, tmp_path):
    repo.set_mapping(session, 1, 10, "confirmed", "sale01", "A", "X")
    repo.set_mapping(session, 2, 20, "auto", "claude", target_ids=[20, 21])
    data = export_mappings(session)
    other = make_session_factory(make_engine(tmp_path / "b.db"))()
    repo.set_mapping(other, 1, 11, "confirmed", "sale02")
    counts = import_mappings(other, data)
    assert counts == {"changed": 2, "same": 0, "kept_confirmed": 0}
    assert other.get(NameMapping, 1).target_variant_id == 10
    assert other.get(NameMapping, 2).target_ids == [20, 21]
    assert import_mappings(other, data)["same"] == 2
    data["mappings"][0]["status"] = "auto"
    repo.set_mapping(other, 1, 12, "confirmed", "sale02")
    assert import_mappings(other, data)["kept_confirmed"] == 1
    with pytest.raises(ValueError):
        import_mappings(other, {"version": 99})
    other.close()


def test_backup_once_per_day_and_prunes(tmp_path):
    db = tmp_path / "app.db"
    make_engine(db).dispose()
    out = tmp_path / "backups"
    for i in range(4):
        assert backup_db(db, out, TODAY + timedelta(days=i), keep=3) is not None
    assert backup_db(db, out, TODAY + timedelta(days=3), keep=3) is None
    names = sorted(p.name for p in out.glob("app-*.db"))
    assert names == ["app-2026-12-21.db", "app-2026-12-22.db", "app-2026-12-23.db"]
