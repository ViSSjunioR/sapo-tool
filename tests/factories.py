"""Small builders for test objects (synthetic data, not from Sapo)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sapo_tool.models import SourceLine, SourceOrder, StatementLine, TargetVariant, statement_key
from sapo_tool.timeutil import parse_statement_time


def vn(text: str) -> datetime:
    """'08-12-2026 08:15:00' (VN) -> UTC."""
    return parse_statement_time(text)


def stmt(time_vn: str, amount: int, desc: str = "CK", row: int = 2) -> StatementLine:
    t = vn(time_vn)
    return StatementLine(statement_key(t, amount, desc), row, t, amount, desc)


def sline(variant_id: int, qty: str = "1", price: int = 10000, unit: str = "Cái") -> SourceLine:
    q = Decimal(qty)
    return SourceLine(
        variant_id=variant_id,
        product_name=f"SP {variant_id}",
        variant_name=f"SP {variant_id}",
        unit=unit,
        quantity=q,
        price=price,
        line_amount=int(q * price),
    )


def order(
    oid: int,
    time_vn: str,
    transfer: int,
    lines: tuple[SourceLine, ...] = (),
    status: str = "finalized",
) -> SourceOrder:
    return SourceOrder(
        id=oid,
        code=f"SON{oid}",
        created_on_utc=vn(time_vn),
        status=status,
        total=transfer,
        transfer_amount=transfer,
        lines=lines,
    )


def target(
    vid: int,
    price: int,
    available: str = "100",
    name: str | None = None,
    root: int | None = None,
    factor: str = "1",
) -> TargetVariant:
    """`available` is in root units (the packsize root's stock)."""
    return TargetVariant(
        id=vid,
        product_id=vid * 10,
        name=name or f"VL {vid}",
        unit="Cái",
        price=price,
        stock_key=root or vid,
        stock_factor=Decimal(factor),
        stock_available=Decimal(available),
    )


def raw_variant(t: TargetVariant, location_id: int = 785056, stock: str | None = None) -> dict:
    """A vanlieu165 variant as GET /admin/variants/{id}.json returns it (fields tool 2
    reads), from a TargetVariant; `stock` overrides its available stock."""
    return {
        "id": t.id, "product_id": t.product_id, "name": t.name, "unit": t.unit,
        "status": "active", "sellable": True, "packsize": False,
        "variant_retail_price": t.price, "variant_prices": [],
        "inventories": [{"location_id": location_id,
                         "available": float(stock if stock is not None else t.stock_available)}],
        "output_vat_id": 2473935, "output_vat_rate": 8.0, "output_vat_invoice_tax_name": "8%",
    }  # fmt: skip


class FakeExclusionSheet:
    """In-memory exclusions tab (exclusions.ExclusionSheet)."""

    def __init__(self, values: list[list[str]] | None = None):
        self.rows: list[list[str]] = [list(r) for r in values or []]

    def values(self) -> list[list[str]]:
        return [list(r) for r in self.rows]

    def append(self, row: list[str]) -> None:
        from sapo_tool.exclusions import HEADER

        if not self.rows:
            self.rows.append(list(HEADER))
        self.rows.append(list(row))

    def delete_rows(self, rows: list[int]) -> None:
        for r in sorted(set(rows), reverse=True):
            del self.rows[r - 1]
