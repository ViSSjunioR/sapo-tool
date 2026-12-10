"""Map bachoavanlieu items to vanlieu165 variants (decisions #4, #5).

rapidfuzz proposes candidates (name + size + unit + price, never SKU/barcode); a
person or the Claude Code session picks; the pick is stored in `name_mappings`.
Daily runs only look the table up.

CLI:
  python -m sapo_tool.mapping auto                                  # apply the safe rule
  python -m sapo_tool.mapping worklist [--limit 80] [--offset 0]   # write + print a batch
  python -m sapo_tool.mapping apply <decisions.json> [--status auto|confirmed] [--by NAME]
  python -m sapo_tool.mapping stats
decisions.json: {"<source variant id>": <target variant id> | 0 (no match) | null (hold:
not sure, leave it for a person on the mapping screen)}
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

from rapidfuzz import fuzz, process
from unidecode import unidecode

# Distributor abbreviations seen in vanlieu165 names -> words used by bachoavanlieu.
ABBREVIATIONS = {
    # Only unambiguous ones; extend when a batch review shows a new pattern.
    "sttt": "sua tuoi tiet trung",
    "sca": "sua chua an",
    "scu": "sua chua uong",
    "vnm": "vinamilk",
    "thtruemilk": "th true milk",
}

_UNIT_WORDS = {"ml": "ml", "l": "l", "lit": "l", "lít": "l", "g": "g", "gr": "g", "gam": "g",
               "kg": "kg"}  # fmt: skip
_SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(ml|lit|l|kg|gr|gam|g)\b")


def _ascii(text: str) -> str:
    return unidecode(text or "").lower()


def sizes(text: str) -> set[str]:
    """Canonical sizes in a name: '1.2kg' -> '1200g', '1L' -> '1000ml'."""
    out = set()
    for num, unit in _SIZE.findall(_ascii(text)):
        value = float(num.replace(",", "."))
        unit = _UNIT_WORDS[unit]
        if unit == "l":
            value, unit = value * 1000, "ml"
        elif unit == "kg":
            value, unit = value * 1000, "g"
        out.add(f"{value:g}{unit}")
    return out


def normalize(text: str) -> str:
    s = _ascii(text)
    s = re.sub(r"[^a-z0-9.,]+", " ", s)
    words = []
    for w in s.split():
        w = w.strip(".,")
        if w:
            words.append(ABBREVIATIONS.get(w, w))
    return " ".join(words)


# Packaging words that mean the same thing in the two stores.
_UNIT_GROUPS = {"vi": "loc", "hu": "lo", "bich": "tui"}


def unit_key(unit: str | None) -> str:
    """'thùng 48 hộp' -> 'thung'; 'Lốc 4h' -> 'loc'; 'vỉ' -> 'loc'."""
    words = _ascii(unit or "").split()
    key = words[0] if words else ""
    return _UNIT_GROUPS.get(key, key)


@dataclass(frozen=True)
class SourceItem:
    variant_id: int
    name: str
    unit: str | None
    price: int
    orders: int  # how many orders it appears in (priority)


@dataclass(frozen=True)
class Candidate:
    variant_id: int
    name: str
    unit: str | None
    price: int
    score: float
    text: float = 0.0  # token_set_ratio of normalized names
    size_ok: bool | None = None  # None: one side has no size in its name
    unit_ok: bool | None = None
    price_ratio: float = 0.0  # cheaper / dearer
    stock: float = 0.0


class Matcher:
    def __init__(self, targets: Iterable):
        """targets: TargetVariant-like objects (id, name, unit, price, stock_available)."""
        self.targets = [t for t in targets if t.price > 0]
        self._norm = [normalize(t.name) for t in self.targets]
        self._sizes = [sizes(t.name) for t in self.targets]
        self._units = [unit_key(t.unit) for t in self.targets]

    def candidates(self, item: SourceItem, k: int = 6, pool: int = 60) -> list[Candidate]:
        query = normalize(item.name)
        if not query:
            return []
        hits = process.extract(query, self._norm, scorer=fuzz.token_set_ratio, limit=pool)
        s_sizes = sizes(item.name)
        s_unit = unit_key(item.unit)
        scored = []
        for _, text_score, i in hits:
            t = self.targets[i]
            score = 0.6 * text_score + 0.4 * fuzz.partial_ratio(query, self._norm[i])
            size_ok = unit_ok = None
            if s_sizes and self._sizes[i]:
                size_ok = bool(s_sizes & self._sizes[i])
                score += 12 if size_ok else -15
            if s_unit and self._units[i]:
                unit_ok = s_unit == self._units[i]
                score += 8 if unit_ok else -4
            ratio = 0.0
            if item.price > 0:
                ratio = min(item.price, t.price) / max(item.price, t.price)
                score += 15 if ratio >= 0.9 else 7 if ratio >= 0.75 else -10 if ratio < 0.5 else 0
            scored.append(
                Candidate(
                    t.id, t.name, t.unit, t.price, round(score, 1), round(text_score, 1),
                    size_ok, unit_ok, round(ratio, 3),
                    float(getattr(t, "stock_available", 0) or 0),
                )
            )  # fmt: skip
        scored.sort(key=lambda c: -c.score)
        return scored[:k]


# Auto-accept rule (decisions #21): only when the best candidate is clearly right.
AUTO_MIN_TEXT = 85
AUTO_MIN_PRICE_RATIO = 0.9
AUTO_MIN_MARGIN = 8


# Packaging / filler words ignored when checking that every source word is present.
_FILLER = {
    "goi", "chai", "hop", "loc", "thung", "tui", "bich", "lon", "ly", "vi", "hu", "lo",
    "cay", "bao", "cai", "chiec", "qua", "cuon", "dang", "loai", "va", "vi.", "x",
}  # fmt: skip


def _content_words(name: str) -> set[str]:
    words = set()
    for w in normalize(name).split():
        if w in _FILLER or _SIZE.fullmatch(w) or w.isdigit():
            continue
        words.add(w)
    return words


def covers(source_name: str, target_name: str) -> bool:
    """Every content word of the source name appears in the target name."""
    target_words = set(normalize(target_name).split())
    return _content_words(source_name) <= target_words


_PROMO = re.compile(r"\b(combo|km|khuyen mai|tang|qua tang|tet km|hang km)\b")


def _promo(name: str) -> bool:
    return bool(_PROMO.search(_ascii(name)))


def _same_listing(a: Candidate, b: Candidate) -> bool:
    """The same product listed twice at vanlieu165 (same name, unit, price)."""
    return (
        normalize(a.name) == normalize(b.name)
        and unit_key(a.unit) == unit_key(b.unit)
        and a.price == b.price
    )


def auto_pick(item: SourceItem, cands: list[Candidate]) -> Candidate | None:
    """The candidate to accept without review, or None. Requires: same size (when the
    source name has one), same packaging unit, price within 10%, names very close, and a
    clear lead over the next different product. Of duplicate listings, the one with stock."""
    if not cands:
        return None
    best = cands[0]
    if best.text < AUTO_MIN_TEXT or best.price_ratio < AUTO_MIN_PRICE_RATIO:
        return None
    if best.unit_ok is not True:
        return None
    if sizes(item.name) and best.size_ok is not True:
        return None
    if not covers(item.name, best.name):
        return None
    if _promo(best.name) and not _promo(item.name):
        return None  # a combo / promo listing is a different product
    dupes = [c for c in cands if _same_listing(c, best)]
    others = [c for c in cands if not _same_listing(c, best)]
    if others and best.score - others[0].score < AUTO_MIN_MARGIN:
        return None
    return max(dupes, key=lambda c: (c.stock, -c.variant_id))


def source_items(orders: Iterable, skip_ids: set[int] = frozenset()) -> list[SourceItem]:
    """Distinct items of transfer orders, most frequent first."""
    count: Counter[int] = Counter()
    info: dict[int, tuple[str, str | None, Counter]] = {}
    for o in orders:
        if o.status == "cancelled" or o.transfer_amount <= 0:
            continue
        for line in {li.variant_id: li for li in o.lines}.values():
            vid = line.variant_id
            if not vid or vid in skip_ids:
                continue
            count[vid] += 1
            _name, _unit, prices = info.setdefault(
                vid, (line.variant_name or line.product_name, line.unit, Counter())
            )
            prices[line.price] += 1
    return [
        SourceItem(vid, info[vid][0], info[vid][1], info[vid][2].most_common(1)[0][0], n)
        for vid, n in count.most_common()
    ]


def format_batch(batch: list[tuple[SourceItem, list[Candidate]]], start: int = 0) -> str:
    def vnd(n):
        return f"{n:,}".replace(",", ".")

    out = []
    for n, (it, cands) in enumerate(batch, start):
        out.append(
            f"[{n}] S{it.variant_id} {it.name} | {it.unit} | {vnd(it.price)} | {it.orders} đơn"
        )
        for c in cands[:5]:
            out.append(
                f"   {c.variant_id} {c.name} | {c.unit} | {vnd(c.price)} | tồn {c.stock:g}"
                f" | {c.score:.0f}"
            )
    return "\n".join(out)


def apply_decisions(
    session,
    decisions: Mapping[str, int],
    names: Mapping[int, str],
    status: str,
    by: str,
    source_names: Mapping[int, str] | None = None,
) -> Counter:
    """decisions: source id -> target id; 0 = no vanlieu165 product; None = hold."""
    from .db import NameMapping, utcnow

    source_names = source_names or {}
    result: Counter[str] = Counter()
    for sid_text, tid in decisions.items():
        sid = int(sid_text)
        row = session.get(NameMapping, sid)
        if row is not None and row.status == "confirmed" and status != "confirmed":
            result["kept_confirmed"] += 1
            continue
        if row is None:
            row = NameMapping(source_variant_id=sid)
            session.add(row)
        row.target_variant_id = int(tid or 0)
        row.status = "hold" if tid is None else "no_match" if not tid else status
        row.target_name = names.get(int(tid)) if tid else None
        row.source_name = source_names.get(sid, row.source_name)
        row.by = by
        row.at = utcnow()
        result[row.status] += 1
    session.flush()
    return result


def main(argv: list[str] | None = None) -> int:
    from sqlalchemy import func, select

    from . import repo
    from .catalog import build_targets, catalog_path, load_catalog
    from .config import PROJECT_ROOT, load_settings
    from .db import NameMapping, SourceOrderRow, make_engine, make_session_factory
    from .env import load_env

    parser = argparse.ArgumentParser(prog="python -m sapo_tool.mapping")
    sub = parser.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("worklist", help="món chưa ghép + ứng viên")
    w.add_argument("--limit", type=int, default=80)
    w.add_argument("--offset", type=int, default=0)
    w.add_argument("--out", type=Path, default=PROJECT_ROOT / "data" / "mapping_worklist.json")
    a = sub.add_parser("apply", help="lưu lựa chọn vào bảng ánh xạ")
    a.add_argument("file", type=Path)
    a.add_argument("--status", choices=["auto", "confirmed", "rule"], default="auto")
    a.add_argument("--by", default="claude")
    sub.add_parser("stats", help="thống kê bảng ánh xạ")
    sub.add_parser("auto", help="tự nhận các ứng viên rất chắc (decisions #21)")
    args = parser.parse_args(argv)

    s = load_settings()
    Session = make_session_factory(make_engine(load_env().db_path))
    tgt = s.stores.target
    cached = load_catalog(catalog_path(PROJECT_ROOT / "data", tgt.name))
    if cached is None:
        print(
            "LỖI: chưa có danh mục vanlieu165. Chạy: python -m sapo_tool.catalog", file=sys.stderr
        )
        return 2
    targets = build_targets(cached[1], tgt.price_list_id, tgt.location_id)

    with Session() as session:
        if args.cmd == "stats":
            rows = session.execute(
                select(NameMapping.status, func.count()).group_by(NameMapping.status)
            ).all()
            print("Bảng ánh xạ:", dict(rows) or "trống")
            return 0

        if args.cmd == "apply":
            decisions = json.loads(args.file.read_text(encoding="utf-8"))
            names = {t.id: t.name for t in targets.values()}
            wl = PROJECT_ROOT / "data" / "mapping_worklist.json"
            source_names = (
                {
                    e["item"]["variant_id"]: e["item"]["name"]
                    for e in json.loads(wl.read_text(encoding="utf-8"))
                }
                if wl.exists()
                else {}
            )
            unknown = [t for t in decisions.values() if t and int(t) not in names]
            if args.status == "auto" and any(t == 0 for t in decisions.values()):
                print("Lưu ý: giá trị 0 = không có bên 165; dùng null nếu chỉ là chưa chắc.")
            if unknown:
                print(
                    f"LỖI: mã vanlieu165 không có trong danh mục: {unknown[:10]}", file=sys.stderr
                )
                return 2
            result = apply_decisions(session, decisions, names, args.status, args.by, source_names)
            session.commit()
            print("Đã lưu:", dict(result))
            return 0

        done = set(session.scalars(select(NameMapping.source_variant_id)))
        orders = [repo._order_from_row(r) for r in session.scalars(select(SourceOrderRow))]
        items = source_items(orders, skip_ids=done)
        matcher = Matcher(targets.values())

        if args.cmd == "auto":
            picks = {it: auto_pick(it, matcher.candidates(it)) for it in items}
            decisions = {str(it.variant_id): p.variant_id for it, p in picks.items() if p}
            names = {t.id: t.name for t in targets.values()}
            source_names = {it.variant_id: it.name for it in picks}
            result = apply_decisions(session, decisions, names, "rule", "rule", source_names)
            session.commit()
            print(f"Tự nhận {len(decisions)}/{len(items)} món chưa ghép:", dict(result))
            return 0

        batch_items = items[args.offset : args.offset + args.limit]
        batch = [(it, matcher.candidates(it)) for it in batch_items]
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(
                [{"item": asdict(it), "candidates": [asdict(c) for c in cs]} for it, cs in batch],
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        print(f"Còn {len(items)} món chưa ghép (từ {len(orders)} đơn gốc đã lưu). "
              f"Lô {args.offset}–{args.offset + len(batch) - 1}:")  # fmt: skip
        print(format_batch(batch, args.offset))
    return 0


if __name__ == "__main__":
    sys.exit(main())
