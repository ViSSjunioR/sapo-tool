"""Fetch and parse bachoavanlieu orders (docs/sapo-api.md, decisions #12, #15).

CLI (read-only):
  python -m sapo_tool.source_orders --date 2026-12-08 [--save-fixture tests/fixtures/x.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Collection, Iterable
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from .models import SourceLine, SourceOrder
from .sapo_client import BadResponse, SapoBrowser, SapoError, SapoStore
from .timeutil import format_vn, parse_sapo_time, to_sapo_iso, vn_day_bounds

ORDERS_PATH = "/admin/orders.json"

# Only these fields are kept when saving fixtures: no customer data.
_ORDER_FIELDS = (
    "id", "code", "created_on", "status", "return_status", "total", "prepayments",
    "order_line_items",
)  # fmt: skip
_PREPAYMENT_FIELDS = ("payment_method_id", "amount", "paid_amount", "status", "type", "paid_on")
_LINE_FIELDS = (
    "variant_id", "product_name", "variant_name", "unit", "quantity", "price",
    "line_amount", "is_packsize", "pack_size_quantity", "discount_amount", "tax_rate",
)  # fmt: skip


def _int_money(value: Any) -> int:
    """Sapo money fields may be floats; round half-up to whole VND."""
    if value is None:
        return 0
    return int(Decimal(str(value)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def parse_order(raw: dict, transfer_method_ids: Collection[int]) -> SourceOrder:
    try:
        transfer = sum(
            _int_money(p.get("amount"))
            for p in raw.get("prepayments") or []
            if p.get("payment_method_id") in transfer_method_ids
            and (p.get("status") or "active") == "active"  # skip cancelled payments
        )
        lines = tuple(
            SourceLine(
                variant_id=int(li.get("variant_id") or 0),  # 0 = free-form item, never mapped
                product_name=li.get("product_name") or "",
                variant_name=li.get("variant_name") or "",
                unit=li.get("unit"),
                quantity=Decimal(str(li["quantity"])),
                price=_int_money(li.get("price")),
                line_amount=_int_money(li.get("line_amount")),
            )
            for li in raw.get("order_line_items") or []
        )
        return SourceOrder(
            id=int(raw["id"]),
            code=str(raw["code"]),
            created_on_utc=parse_sapo_time(raw["created_on"]),
            status=str(raw.get("status") or ""),
            total=_int_money(raw.get("total")),
            transfer_amount=transfer,
            lines=lines,
            return_status=str(raw.get("return_status") or "unreturned"),
        )
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise BadResponse(f"Đơn gốc sai cấu trúc (id={raw.get('id')}): {exc}") from exc


def fetch_window(
    day: date,
    fetched_until: datetime | None,
    now: datetime,
    window_before_minutes: int,
    window_after_minutes: int,
    overlap_minutes: int,
) -> tuple[datetime, datetime] | None:
    """Time range of orders to fetch for `day` this run (decisions #15).

    Orders that can match day D's statement lines were created within
    [D start - before, D end + after]. Each run fetches from the previous cursor
    (minus an overlap) up to now. Returns None when there is nothing new to fetch.
    """
    day_start, day_end = vn_day_bounds(day)
    lo = day_start - timedelta(minutes=window_before_minutes)
    hi = min(now, day_end + timedelta(minutes=window_after_minutes))
    start = lo if fetched_until is None else max(lo, fetched_until - timedelta(minutes=overlap_minutes))
    if start >= hi:
        return None
    return start, hi


def fetch_raw_orders(store: SapoStore, start: datetime, end: datetime, limit: int = 250) -> list[dict]:
    params = {"created_on_min": to_sapo_iso(start), "created_on_max": to_sapo_iso(end)}
    seen: dict[int, dict] = {}
    for raw in store.get_pages(ORDERS_PATH, "orders", params, limit):
        if not isinstance(raw, dict) or "id" not in raw:
            raise BadResponse("Danh sách đơn gốc sai cấu trúc")
        seen[raw["id"]] = raw  # pages can shift while new orders arrive
    return list(seen.values())


def parse_orders(raws: Iterable[dict], transfer_method_ids: Collection[int]) -> list[SourceOrder]:
    return [parse_order(r, transfer_method_ids) for r in raws]


def strip_order(raw: dict) -> dict:
    """Whitelist the fields we use, for fixtures."""
    out = {k: raw.get(k) for k in _ORDER_FIELDS}
    out["prepayments"] = [
        {k: p.get(k) for k in _PREPAYMENT_FIELDS} for p in raw.get("prepayments") or []
    ]
    out["order_line_items"] = [
        {k: li.get(k) for k in _LINE_FIELDS} for li in raw.get("order_line_items") or []
    ]
    return out


def main(argv: list[str] | None = None) -> int:
    from .config import load_settings
    from .env import load_env
    from .timeutil import ensure_utc

    parser = argparse.ArgumentParser(prog="python -m sapo_tool.source_orders")
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    parser.add_argument("--save-fixture", type=Path, help="lưu đơn (đã bỏ thông tin khách)")
    args = parser.parse_args(argv)

    settings = load_settings()
    m = settings.matching
    now = ensure_utc(datetime.now().astimezone())
    window = fetch_window(
        args.date, None, now, m.window_before_minutes, m.window_after_minutes, 0
    )
    if window is None:
        print("Ngày này chưa bắt đầu, không có gì để tải.")
        return 0
    start, end = window
    try:
        with SapoBrowser(settings, load_env().chrome_profile_dir) as b:
            raws = fetch_raw_orders(b.store("source"), start, end, settings.sapo.page_limit)
        orders = parse_orders(raws, m.transfer_payment_method_ids)
    except SapoError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2

    usable = [o for o in orders if o.status != "cancelled" and o.transfer_amount > 0]
    print(f"Khoảng: {format_vn(start)} → {format_vn(end)} (giờ VN)")
    print(f"Tổng đơn: {len(orders)} · có chuyển khoản, chưa hủy: {len(usable)}")
    if args.save_fixture:
        args.save_fixture.parent.mkdir(parents=True, exist_ok=True)
        args.save_fixture.write_text(
            json.dumps([strip_order(r) for r in raws], ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(f"Đã lưu {len(raws)} đơn vào {args.save_fixture}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
