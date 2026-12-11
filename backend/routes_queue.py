"""Main screen (statement lines of a day), detail screen, jobs, catalog search."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from sapo_tool import repo, review
from sapo_tool.db import (
    FetchState,
    NameMapping,
    QueueOrderRow,
    SourceOrderRow,
    StatementLineRow,
    User,
)
from sapo_tool.models import REASON_LABELS, QueueStatus, Reason
from sapo_tool.sheets import sheet_id_from_link
from sapo_tool.timeutil import vn_day_bounds

from .state import AppState

router = APIRouter(prefix="/api")


# --- dependencies ------------------------------------------------------------


def state(request: Request) -> AppState:
    return request.app.state.s


def db(st: AppState = Depends(state)) -> Iterator[Session]:
    with st.Session() as s:
        yield s


def current_user(request: Request, st: AppState = Depends(state)) -> User:
    name = request.session.get("user")
    if name:
        with st.Session() as s:
            u = s.get(User, name)
            if u is not None and u.active:
                return u
    raise HTTPException(401, "Cần đăng nhập.")


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _reasons(codes: list[str] | None) -> list[dict]:
    out = []
    for c in codes or []:
        try:
            out.append({"code": c, "label": REASON_LABELS[Reason(c)]})
        except ValueError:
            out.append({"code": c, "label": c})
    return out


# --- main screen ---------------------------------------------------------------


@router.get("/day")
def get_day(
    day: date = Query(alias="date"),
    s: Session = Depends(db),
    st: AppState = Depends(state),
    _u: User = Depends(current_user),
):
    fs = s.get(FetchState, day)
    rows = s.execute(
        select(StatementLineRow, QueueOrderRow)
        .outerjoin(QueueOrderRow, QueueOrderRow.statement_key == StatementLineRow.key)
        .where(StatementLineRow.day == day)
        .order_by(StatementLineRow.time_utc.desc(), StatementLineRow.key)
    ).all()
    out = []
    counts: dict[str, dict] = {}
    store = st.settings.stores.target
    names = {m.id: m.name for m in store.methods()}
    for line, q in rows:
        kind = line.kind or "transfer"
        pay_id = review.payment_method_id(q, kind, store) if q else store.default_method_id(kind)
        status = q.status if q else "new"
        c = counts.setdefault(status, {"count": 0, "amount": 0})
        c["count"] += 1
        c["amount"] += line.amount
        missing = bool(
            fs and fs.last_read_at and line.last_seen_at < fs.last_read_at - timedelta(seconds=1)
        )
        out.append({
            "key": line.key, "queue_id": q.id if q else None,
            "time_utc": _iso(line.time_utc), "amount": line.amount,
            "description": line.description, "sheet_status": line.status_in_sheet or "",
            "source_order_id": q.source_order_id if q else None,
            "source_order_code": q.source_order_code if q else None,
            "total": q.total if q else None, "status": status,
            "reasons": _reasons(q.reasons if q else []),
            "note": q.note if q else None, "edited": bool(q and q.overrides),
            "approved_by": q.approved_by if q else None,
            "vanlieu_order_code": q.vanlieu_order_code if q else None,
            "error": q.error if q else None,
            "missing_from_sheet": missing,
            "kind": kind, "payment_method_id": pay_id, "payment_method_name": names.get(pay_id),
            "manual": bool(q and (q.overrides or {}).get("manual") is not None),
        })  # fmt: skip
    sheet_id = fs.sheet_id if fs else None
    return {
        "date": day.isoformat(),
        "sheet_link": f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit" if sheet_id else None,
        "fetched_until": _iso(fs.fetched_until_utc) if fs else None,
        "last_read_at": _iso(fs.last_read_at) if fs else None,
        "catalog_fetched_at": _iso(st.catalogs.fetched_at("target")),
        "rows": out,
        "counts": counts,
    }


class FetchIn(BaseModel):
    date: date
    sheet_link: str | None = None
    mode: Literal["all", "sheet", "orders"] = "all"


@router.post("/fetch")
def fetch(
    body: FetchIn,
    s: Session = Depends(db),
    st: AppState = Depends(state),
    u: User = Depends(current_user),
):
    from sapo_tool.tool1_prepare import MODE_LABELS

    link = (body.sheet_link or "").strip() or None
    if body.mode == "orders":
        link = None
        if repo.get_last_read_at(s, body.date) is None:
            raise HTTPException(400, "Chưa có sao kê ngày này. Bấm \"Cập nhật sao kê\" trước.")
    elif link:
        try:
            sheet_id_from_link(link)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc
    elif repo.get_sheet_id(s, body.date) is None:
        raise HTTPException(400, "Dán link sheet sao kê của ngày này trước khi tải.")

    def run():
        summary = st.prepare(body.date, link, mode=body.mode)
        return summary.format_vi(), summary.to_dict()

    label = f"{MODE_LABELS[body.mode]} ngày {body.date:%d-%m-%Y}"
    return st.jobs.start("fetch", label, u.username, run)


@router.get("/job")
def job(st: AppState = Depends(state), _u: User = Depends(current_user)):
    return st.jobs.status()


class CreateIn(BaseModel):
    statement_keys: list[str]
    dry_run: bool = False


@router.post("/create")
def create(
    body: CreateIn,
    s: Session = Depends(db),
    st: AppState = Depends(state),
    u: User = Depends(current_user),
):
    """Tool 2 for the selected lines, in the background (one job at a time)."""
    from sapo_tool.tool2_create import CREATABLE

    keys = list(dict.fromkeys(body.statement_keys))
    if not keys:
        raise HTTPException(400, "Chưa chọn dòng nào.")
    ok = set(s.scalars(select(QueueOrderRow.statement_key).where(
        QueueOrderRow.statement_key.in_(keys), QueueOrderRow.status.in_(CREATABLE))))  # fmt: skip
    if not ok:
        raise HTTPException(400, "Không có dòng nào tạo được (chỉ dòng Sẵn sàng, Đã duyệt, Lỗi).")
    label = f"{'Chạy thử tạo' if body.dry_run else 'Tạo'} {len(keys)} đơn"

    def run():
        summary = st.create(keys, u.username, body.dry_run)
        return summary.format_vi(), summary.to_dict()

    return st.jobs.start("create", label, u.username, run)


# --- detail screen ---------------------------------------------------------------


def _row(s: Session, queue_id: int) -> QueueOrderRow:
    row = s.get(QueueOrderRow, queue_id)
    if row is None:
        raise HTTPException(404, "Không tìm thấy dòng này (có thể đã bị dọn).")
    return row


def _candidates(
    s: Session, st: AppState, row: QueueOrderRow, amount: int, day: date, kind: str = "transfer"
) -> list:
    """Linker candidates, plus any order that day whose transfer part (cash part for a
    cash line, decisions #28) equals the amount."""
    m = st.settings.matching
    start, end = vn_day_bounds(day)
    paid = (
        SourceOrderRow.total - SourceOrderRow.transfer_amount
        if kind == "cash"
        else SourceOrderRow.transfer_amount
    )
    same_amount = s.scalars(
        select(SourceOrderRow.id).where(
            paid == amount,
            SourceOrderRow.status != "cancelled",
            SourceOrderRow.created_on_utc >= start - timedelta(minutes=m.window_before_minutes),
            SourceOrderRow.created_on_utc <= end + timedelta(minutes=m.window_after_minutes),
        )
    ).all()
    ids = list(dict.fromkeys([*(row.candidate_ids or []), *same_amount]))
    if row.source_order_id and row.source_order_id not in ids:
        ids.insert(0, row.source_order_id)
    users = {
        q.source_order_id: q
        for q in s.scalars(
            select(QueueOrderRow).where(
                QueueOrderRow.source_order_id.in_(ids), QueueOrderRow.id != row.id
            )
        )
    }
    locked = {st_.value for st_ in (QueueStatus.APPROVED, QueueStatus.CREATING,
                                     QueueStatus.CREATED, QueueStatus.ERROR,
                                     QueueStatus.SKIPPED)}  # fmt: skip
    out = []
    for oid in ids:
        o = repo.get_source_order(s, oid)
        if o is None:
            continue
        other = users.get(oid)
        out.append({
            "id": o.id, "code": o.code, "created_on_utc": _iso(o.created_on_utc),
            "transfer_amount": o.transfer_amount, "total": o.total, "lines": len(o.lines),
            "preview": [li.variant_name or li.product_name for li in o.lines[:3]],
            "return_status": o.return_status,
            "linker_candidate": oid in (row.candidate_ids or []),
            "used_by": None if other is None else {
                "queue_id": other.id, "status": other.status,
                "locked": other.status in locked,
            },
        })  # fmt: skip
    return out


def _rule_names() -> dict[str, str]:
    from sapo_tool.autofill import RulesError, load_rules

    try:
        return {r.id: r.name for r in load_rules()}
    except RulesError:
        return {}


def detail(s: Session, st: AppState, row: QueueOrderRow) -> dict:
    line = s.get(StatementLineRow, row.statement_key)
    targets = st.catalogs.targets()
    ov = row.overrides or {}
    same = ov.get("source_order_id") == row.source_order_id and row.source_order_id is not None
    tmap = ov.get("targets") or {} if same else {}
    pmap = ov.get("prices") or {} if same else {}
    maps = {
        m.source_variant_id: m
        for m in s.scalars(
            select(NameMapping).where(
                NameMapping.source_variant_id.in_([li.source_variant_id for li in row.lines])
            )
        )
    }
    manual_items = ov.get("manual")
    extra = (ov.get("extra") or []) if same else []
    order = repo.get_source_order(s, row.source_order_id) if row.source_order_id else None
    first_extra = len(order.lines) if order else 0
    dropped = sorted(int(p) for p in (ov.get("dropped") or ())) if same and order else []
    rule_names = _rule_names()
    lines = []
    for li in row.lines:
        t = targets.get(li.target_variant_id) if li.target_variant_id else None
        m = maps.get(li.source_variant_id)
        if manual_items is not None:
            kind, idx = "manual", li.position
            item = manual_items[idx] if idx < len(manual_items) else {}
        elif li.position >= first_extra and li.position - first_extra < len(extra):
            kind, idx = "extra", li.position - first_extra
            item = extra[idx]
        else:
            kind, idx, item = "source", None, {}
        lines.append({
            "position": li.position, "source_variant_id": li.source_variant_id,
            "source_name": li.source_name, "unit": li.unit, "quantity": str(li.quantity),
            "source_price": li.source_price,
            "target_variant_id": li.target_variant_id, "target_name": li.target_name,
            "target_unit": t.unit if t else None,
            "stock": float(t.stock_available / t.stock_factor) if t else None,
            "retail_price": t.price if t else None,
            "price": li.price, "line_amount": li.line_amount,
            "issues": _reasons(li.issues),
            "target_edited": str(li.position) in tmap, "price_edited": str(li.position) in pmap,
            "mapping_status": m.status if m else None,
            "kind": kind, "item_index": idx,
            "rule": rule_names.get(item.get("rule"), item.get("rule")) if item.get("rule") else None,
        })  # fmt: skip
    editable = row.status in review.EDITABLE
    kind = (line.kind if line else None) or "transfer"
    store = st.settings.stores.target
    pay_id = review.payment_method_id(row, kind, store)
    pay = store.method(pay_id) if pay_id is not None else None
    return {
        "id": row.id, "key": row.statement_key,
        "statement": {
            "time_utc": _iso(line.time_utc) if line else None,
            "amount": line.amount if line else 0,
            "description": line.description if line else "",
            "sheet_status": (line.status_in_sheet or "") if line else "",
            "day": line.day.isoformat() if line else None,
            "kind": kind,
        },
        "payment_method_id": pay_id, "payment_method_name": pay.name if pay else None,
        "payment_edited": "payment_method_id" in ov,
        "manual": ov.get("manual") is not None,
        "manual_items": ov.get("manual"),
        "extra_items": extra,
        "dropped": [
            {"position": p, "name": order.lines[p].variant_name or order.lines[p].product_name,
             "unit": order.lines[p].unit, "quantity": str(order.lines[p].quantity),
             "source_price": order.lines[p].price}
            for p in dropped if p < len(order.lines)
        ],
        "status": row.status, "reasons": _reasons(row.reasons), "note": row.note,
        "total": row.total, "diff": row.total - (line.amount if line else 0),
        "source_order_id": row.source_order_id, "source_order_code": row.source_order_code,
        "lines": lines,
        "candidates": _candidates(s, st, row, line.amount, line.day, kind) if line else [],
        "edited": bool(row.overrides), "edited_by": row.edited_by,
        "edited_at": _iso(row.edited_at),
        "approved_by": row.approved_by, "approved_at": _iso(row.approved_at),
        "vanlieu_order_code": row.vanlieu_order_code, "error": row.error,
        "created_by": row.created_by, "sheet_written": row.sheet_written,
        "can_edit": editable,
        "can_approve": editable and row.status == QueueStatus.READY.value,
    }  # fmt: skip


@router.get("/queue/{queue_id}")
def get_queue(
    queue_id: int,
    s: Session = Depends(db),
    st: AppState = Depends(state),
    _u: User = Depends(current_user),
):
    return detail(s, st, _row(s, queue_id))


class SourceIn(BaseModel):
    source_order_id: int


class LineIn(BaseModel):
    """Send target_variant_id and/or price; null = back to the default."""

    target_variant_id: int | None = None
    price: int | None = None


class SkipIn(BaseModel):
    note: str = ""


class PaymentIn(BaseModel):
    payment_method_id: int | None = None  # null = default of the line's tab


class ManualItem(BaseModel):
    target_id: int
    quantity: str
    price: int | None = None  # null = vanlieu165 retail price
    rule: str | None = None  # auto-fill rule that added it (#31), kept when editing


class ExtraIn(BaseModel):
    items: list[ManualItem]


class DroppedIn(BaseModel):
    positions: list[int]


class ManualIn(BaseModel):
    items: list[ManualItem] | None = None  # null = stop typing items in


@router.get("/payment-methods")
def payment_methods(st: AppState = Depends(state), _u: User = Depends(current_user)):
    store = st.settings.stores.target
    return {
        "methods": [{"id": m.id, "name": m.name} for m in store.methods()],
        "defaults": {"transfer": store.default_method_id("transfer"),
                     "cash": store.default_method_id("cash")},
    }  # fmt: skip


Action = Literal["approve", "unapprove", "reset", "unskip"]


def _done(s: Session, st: AppState, row: QueueOrderRow) -> dict:
    s.commit()
    return detail(s, st, row)


@router.post("/queue/{queue_id}/source")
def set_source(queue_id: int, body: SourceIn, s: Session = Depends(db),
               st: AppState = Depends(state), u: User = Depends(current_user)):  # fmt: skip
    row = _row(s, queue_id)
    review.set_source(s, row, body.source_order_id, u.username, st.catalogs.targets())
    return _done(s, st, row)


@router.patch("/queue/{queue_id}/lines/{position}")
def set_line(queue_id: int, position: int, body: LineIn, s: Session = Depends(db),
             st: AppState = Depends(state), u: User = Depends(current_user)):  # fmt: skip
    row = _row(s, queue_id)
    sent = body.model_fields_set
    review.set_line(
        s, row, position, u.username, st.catalogs.targets(),
        target_id=body.target_variant_id if "target_variant_id" in sent else review.UNSET,
        price=body.price if "price" in sent else review.UNSET,
    )  # fmt: skip
    return _done(s, st, row)


@router.patch("/queue/{queue_id}/payment")
def set_payment(queue_id: int, body: PaymentIn, s: Session = Depends(db),
                st: AppState = Depends(state), u: User = Depends(current_user)):  # fmt: skip
    row = _row(s, queue_id)
    review.set_payment(s, row, body.payment_method_id, u.username, st.settings.stores.target)
    return _done(s, st, row)


@router.put("/queue/{queue_id}/manual")
def set_manual(queue_id: int, body: ManualIn, s: Session = Depends(db),
               st: AppState = Depends(state), u: User = Depends(current_user)):  # fmt: skip
    row = _row(s, queue_id)
    items = None if body.items is None else [i.model_dump() for i in body.items]
    review.set_manual(s, row, items, u.username, st.catalogs.targets())
    return _done(s, st, row)


@router.put("/queue/{queue_id}/extra")
def set_extra(queue_id: int, body: ExtraIn, s: Session = Depends(db),
              st: AppState = Depends(state), u: User = Depends(current_user)):  # fmt: skip
    row = _row(s, queue_id)
    review.set_extra(s, row, [i.model_dump() for i in body.items], u.username, st.catalogs.targets())
    return _done(s, st, row)


@router.put("/queue/{queue_id}/dropped")
def set_dropped(queue_id: int, body: DroppedIn, s: Session = Depends(db),
                st: AppState = Depends(state), u: User = Depends(current_user)):  # fmt: skip
    row = _row(s, queue_id)
    review.set_dropped(s, row, body.positions, u.username, st.catalogs.targets())
    return _done(s, st, row)


@router.post("/queue/{queue_id}/autofill")
def autofill(queue_id: int, s: Session = Depends(db),
             st: AppState = Depends(state), u: User = Depends(current_user)):  # fmt: skip
    """Fill the missing amount by the rules of config/autofill_rules.yaml (#31)."""
    from sapo_tool.autofill import RulesError, load_rules

    try:
        rules = load_rules(st.rules_path)
    except RulesError as exc:
        raise HTTPException(500, str(exc)) from exc
    row = _row(s, queue_id)
    _, msg = review.autofill(s, row, u.username, st.catalogs.targets(), rules)
    out = _done(s, st, row)
    out["autofill_message"] = msg
    return out


@router.post("/queue/{queue_id}/skip")
def skip(queue_id: int, body: SkipIn, s: Session = Depends(db),
         st: AppState = Depends(state), u: User = Depends(current_user)):  # fmt: skip
    row = _row(s, queue_id)
    review.skip(s, row, u.username, body.note)
    return _done(s, st, row)


@router.post("/queue/{queue_id}/{action}")
def act(queue_id: int, action: Action, s: Session = Depends(db),
        st: AppState = Depends(state), u: User = Depends(current_user)):  # fmt: skip
    row = _row(s, queue_id)
    fn = {"approve": review.approve, "unapprove": review.unapprove,
          "reset": review.reset, "unskip": review.unskip}[action]  # fmt: skip
    fn(s, row, u.username, st.catalogs.targets())
    return _done(s, st, row)


# --- catalogs ----------------------------------------------------------------------


def _product(p) -> dict:
    return {"id": p.id, "name": p.name, "unit": p.unit, "price": p.price, "stock": p.stock}


@router.get("/catalog/status")
def catalog_status(st: AppState = Depends(state), _u: User = Depends(current_user)):
    src = st.catalogs.source_index()
    return {
        "target_fetched_at": _iso(st.catalogs.fetched_at("target")),
        "source_fetched_at": _iso(st.catalogs.fetched_at("source")),
        "source_count": len(src) if src else 0,
    }


@router.get("/catalog/target")
def search_target(q: str = "", limit: int = 30, st: AppState = Depends(state),
                  _u: User = Depends(current_user)):  # fmt: skip
    return [_product(p) for p in st.catalogs.target_index().search(q, min(limit, 100))]


class RefreshIn(BaseModel):
    store: Literal["source", "target"]


@router.post("/catalog/refresh")
def refresh(body: RefreshIn, st: AppState = Depends(state), u: User = Depends(current_user)):
    name = (st.settings.stores.source if body.store == "source" else st.settings.stores.target).name

    def run():
        n = st.refresh_catalog(body.store)
        return f"Đã tải danh mục {name}: {n:,} sản phẩm.".replace(",", "."), {"count": n}

    return st.jobs.start("catalog", f"Tải danh mục {name}", u.username, run)
