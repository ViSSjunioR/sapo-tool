"""Map bachoavanlieu items to vanlieu165 variants (decisions #4, #5).

rapidfuzz proposes candidates (name + size + unit + price, never SKU/barcode); a
person or the Claude Code session picks; the pick is stored in `name_mappings`.
Daily runs only look the table up.

CLI:
  python -m sapo_tool.mapping worklist [--limit 80] [--offset 0]   # write + print a batch
  python -m sapo_tool.mapping apply <decisions.json> [--status auto|confirmed] [--by NAME]
  python -m sapo_tool.mapping stats
decisions.json: {"<source variant id>": <target variant id> | 0 (no match)}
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


def unit_key(unit: str | None) -> str:
    """'thùng 48 hộp' -> 'thung'; 'Lốc 4h' -> 'loc'."""
    words = _ascii(unit or "").split()
    return words[0] if words else ""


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


class Matcher:
    def __init__(self, targets: Iterable):
        """targets: TargetVariant-like objects (id, name, unit, price)."""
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
            if s_sizes and self._sizes[i]:
                score += 12 if s_sizes & self._sizes[i] else -15
            if s_unit and self._units[i]:
                score += 8 if s_unit == self._units[i] else -4
            if item.price > 0:
                ratio = min(item.price, t.price) / max(item.price, t.price)
                score += 15 if ratio >= 0.9 else 7 if ratio >= 0.75 else -10 if ratio < 0.5 else 0
            scored.append((score, t))
        scored.sort(key=lambda x: -x[0])
        return [Candidate(t.id, t.name, t.unit, t.price, round(s, 1)) for s, t in scored[:k]]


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
        for c in cands:
            out.append(f"     {c.variant_id} {c.name} | {c.unit} | {vnd(c.price)} | {c.score}")
    return "\n".join(out)


def apply_decisions(
    session,
    decisions: Mapping[str, int],
    names: Mapping[int, str],
    status: str,
    by: str,
    source_names: Mapping[int, str] | None = None,
) -> Counter:
    """decisions: source id -> target id, or 0 = no vanlieu165 product."""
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
        row.status = "no_match" if not tid else status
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
    a.add_argument("--status", choices=["auto", "confirmed"], default="auto")
    a.add_argument("--by", default="claude")
    sub.add_parser("stats", help="thống kê bảng ánh xạ")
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
        batch_items = items[args.offset : args.offset + args.limit]
        matcher = Matcher(targets.values())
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
