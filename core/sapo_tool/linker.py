"""Link statement lines to source orders (decisions #6, #12, #14).

A pair (line, order) is a candidate when the order is not cancelled, its transfer
prepayment equals the line amount, and it was created within
[line time - before, line time + after]. Pairs are assigned globally, nearest |Δt|
first; each line and each order is used at most once. If a line's nearest free
candidates are exactly equally near, the line is left for review instead.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import timedelta

from .models import LinkResult, Reason, SourceOrder, StatementLine


def link(
    lines: Iterable[StatementLine],
    orders: Iterable[SourceOrder],
    window_before_minutes: int = 60,
    window_after_minutes: int = 10,
) -> list[LinkResult]:
    """Return one LinkResult per line, in input order.

    `orders` must already exclude orders used by locked queue entries.
    """
    lines = list(lines)
    before = timedelta(minutes=window_before_minutes)
    after = timedelta(minutes=window_after_minutes)

    by_amount: dict[int, list[SourceOrder]] = defaultdict(list)
    for order in orders:
        if order.status == "cancelled" or order.transfer_amount <= 0:
            continue
        by_amount[order.transfer_amount].append(order)

    # (abs seconds, line index, order) for every candidate pair
    pairs: list[tuple[float, int, SourceOrder]] = []
    candidates: dict[int, list[tuple[float, SourceOrder]]] = defaultdict(list)
    for i, line in enumerate(lines):
        for order in by_amount.get(line.amount, ()):
            if line.time_utc - before <= order.created_on_utc <= line.time_utc + after:
                dist = abs((order.created_on_utc - line.time_utc).total_seconds())
                pairs.append((dist, i, order))
                candidates[i].append((dist, order))

    pairs.sort(key=lambda p: (p[0], lines[p[1]].time_utc, p[1], p[2].created_on_utc, p[2].id))

    assigned: dict[int, int] = {}  # line index -> order id
    tied: set[int] = set()
    used_orders: set[int] = set()
    for dist, i, order in pairs:
        if i in assigned or i in tied or order.id in used_orders:
            continue
        rivals = [
            o for d, o in candidates[i] if d == dist and o.id != order.id and o.id not in used_orders
        ]
        if rivals:
            tied.add(i)
            continue
        assigned[i] = order.id
        used_orders.add(order.id)

    results = []
    for i, line in enumerate(lines):
        cand_ids = tuple(
            o.id for _, o in sorted(candidates[i], key=lambda c: (c[0], c[1].created_on_utc, c[1].id))
        )
        if i in assigned:
            results.append(LinkResult(line.key, assigned[i], cand_ids, None))
        elif i in tied:
            results.append(LinkResult(line.key, None, cand_ids, Reason.MULTIPLE_SOURCES))
        else:
            # Candidates may exist but all were taken by nearer lines.
            results.append(LinkResult(line.key, None, cand_ids, Reason.NO_SOURCE))
    return results
