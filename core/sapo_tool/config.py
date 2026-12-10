"""Load non-secret settings from config/settings.yaml."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SETTINGS_PATH = PROJECT_ROOT / "config" / "settings.yaml"


class SourceStore(BaseModel):
    name: str
    base_url: str


class TargetStore(BaseModel):
    name: str
    base_url: str
    location_id: int
    source_id: int
    price_list_id: int
    assignee_id: int
    payment_method_id: int
    payment_method_name: str


class Stores(BaseModel):
    source: SourceStore
    target: TargetStore


class StatementColumns(BaseModel):
    no: str
    time: str
    description: str
    debit: str
    credit: str
    status: str
    target_code: str
    source_code: str
    note: str


class StatementSheet(BaseModel):
    default_id: str
    tab_gid: int = 0
    columns: StatementColumns
    status_values: dict[str, str]


class Sheets(BaseModel):
    exclusions_id: str
    statement: StatementSheet


class Matching(BaseModel):
    timezone: str = "Asia/Ho_Chi_Minh"
    window_before_minutes: int = 60
    window_after_minutes: int = 10
    transfer_payment_method_ids: list[int]
    fuzzy_candidates: int = 10
    fetch_overlap_minutes: int = 15
    catalog_max_age_minutes: int = 60


class Sapo(BaseModel):
    page_limit: int = 250
    request_interval_seconds: float = 1.0
    max_retries: int = 3
    browser_channel: str = "chrome"  # installed Google Chrome; "" = bundled Chromium


class Tool2(BaseModel):
    auto_run_minutes: int = 0
    catalog_max_age_minutes: int = 5  # reload vanlieu165 prices/stock before creating
    send_variant: bool = False  # also send the variant object per line, like the POS screen
    write_order_code: bool = False  # write the vanlieu165 order code to column G (open question)


class Storage(BaseModel):
    keep_days: int = 10  # statement lines, source orders, queue: last N VN days (decisions #24)
    backups_keep: int = 30  # daily DB copies in data/backups/


class Settings(BaseModel):
    stores: Stores
    sheets: Sheets
    matching: Matching
    sapo: Sapo = Sapo()
    tool2: Tool2 = Tool2()
    storage: Storage = Storage()


class ConfigError(Exception):
    pass


def load_settings(path: Path | str | None = None) -> Settings:
    path = Path(path) if path else DEFAULT_SETTINGS_PATH
    if not path.exists():
        raise ConfigError(
            f"Không tìm thấy file cấu hình {path}. "
            "Hãy copy config/settings.example.yaml thành config/settings.yaml."
        )
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return Settings.model_validate(data)
