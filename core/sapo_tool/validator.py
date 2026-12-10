"""Turn a linked statement line into a draft vanlieu165 order and judge it.

Rules: decisions #1, #2, #3, #13. A draft is `ready` only when it has a source order,
every item maps to a vanlieu165 variant, nothing is excluded, stock covers every
variant, and the total at vanlieu165 retail prices equals the statement amount.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Mapping
from decimal import Decimal

from .models import (
    Draft,
    DraftLine,
    LinkResult,
    QueueStatus,
    Reason,
    SourceOrder,
    StatementLine,
    TargetVariant,
)
from .money import line_amount

# Source variant id -> target variant id, or None when not mapped yet.
MappingLookup = Callable[[int], int | None]

_REASON_ORDER = list(Reason)


def evaluate(
    line: StatementLine,
    link: LinkResult,
    order: SourceOrder | None,
    lookup: MappingLookup,
    catalog: Mapping[int, TargetVariant],
    excluded_source_ids: Collection[int] = (),
    excluded_target_ids: Collection[int] = (),
    line_targets: Mapping[int, int] | None = None,
    line_prices: Mapping[int, int] | None = None,
) -> Draft:
    """line_targets / line_prices: per-order edits by position in order.lines; they win
    over the mapping table and the vanlieu165 retail price (decisions #22, #25)."""
    line_targets = line_targets or {}
    line_prices = line_prices or {}
    if link.source_order_id is None or order is None:
        reason = link.reason or Reason.NO_SOURCE
        return Draft(
            statement_key=line.key,
            statement_amount=line.amount,
            source_order_id=None,
            candidate_ids=link.candidate_ids,
            lines=(),
            total=0,
            status=QueueStatus.NEEDS_REVIEW,
            reasons=(reason,),
        )
    if order.id != link.source_order_id:
        raise ValueError("order does not match link.source_order_id")

    built: list[tuple] = []  # (source line, target or None, issues list)
    for pos, src in enumerate(order.lines):
        issues: list[Reason] = []
        target_id = line_targets.get(pos, lookup(src.variant_id))
        target = catalog.get(target_id) if target_id is not None else None
        if target is None:
            issues.append(Reason.UNMAPPED)
        if src.variant_id in excluded_source_ids or (
            target is not None and target.id in excluded_target_ids
        ):
            issues.append(Reason.EXCLUDED)
        built.append((pos, src, target, issues))

    # Stock is checked per packsize root, in root units: several items (or a bottle and
    # a case of the same product) may draw from the same stock.
    needed: dict[int, Decimal] = defaultdict(Decimal)
    available: dict[int, Decimal] = {}
    for _, src, target, _ in built:
        if target is not None:
            needed[target.stock_key] += src.quantity * target.stock_factor
            available[target.stock_key] = target.stock_available
    short = {key for key, qty in needed.items() if qty > available[key]}

    draft_lines = []
    for pos, src, target, issues in built:
        if target is not None and target.stock_key in short:
            issues.append(Reason.OUT_OF_STOCK)
        price = target.price if target is not None else 0
        if target is not None and pos in line_prices:
            price = line_prices[pos]
        draft_lines.append(
            DraftLine(
                source=src,
                target=target,
                quantity=src.quantity,
                price=price,
                line_amount=line_amount(src.quantity, price),
                issues=tuple(issues),
            )
        )

    total = sum(dl.line_amount for dl in draft_lines)
    reasons = {issue for dl in draft_lines for issue in dl.issues}
    # A mismatch is only meaningful once every item has a price.
    if Reason.UNMAPPED not in reasons and total != line.amount:
        reasons.add(Reason.AMOUNT_MISMATCH)
    if not draft_lines:
        reasons.add(Reason.AMOUNT_MISMATCH)
    if order.return_status not in ("", "unreturned"):
        reasons.add(Reason.SOURCE_RETURNED)  # decisions #20

    return Draft(
        statement_key=line.key,
        statement_amount=line.amount,
        source_order_id=order.id,
        candidate_ids=link.candidate_ids,
        lines=tuple(draft_lines),
        total=total,
        status=QueueStatus.NEEDS_REVIEW if reasons else QueueStatus.READY,
        reasons=tuple(sorted(reasons, key=_REASON_ORDER.index)),
    )
