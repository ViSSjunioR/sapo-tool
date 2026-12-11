"""Turn a linked statement line into a draft vanlieu165 order and judge it.

Rules: decisions #1, #2, #3, #13. A draft is `ready` only when it has a source order,
every item maps to a vanlieu165 variant, nothing is excluded, stock covers every
variant, and the total at vanlieu165 retail prices equals the statement amount.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from decimal import Decimal

from .models import (
    Draft,
    DraftLine,
    LinkResult,
    QueueStatus,
    Reason,
    SourceLine,
    SourceOrder,
    StatementLine,
    TargetVariant,
)
from .money import line_amount

# Source variant id -> target variant id (or a group of them, decisions #32), or None
# when not mapped yet.
MappingLookup = Callable[[int], int | Sequence[int] | None]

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
    extra_items: list[Mapping] | None = None,
    dropped: Collection[int] = (),
) -> Draft:
    """line_targets / line_prices: per-order edits by position in order.lines; they win
    over the mapping table and the vanlieu165 retail price (decisions #22, #25).
    extra_items: vanlieu165 items added after the order's own (auto-fill, #31), same
    shape as typed-in items. dropped: positions of order.lines left out of the order
    (auto-fill drops items that cannot be created, #31)."""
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

    built: list[tuple] = []  # (position, source line, target or None, issues, price or None)
    for pos, src in enumerate(order.lines):
        if pos in dropped:
            continue
        issues: list[Reason] = []
        if pos in line_targets:
            target = catalog.get(line_targets[pos])
        else:
            target = pick_from_group(lookup(src.variant_id), src.quantity, catalog)
        if target is None:
            issues.append(Reason.UNMAPPED)
        if src.variant_id in excluded_source_ids or (
            target is not None and target.id in excluded_target_ids
        ):
            issues.append(Reason.EXCLUDED)
        price = line_prices.get(pos) if target is not None else None
        built.append((pos, src, target, issues, price))
    for i, it in enumerate(extra_items or ()):
        built.append(_typed(len(order.lines) + i, it, catalog, excluded_target_ids))

    extra = set()
    if order.return_status not in ("", "unreturned"):
        extra.add(Reason.SOURCE_RETURNED)  # decisions #20
    return _judge(line, built, order.id, link.candidate_ids, extra)


def pick_from_group(
    got: int | Sequence[int] | None, quantity: Decimal, catalog: Mapping[int, TargetVariant]
) -> TargetVariant | None:
    """One vanlieu165 product for an item mapped to a group (decisions #32): one whose
    stock covers the quantity, the one with the most stock among them; when none does,
    the one with the most stock. Deterministic, so re-judging gives the same pick."""
    if got is None:
        return None
    ids = (got,) if isinstance(got, int) else tuple(got)
    group = [catalog[i] for i in ids if i in catalog]
    if not group:
        return None
    if len(group) == 1:
        return group[0]

    def stock(t: TargetVariant) -> Decimal:
        return t.stock_available / t.stock_factor if t.stock_factor else Decimal(0)

    covers = [t for t in group if quantity * t.stock_factor <= t.stock_available]
    return max(covers or group, key=stock)


def evaluate_manual(
    line: StatementLine,
    items: list[Mapping],
    catalog: Mapping[int, TargetVariant],
    excluded_target_ids: Collection[int] = (),
    candidate_ids: tuple[int, ...] = (),
) -> Draft:
    """Items typed in by the sale, no source order (decisions #28).
    items: [{"target_id": int, "quantity": str|number, "price": int|None}]."""
    built = [_typed(pos, it, catalog, excluded_target_ids) for pos, it in enumerate(items)]
    return _judge(line, built, None, candidate_ids, set())


def _typed(pos: int, it: Mapping, catalog: Mapping[int, TargetVariant],
           excluded_target_ids: Collection[int]) -> tuple:  # fmt: skip
    """A vanlieu165 item given directly (typed in, or added by auto-fill)."""
    target = catalog.get(int(it["target_id"]))
    qty = Decimal(str(it["quantity"]))
    price = it.get("price")
    issues = [] if target is not None else [Reason.UNMAPPED]
    if target is not None and target.id in excluded_target_ids:
        issues.append(Reason.EXCLUDED)
    unit_price = price if price is not None else (target.price if target else 0)
    src = SourceLine(
        variant_id=0,
        product_name=target.name if target else f"Sản phẩm #{it['target_id']} (ngừng bán?)",
        variant_name="",
        unit=target.unit if target else None,
        quantity=qty,
        price=unit_price,
        line_amount=line_amount(qty, unit_price),
    )
    return (pos, src, target, issues, price)


def _judge(line, built, source_order_id, candidate_ids, extra: set) -> Draft:
    # Stock is checked per packsize root, in root units: several items (or a bottle and
    # a case of the same product) may draw from the same stock.
    needed: dict[int, Decimal] = defaultdict(Decimal)
    available: dict[int, Decimal] = {}
    for _, src, target, _, _ in built:
        if target is not None:
            needed[target.stock_key] += src.quantity * target.stock_factor
            available[target.stock_key] = target.stock_available
    short = {key for key, qty in needed.items() if qty > available[key]}

    draft_lines = []
    for pos, src, target, issues, override in built:
        if target is not None and target.stock_key in short:
            issues.append(Reason.OUT_OF_STOCK)
        price = target.price if target is not None else 0
        if target is not None and override is not None:
            price = override
        draft_lines.append(
            DraftLine(
                source=src,
                target=target,
                quantity=src.quantity,
                price=price,
                line_amount=line_amount(src.quantity, price),
                issues=tuple(issues),
                position=pos,
            )
        )

    total = sum(dl.line_amount for dl in draft_lines)
    reasons = {issue for dl in draft_lines for issue in dl.issues} | extra
    # A mismatch is only meaningful once every item has a price.
    if Reason.UNMAPPED not in reasons and total != line.amount:
        reasons.add(Reason.AMOUNT_MISMATCH)
    if not draft_lines:
        reasons.add(Reason.AMOUNT_MISMATCH)

    return Draft(
        statement_key=line.key,
        statement_amount=line.amount,
        source_order_id=source_order_id,
        candidate_ids=candidate_ids,
        lines=tuple(draft_lines),
        total=total,
        status=QueueStatus.NEEDS_REVIEW if reasons else QueueStatus.READY,
        reasons=tuple(sorted(reasons, key=_REASON_ORDER.index)),
    )


def _int_keys(d) -> dict[int, int]:
    return {int(k): int(v) for k, v in (d or {}).items()}


def evaluate_entry(
    line: StatementLine,
    link: LinkResult,
    order: SourceOrder | None,
    overrides: Mapping | None,
    lookup: MappingLookup,
    catalog: Mapping[int, TargetVariant],
    excluded_source_ids: Collection[int] = (),
    excluded_target_ids: Collection[int] = (),
) -> Draft:
    """Judge one queue entry with the sale's edits (decisions #22, #25, #28): typed-in
    items win; item edits apply only while the chosen source order is the same."""
    ov = overrides or {}
    if ov.get("manual") is not None:
        return evaluate_manual(line, ov["manual"], catalog, excluded_target_ids, link.candidate_ids)
    same = order is not None and ov.get("source_order_id") == order.id
    return evaluate(
        line, link, order, lookup, catalog, excluded_source_ids, excluded_target_ids,
        _int_keys(ov.get("targets")) if same else None,
        _int_keys(ov.get("prices")) if same else None,
        ov.get("extra") if same else None,
        {int(p) for p in ov.get("dropped") or ()} if same else (),
    )  # fmt: skip

