"""Read/write the queue. Every write is idempotent so tool 1 can run many times a day."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import (
    FetchState,
    MappingHistory,
    NameMapping,
    QueueLineRow,
    QueueOrderRow,
    SourceOrderRow,
    StatementLineRow,
    utcnow,
)
from .models import LOCKED_STATUSES, Draft, SourceLine, SourceOrder, StatementLine
from .validator import MappingLookup

_LOCKED = [s.value for s in LOCKED_STATUSES]
# rule: auto-accepted by mapping.auto_pick · auto: picked by Claude · confirmed: by a person
USABLE_MAPPING_STATUSES = ("rule", "auto", "confirmed")


# --- statement lines -------------------------------------------------------


def upsert_statement_lines(
    session: Session,
    day: date,
    sheet_id: str,
    lines: Iterable[StatementLine],
    seen_at: datetime | None = None,
) -> int:
    """Insert new lines; refresh row/column F of known ones. Returns the count of new lines."""
    seen_at = seen_at or utcnow()
    new = 0
    for line in lines:
        row = session.get(StatementLineRow, line.key)
        if row is None:
            session.add(
                StatementLineRow(
                    key=line.key,
                    day=day,
                    sheet_id=sheet_id,
                    row=line.row,
                    time_utc=line.time_utc,
                    amount=line.amount,
                    description=line.description,
                    status_in_sheet=line.sheet_status,
                    kind=line.kind,
                    first_seen_at=seen_at,
                    last_seen_at=seen_at,
                )
            )
            new += 1
        else:
            row.row = line.row
            row.sheet_id = sheet_id
            row.status_in_sheet = line.sheet_status
            row.last_seen_at = seen_at
    session.flush()
    return new


def statement_lines_for_day(session: Session, day: date) -> list[StatementLine]:
    rows = session.scalars(
        select(StatementLineRow)
        .where(StatementLineRow.day == day)
        .order_by(StatementLineRow.time_utc, StatementLineRow.key)
    )
    return [
        StatementLine(
            key=r.key,
            row=r.row,
            time_utc=r.time_utc,
            amount=r.amount,
            description=r.description,
            sheet_status=r.status_in_sheet or "",
            kind=r.kind or "transfer",
        )
        for r in rows
    ]


def current_statement_lines(session: Session, day: date) -> list[StatementLine]:
    """Lines of `day` that were on the sheet at its last read (not deleted since)."""
    state = session.get(FetchState, day)
    lines = statement_lines_for_day(session, day)
    if state is None or state.last_read_at is None:
        return lines
    cutoff = state.last_read_at - timedelta(seconds=1)
    seen = set(session.scalars(select(StatementLineRow.key).where(
        StatementLineRow.day == day, StatementLineRow.last_seen_at >= cutoff)))  # fmt: skip
    return [x for x in lines if x.key in seen]


def get_last_read_at(session: Session, day: date) -> datetime | None:
    state = session.get(FetchState, day)
    return state.last_read_at if state else None


# --- source orders ---------------------------------------------------------


def _line_to_json(line: SourceLine) -> dict:
    d = asdict(line)
    d["quantity"] = str(line.quantity)
    return d


def _line_from_json(d: dict) -> SourceLine:
    return SourceLine(**{**d, "quantity": Decimal(d["quantity"])})


def upsert_source_orders(session: Session, orders: Iterable[SourceOrder]) -> int:
    """Insert new orders, update known ones (status may change). Returns the count of new."""
    new = 0
    for o in orders:
        row = session.get(SourceOrderRow, o.id)
        values = {
            "code": o.code,
            "created_on_utc": o.created_on_utc,
            "status": o.status,
            "total": o.total,
            "transfer_amount": o.transfer_amount,
            "return_status": o.return_status,
            "lines_json": [_line_to_json(line) for line in o.lines],
        }
        if row is None:
            session.add(SourceOrderRow(id=o.id, **values))
            new += 1
        else:
            for k, v in values.items():
                setattr(row, k, v)
    session.flush()
    return new


def _order_from_row(r: SourceOrderRow) -> SourceOrder:
    return SourceOrder(
        id=r.id,
        code=r.code,
        created_on_utc=r.created_on_utc,
        status=r.status,
        total=r.total,
        transfer_amount=r.transfer_amount,
        lines=tuple(_line_from_json(d) for d in r.lines_json),
        return_status=r.return_status,
    )


def source_orders_between(session: Session, start: datetime, end: datetime) -> list[SourceOrder]:
    rows = session.scalars(
        select(SourceOrderRow)
        .where(SourceOrderRow.created_on_utc >= start, SourceOrderRow.created_on_utc <= end)
        .order_by(SourceOrderRow.created_on_utc, SourceOrderRow.id)
    )
    return [_order_from_row(r) for r in rows]


def get_source_order(session: Session, order_id: int) -> SourceOrder | None:
    row = session.get(SourceOrderRow, order_id)
    return _order_from_row(row) if row is not None else None


def get_statement_line(session: Session, key: str) -> StatementLine | None:
    r = session.get(StatementLineRow, key)
    if r is None:
        return None
    return StatementLine(
        r.key, r.row, r.time_utc, r.amount, r.description, r.status_in_sheet or "",
        r.kind or "transfer",
    )  # fmt: skip


# --- fetch cursor (decisions #15) ------------------------------------------


def get_fetched_until(session: Session, day: date) -> datetime | None:
    state = session.get(FetchState, day)
    return state.fetched_until_utc if state else None


def set_fetched_until(session: Session, day: date, until: datetime) -> None:
    state = session.get(FetchState, day)
    if state is None:
        session.add(FetchState(day=day, fetched_until_utc=until))
    elif state.fetched_until_utc is None or until > state.fetched_until_utc:
        state.fetched_until_utc = until
    session.flush()


def get_sheet_id(session: Session, day: date) -> str | None:
    state = session.get(FetchState, day)
    return state.sheet_id if state else None


def set_sheet_read(session: Session, day: date, sheet_id: str, read_at: datetime) -> None:
    state = session.get(FetchState, day)
    if state is None:
        session.add(FetchState(day=day, sheet_id=sheet_id, last_read_at=read_at))
    else:
        state.sheet_id = sheet_id
        state.last_read_at = read_at
    session.flush()


# --- queue -----------------------------------------------------------------


def locked_statement_keys(session: Session) -> set[str]:
    return set(
        session.scalars(
            select(QueueOrderRow.statement_key).where(QueueOrderRow.status.in_(_LOCKED))
        )
    )


def locked_source_order_ids(session: Session) -> set[int]:
    """Source orders already used by an approved/created/... entry: never link them again."""
    return set(
        session.scalars(
            select(QueueOrderRow.source_order_id).where(
                QueueOrderRow.status.in_(_LOCKED), QueueOrderRow.source_order_id.is_not(None)
            )
        )
    )


def queue_edits(session: Session) -> dict[str, tuple[dict, list[int]]]:
    """statement key -> (sale's overrides, candidate ids) for unlocked edited entries."""
    rows = session.execute(
        select(
            QueueOrderRow.statement_key, QueueOrderRow.overrides, QueueOrderRow.candidate_ids
        ).where(QueueOrderRow.overrides.is_not(None), QueueOrderRow.status.not_in(_LOCKED))
    ).all()
    return {k: (ov or {}, list(c or [])) for k, ov, c in rows if ov}


def int_keys(d: dict | None) -> dict[int, int]:
    """JSON object keys are strings; positions are ints."""
    return {int(k): int(v) for k, v in (d or {}).items()}


SaveResult = Literal["inserted", "updated", "locked"]


def save_draft(session: Session, draft: Draft, source_order_code: str | None) -> SaveResult:
    """Write a draft into the queue unless its entry is locked (decisions: rerun is safe)."""
    row = session.scalar(
        select(QueueOrderRow).where(QueueOrderRow.statement_key == draft.statement_key)
    )
    if row is not None and row.status in _LOCKED:
        return "locked"

    result: SaveResult = "updated"
    if row is None:
        row = QueueOrderRow(statement_key=draft.statement_key)
        session.add(row)
        result = "inserted"

    row.source_order_id = draft.source_order_id
    row.source_order_code = source_order_code
    row.candidate_ids = list(draft.candidate_ids)
    row.status = draft.status.value
    row.reasons = [r.value for r in draft.reasons]
    row.total = draft.total
    row.error = None
    row.lines = [
        QueueLineRow(
            position=dl.position if dl.position >= 0 else i,
            source_variant_id=dl.source.variant_id,
            source_name=dl.source.variant_name or dl.source.product_name,
            unit=dl.source.unit,
            quantity=dl.quantity,
            source_price=dl.source.price,
            target_variant_id=dl.target.id if dl.target else None,
            target_name=dl.target.name if dl.target else None,
            price=dl.price,
            line_amount=dl.line_amount,
            issues=[r.value for r in dl.issues],
        )
        for i, dl in enumerate(draft.lines)
    ]
    session.flush()
    return result


# --- mapping --------------------------------------------------------------


def mapping_lookup(session: Session) -> MappingLookup:
    """Snapshot of usable mappings (auto or confirmed, never rejected); a group mapping
    (decisions #32) gives a tuple of target ids."""
    table: dict[int, int | tuple[int, ...]] = {}
    for sid, tid, group in session.execute(
        select(
            NameMapping.source_variant_id, NameMapping.target_variant_id, NameMapping.target_ids
        ).where(NameMapping.status.in_(USABLE_MAPPING_STATUSES))
    ):
        table[sid] = tuple(int(i) for i in group) if group and len(group) > 1 else tid
    return table.get


def set_mapping(
    session: Session,
    source_id: int,
    target_id: int,
    status: str,
    by: str,
    source_name: str | None = None,
    target_name: str | None = None,
    target_ids: list[int] | None = None,
) -> NameMapping:
    """Create or change one mapping and log the change in mapping_history.
    target_ids: a group of vanlieu165 products (decisions #32), target_id first."""
    group = [target_id, *(i for i in dict.fromkeys(target_ids or ()) if i != target_id)]
    group_val = group if len(group) > 1 else None
    row = session.get(NameMapping, source_id)
    old = (row.target_variant_id, row.status) if row is not None else (None, None)
    group_changed = row is not None and (row.target_ids or None) != group_val
    if row is None:
        row = NameMapping(source_variant_id=source_id)
        session.add(row)
    row.target_variant_id = target_id
    row.target_ids = group_val
    row.status = status
    row.target_name = target_name
    if source_name:
        row.source_name = source_name
    row.by = by
    row.at = utcnow()
    if old != (target_id, status) or group_changed:
        session.add(
            MappingHistory(
                source_variant_id=source_id,
                old_target_variant_id=old[0],
                old_status=old[1],
                new_target_variant_id=target_id,
                new_status=status,
                by=by,
                at=row.at,
            )
        )
    return row


def remove_mapping(session: Session, source_id: int, by: str) -> bool:
    row = session.get(NameMapping, source_id)
    if row is None:
        return False
    session.add(
        MappingHistory(
            source_variant_id=source_id,
            old_target_variant_id=row.target_variant_id,
            old_status=row.status,
            by=by,
        )
    )
    session.delete(row)
    return True
