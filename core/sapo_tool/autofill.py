"""Rules behind the "Tự động điền" button of the detail screen (decisions #31).

The rules live in config/autofill_rules.yaml: order, on/off and parameters. Each rule
*type* is code here (matching, not meaning), so a new kind of rule is added by asking
Claude to write it. Applying the rules is in review.autofill; this module holds the
rule list and the search of the default rule.

Default rule `fill_amount`: pick vanlieu165 products in stock, not excluded, so that
their total equals the missing amount. With `one_each` (default) every product is taken
once, so the order holds several different products; more of one product only when
one-of-each cannot reach the amount exactly. Then: fewest lines, then (greedily) more
stock. No exact combination → the nearest total; the order then still shows "Tổng đơn
lệch" and cannot be approved until a person fixes it.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from .config import PROJECT_ROOT
from .models import TargetVariant

DEFAULT_RULES_PATH = PROJECT_ROOT / "config" / "autofill_rules.yaml"
RULE_TYPES = ("source_order", "fill_amount")


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: str
    name: str
    enabled: bool = True
    # source_order: which statement kinds it may pick a source order for
    kinds: list[str] = ["transfer"]
    # fill_amount: only prices that are a multiple of this (VND)
    price_step: int = 500
    # fill_amount: "bands" = one of each product, taken from the highest price band
    # down (decisions #31); "fewest" = fewest lines
    strategy: str = "bands"
    # fill_amount, strategy "bands": band limits in VND; the default makes
    # < 50k, 50–100k, 100–200k, 200–300k, 300–400k, ≥ 400k
    price_bands: list[int] = [50000, 100000, 200000, 300000, 400000]
    # fill_amount: vary the products from order to order: products added to other
    # orders in the last `recent_days` days come last, ties are drawn at random
    # (more stock = a bit more likely); False = always the most stock first
    variety: bool = True
    recent_days: int = 7
    # fill_amount: one of each product first (many different products); more than one
    # of a product only when that cannot reach the amount exactly
    one_each: bool = True
    # fill_amount: how many lines the search tries at most (not a limit on the order)
    search_depth: int = 20


class RulesError(Exception):
    pass


def load_rules(path: Path | str | None = None) -> list[Rule]:
    """Enabled rules, top to bottom. Read on every use, so editing the file needs no
    restart."""
    path = Path(path) if path else DEFAULT_RULES_PATH
    if not path.exists():
        raise RulesError(f"Không tìm thấy file quy tắc {path.name}.")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        rules = [Rule.model_validate(r) for r in data.get("rules") or []]
    except ValueError as exc:
        raise RulesError(f"File quy tắc {path.name} sai cấu trúc: {exc}") from exc
    for r in rules:
        if r.type not in RULE_TYPES:
            raise RulesError(f"Quy tắc \"{r.id}\": loại \"{r.type}\" chưa có trong code.")
        if r.price_step <= 0 or r.search_depth <= 0:
            raise RulesError(f"Quy tắc \"{r.id}\": price_step và search_depth phải > 0.")
        if r.strategy not in ("bands", "fewest"):
            raise RulesError(f"Quy tắc \"{r.id}\": strategy phải là bands hoặc fewest.")
        if r.price_bands != sorted(set(r.price_bands)) or any(b <= 0 for b in r.price_bands):
            raise RulesError(f"Quy tắc \"{r.id}\": price_bands phải tăng dần, > 0.")
    ids = [r.id for r in rules]
    if len(ids) != len(set(ids)):
        raise RulesError("File quy tắc có id trùng nhau.")
    return [r for r in rules if r.enabled]


def product_order(
    uses: Mapping[int, int] | None, rng: random.Random | None
) -> Callable[[TargetVariant], tuple]:
    """Sort key for the products of a price band (decisions #31): least used in recent
    orders first, then a random draw weighted by stock (log scale, so a product with
    500 in stock is not 100 times likelier than one with 5). Without `rng`: most stock
    first, as before."""
    uses = uses or {}

    def key(t: TargetVariant) -> tuple:
        stock = float(t.stock_available / t.stock_factor) if t.stock_factor > 0 else 0.0
        if rng is None:
            return (uses.get(t.id, 0), -stock, t.id)
        weight = 1.0 + math.log1p(max(stock, 0.0))
        return (uses.get(t.id, 0), -(rng.random() ** (1.0 / weight)), t.id)

    return key


def fill_for_rule(want: int, targets: Mapping[int, TargetVariant], rule: Rule, **kw) -> FillResult | None:
    """fill_amount with the rule's parameters: one of each first, if the rule says so."""
    order = kw.pop("order", None)
    if rule.strategy == "bands":
        res = fill_by_bands(want, targets, bands=rule.price_bands, price_step=rule.price_step,
                            order=order, **kw)  # fmt: skip
        if res is not None:
            return res
    common = dict(price_step=rule.price_step, search_depth=rule.search_depth, order=order, **kw)
    first = fill_amount(want, targets, max_quantity=1, **common) if rule.one_each else None
    if first is not None and first.diff == 0:
        return first
    other = fill_amount(want, targets, **common)
    if first is None:
        return other
    if other is None or abs(first.diff) <= abs(other.diff):
        return first
    return other


# --- fill_amount -----------------------------------------------------------------


@dataclass(frozen=True)
class Pick:
    target: TargetVariant
    quantity: int

    @property
    def amount(self) -> int:
        return self.target.price * self.quantity


@dataclass(frozen=True)
class FillResult:
    want: int
    picks: tuple[Pick, ...]

    @property
    def total(self) -> int:
        return sum(p.amount for p in self.picks)

    @property
    def diff(self) -> int:
        return self.total - self.want


def fill_amount(
    want: int,
    targets: Mapping[int, TargetVariant],
    *,
    excluded: Collection[int] = (),
    used: Mapping[int, Decimal] | None = None,
    avoid_keys: Collection[int] = (),
    price_step: int = 500,
    search_depth: int = 20,
    max_quantity: int | None = None,
    order: Callable[[TargetVariant], tuple] | None = None,
    node_budget: int = 2_000,
) -> FillResult | None:
    """Products whose total is `want` (or as near as possible).

    used: root units of stock already taken per stock key (items already on the order).
    avoid_keys: stock keys not to pick again (products already on the order).
    max_quantity: at most this many of one product (1 = one of each).
    Each pick is a different product (stock key), with a whole quantity within stock.
    Returns None when nothing can be picked at all.
    """
    if want <= 0:
        return None
    used = used or {}
    avoid = set(avoid_keys)

    # Products by price, in units of price_step; the most stock first.
    groups: dict[int, list[tuple[TargetVariant, int]]] = defaultdict(list)
    for t in targets.values():
        if t.id in excluded or t.price <= 0 or t.price % price_step or t.stock_key in avoid:
            continue
        free = t.stock_available - used.get(t.stock_key, Decimal(0))
        cap = int(free / t.stock_factor) if t.stock_factor > 0 else 0
        if max_quantity is not None:
            cap = min(cap, max_quantity)
        if cap >= 1:
            groups[t.price // price_step].append((t, cap))
    if not groups:
        return None
    for g in groups.values():
        if order is None:
            g.sort(key=lambda tc: (-tc[1], tc[0].id))
        else:
            g.sort(key=lambda tc: order(tc[0]))
    max_cap = {p: g[0][1] for p, g in groups.items()}

    goal = want // price_step  # in units; exact only when want is a multiple
    exact_possible = want % price_step == 0
    limit = max(2 * goal, min(groups)) + 1  # sums above this are never nearer
    mask = (1 << (limit + 1)) - 1

    # One line = one product × quantity: every reachable amount, with its prices
    # (larger price first = fewer units).
    one: dict[int, list[int]] = defaultdict(list)
    for p in sorted(groups, reverse=True):
        for q in range(1, min(max_cap[p], limit // p) + 1):
            one[q * p].append(p)
    amounts = sorted(one, reverse=True)

    # levels[k]: bitset of sums reachable with exactly k lines (a product may repeat
    # here; the backtracking below keeps products distinct).
    levels = [1]
    found: list[tuple[int, int, int]] = []  # (distance, lines, sum in units)
    exact_at = None
    for k in range(1, search_depth + 1):
        cur = 0
        for a in amounts:
            cur |= levels[-1] << a
        cur &= mask
        levels.append(cur)
        if not cur:
            break
        if exact_possible and cur >> goal & 1:
            found.append((0, k, goal))
            exact_at = exact_at or k
        low = cur & ((1 << goal) - 1) if exact_possible else cur & ((1 << (goal + 1)) - 1)
        if low:
            s = low.bit_length() - 1
            found.append((want - s * price_step, k, s))
        high = cur >> (goal + 1)
        if high:
            s = (high & -high).bit_length() - 1 + goal + 1
            found.append((s * price_step - want, k, s))
        if exact_at is not None and k >= exact_at + 2:
            break  # two spare levels in case products clash at the first one
    if not found:
        return None
    found.sort()

    budget = [node_budget]

    def pick_product(p: int, q: int, taken: set[int]) -> TargetVariant | None:
        for t, cap in groups[p]:
            if cap >= q and t.stock_key not in taken:
                return t
        return None

    def solve(total: int, k: int, taken: set[int]) -> list[Pick] | None:
        budget[0] -= 1
        if budget[0] < 0:
            return None
        if k == 1:
            options = [total] if total in one else []
        else:
            below = levels[k - 1]
            options = [a for a in amounts if a < total and below >> (total - a) & 1]
        for a in options:
            for p in one[a]:
                t = pick_product(p, a // p, taken)
                if t is None:
                    continue
                if k == 1:
                    return [Pick(t, a // p)]
                rest = solve(total - a, k - 1, taken | {t.stock_key})
                if rest is not None:
                    return [Pick(t, a // p), *rest]
        return None

    for _, k, total in found[:10]:
        budget[0] = node_budget
        picks = solve(total, k, set(avoid))
        if picks is not None:
            picks.sort(key=lambda pk: -pk.amount)
            return FillResult(want, tuple(picks))
    return None


def band_of(price: int, bands: list[int]) -> int:
    """0 for the cheapest band, len(bands) for the top one."""
    return sum(1 for b in bands if price >= b)


def fill_by_bands(
    want: int,
    targets: Mapping[int, TargetVariant],
    *,
    bands: list[int],
    excluded: Collection[int] = (),
    used: Mapping[int, Decimal] | None = None,
    avoid_keys: Collection[int] = (),
    price_step: int = 500,
    order: Callable[[TargetVariant], tuple] | None = None,
) -> FillResult | None:
    """One of each product, from the highest price band down (decisions #31): each
    step takes a product from the highest band that still fits the remaining amount,
    the next steps stay in that band or go lower, and the last product makes the total
    exact. Not the whole amount in a single product when anything else works.
    Products of a band: by `order` (see product_order), else most stock first. None
    when no exact total is found."""
    if want <= 0 or want % price_step:
        return None
    used = used or {}
    goal = want // price_step
    mask = (1 << (goal + 1)) - 1
    by_band: dict[int, list[tuple[TargetVariant, int]]] = defaultdict(list)
    for t in targets.values():
        if t.id in excluded or t.price <= 0 or t.price % price_step or t.stock_key in avoid_keys:
            continue
        free = t.stock_available - used.get(t.stock_key, Decimal(0))
        if t.stock_factor > 0 and free / t.stock_factor >= 1 and t.price // price_step <= goal:
            by_band[band_of(t.price, bands)].append((t, t.price // price_step))
    if not by_band:
        return None
    # reach[b]: sums of distinct products (each once) from bands <= b.
    reach: dict[int, int] = {}
    bits = 1
    for b in range(len(bands) + 1):
        for _, p in by_band.get(b, ()):
            bits |= (bits << p) & mask
        reach[b] = bits
    if not reach[len(bands)] >> goal & 1:
        return None
    for g in by_band.values():
        g.sort(key=lambda tp: order(tp[0]) if order else (-tp[0].stock_available / tp[0].stock_factor, tp[0].id))

    def run(single_ok: bool) -> list[Pick] | None:
        left, top, taken, picks = goal, len(bands), set(avoid_keys), []
        while left > 0:
            found = None
            for b in range(top, -1, -1):
                for t, p in by_band.get(b, ()):
                    if p > left or t.stock_key in taken or (p == left and not picks and not single_ok):
                        continue
                    if p == left or reach[b] >> (left - p) & 1:
                        found = (b, t, p)
                        break
                if found:
                    break
            if found is None:
                return None
            b, t, p = found
            picks.append(Pick(t, 1))
            taken.add(t.stock_key)
            left -= p
            top = b
        return picks

    picks = run(False) or run(True)
    return FillResult(want, tuple(picks)) if picks else None
