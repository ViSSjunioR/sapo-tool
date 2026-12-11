"""Shared state of the running backend: DB sessions, settings, cached catalogs, jobs."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from sapo_tool.catalog import _money, build_targets, catalog_path, load_catalog
from sapo_tool.config import Settings
from sapo_tool.mapping import Matcher
from sapo_tool.models import TargetVariant
from sapo_tool.search import NameIndex, Product

from .jobs import Jobs


class CatalogMissing(Exception):
    pass


class Catalogs:
    """vanlieu165 / bachoavanlieu catalogs from data/catalog_*.json, reloaded when the
    file changes (tool 1 refreshes the vanlieu165 one every hour)."""

    def __init__(self, data_dir: Path, settings: Settings):
        self.settings = settings
        self._paths = {
            "target": catalog_path(data_dir, settings.stores.target.name),
            "source": catalog_path(data_dir, settings.stores.source.name),
        }
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, dict]] = {}

    def _load(self, which: str) -> dict | None:
        path = self._paths[which]
        if not path.exists():
            return None
        mtime = path.stat().st_mtime
        with self._lock:
            hit = self._cache.get(which)
            if hit and hit[0] == mtime:
                return hit[1]
            fetched_at, variants = load_catalog(path)
            built = self._build(which, fetched_at, variants)
            self._cache[which] = (mtime, built)
            return built

    def _build(self, which: str, fetched_at: datetime, variants: list[dict]) -> dict:
        if which == "target":
            tgt = self.settings.stores.target
            targets = build_targets(variants, tgt.price_list_id, tgt.location_id)
            products = [
                Product(t.id, t.name, t.unit, t.price, float(t.stock_available / t.stock_factor))
                for t in targets.values()
            ]
            return {
                "fetched_at": fetched_at, "targets": targets,
                "index": NameIndex(products), "matcher": Matcher(targets.values()),
                "skus": {v["id"]: v.get("sku") for v in variants},
            }  # fmt: skip
        products = [
            Product(v["id"], v.get("name") or v.get("product_name") or "", v.get("unit"),
                    _money(v.get("variant_retail_price")))
            for v in variants
        ]  # fmt: skip
        return {"fetched_at": fetched_at, "index": NameIndex(products)}

    def fetched_at(self, which: str) -> datetime | None:
        c = self._load(which)
        return c["fetched_at"] if c else None

    def targets(self) -> dict[int, TargetVariant]:
        c = self._load("target")
        if c is None:
            raise CatalogMissing(
                "Chưa có danh mục vanlieu165. Bấm \"Tải dữ liệu\" (hoặc cập nhật danh mục) trước."
            )
        return c["targets"]

    def target_index(self) -> NameIndex:
        self.targets()
        return self._load("target")["index"]

    def matcher(self) -> Matcher:
        self.targets()
        return self._load("target")["matcher"]

    def sku(self, variant_id: int) -> str | None:
        self.targets()
        return self._load("target")["skus"].get(variant_id)

    def source_index(self) -> NameIndex | None:
        c = self._load("source")
        return c["index"] if c else None


@dataclass
class AppState:
    settings: Settings
    Session: sessionmaker
    data_dir: Path
    catalogs: Catalogs
    jobs: Jobs
    # Injected so tests run without Sapo / Google: (day, sheet_link) -> PrepareSummary
    prepare: Callable = field(default=None)
    refresh_catalog: Callable = field(default=None)
    # (statement keys, by, dry_run) -> CreateSummary (tool 2)
    create: Callable = field(default=None)
    # () -> ExclusionSheet (the exclusions tab of the master sheet, decisions #30)
    exclusion_sheet: Callable = field(default=None)
    # () -> MappingSheet (mapping table shared between machines, decisions #33)
    mapping_sheet: Callable = field(default=None)
    rules_path: Path | None = None  # config/autofill_rules.yaml when None
    sapo_login: object = None  # backend.sapo_login.SapoLogin
