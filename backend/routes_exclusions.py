"""Exclusions screen (decisions #30): list, add from the vanlieu165 catalog, remove.
Every change is written to the master Google Sheet first, then read back."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from sapo_tool import exclusions, review
from sapo_tool.db import ExcludedProduct, QueueOrderRow, User
from sapo_tool.sheets import SheetError

from .routes_queue import current_user, db, state
from .state import AppState, CatalogMissing

router = APIRouter(prefix="/api")


def _sheet(st: AppState):
    try:
        return st.exclusion_sheet()
    except SheetError as exc:
        raise HTTPException(502, str(exc)) from exc


def _recheck_open(s: Session, st: AppState) -> int:
    """Re-judge every open line: an excluded product may sit on any of them."""
    try:
        targets = st.catalogs.targets()
    except CatalogMissing:
        return 0
    rows = s.scalars(select(QueueOrderRow).where(QueueOrderRow.status.in_(review.EDITABLE))).all()
    for row in rows:
        try:
            review.reevaluate(s, row, targets)
        except review.ReviewError:
            continue
    return len(rows)


def _listing(s: Session, st: AppState) -> dict:
    try:
        targets = st.catalogs.targets()
    except CatalogMissing:
        targets = {}
    by_key: dict[str, list] = {}
    for t in targets.values():
        by_key.setdefault(exclusions.product_key(t.name, t.unit), []).append(t)
    items = []
    for e in s.scalars(select(ExcludedProduct).order_by(ExcludedProduct.sheet_row)):
        hits = by_key.get(e.key, [])
        items.append({
            "id": e.id, "row": e.sheet_row, "name": e.name, "unit": e.unit, "sku": e.sku,
            "reason": e.reason, "added_by": e.added_by, "added_on": e.added_on,
            "matches": [{"id": t.id, "price": t.price,
                         "stock": float(t.stock_available / t.stock_factor)} for t in hits],
        })  # fmt: skip
    info = exclusions.sync_info(s)
    cfg = st.settings.sheets
    return {
        "items": items,
        "read_at": info.get("read_at"),
        "problems": info.get("problems") or [],
        "sheet_link": f"https://docs.google.com/spreadsheets/d/{cfg.exclusions_id}/edit",
        "tab": cfg.exclusions_tab,
    }


@router.get("/exclusions")
def list_exclusions(s: Session = Depends(db), st: AppState = Depends(state),
                    _u: User = Depends(current_user)):  # fmt: skip
    return _listing(s, st)


@router.post("/exclusions/sync")
def sync(s: Session = Depends(db), st: AppState = Depends(state), _u: User = Depends(current_user)):
    try:
        exclusions.sync(s, _sheet(st), datetime.now(UTC))
    except SheetError as exc:
        raise HTTPException(502, str(exc)) from exc
    _recheck_open(s, st)
    s.commit()
    return _listing(s, st)


class AddIn(BaseModel):
    target_id: int
    reason: str = ""


@router.post("/exclusions")
def add(body: AddIn, s: Session = Depends(db), st: AppState = Depends(state),
        u: User = Depends(current_user)):  # fmt: skip
    t = st.catalogs.targets().get(body.target_id)
    if t is None:
        raise HTTPException(404, "Không có sản phẩm này trong danh mục vanlieu165.")
    try:
        exclusions.add(
            s, _sheet(st), name=t.name, unit=t.unit, sku=st.catalogs.sku(t.id),
            reason=body.reason, by=u.username, now=datetime.now(UTC),
        )  # fmt: skip
    except exclusions.ExclusionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except SheetError as exc:
        raise HTTPException(502, str(exc)) from exc
    _recheck_open(s, st)
    s.commit()
    return _listing(s, st)


@router.delete("/exclusions/{item_id}")
def remove(item_id: int, s: Session = Depends(db), st: AppState = Depends(state),
           _u: User = Depends(current_user)):  # fmt: skip
    e = s.get(ExcludedProduct, item_id)
    if e is None:
        raise HTTPException(404, "Không tìm thấy dòng này (danh sách vừa được đọc lại?).")
    try:
        exclusions.remove(s, _sheet(st), e.key, datetime.now(UTC))
    except exclusions.ExclusionError as exc:
        s.commit()
        raise HTTPException(409, str(exc)) from exc
    except SheetError as exc:
        raise HTTPException(502, str(exc)) from exc
    _recheck_open(s, st)
    s.commit()
    return _listing(s, st)
