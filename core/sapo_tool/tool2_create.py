"""Tool 2 – create POS orders on vanlieu165 for the statement lines the sale picked.

The only code that creates orders (decisions #7). For each line, in time order:
1. the line must still be on the sheet; column F "Đang tạo"/"Đã tạo" (done by a person)
   → `manual`, skipped;
2. judged again with fresh vanlieu165 prices/stock, minus what earlier orders of this run
   took: anything wrong → back to `needs_review`, not created;
3. a line tried before (crash, network error) is first looked up on vanlieu165 by the
   key in the order note, so it is never created twice (decisions #8);
4. with several machines (decisions #33) the line is claimed on the sheet first: column
   F "Đang tạo" + "Giữ chỗ: user@machine #token" in the claim column, a short wait, read
   back; another machine's token → `manual`, skipped. Then vanlieu165 is searched for an
   order with this key (made by another machine) before creating;
5. status `creating` is saved, column F → "Đang tạo", the order is sent once, then
   status `created` + order code, column F → "Đã tạo".

CLI:
  python -m sapo_tool.tool2_create --date 2026-12-10 --dry-run
  python -m sapo_tool.tool2_create --keys <key1>,<key2> [--dry-run] [--limit 1]
"""

from __future__ import annotations

import argparse
import secrets
import socket
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import repo, review
from .catalog import build_targets
from .config import Settings
from .db import QueueOrderRow, StatementLineRow
from .models import REASON_LABELS, QueueStatus, Reason, TargetVariant
from .money import format_vnd
from .order_builder import OrderLine, build_pos_order, has_key, note_for
from .sapo_client import BadResponse, SapoError, SessionExpired, UncertainResult
from .sheets import LiveStatement, SheetError
from .timeutil import format_vn, to_sapo_iso

CREATABLE = {
    QueueStatus.READY.value,
    QueueStatus.APPROVED.value,
    QueueStatus.ERROR.value,
    QueueStatus.CREATING.value,  # left over by a crash: looked up before retrying
}


class TargetApi(Protocol):
    def create_order(self, body: dict) -> dict: ...
    def find_by_key(self, statement_key: str, since: datetime) -> dict | None: ...
    def get_variant(self, variant_id: int) -> dict: ...


class SapoTargetApi:
    """vanlieu165 through the Sapo client."""

    def __init__(self, store, page_limit: int = 250, location_id: int | None = None):
        self.store = store
        self.page_limit = page_limit
        self.location_id = location_id

    def create_order(self, body: dict) -> dict:
        # The POS endpoint wants the branch in a header too:
        # "Truyền thiếu X-Sapo-LocationId trên header" (HTTP 500 otherwise).
        location = self.location_id or body["order"]["location_id"]
        data = self.store.post_json(
            "/admin/orders/pos.json", body, {"X-Sapo-LocationId": str(location)}
        )
        order = data.get("order")
        if not isinstance(order, dict) or "id" not in order or "code" not in order:
            raise UncertainResult("Sapo trả kết quả tạo đơn sai cấu trúc; kiểm tra trên Sapo.")
        return order

    def get_variant(self, variant_id: int) -> dict:
        """Full variant, as the POS screen sends it in each line."""
        v = self.store.get_json(f"/admin/variants/{variant_id}.json").get("variant")
        if not isinstance(v, dict) or v.get("id") != variant_id:
            raise BadResponse(f"Sapo trả thông tin sản phẩm {variant_id} sai cấu trúc.")
        return v

    def find_by_key(self, statement_key: str, since: datetime) -> dict | None:
        params = {
            "created_on_min": to_sapo_iso(since),
            "created_on_max": to_sapo_iso(datetime.now(UTC) + timedelta(minutes=5)),
        }
        for o in self.store.get_pages("/admin/orders.json", "orders", params, self.page_limit):
            if has_key(o.get("note"), statement_key) and o.get("status") != "cancelled":
                return o
        return None


class _LessStock(Mapping):
    """Catalog view where stock already used by this run's orders is taken off."""

    def __init__(self, targets: Mapping[int, TargetVariant], used: Mapping[int, Decimal]):
        self._t = targets
        self._used = used

    def __getitem__(self, vid: int) -> TargetVariant:
        t = self._t[vid]
        used = self._used.get(t.stock_key)
        return replace(t, stock_available=t.stock_available - used) if used else t

    def __iter__(self) -> Iterator[int]:
        return iter(self._t)

    def __len__(self) -> int:
        return len(self._t)


@dataclass
class Outcome:
    key: str
    queue_id: int
    time_utc: datetime | None
    amount: int
    result: str  # created | found | dry_run | needs_review | manual | error | skipped
    message: str = ""
    order_code: str | None = None


RESULT_LABELS = {
    "created": "Đã tạo",
    "found": "Đã có đơn từ lần trước",
    "dry_run": "Chạy thử (không tạo)",
    "needs_review": "Chuyển về Cần xem",
    "manual": "Đã có người làm tay (cột F)",
    "error": "Lỗi",
    "skipped": "Bỏ qua",
}


@dataclass
class CreateSummary:
    dry_run: bool
    outcomes: list[Outcome] = field(default_factory=list)
    stopped: str | None = None  # why the run stopped early (session expired, ...)
    # Full vanlieu165 variants read during the run: written back to the cached catalog
    fresh_variants: dict[int, dict] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    session_expired: bool = False  # stopped because the Sapo session ended

    def count(self, result: str) -> int:
        return sum(1 for o in self.outcomes if o.result == result)

    def to_dict(self) -> dict:
        return {
            "dry_run": self.dry_run,
            "stopped": self.stopped,
            "session_expired": self.session_expired,
            "warnings": self.warnings,
            "outcomes": [
                {"key": o.key, "queue_id": o.queue_id, "result": o.result, "message": o.message,
                 "order_code": o.order_code, "amount": o.amount}
                for o in self.outcomes
            ],
        }  # fmt: skip

    def format_vi(self) -> str:
        head = "CHẠY THỬ – không tạo đơn nào. " if self.dry_run else ""
        counts = [
            f"{RESULT_LABELS[r]}: {self.count(r)}" for r in RESULT_LABELS if self.count(r)
        ]
        out = [head + (" · ".join(counts) or "Không có dòng nào.")]
        if self.stopped:
            out.append(f"DỪNG GIỮA CHỪNG: {self.stopped}")
        out.extend(f"Lưu ý: {w}" for w in self.warnings)
        for o in self.outcomes:
            t = format_vn(o.time_utc)[-8:] if o.time_utc else "?"
            code = f" → {o.order_code}" if o.order_code else ""
            msg = f": {o.message}" if o.message else ""
            out.append(f"  {t} {format_vnd(o.amount)} đ – {RESULT_LABELS[o.result]}{code}{msg}")
        return "\n".join(out)


SheetFor = Callable[[date, str], LiveStatement]  # (day, "transfer" | "cash")
# (statement key, request body, error text): keeps what was sent when Sapo refuses
LogFailure = Callable[[str, dict, str], None]


def run_create(
    session: Session,
    settings: Settings,
    keys: list[str],
    api: TargetApi,
    sheet_for: SheetFor,
    targets: Mapping[int, TargetVariant],
    by: str,
    dry_run: bool = False,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    log_failure: LogFailure | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> CreateSummary:
    """Core of tool 2 against an open session. Commits after every order so a crash
    never loses an order that was created."""
    st = settings.sheets.statement
    sv = st.status_values
    manual_values = {sv["creating"], sv["created"]}
    col_f = st.columns.status
    col_claim = settings.tool2.claim_column.strip().upper()
    machine = socket.gethostname()
    summary = CreateSummary(dry_run=dry_run)
    used: dict[int, Decimal] = defaultdict(Decimal)
    # Cached catalog, overlaid with what is read fresh from vanlieu165 for each order.
    overlay: dict[int, TargetVariant] = dict(targets)
    fresh = summary.fresh_variants
    live_targets = _LessStock(overlay, used)
    sheets: dict[tuple[date, str], LiveStatement | SheetError] = {}
    store = settings.stores.target

    rows = session.execute(
        select(QueueOrderRow, StatementLineRow)
        .join(StatementLineRow, StatementLineRow.key == QueueOrderRow.statement_key)
        .where(QueueOrderRow.statement_key.in_(keys))
        .order_by(StatementLineRow.time_utc)
    ).all()
    found_keys = {q.statement_key for q, _ in rows}
    for k in keys:
        if k not in found_keys:
            summary.outcomes.append(Outcome(k, 0, None, 0, "skipped", "Không có trong hàng chờ."))

    for row, line in rows:
        out = Outcome(row.statement_key, row.id, line.time_utc, line.amount, "skipped")
        summary.outcomes.append(out)
        if summary.stopped:
            out.message = "Chưa làm vì lượt chạy đã dừng."
            continue
        if row.status not in CREATABLE:
            out.message = f"Trạng thái hiện tại không tạo được ({row.status})."
            continue

        # 1. The line on the live sheet.
        kind = line.kind or "transfer"
        if (line.day, kind) not in sheets:
            try:
                sheets[line.day, kind] = sheet_for(line.day, kind)
            except SheetError as exc:
                sheets[line.day, kind] = exc
        sheet = sheets[line.day, kind]
        try:
            if isinstance(sheet, SheetError):
                raise sheet
            live = sheet.find(row.statement_key)
        except SheetError as exc:
            out.result, out.message = "error", f"Không đọc được sheet sao kê: {exc}"
            continue
        if live is None:
            out.result, out.message = "error", "Dòng không còn trên sheet sao kê (bị xóa/sửa)."
            continue
        if live.sheet_status in manual_values:
            row.status = QueueStatus.MANUAL.value
            session.commit()
            out.result, out.message = "manual", f"Cột F đang là \"{live.sheet_status}\"."
            continue

        # 2. A line tried before: maybe the order exists already.
        if row.attempted_at is not None:
            try:
                existing = api.find_by_key(row.statement_key, row.attempted_at - timedelta(minutes=10))
            except SessionExpired as exc:
                summary.stopped = str(exc)
                summary.session_expired = True
                out.result, out.message = "error", str(exc)
                continue
            except SapoError as exc:
                out.result, out.message = "error", f"Không kiểm tra được đơn cũ: {exc}"
                continue
            if existing is not None:
                if not dry_run:
                    _mark_created(row, existing, by, line.amount)
                    session.commit()
                    _write_sheet(row, sheet, _done_cells(settings, existing["code"]))
                    session.commit()
                out.result, out.order_code = "found", existing.get("code")
                out.message = "Lần trước đã tạo được đơn này; không tạo lại."
                continue

        # 3. Read this order's items (and their packsize roots, which hold the stock)
        #    fresh from vanlieu165, then judge again with those prices and stock (#29).
        first, _order = review.draft_for(session, row, live_targets)
        ids = {dl.target.id for dl in first.lines if dl.target is not None}
        ids |= {overlay[i].stock_key for i in ids if i in overlay}
        try:
            for vid in sorted(ids - fresh.keys()):
                fresh[vid] = api.get_variant(vid)
        except SessionExpired as exc:
            summary.stopped = str(exc)
            summary.session_expired = True
            out.result, out.message = "error", str(exc)
            continue
        except SapoError as exc:
            out.result, out.message = "error", f"Không lấy được giá/tồn sản phẩm: {exc}"
            continue
        rebuilt = build_targets(fresh.values(), store.price_list_id, store.location_id)
        for vid in fresh:
            if vid in rebuilt:
                overlay[vid] = rebuilt[vid]
            else:
                overlay.pop(vid, None)  # stopped selling since the catalog was saved

        draft, _order = review.draft_for(session, row, live_targets)
        if draft.status != QueueStatus.READY:
            labels = "; ".join(REASON_LABELS[r] for r in draft.reasons)
            detail = _stock_detail(draft)
            message = labels + (f" ({detail})" if detail else "")
            if not dry_run:
                row.status = QueueStatus.NEEDS_REVIEW.value
                row.approved_by = row.approved_at = None
                repo.save_draft(session, draft, row.source_order_code)
                row.error = f"Lúc tạo đơn: {message}"
                session.commit()
            out.result, out.message = "needs_review", message
            continue

        pay_id = review.payment_method_id(row, kind, store)
        method = store.method(pay_id) if pay_id is not None else None
        if method is None:
            out.result = "error"
            out.message = "Chưa cấu hình phương thức thanh toán cho dòng này (settings.yaml)."
            continue
        body = build_pos_order(
            [OrderLine(fresh[dl.target.id], dl.quantity, dl.price) for dl in draft.lines],
            draft.total,
            note_for(row.statement_key, row.source_order_code, line.amount, kind),
            store,
            settings.tool2.send_variant,
            (method.id, method.name),
        )
        if dry_run:
            out.result = "dry_run"
            out.message = f"{len(draft.lines)} món, tổng {format_vnd(draft.total)} đ, {method.name}"
            _take_stock(used, draft)
            continue

        # 4. Several machines: claim the line, then look for an order another one made.
        if col_claim:
            claim = f"Giữ chỗ: {by}@{machine} #{secrets.token_hex(3)}"
            try:
                sheet.write(row.statement_key, {col_f: sv["creating"], col_claim: claim})
                sleep(settings.tool2.claim_wait_seconds)
                got = sheet.read(row.statement_key, [col_claim])[col_claim]
            except SheetError as exc:
                out.result = "error"
                out.message = f"Không giữ chỗ được trên sheet sao kê, chưa tạo: {exc}"
                continue
            if got != claim:
                row.status = QueueStatus.MANUAL.value
                session.commit()
                out.result = "manual"
                out.message = f"Máy khác đang tạo dòng này ({got or 'cột F đã đổi'})."
                continue
            try:
                existing = api.find_by_key(row.statement_key, line.time_utc - timedelta(minutes=10))
            except SessionExpired as exc:
                _try_write(sheet, row.statement_key, _not_created_cells(settings))
                summary.stopped = str(exc)
                summary.session_expired = True
                out.result, out.message = "error", str(exc)
                continue
            except SapoError as exc:
                _try_write(sheet, row.statement_key, _not_created_cells(settings))
                out.result, out.message = "error", f"Không kiểm tra được đơn đã có: {exc}"
                continue
            if existing is not None:
                _mark_created(row, existing, by, line.amount)
                session.commit()
                _write_sheet(row, sheet, _done_cells(settings, existing["code"]))
                session.commit()
                out.result, out.order_code = "found", existing.get("code")
                out.message = "Đơn này đã được tạo (máy khác); không tạo lại."
                continue

        # 5. Create.
        previous_status = row.status
        row.status = QueueStatus.CREATING.value
        row.attempted_at = now()
        row.error = None
        session.commit()
        sheet_warning = None
        if not col_claim:  # with a claim, column F is "Đang tạo" already
            sheet_warning = _try_write(sheet, row.statement_key, {col_f: sv["creating"]})
        try:
            order = api.create_order(body)
        except SessionExpired as exc:
            # Rejected before anything was created.
            row.status, row.attempted_at = previous_status, None
            session.commit()
            _try_write(sheet, row.statement_key, _not_created_cells(settings))
            summary.stopped = str(exc)
            summary.session_expired = True
            out.result, out.message = "error", str(exc)
            continue
        except BadResponse as exc:
            if log_failure:
                log_failure(row.statement_key, body, str(exc))
            row.status, row.attempted_at, row.error = QueueStatus.ERROR.value, None, str(exc)
            session.commit()
            _try_write(sheet, row.statement_key, _not_created_cells(settings))
            out.result, out.message = "error", str(exc)
            continue
        except SapoError as exc:  # UncertainResult and others: maybe created
            if log_failure:
                log_failure(row.statement_key, body, str(exc))
            row.status = QueueStatus.ERROR.value
            row.error = f"{exc} Bấm tạo lại: tool sẽ tìm đơn theo mã trước khi tạo."
            session.commit()
            summary.stopped = f"Không rõ kết quả tạo đơn: {exc}"
            out.result, out.message = "error", row.error
            continue

        _mark_created(row, order, by, line.amount)
        session.commit()
        _take_stock(used, draft)
        _write_sheet(row, sheet, _done_cells(settings, order["code"]))
        session.commit()
        out.result, out.order_code = "created", order["code"]
        out.message = "; ".join(m for m in (row.error, sheet_warning) if m)
    return summary


def _mark_created(row: QueueOrderRow, order: dict, by: str, amount: int) -> None:
    row.status = QueueStatus.CREATED.value
    row.vanlieu_order_id = order.get("id")
    row.vanlieu_order_code = order.get("code")
    row.created_by = by
    total = order.get("total")
    row.error = None
    if total is not None and round(float(total)) != amount:
        row.error = (
            f"Đơn đã tạo nhưng tổng trên Sapo {format_vnd(round(float(total)))} đ khác số tiền "
            f"sao kê {format_vnd(amount)} đ – kiểm tra đơn {order.get('code')}."
        )


def _qty(q: Decimal) -> str:
    q = q.quantize(Decimal("0.001")).normalize()
    return f"{q:f}".replace(".", ",")


def _stock_detail(draft) -> str:
    """'Mì Hảo Hảo: cần 3, còn 1' for each item short of stock."""
    parts = []
    for dl in draft.lines:
        if Reason.OUT_OF_STOCK in dl.issues and dl.target is not None:
            left = max(dl.target.stock_available, Decimal(0)) / dl.target.stock_factor
            parts.append(f"{dl.target.name}: cần {_qty(dl.quantity)}, còn {_qty(left)}")
    return "; ".join(parts)


def _take_stock(used: dict[int, Decimal], draft) -> None:
    for dl in draft.lines:
        used[dl.target.stock_key] += dl.quantity * dl.target.stock_factor


def _done_cells(settings: Settings, code: str) -> dict[str, str]:
    """Column F "Đã tạo"; the order code in G if enabled; the claim cleared."""
    st = settings.sheets.statement
    cells = {st.columns.status: st.status_values["created"]}
    claim = settings.tool2.claim_column.strip().upper()
    if claim:
        cells[claim] = ""
    if settings.tool2.write_order_code:
        cells[st.columns.target_code] = code
    return cells


def _not_created_cells(settings: Settings) -> dict[str, str]:
    st = settings.sheets.statement
    cells = {st.columns.status: st.status_values["not_created"]}
    claim = settings.tool2.claim_column.strip().upper()
    if claim:
        cells[claim] = ""
    return cells


def _try_write(sheet: LiveStatement, key: str, cells: dict[str, str]) -> str | None:
    try:
        sheet.write(key, cells)
        return None
    except SheetError as exc:
        return f"Chưa ghi được cột F: {exc}"


def _write_sheet(row: QueueOrderRow, sheet: LiveStatement, cells: dict[str, str]) -> None:
    warning = _try_write(sheet, row.statement_key, cells)
    row.sheet_written = warning is None
    if warning:
        row.error = "; ".join(m for m in (row.error, warning) if m)


def create(keys: list[str], by: str, dry_run: bool = False) -> CreateSummary:
    """Full run with real Sapo + Google Sheets. Used by the backend and the CLI."""
    from .catalog import (
        catalog_path,
        ensure_catalog,
        fetch_variants,
        save_catalog,
        strip_variant,
    )
    from .config import PROJECT_ROOT, load_settings
    from .db import Run, make_engine, make_session_factory
    from .env import load_env
    from .sapo_client import SapoBrowser
    from .sheets import open_live_statement

    settings = load_settings()
    env = load_env()
    tgt = settings.stores.target
    st = settings.sheets.statement
    Session = make_session_factory(make_engine(env.db_path))
    started = datetime.now(UTC)
    # Re-read the exclusions: a product added to the sheet since tool 1 ran must not go
    # into an order (decisions #3, #30). Unreadable sheet: last copy, with a warning.
    from .exclusions import refresh as refresh_exclusions

    warning = refresh_exclusions(Session, settings, env.google_service_account_file, started)

    with Session() as session:
        def sheet_for(day: date, kind: str) -> LiveStatement:
            sheet_id = repo.get_sheet_id(session, day)
            if not sheet_id:
                raise SheetError(f"chưa có link sheet của ngày {day:%d-%m-%Y}")
            return open_live_statement(
                sheet_id, st.tab_gid, day, st.columns, env.google_service_account_file,
                st.cash_tab_title if kind == "cash" else None,
            )  # fmt: skip

        with SapoBrowser(settings, env.chrome_profile_dir) as browser:
            store = browser.store("target")
            # The saved catalog is enough to find each order's items: their price and
            # stock are read fresh per order (#29). Downloaded only if missing.
            path = catalog_path(PROJECT_ROOT / "data", tgt.name)
            fetched_at, raw, _ = ensure_catalog(
                path, lambda: fetch_variants(store, settings.sapo.page_limit), started,
                max_age_minutes=10**9,
            )  # fmt: skip
            targets = build_targets(raw, tgt.price_list_id, tgt.location_id)
            log_dir = PROJECT_ROOT / "data" / "logs"

            def log_failure(key: str, body: dict, error: str) -> None:
                import json

                log_dir.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
                (log_dir / f"tool2-{stamp}-{key}.json").write_text(
                    json.dumps({"error": error, "request": body}, ensure_ascii=False, indent=1),
                    encoding="utf-8",
                )

            summary = run_create(
                session, settings, keys,
                SapoTargetApi(store, settings.sapo.page_limit, tgt.location_id),
                sheet_for, targets, by, dry_run, log_failure=log_failure,
            )  # fmt: skip
            if warning:
                summary.warnings.append(warning)
        if summary.fresh_variants:
            # The screens show these items' fresh price and stock from now on.
            fresh = {vid: strip_variant(v) for vid, v in summary.fresh_variants.items()}
            merged = [fresh.pop(v["id"], v) for v in raw] + list(fresh.values())
            save_catalog(path, merged, fetched_at)
        if not dry_run:
            session.add(Run(tool="tool2", started_at=started, finished_at=datetime.now(UTC),
                            dry_run=False, summary=summary.to_dict(), error=summary.stopped))  # fmt: skip
            session.commit()
    return summary


def keys_for_day(day: date) -> list[str]:
    """Every line of the day that tool 2 may create (CLI --date)."""
    from .db import make_engine, make_session_factory
    from .env import load_env

    with make_session_factory(make_engine(load_env().db_path))() as s:
        return list(
            s.scalars(
                select(QueueOrderRow.statement_key)
                .join(StatementLineRow, StatementLineRow.key == QueueOrderRow.statement_key)
                .where(StatementLineRow.day == day, QueueOrderRow.status.in_(CREATABLE))
                .order_by(StatementLineRow.time_utc)
            )
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m sapo_tool.tool2_create")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--date", type=date.fromisoformat, help="mọi dòng tạo được của ngày")
    which.add_argument("--keys", help="mã dòng sao kê, cách nhau bằng dấu phẩy")
    parser.add_argument("--limit", type=int, help="chỉ làm N dòng đầu")
    parser.add_argument("--dry-run", action="store_true", help="kiểm tra, không tạo đơn")
    parser.add_argument("--by", default="cli", help="tên người chạy, ghi vào đơn chờ")
    args = parser.parse_args(argv)

    keys = keys_for_day(args.date) if args.date else [k.strip() for k in args.keys.split(",") if k.strip()]
    if args.limit:
        keys = keys[: args.limit]
    if not keys:
        print("Không có dòng nào để tạo.")
        return 0
    try:
        summary = create(keys, args.by, dry_run=args.dry_run)
    except (SapoError, SheetError) as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    print(summary.format_vi())
    return 1 if summary.stopped else 0


if __name__ == "__main__":
    sys.exit(main())
