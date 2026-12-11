"""Mapping screen (decisions #22): bachoavanlieu items ↔ vanlieu165 products."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from sapo_tool import repo, review
from sapo_tool.db import MappingHistory, NameMapping, SourceOrderRow, User
from sapo_tool.mapping import SourceItem, normalize, source_items

from .routes_queue import _iso, _product, current_user, db, state
from .state import AppState, CatalogMissing

router = APIRouter(prefix="/api")

DONE = {"rule", "auto", "confirmed", "no_match"}
STATUS_LABELS = {
    "rule": "Quy tắc tự nhận",
    "auto": "Claude",
    "confirmed": "Sale xác nhận",
    "no_match": "Không có bên 165",
    "hold": "Chưa ghép",
    "rejected": "Chưa ghép",
}


def _mapping(m: NameMapping | None, targets: dict | None = None) -> dict | None:
    if m is None:
        return None
    ids = list(m.target_ids or ([m.target_variant_id] if m.target_variant_id else []))
    names = [targets[i].name if targets and i in targets else None for i in ids]
    if names and names[0] is None:
        names[0] = m.target_name
    return {
        "status": m.status, "label": STATUS_LABELS.get(m.status, m.status),
        "target_variant_id": m.target_variant_id or None, "target_name": m.target_name,
        "target_ids": ids, "target_names": [n or f"#{i}" for i, n in zip(ids, names)],
        "by": m.by, "at": _iso(m.at), "done": m.status in DONE,
    }  # fmt: skip


def _targets_or_empty(st: AppState) -> dict:
    try:
        return st.catalogs.targets()
    except CatalogMissing:
        return {}


def _items(s: Session) -> list[SourceItem]:
    orders = [repo._order_from_row(r) for r in s.scalars(select(SourceOrderRow))]
    return source_items(orders)


@router.get("/mapping/items")
def items(
    filter: Literal["todo", "done", "all"] = "todo",
    q: str = "",
    offset: int = 0,
    limit: int = 50,
    s: Session = Depends(db),
    st: AppState = Depends(state),
    _u: User = Depends(current_user),
):
    """Items of transfer orders kept in the DB (last days), most frequent first; with a
    query, also matching products of the whole bachoavanlieu catalog if downloaded."""
    maps = {m.source_variant_id: m for m in s.scalars(select(NameMapping))}
    all_items = _items(s)
    counts = {"todo": 0, "done": 0, "all": len(all_items)}
    for it in all_items:
        m = maps.get(it.variant_id)
        counts["done" if m and m.status in DONE else "todo"] += 1

    pool = all_items
    words = normalize(q).split()
    if words:
        pool = [it for it in all_items if all(w in normalize(it.name) for w in words)]
        idx = st.catalogs.source_index()
        if idx is not None:
            have = {it.variant_id for it in pool}
            pool += [SourceItem(p.id, p.name, p.unit, p.price, 0)
                     for p in idx.search(q, 50) if p.id not in have]  # fmt: skip

    def keep(it: SourceItem) -> bool:
        m = maps.get(it.variant_id)
        done = bool(m and m.status in DONE)
        return filter == "all" or (filter == "done") == done

    picked = [it for it in pool if keep(it)]
    targets = _targets_or_empty(st)
    return {
        "counts": counts,
        "total": len(picked),
        "mapped_total": sum(1 for m in maps.values() if m.status in DONE - {"no_match"}),
        "no_match_total": sum(1 for m in maps.values() if m.status == "no_match"),
        "items": [
            {
                "id": it.variant_id,
                "name": it.name,
                "unit": it.unit,
                "price": it.price,
                "orders": it.orders,
                "mapping": _mapping(maps.get(it.variant_id), targets),
            }
            for it in picked[offset : offset + min(limit, 200)]
        ],
    }


@router.get("/mapping/suggest")
def suggest(
    name: str,
    unit: str | None = None,
    price: int = 0,
    q: str = "",
    st: AppState = Depends(state),
    _u: User = Depends(current_user),
):
    """vanlieu165 products for one bachoavanlieu item: ranked suggestions, or a search."""
    targets = st.catalogs.targets()
    if q.strip():
        products = st.catalogs.target_index().search(q, 30)
        return [{**_product(p), "hint": None} for p in products]
    out = []
    for c in st.catalogs.matcher().candidates(SourceItem(0, name, unit, price, 0), k=12):
        t = targets[c.variant_id]
        out.append({
            "id": c.variant_id, "name": c.name, "unit": c.unit, "price": c.price,
            "stock": float(t.stock_available / t.stock_factor),
            "hint": {"unit_ok": c.unit_ok, "size_ok": c.size_ok, "price_ratio": c.price_ratio},
        })  # fmt: skip
    return out


class MappingIn(BaseModel):
    source_variant_id: int
    target_variant_id: int  # 0 = no such product at vanlieu165
    # Several vanlieu165 products for one item (decisions #32); target_variant_id first.
    target_variant_ids: list[int] | None = None
    source_name: str | None = None


@router.post("/mappings")
def save_mapping(
    body: MappingIn,
    s: Session = Depends(db),
    st: AppState = Depends(state),
    u: User = Depends(current_user),
):
    targets = st.catalogs.targets()
    ids = [i for i in dict.fromkeys(body.target_variant_ids or ()) if i]
    tid = body.target_variant_id or (ids[0] if ids else 0)
    if tid and tid not in ids:
        ids.insert(0, tid)
    missing = [i for i in ids if i not in targets]
    if missing:
        raise HTTPException(400, "Sản phẩm vanlieu165 không có trong danh mục (hoặc ngừng bán).")
    m = repo.set_mapping(
        s, body.source_variant_id, tid, "confirmed" if tid else "no_match", u.username,
        body.source_name, targets[tid].name if tid else None, ids,
    )  # fmt: skip
    s.flush()
    n = review.revalidate_with_item(s, body.source_variant_id, targets)
    s.commit()
    return {"mapping": _mapping(m, targets), "revalidated": n}


@router.delete("/mappings/{source_variant_id}")
def delete_mapping(
    source_variant_id: int,
    s: Session = Depends(db),
    st: AppState = Depends(state),
    u: User = Depends(current_user),
):
    if not repo.remove_mapping(s, source_variant_id, u.username):
        raise HTTPException(404, "Món này chưa được ghép.")
    s.flush()
    n = review.revalidate_with_item(s, source_variant_id, st.catalogs.targets())
    s.commit()
    return {"revalidated": n}


@router.get("/mappings/recent")
def recent(
    limit: int = 30,
    s: Session = Depends(db),
    st: AppState = Depends(state),
    _u: User = Depends(current_user),
):
    hist = s.scalars(
        select(MappingHistory).order_by(MappingHistory.id.desc()).limit(min(limit, 200))
    ).all()
    maps = {
        m.source_variant_id: m
        for m in s.scalars(
            select(NameMapping).where(
                NameMapping.source_variant_id.in_([h.source_variant_id for h in hist])
            )
        )
    }
    targets = _targets_or_empty(st)
    names = {it.variant_id: it.name for it in _items(s)}

    def tname(tid):
        if not tid:
            return None
        t = targets.get(tid)
        return t.name if t else f"#{tid}"

    out = []
    for h in hist:
        m = maps.get(h.source_variant_id)
        out.append({
            "id": h.id, "source_variant_id": h.source_variant_id,
            "source_name": (m.source_name if m else None) or names.get(h.source_variant_id)
            or f"#{h.source_variant_id}",
            "old": {"status": h.old_status, "target_name": tname(h.old_target_variant_id)},
            "new": {"status": h.new_status, "target_name": tname(h.new_target_variant_id)},
            "current": _mapping(m, targets), "by": h.by, "at": _iso(h.at),
        })  # fmt: skip
    return out
