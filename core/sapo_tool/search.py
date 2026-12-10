"""Find products by name for the UI (both stores), from cached catalogs / stored orders."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from rapidfuzz import fuzz, process

from .mapping import normalize


@dataclass(frozen=True)
class Product:
    id: int
    name: str
    unit: str | None
    price: int
    stock: float | None = None  # vanlieu165 only, in the variant's own unit


class NameIndex:
    def __init__(self, products: Iterable[Product]):
        self.products = list(products)
        self._norm = [normalize(p.name) for p in self.products]
        self.by_id = {p.id: p for p in self.products}

    def __len__(self) -> int:
        return len(self.products)

    def search(self, query: str, limit: int = 30) -> list[Product]:
        """Names where every query word starts a word come first, then names that only
        contain the words (accents are dropped, so "hao" is inside "thao"), shortest
        names first; then fuzzy matches. A number query matches the variant id."""
        q = normalize(query)
        if not q:
            return []
        if q.isdigit() and int(q) in self.by_id:
            return [self.by_id[int(q)]]
        words = q.split()
        exact = [i for i, n in enumerate(self._norm) if all(w in n for w in words)]

        def starts(i: int) -> bool:
            name_words = self._norm[i].split()
            return all(any(nw.startswith(w) for nw in name_words) for w in words)

        exact.sort(key=lambda i: (not starts(i), len(self._norm[i])))
        out = exact[:limit]
        if len(out) < limit:
            seen = set(out)
            for _, score, i in process.extract(
                q, self._norm, scorer=fuzz.token_set_ratio, limit=limit * 2
            ):
                if score >= 60 and i not in seen:
                    out.append(i)
                    seen.add(i)
                if len(out) >= limit:
                    break
        return [self.products[i] for i in out]
