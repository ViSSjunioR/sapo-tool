"""Tool 1 – prepare: statement + source orders -> link -> evaluate -> queue.

Never creates orders (decisions #7). Safe to run many times a day (decisions #15):
reads the whole day's statement, fetches source orders since the last run, re-links
every line that is not locked, and leaves approved/created entries untouched.

Three modes (decisions #27): `all` does both reads; `sheet` only reads the statement
and links with the source orders already stored (no Sapo call); `orders` only fetches
source orders (and the vanlieu165 catalog when stale) and links the stored statement.

CLI:
  python -m sapo_tool.tool1_prepare --date 2026-12-10 --sheet <link> [--mode sheet] [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from . import repo
from .config import Settings
from .exclusions import excluded_target_ids
from .linker import link
from .models import (
    REASON_LABELS,
    LinkResult,
    QueueStatus,
    Reason,
    SourceOrder,
    StatementLine,
    TargetVariant,
)
from .money import format_vnd
from .sheets import RowProblem
from .source_orders import fetch_window
from .timeutil import format_vn, vn_day_bounds
from .validator import evaluate_entry

FetchOrders = Callable[[datetime, datetime], list[SourceOrder]]
MODES = ("all", "sheet", "orders")
MODE_LABELS = {
    "all": "Tải dữ liệu",
    "sheet": "Cập nhật sao kê",
    "orders": "Tải đơn Sapo",
}

STATUS_LABELS = {
    QueueStatus.READY: "Sẵn sàng",
    QueueStatus.NEEDS_REVIEW: "Cần xem",
    QueueStatus.MANUAL: "Đã làm tay (cột F)",
    QueueStatus.APPROVED: "Đã duyệt",
    QueueStatus.CREATING: "Đang tạo",
    QueueStatus.CREATED: "Đã tạo",
    QueueStatus.ERROR: "Lỗi",
    QueueStatus.SKIPPED: "Bỏ qua",
}


class PrepareError(Exception):
    """A problem the user must fix (wrong sheet, no data, ...); message is Vietnamese."""


@dataclass
class PrepareSummary:
    day: date
    sheet_id: str
    statement_lines: int = 0
    cash_lines: int = 0  # of statement_lines, from the cash tab (decisions #28)
    new_lines: int = 0
    statement_amount: int = 0
    fetch_window: tuple[datetime, datetime] | None = None
    orders_fetched: int = 0
    new_orders: int = 0
    by_status: Counter = field(default_factory=Counter)
    by_reason: Counter = field(default_factory=Counter)
    ready_amount: int = 0
    locked: int = 0
    unmapped: Counter = field(default_factory=Counter)  # source item name -> count
    problems: list[RowProblem] = field(default_factory=list)
    catalog_refreshed: bool = False
    dry_run: bool = False
    mode: str = "all"
    sheet_read_at: datetime | None = None  # mode "orders": when the stored statement was read
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "day": self.day.isoformat(),
            "sheet_id": self.sheet_id,
            "statement_lines": self.statement_lines,
            "cash_lines": self.cash_lines,
            "new_lines": self.new_lines,
            "statement_amount": self.statement_amount,
            "fetch_window": [w.isoformat() for w in self.fetch_window]
            if self.fetch_window
            else None,
            "orders_fetched": self.orders_fetched,
            "new_orders": self.new_orders,
            "by_status": dict(self.by_status),
            "by_reason": dict(self.by_reason),
            "ready_amount": self.ready_amount,
            "locked": self.locked,
            "unmapped": dict(self.unmapped.most_common(50)),
            "problems": [{"row": p.row, "message": p.message} for p in self.problems],
            "catalog_refreshed": self.catalog_refreshed,
            "dry_run": self.dry_run,
            "mode": self.mode,
            "warnings": self.warnings,
        }

    def format_vi(self) -> str:
        out = [
            f"{MODE_LABELS[self.mode]} – ngày {self.day:%d-%m-%Y}"
            + (" (THỬ, không lưu)" if self.dry_run else ""),
        ]
        cash = f" (có {self.cash_lines} dòng tab Tiền mặt)" if self.cash_lines else ""
        if self.mode == "orders":
            out.append(
                f"Sao kê: không đọc lại sheet, dùng {self.statement_lines} dòng đã đọc lúc "
                f"{format_vn(self.sheet_read_at) if self.sheet_read_at else '?'}{cash}"
            )
        else:
            out.append(
                f"Sao kê: {self.statement_lines} dòng tiền vào ({self.new_lines} dòng mới), "
                f"tổng {format_vnd(self.statement_amount)} đ{cash}"
            )
        if self.mode == "sheet":
            out.append("Đơn gốc: không tải mới, dùng các đơn đã tải trước đó")
        elif self.fetch_window:
            a, b = self.fetch_window
            out.append(
                f"Đơn gốc: tải {self.orders_fetched} đơn ({self.new_orders} mới) "
                f"từ {format_vn(a)} đến {format_vn(b)}"
            )
        else:
            out.append("Đơn gốc: không có khoảng giờ mới để tải")
        out.append("Trạng thái:")
        for status, n in sorted(self.by_status.items(), key=lambda kv: -kv[1]):
            out.append(f"  {STATUS_LABELS.get(QueueStatus(status), status)}: {n}")
        if self.locked:
            out.append(f"  (giữ nguyên {self.locked} dòng đã duyệt/đã tạo)")
        if self.by_reason:
            out.append("Lý do cần xem:")
            for reason, n in self.by_reason.most_common():
                out.append(f"  {REASON_LABELS[Reason(reason)]}: {n}")
        out.append(f"Tổng tiền dòng sẵn sàng: {format_vnd(self.ready_amount)} đ")
        if self.unmapped:
            out.append(f"Món chưa ghép sang vanlieu165: {len(self.unmapped)} món khác nhau")
        for p in self.problems:
            out.append(f"  Sheet dòng {p.row}: {p.message}")
        out.extend(f"Lưu ý: {w}" for w in self.warnings)
        return "\n".join(out)


def run_prepare(
    session: Session,
    settings: Settings,
    day: date,
    sheet_id: str,
    lines: list[StatementLine],
    problems: list[RowProblem],
    fetch_orders: FetchOrders,
    targets: Mapping[int, TargetVariant],
    now: datetime,
    mode: str = "all",
) -> PrepareSummary:
    """Core of tool 1, against an open DB session (caller commits or rolls back).
    mode "orders": `lines` are the stored ones, the sheet is not saved again;
    mode "sheet": no source orders are fetched (`fetch_orders` is not called)."""
    m = settings.matching
    sv = settings.sheets.statement.status_values
    manual_values = {sv["creating"], sv["created"]}

    if not lines:
        raise PrepareError(
            f"Sheet không có dòng tiền vào nào của ngày {day:%d-%m-%Y}. "
            "Kiểm tra link sheet sao kê có đúng ngày không."
        )

    summary = PrepareSummary(day=day, sheet_id=sheet_id, problems=list(problems), mode=mode)
    summary.statement_lines = len(lines)
    summary.cash_lines = sum(1 for x in lines if x.kind == "cash")
    summary.statement_amount = sum(x.amount for x in lines)
    if mode == "orders":
        summary.sheet_read_at = repo.get_last_read_at(session, day)
    else:
        summary.new_lines = repo.upsert_statement_lines(session, day, sheet_id, lines, seen_at=now)
        repo.set_sheet_read(session, day, sheet_id, now)

    window = None if mode == "sheet" else fetch_window(
        day,
        repo.get_fetched_until(session, day),
        now,
        m.window_before_minutes,
        m.window_after_minutes,
        m.fetch_overlap_minutes,
    )
    summary.fetch_window = window
    if window is not None:
        orders = fetch_orders(*window)
        summary.orders_fetched = len(orders)
        summary.new_orders = repo.upsert_source_orders(session, orders)
        repo.set_fetched_until(session, day, window[1])

    day_start, day_end = vn_day_bounds(day)
    used = repo.locked_source_order_ids(session)
    pool = [
        o
        for o in repo.source_orders_between(
            session,
            day_start - timedelta(minutes=m.window_before_minutes),
            day_end + timedelta(minutes=m.window_after_minutes),
        )
        if o.id not in used
    ]
    by_id = {o.id: o for o in pool}

    locked_keys = repo.locked_statement_keys(session)
    todo = [x for x in lines if x.key not in locked_keys]
    summary.locked = len(lines) - len(todo)
    lookup = repo.mapping_lookup(session)
    ex_tgt = excluded_target_ids(session, targets)

    # A source order the sale picked for a line stays with that line (decisions #25),
    # as long as it is still free.
    edits = repo.queue_edits(session)
    pins = {
        x.key: edits[x.key][0]["source_order_id"]
        for x in todo
        if x.key in edits and edits[x.key][0].get("source_order_id") in by_id
    }
    pinned_ids = set(pins.values())
    # Cash lines (rough times) are never linked automatically (decisions #28).
    to_link = [x for x in todo if x.key not in pins and x.kind != "cash"]
    # Lines already handled by hand still take part in linking, so their source
    # orders are not handed to another line (decisions #17).
    linked = dict(zip(
        (x.key for x in to_link),
        link(to_link, [o for o in pool if o.id not in pinned_ids],
             m.window_before_minutes, m.window_after_minutes),
        strict=True,
    ))  # fmt: skip

    taken = used | pinned_ids | {lk.source_order_id for lk in linked.values() if lk.source_order_id}
    for line in todo:
        ov = edits.get(line.key, ({}, []))[0]
        if line.key in pins:
            sid = pins[line.key]
            cands = edits[line.key][1] or [sid]
            lk = LinkResult(line.key, sid, tuple(cands if sid in cands else [sid, *cands]), None)
        elif line.kind == "cash":
            lk = LinkResult(line.key, None, cash_candidates(line, pool, taken), Reason.CASH_PICK)
        else:
            lk = linked[line.key]
        order = by_id.get(lk.source_order_id) if lk.source_order_id else None
        if ov.get("manual") is not None:
            order = None
        draft = evaluate_entry(line, lk, order, ov, lookup, targets, (), ex_tgt)
        if line.sheet_status in manual_values:
            draft = replace(draft, status=QueueStatus.MANUAL, reasons=())
        repo.save_draft(session, draft, order.code if order else None)

        summary.by_status[draft.status.value] += 1
        if draft.status == QueueStatus.NEEDS_REVIEW:
            summary.by_reason.update(r.value for r in draft.reasons)
            for dl in draft.lines:
                if Reason.UNMAPPED in dl.issues:
                    summary.unmapped[dl.source.variant_name or dl.source.product_name] += 1
        elif draft.status == QueueStatus.READY:
            summary.ready_amount += draft.statement_amount

    session.flush()
    return summary


def cash_candidates(line: StatementLine, pool: list[SourceOrder], taken: set[int]) -> tuple[int, ...]:
    """Source orders whose non-transfer part equals a cash line's amount, nearest in
    time first; only a suggestion, the sale picks (decisions #28)."""
    hits = [o for o in pool if o.id not in taken and o.total - o.transfer_amount == line.amount]
    hits.sort(key=lambda o: abs((o.created_on_utc - line.time_utc).total_seconds()))
    return tuple(o.id for o in hits[:10])


def prepare(
    day: date, sheet_link: str | None, dry_run: bool = False, mode: str = "all"
) -> PrepareSummary:
    """Full run with real Google Sheets + Sapo. Used by the CLI and the backend."""
    from .catalog import (
        build_targets,
        catalog_path,
        ensure_catalog,
        fetch_variants,
        load_catalog,
    )
    from .config import PROJECT_ROOT, load_settings
    from .db import Run, make_engine, make_session_factory
    from .env import load_env
    from .sapo_client import SapoBrowser
    from .sheets import read_statement, sheet_id_from_link
    from .source_orders import fetch_raw_orders, parse_orders
    from .timeutil import ensure_utc

    settings = load_settings()
    env = load_env()
    st = settings.sheets.statement
    tgt = settings.stores.target
    Session = make_session_factory(make_engine(env.db_path))
    if mode not in MODES:
        raise ValueError(mode)

    with Session() as session:
        sheet_id = (
            sheet_id_from_link(sheet_link)
            if sheet_link and mode != "orders"
            else repo.get_sheet_id(session, day) or st.default_id
        )
        stored = repo.current_statement_lines(session, day) if mode == "orders" else []

    if mode == "orders":
        lines, problems = stored, []
        if not lines:
            raise PrepareError(
                f"Chưa có sao kê ngày {day:%d-%m-%Y} trong máy. Bấm \"Cập nhật sao kê\" trước."
            )
    else:
        # Sheet first: a wrong link fails fast, before any Sapo call.
        lines, problems = read_statement(
            sheet_id, st.tab_gid, day, st.columns, env.google_service_account_file,
            st.cash_tab_title,
        )  # fmt: skip
    if not lines:
        raise PrepareError(
            f"Sheet không có dòng tiền vào nào của ngày {day:%d-%m-%Y}. "
            "Kiểm tra link sheet sao kê có đúng ngày không."
        )

    now = ensure_utc(datetime.now().astimezone())
    if not dry_run:
        from .maintenance import daily_upkeep
        from .timeutil import vn_date_of

        with Session() as session:
            daily_upkeep(
                session, env.db_path, vn_date_of(now),
                settings.storage.keep_days, settings.storage.backups_keep,
            )  # fmt: skip
    # Exclusions first, so every line is judged against the current list (#30).
    from .exclusions import refresh as refresh_exclusions

    warning = None if dry_run else refresh_exclusions(
        Session, settings, env.google_service_account_file, now
    )
    # Mappings made on other machines (#33).
    if not dry_run:
        from .mapping_sheet import refresh as refresh_mappings

        map_warning = refresh_mappings(Session, settings, env.google_service_account_file, now)
        warning = "; ".join(w for w in (warning, map_warning) if w) or None

    def run(fetch_orders, targets, refreshed):
        with Session() as session:
            summary = run_prepare(
                session, settings, day, sheet_id, lines, problems, fetch_orders, targets, now,
                mode,
            )  # fmt: skip
            summary.catalog_refreshed = refreshed
            summary.dry_run = dry_run
            summary.warnings = [warning] if warning else []
            if dry_run:
                session.rollback()
            else:
                session.add(
                    Run(
                        tool="tool1",
                        started_at=now,
                        finished_at=ensure_utc(datetime.now().astimezone()),
                        dry_run=False,
                        summary=summary.to_dict(),
                    )
                )
                session.commit()
        return summary

    if mode == "sheet":
        cached = load_catalog(catalog_path(PROJECT_ROOT / "data", tgt.name))
        if cached is None:
            raise PrepareError(
                "Chưa có danh mục sản phẩm vanlieu165 trong máy. Bấm \"Tải đơn Sapo\" trước."
            )
        targets = build_targets(cached[1], tgt.price_list_id, tgt.location_id)

        def no_fetch(start: datetime, end: datetime) -> list[SourceOrder]:
            raise AssertionError("mode 'sheet' does not fetch source orders")

        return run(no_fetch, targets, False)

    with SapoBrowser(settings, env.chrome_profile_dir) as browser:
        source = browser.store("source")
        target = browser.store("target")
        _, variants, refreshed = ensure_catalog(
            catalog_path(PROJECT_ROOT / "data", tgt.name),
            lambda: fetch_variants(target, settings.sapo.page_limit),
            now,
            settings.matching.catalog_max_age_minutes,
        )
        targets = build_targets(variants, tgt.price_list_id, tgt.location_id)

        def fetch_orders(start: datetime, end: datetime) -> list[SourceOrder]:
            raws = fetch_raw_orders(source, start, end, settings.sapo.page_limit)
            return parse_orders(raws, settings.matching.transfer_payment_method_ids)

        return run(fetch_orders, targets, refreshed)


def main(argv: list[str] | None = None) -> int:
    from .sapo_client import SapoError
    from .sheets import SheetError

    parser = argparse.ArgumentParser(prog="python -m sapo_tool.tool1_prepare")
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    parser.add_argument("--sheet", help="link (hoặc ID) sheet sao kê của ngày")
    parser.add_argument(
        "--mode", choices=MODES, default="all",
        help="all = cả hai; sheet = chỉ đọc sao kê; orders = chỉ tải đơn Sapo",
    )  # fmt: skip
    parser.add_argument("--dry-run", action="store_true", help="chạy thử, không lưu DB")
    args = parser.parse_args(argv)
    try:
        summary = prepare(args.date, args.sheet, dry_run=args.dry_run, mode=args.mode)
    except (PrepareError, SheetError, SapoError) as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    print(summary.format_vi())
    return 0


if __name__ == "__main__":
    sys.exit(main())
