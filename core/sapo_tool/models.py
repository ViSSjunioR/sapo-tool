"""Plain domain objects shared by linker, validator and repo (no I/O)."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from .timeutil import ensure_utc


class Reason(StrEnum):
    NO_SOURCE = "no_source"
    MULTIPLE_SOURCES = "multiple_sources"
    UNMAPPED = "unmapped"
    EXCLUDED = "excluded"
    OUT_OF_STOCK = "out_of_stock"
    AMOUNT_MISMATCH = "amount_mismatch"


REASON_LABELS: dict[Reason, str] = {
    Reason.NO_SOURCE: "Không tìm thấy đơn gốc",
    Reason.MULTIPLE_SOURCES: "Nhiều đơn gốc khớp như nhau",
    Reason.UNMAPPED: "Có món chưa ghép sang vanlieu165",
    Reason.EXCLUDED: "Có món thuộc danh sách loại trừ",
    Reason.OUT_OF_STOCK: "Có món không đủ tồn",
    Reason.AMOUNT_MISMATCH: "Tổng đơn lệch số tiền sao kê",
}


class QueueStatus(StrEnum):
    READY = "ready"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    CREATING = "creating"
    CREATED = "created"
    ERROR = "error"
    SKIPPED = "skipped"


# Statuses tool 1 must never overwrite: a person or tool 2 has acted on them.
LOCKED_STATUSES = frozenset(
    {
        QueueStatus.APPROVED,
        QueueStatus.CREATING,
        QueueStatus.CREATED,
        QueueStatus.ERROR,
        QueueStatus.SKIPPED,
    }
)


@dataclass(frozen=True)
class StatementLine:
    key: str
    row: int  # sheet row number, only used to write back
    time_utc: datetime
    amount: int
    description: str


def _normalize_description(text: str) -> str:
    return " ".join(text.split())


def statement_key(time_utc: datetime, amount: int, description: str, occurrence: int = 0) -> str:
    """Stable id of a statement line: hash of time + amount + description (decisions #11).

    `occurrence` separates fully identical lines (same second, amount and text).
    """
    raw = "|".join(
        [
            ensure_utc(time_utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            str(amount),
            _normalize_description(description),
            str(occurrence),
        ]
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def make_statement_lines(
    rows: Iterable[tuple[int, datetime, int, str]],
) -> list[StatementLine]:
    """Build StatementLines from (row, time_utc, amount, description) in sheet order."""
    seen: Counter[tuple] = Counter()
    lines = []
    for row, time_utc, amount, description in rows:
        ident = (ensure_utc(time_utc), amount, _normalize_description(description))
        occurrence = seen[ident]
        seen[ident] += 1
        lines.append(
            StatementLine(
                key=statement_key(time_utc, amount, description, occurrence),
                row=row,
                time_utc=ensure_utc(time_utc),
                amount=amount,
                description=description,
            )
        )
    return lines


@dataclass(frozen=True)
class SourceLine:
    variant_id: int
    product_name: str
    variant_name: str
    unit: str | None
    quantity: Decimal
    price: int
    line_amount: int


@dataclass(frozen=True)
class SourceOrder:
    id: int
    code: str
    created_on_utc: datetime
    status: str
    total: int
    transfer_amount: int  # sum of transfer prepayments (decisions #12)
    lines: tuple[SourceLine, ...] = ()


@dataclass(frozen=True)
class TargetVariant:
    id: int
    product_id: int
    name: str
    unit: str | None
    price: int  # vanlieu165 retail price (decisions #13)
    available: Decimal


@dataclass(frozen=True)
class LinkResult:
    statement_key: str
    source_order_id: int | None
    candidate_ids: tuple[int, ...]  # every valid candidate, nearest first
    reason: Reason | None  # NO_SOURCE or MULTIPLE_SOURCES when not linked


@dataclass(frozen=True)
class DraftLine:
    source: SourceLine
    target: TargetVariant | None
    quantity: Decimal
    price: int
    line_amount: int
    issues: tuple[Reason, ...] = ()


@dataclass(frozen=True)
class Draft:
    statement_key: str
    statement_amount: int
    source_order_id: int | None
    candidate_ids: tuple[int, ...]
    lines: tuple[DraftLine, ...]
    total: int
    status: QueueStatus
    reasons: tuple[Reason, ...] = field(default=())
