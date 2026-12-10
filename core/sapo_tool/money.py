"""VND amounts are always int. Parse the formats seen in sheets and Sapo."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

_US = re.compile(r"^\d{1,3}(,\d{3})*(\.\d+)?$|^\d+(\.\d+)?$")  # 276,000.00 / 276000.00
_VN = re.compile(r"^\d{1,3}(\.\d{3})+(,\d+)?$")  # 276.000 / 276.000,00


def parse_vnd(value: object) -> int:
    """Parse a VND amount; reject anything with a non-zero fractional part."""
    if isinstance(value, bool):
        raise TypeError(f"Số tiền không hợp lệ: {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return _to_int(Decimal(repr(value)), value)
    if isinstance(value, Decimal):
        return _to_int(value, value)
    if not isinstance(value, str):
        raise TypeError(f"Số tiền không hợp lệ: {value!r}")

    s = value.strip().replace(" ", "").replace(" ", "")
    for suffix in ("VND", "VNĐ", "đ", "₫"):
        s = s.removesuffix(suffix)
    if not s:
        raise ValueError("Số tiền trống")
    if _VN.match(s):
        normalized = s.replace(".", "").replace(",", ".")
    elif _US.match(s):
        normalized = s.replace(",", "")
    else:
        raise ValueError(f"Số tiền không hợp lệ: {value!r}")
    return _to_int(Decimal(normalized), value)


def _to_int(d: Decimal, original: object) -> int:
    if d != d.to_integral_value():
        raise ValueError(f"Số tiền có phần lẻ: {original!r}")
    return int(d)


def line_amount(quantity: Decimal, price: int) -> int:
    """quantity × price rounded half-up to whole VND."""
    return int((quantity * price).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def format_vnd(amount: int) -> str:
    """276000 -> '276.000' (Vietnamese grouping)."""
    return f"{amount:,}".replace(",", ".")
