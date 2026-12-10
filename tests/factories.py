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
