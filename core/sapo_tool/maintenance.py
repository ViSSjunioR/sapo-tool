"""Keep the database small and the mapping table safe (decisions #24).

- Day data (statement lines, source orders, queue, fetch state, runs) is kept for the
  last `storage.keep_days` VN days, then deleted.
- name_mappings, mapping_history and excluded_products are never deleted.
- One copy of the whole DB per day goes to data/backups/ (last `storage.backups_keep`).
- Mappings can be exported to / imported from a JSON file to keep a copy elsewhere.

CLI: python -m sapo_tool.maintenance backup | purge | export FILE | import FILE
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import repo
from .db import (
    FetchState,
    NameMapping,
    QueueLineRow,
    QueueOrderRow,
    Run,
    SourceOrderRow,
    StatementLineRow,
)
from .timeutil import vn_day_bounds

EXPORT_VERSION = 1


def purge_old(session: Session, today: date, keep_days: int) -> dict[str, int]:
    """Delete day data older than the last `keep_days` VN days (today included)."""
    if keep_days < 1:
        raise ValueError("keep_days must be >= 1")
    first_kept = today - timedelta(days=keep_days - 1)
    start_utc, _ = vn_day_bounds(first_kept)

    old_keys = select(StatementLineRow.key).where(StatementLineRow.day < first_kept)
    old_queue = select(QueueOrderRow.id).where(QueueOrderRow.statement_key.in_(old_keys))
    counts = {}
    for name, stmt in (
        ("queue_lines", delete(QueueLineRow).where(QueueLineRow.queue_order_id.in_(old_queue))),
        ("queue_orders", delete(QueueOrderRow).where(QueueOrderRow.statement_key.in_(old_keys))),
        ("statement_lines", delete(StatementLineRow).where(StatementLineRow.day < first_kept)),
        ("source_orders", delete(SourceOrderRow).where(SourceOrderRow.created_on_utc < start_utc)),
        ("fetch_state", delete(FetchState).where(FetchState.day < first_kept)),
        ("runs", delete(Run).where(Run.started_at < start_utc)),
    ):
        counts[name] = session.execute(stmt, execution_options={"synchronize_session": False}).rowcount
    session.flush()
    return counts


def backup_db(db_path: Path, backup_dir: Path, today: date, keep: int) -> Path | None:
    """Copy the DB to backup_dir/app-YYYY-MM-DD.db once per day; prune old copies.

    Uses SQLite's online backup, so it is safe while the app is running.
    Returns the new file, or None when today's copy already exists.
    """
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"app-{today.isoformat()}.db"
    made = None
    if not target.exists():
        tmp = target.with_suffix(".tmp")
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        tmp.replace(target)
        made = target
    copies = sorted(backup_dir.glob("app-*.db"))
    for old in copies[: max(0, len(copies) - keep)]:
        old.unlink()
    return made


def daily_upkeep(session: Session, db_path: Path, today: date, keep_days: int, backups_keep: int):
    """Backup first (so the copy still has yesterday's data), then purge. Commits."""
    backup = backup_db(db_path, db_path.parent / "backups", today, backups_keep)
    counts = purge_old(session, today, keep_days)
    session.commit()
    return backup, counts


def export_mappings(session: Session) -> dict:
    rows = session.scalars(select(NameMapping).order_by(NameMapping.source_variant_id)).all()
    return {
        "version": EXPORT_VERSION,
        "mappings": [
            {
                "source_variant_id": r.source_variant_id,
                "target_variant_id": r.target_variant_id,
                "target_ids": r.target_ids,
                "status": r.status,
                "source_name": r.source_name,
                "target_name": r.target_name,
                "by": r.by,
                "at": r.at.isoformat() if r.at else None,
            }
            for r in rows
        ],
    }


def import_mappings(session: Session, data: dict, by: str = "import") -> dict[str, int]:
    """Restore mappings from an export. A row a person confirmed is never overwritten
    by a non-confirmed one; every change goes to mapping_history."""
    if data.get("version") != EXPORT_VERSION or not isinstance(data.get("mappings"), list):
        raise ValueError("File không đúng định dạng xuất bảng ánh xạ.")
    counts = {"changed": 0, "same": 0, "kept_confirmed": 0}
    for m in data["mappings"]:
        sid, tid, status = int(m["source_variant_id"]), int(m["target_variant_id"]), m["status"]
        group = m.get("target_ids") or None
        row = session.get(NameMapping, sid)
        if row is not None and (row.target_variant_id, row.status, row.target_ids or None) == (
            tid, status, group
        ):
            counts["same"] += 1
            continue
        if row is not None and row.status == "confirmed" and status != "confirmed":
            counts["kept_confirmed"] += 1
            continue
        repo.set_mapping(
            session, sid, tid, status, m.get("by") or by, m.get("source_name"),
            m.get("target_name"), group,
        )  # fmt: skip
        counts["changed"] += 1
    session.flush()
    return counts


def main(argv: list[str] | None = None) -> int:
    from .config import load_settings
    from .db import make_engine, make_session_factory
    from .env import load_env
    from .timeutil import vn_date_of

    parser = argparse.ArgumentParser(prog="python -m sapo_tool.maintenance")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("backup", help="sao lưu DB hôm nay vào data/backups/")
    sub.add_parser("purge", help="xóa dữ liệu ngày cũ (giữ storage.keep_days ngày)")
    e = sub.add_parser("export", help="xuất bảng ánh xạ ra file JSON")
    e.add_argument("file", type=Path)
    i = sub.add_parser("import", help="nhập bảng ánh xạ từ file JSON")
    i.add_argument("file", type=Path)
    args = parser.parse_args(argv)

    from datetime import UTC, datetime

    settings = load_settings()
    env = load_env()
    today = vn_date_of(datetime.now(UTC))
    Session = make_session_factory(make_engine(env.db_path))
    with Session() as session:
        if args.cmd == "backup":
            made = backup_db(
                env.db_path, env.db_path.parent / "backups", today, settings.storage.backups_keep
            )
            print(f"Đã sao lưu: {made}" if made else "Hôm nay đã có bản sao lưu.")
        elif args.cmd == "purge":
            counts = purge_old(session, today, settings.storage.keep_days)
            session.commit()
            print(f"Đã xóa (giữ {settings.storage.keep_days} ngày): {counts}")
        elif args.cmd == "export":
            data = export_mappings(session)
            args.file.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"Đã xuất {len(data['mappings'])} ánh xạ ra {args.file}")
        else:
            try:
                data = json.loads(args.file.read_text(encoding="utf-8"))
                counts = import_mappings(session, data)
            except (ValueError, KeyError, TypeError) as exc:
                print(f"LỖI: {exc}", file=sys.stderr)
                return 1
            session.commit()
            print(f"Đã nhập: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
