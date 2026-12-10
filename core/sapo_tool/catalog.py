"""vanlieu165 catalog: retail price and stock per variant (decisions #13).

Downloaded with the Sapo session and cached in data/catalog_<store>.json; refreshed
when older than `matching.catalog_max_age_minutes`. Stock of a packsize variant
(case of 24) is counted on its packsize root (bottle), in root units.

CLI (read-only): python -m sapo_tool.catalog --refresh
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .models import TargetVariant
from .sapo_client import BadResponse, SapoStore
from .timeutil import ensure_utc, parse_sapo_time, to_sapo_iso

VARIANTS_PATH = "/admin/variants.json"

_FIELDS = (
    "id", "product_id", "name", "product_name", "sku", "unit", "packsize",
    "packsize_quantity", "packsize_root_id", "variant_retail_price", "sellable", "status",
    "output_vat_id", "output_vat_rate", "output_vat_invoice_tax_name",
)  # fmt: skip


def strip_variant(raw: dict) -> dict:
    out = {k: raw.get(k) for k in _FIELDS}
    out["variant_prices"] = [
        {"price_list_id": p.get("price_list_id"), "value": p.get("value")}
        for p in raw.get("variant_prices") or []
    ]
    out["inventories"] = [
        {
            "location_id": i.get("location_id"),
            "available": i.get("available"),
            "on_hand": i.get("on_hand"),
        }
        for i in raw.get("inventories") or []
    ]
    return out


def fetch_variants(store: SapoStore, limit: int = 250) -> list[dict]:
    out = []
    for raw in store.get_pages(VARIANTS_PATH, "variants", {}, limit):
        if not isinstance(raw, dict) or "id" not in raw:
            raise BadResponse("Danh sách sản phẩm sai cấu trúc")
        out.append(strip_variant(raw))
    return out


def catalog_path(data_dir: Path, store_name: str) -> Path:
    return data_dir / f"catalog_{store_name}.json"


def save_catalog(path: Path, variants: list[dict], fetched_at: datetime) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(
            {"fetched_at": to_sapo_iso(fetched_at), "variants": variants}, ensure_ascii=False
        ),
        encoding="utf-8",
    )
    tmp.replace(path)


def load_catalog(path: Path) -> tuple[datetime, list[dict]] | None:
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return parse_sapo_time(data["fetched_at"]), data["variants"]


def ensure_catalog(
    path: Path,
    fetch: Callable[[], list[dict]],
    now: datetime,
    max_age_minutes: int,
    force: bool = False,
) -> tuple[datetime, list[dict], bool]:
    """Return (fetched_at, variants, refreshed), downloading when missing or stale."""
    cached = None if force else load_catalog(path)
    if cached is not None and ensure_utc(now) - cached[0] <= timedelta(minutes=max_age_minutes):
        return cached[0], cached[1], False
    variants = fetch()
    save_catalog(path, variants, now)
    return ensure_utc(now), variants, True


def _dec(value) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal(0)


def _money(value) -> int:
    return int(_dec(value).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _available_at(raw: dict, location_id: int) -> Decimal:
    return sum(
        (
            _dec(i.get("available"))
            for i in raw.get("inventories") or []
            if i.get("location_id") == location_id
        ),
        Decimal(0),
    )


def build_targets(
    variants: Iterable[dict], price_list_id: int, location_id: int
) -> dict[int, TargetVariant]:
    """Sellable, active variants keyed by id."""
    variants = list(variants)
    by_id = {v["id"]: v for v in variants}
    out: dict[int, TargetVariant] = {}
    for v in variants:
        if v.get("status") != "active" or not v.get("sellable"):
            continue
        price = next(
            (p["value"] for p in v.get("variant_prices") or []
             if p.get("price_list_id") == price_list_id and p.get("value") is not None),
            v.get("variant_retail_price"),
        )  # fmt: skip
        root_id = v.get("packsize_root_id") if v.get("packsize") else None
        factor = _dec(v.get("packsize_quantity")) if root_id else Decimal(1)
        if root_id and root_id in by_id:
            stock = _available_at(by_id[root_id], location_id)
        else:
            # Root unknown: fall back to the variant's own figure, converted to root units.
            stock = _available_at(v, location_id) * factor
        out[v["id"]] = TargetVariant(
            id=v["id"],
            product_id=v["product_id"],
            name=v.get("name") or v.get("product_name") or "",
            unit=v.get("unit"),
            price=_money(price),
            stock_key=root_id or v["id"],
            stock_factor=factor if factor > 0 else Decimal(1),
            stock_available=stock,
        )
    return out


def refresh_catalog(which: str) -> int:
    """Download one store's catalog now ("source" | "target"); returns the variant count.
    Used by the UI button; ~1 request/s, about 2 minutes for bachoavanlieu."""
    from .config import PROJECT_ROOT, load_settings
    from .env import load_env
    from .sapo_client import SapoBrowser

    s = load_settings()
    store = s.stores.source if which == "source" else s.stores.target
    with SapoBrowser(s, load_env().chrome_profile_dir) as b:
        variants = fetch_variants(b.store(which), s.sapo.page_limit)
    save_catalog(
        catalog_path(PROJECT_ROOT / "data", store.name),
        variants,
        ensure_utc(datetime.now().astimezone()),
    )
    return len(variants)


def main(argv: list[str] | None = None) -> int:
    from .config import PROJECT_ROOT, load_settings
    from .env import load_env
    from .sapo_client import SapoBrowser, SapoError

    parser = argparse.ArgumentParser(prog="python -m sapo_tool.catalog")
    parser.add_argument("--refresh", action="store_true", help="tải lại dù cache còn mới")
    args = parser.parse_args(argv)

    s = load_settings()
    tgt = s.stores.target
    path = catalog_path(PROJECT_ROOT / "data", tgt.name)
    now = ensure_utc(datetime.now().astimezone())
    try:
        with SapoBrowser(s, load_env().chrome_profile_dir) as b:
            _, variants, refreshed = ensure_catalog(
                path,
                lambda: fetch_variants(b.store("target"), s.sapo.page_limit),
                now,
                s.matching.catalog_max_age_minutes,
                force=args.refresh,
            )
    except SapoError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    targets = build_targets(variants, tgt.price_list_id, tgt.location_id)
    print(f"{tgt.name}: {len(variants)} variant, bán được {len(targets)} "
          f"({'vừa tải' if refreshed else 'dùng cache'})")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
