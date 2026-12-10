"""What a sale does on one queue entry (detail screen): pick the source order, change
the vanlieu165 product or price of an item, approve, skip. Edits apply to this order
only and survive tool 1 reruns (decisions #22, #25). No Sapo call here: prices and
stock come from the cached vanlieu165 catalog; tool 2 checks again before creating.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import repo
from .db import QueueLineRow, QueueOrderRow
from .models import (
    LOCKED_STATUSES,
    REASON_LABELS,
    Draft,
    LinkResult,
    QueueStatus,
    Reason,
    TargetVariant,
)
from .validator import evaluate

Targets = Mapping[int, TargetVariant]
EDITABLE = {QueueStatus.READY.value, QueueStatus.NEEDS_REVIEW.value}
UNSET = object()


class ReviewError(Exception):
    """Refused action; the message is Vietnamese and shown to the sale."""


def _now() -> datetime:
    return datetime.now(UTC)


def _require_editable(row: QueueOrderRow) -> None:
    if row.status not in EDITABLE:
        raise ReviewError("Dòng này đã duyệt/đã tạo/bỏ qua hoặc làm tay, không sửa được.")


def reevaluate(session: Session, row: QueueOrderRow, targets: Targets) -> Draft:
    """Re-judge one entry from its stored state + edits, and save the result."""
    draft, order = draft_for(session, row, targets)
    repo.save_draft(session, draft, order.code if order else None)
    return draft


def draft_for(session: Session, row: QueueOrderRow, targets: Targets):
    """(draft, source order) for an entry with the sale's edits; nothing is saved."""
    line = repo.get_statement_line(session, row.statement_key)
    if line is None:
        raise ReviewError("Không tìm thấy dòng sao kê (có thể đã bị xóa khi dọn dữ liệu cũ).")
    ov = row.overrides or {}
    order_id = ov.get("source_order_id") or row.source_order_id
    order = repo.get_source_order(session, order_id) if order_id else None
    cands = tuple(row.candidate_ids or ())
    if order is not None:
        if order.id not in cands:
            cands = (order.id, *cands)
        lk = LinkResult(line.key, order.id, cands, None)
    else:
        old = Reason(row.reasons[0]) if row.reasons else Reason.NO_SOURCE
        reason = old if old in (Reason.NO_SOURCE, Reason.MULTIPLE_SOURCES) else Reason.NO_SOURCE
        lk = LinkResult(line.key, None, cands, reason)
    same = order is not None and ov.get("source_order_id") == order.id
    ex_src, ex_tgt = repo.excluded_ids(session)
    draft = evaluate(
        line, lk, order, repo.mapping_lookup(session), targets, ex_src, ex_tgt,
        repo.int_keys(ov.get("targets")) if same else None,
        repo.int_keys(ov.get("prices")) if same else None,
    )  # fmt: skip
    return draft, order


def _set_overrides(row: QueueOrderRow, ov: dict, by: str) -> None:
    row.overrides = ov or None  # new object: JSON columns only track reassignment
    row.edited_by = by
    row.edited_at = _now()


def set_source(session: Session, row: QueueOrderRow, order_id: int, by: str, targets: Targets):
    _require_editable(row)
    if repo.get_source_order(session, order_id) is None:
        raise ReviewError("Không tìm thấy đơn gốc này.")
    if order_id in repo.locked_source_order_ids(session):
        raise ReviewError("Đơn gốc này đã dùng cho một dòng sao kê khác đã duyệt/đã tạo.")
    _set_overrides(row, {"source_order_id": order_id}, by)  # item edits belong to old order
    return reevaluate(session, row, targets)


def set_line(
    session: Session,
    row: QueueOrderRow,
    position: int,
    by: str,
    targets: Targets,
    target_id=UNSET,
    price=UNSET,
) -> Draft:
    """target_id / price: a value sets it for this order, None goes back to the default
    (mapping table / vanlieu165 retail price), UNSET leaves it as is."""
    _require_editable(row)
    if row.source_order_id is None:
        raise ReviewError("Chọn đơn gốc trước khi sửa món.")
    order = repo.get_source_order(session, row.source_order_id)
    if order is None or not 0 <= position < len(order.lines):
        raise ReviewError("Không có món này trên đơn gốc.")
    ov = dict(row.overrides or {})
    if ov.get("source_order_id") != row.source_order_id:
        ov = {"source_order_id": row.source_order_id}
    tmap = dict(ov.get("targets") or {})
    pmap = dict(ov.get("prices") or {})
    key = str(position)
    if target_id is not UNSET:
        if target_id is None:
            tmap.pop(key, None)
        else:
            if int(target_id) not in targets:
                raise ReviewError("Sản phẩm vanlieu165 không có trong danh mục (hoặc ngừng bán).")
            tmap[key] = int(target_id)
        pmap.pop(key, None)  # a new product starts at its own price
    if price is not UNSET:
        if price is None:
            pmap.pop(key, None)
        else:
            if not isinstance(price, int) or isinstance(price, bool) or price <= 0:
                raise ReviewError("Giá phải là số nguyên dương (đồng).")
            pmap[key] = price
    ov["targets"], ov["prices"] = tmap, pmap
    _set_overrides(row, ov, by)
    return reevaluate(session, row, targets)


def reset(session: Session, row: QueueOrderRow, by: str, targets: Targets) -> Draft:
    _require_editable(row)
    _set_overrides(row, {}, by)
    return reevaluate(session, row, targets)


def approve(session: Session, row: QueueOrderRow, by: str, targets: Targets) -> Draft:
    _require_editable(row)
    draft = reevaluate(session, row, targets)
    if draft.status != QueueStatus.READY:
        labels = "; ".join(REASON_LABELS[r] for r in draft.reasons)
        raise ReviewError(f"Chưa duyệt được: {labels}.")
    if draft.source_order_id in repo.locked_source_order_ids(session):
        raise ReviewError("Đơn gốc này đã dùng cho một dòng sao kê khác đã duyệt/đã tạo.")
    row.status = QueueStatus.APPROVED.value
    row.approved_by = by
    row.approved_at = _now()
    session.flush()
    return draft


def unapprove(session: Session, row: QueueOrderRow, by: str, targets: Targets) -> Draft:
    if row.status != QueueStatus.APPROVED.value:
        raise ReviewError("Dòng này chưa được duyệt.")
    row.status = QueueStatus.NEEDS_REVIEW.value
    row.approved_by = row.approved_at = None
    row.edited_by, row.edited_at = by, _now()
    return reevaluate(session, row, targets)


def skip(session: Session, row: QueueOrderRow, by: str, note: str) -> None:
    if row.status not in EDITABLE | {QueueStatus.APPROVED.value, QueueStatus.ERROR.value}:
        raise ReviewError("Không bỏ qua được dòng ở trạng thái này.")
    row.status = QueueStatus.SKIPPED.value
    row.note = (note or "").strip() or None
    row.edited_by, row.edited_at = by, _now()
    session.flush()


def unskip(session: Session, row: QueueOrderRow, by: str, targets: Targets) -> Draft:
    if row.status != QueueStatus.SKIPPED.value:
        raise ReviewError("Dòng này không ở trạng thái bỏ qua.")
    row.status = QueueStatus.NEEDS_REVIEW.value
    row.edited_by, row.edited_at = by, _now()
    return reevaluate(session, row, targets)


def revalidate_with_item(session: Session, source_variant_id: int, targets: Targets) -> int:
    """After a mapping change: re-judge open entries containing that item."""
    rows = session.scalars(
        select(QueueOrderRow)
        .join(QueueLineRow, QueueLineRow.queue_order_id == QueueOrderRow.id)
        .where(
            QueueLineRow.source_variant_id == source_variant_id,
            QueueOrderRow.status.in_(EDITABLE),
        )
        .distinct()
    ).all()
    for row in rows:
        reevaluate(session, row, targets)
    return len(rows)


assert not (EDITABLE & {s.value for s in LOCKED_STATUSES})
