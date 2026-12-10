"""Build the body of `POST /admin/orders/pos.json` on vanlieu165 (docs/sapo-api.md).

Shape copied from a real POS order (tests/fixtures/pos_create_request.json). The note
carries the statement key so an order can be found again (decisions #8, #11).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .config import TargetStore


@dataclass(frozen=True)
class OrderLine:
    variant: Mapping[str, Any]  # vanlieu165 variant from the catalog (catalog.strip_variant)
    quantity: Decimal
    price: int


def note_for(
    statement_key: str, source_code: str | None, amount: int, kind: str = "transfer"
) -> str:
    src = f" · đơn gốc {source_code}" if source_code else ""
    what = "bán tiền mặt" if kind == "cash" else "sao kê"
    return f"[SK {statement_key}] Tạo từ {what} {amount:,}đ{src}".replace(",", ".")


def has_key(note: str | None, statement_key: str) -> bool:
    return f"[SK {statement_key}]" in (note or "")


def _number(q: Decimal) -> int | float:
    return int(q) if q == q.to_integral_value() else float(q)


def build_pos_order(
    lines: list[OrderLine],
    total: int,
    note: str,
    store: TargetStore,
    send_variant: bool = False,
    payment: tuple[int, str] | None = None,
) -> dict:
    """payment: (method id, name); default the store's transfer method."""
    pay_id, pay_name = payment or (store.payment_method_id, store.payment_method_name)
    if not lines:
        raise ValueError("an order needs at least one line")
    items = []
    for li in lines:
        v = li.variant
        rate = _number(Decimal(str(v.get("output_vat_rate") or 0)))
        item = {
            "quantity": _number(li.quantity),
            "tax_included": True,
            "variant_id": v["id"],
            "product_id": v["product_id"],
            "tax_rate_override": rate,
            "tax_rate": rate,
            "tax_type_id": v.get("output_vat_id"),
            "note": "",
            "price": li.price,
            "is_freeform": False,
            "invoice_tax_name": v.get("output_vat_invoice_tax_name"),
            "discount_items": [],
        }
        if send_variant:
            item["variant"] = dict(v)
        items.append(item)
    return {
        "order": {
            "status": "fulfilled",
            "channel": "POS",
            "location_id": store.location_id,
            "source_id": store.source_id,
            "price_list_id": store.price_list_id,
            "assignee_id": store.assignee_id,
            "customer_id": None,
            "tax_treatment": "exclusive",
            "note": note,
            "tags": [],
            "discount_items": [],
            "late_delivery_days": None,
            "operation_system": "web",
            "order_line_items": items,
            "prepayments": [
                {
                    "payment_method_id": pay_id,
                    "amount": total,
                    "paid_amount": total,
                    "returned_amount": 0,
                    "payment_method_name": pay_name,
                    "operation_system": "web",
                }
            ],
        }
    }
