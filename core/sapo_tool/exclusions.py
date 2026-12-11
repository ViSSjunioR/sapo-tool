"""Excluded products (decisions #3, #30): a master Google Sheet, one row per vanlieu165
product that must never go into a created order. A product is told apart by its name +
unit (what an invoice shows); same name with another unit is another product.

The sheet is the source of truth. The tool keeps a copy in `excluded_products`, replaced
on every read (tool 1, tool 2, the exclusions screen); adding or removing on the screen
writes the sheet first, then reads it back.

CLI (read-only): python -m sapo_tool.exclusions
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .db import AppMeta, ExcludedProduct
from .mapping import _ascii
from .models import TargetVariant
from .timeutil import ensure_utc, format_vn

HEADER = ["No", "SKU", "Tên sản phẩm", "Đơn vị", "Lý do", "Người thêm", "Ngày thêm"]
DEFAULT_ADDED_BY = "tool"
_META_KEY = "exclusions_sync"

# Header text (no accents, lower case) -> field
_FIELDS = {
    "no": "no", "stt": "no", "sku": "sku", "ma": "sku",
    "ten san pham": "name", "ten": "name", "don vi": "unit", "dvt": "unit",
    "ly do": "reason", "nguoi them": "added_by", "ngay them": "added_on",
}  # fmt: skip


class ExclusionError(Exception):
    """Refused or failed action; the message is Vietnamese and shown to the user."""


class ExclusionSheet(Protocol):
    """The exclusions tab. Implemented with gspread; faked in tests."""

    def values(self) -> list[list[str]]:
        """Every cell of the tab; [] when the tab does not exist yet."""

    def append(self, row: list[str]) -> None:
        """Add a row at the end, creating the tab with HEADER if missing."""

    def delete_rows(self, rows: list[int]) -> None:
        """Delete these 1-based rows."""


def product_key(name: str | None, unit: str | None) -> str:
    def norm(s: str | None) -> str:
        return " ".join((s or "").split()).casefold()

    return f"{norm(name)}|{norm(unit)}"


@dataclass(frozen=True)
class ExclusionRow:
    row: int  # 1-based sheet row
    name: str
    unit: str
    sku: str = ""
    reason: str = ""
    added_by: str = ""
    added_on: str = ""
    no: str = ""

    @property
    def key(self) -> str:
        return product_key(self.name, self.unit)


def _header_map(row: list[str]) -> dict[str, int] | None:
    found = {}
    for i, cell in enumerate(row):
        f = _FIELDS.get(" ".join(_ascii(cell or "").lower().split()))
        if f and f not in found:
            found[f] = i
    return found if "name" in found else None


def parse_rows(values: list[list[str]]) -> tuple[list[ExclusionRow], list[str]]:
    """Rows under the header row (the first row with a "Tên sản phẩm" column).
    Columns are found by their header, so they may be moved around."""
    problems: list[str] = []
    cols = None
    start = 0
    for i, row in enumerate(values):
        cols = _header_map(row)
        if cols:
            start = i + 1
            break
    if cols is None:
        if any(any((c or "").strip() for c in r) for r in values):
            problems.append("Tab loại trừ không có dòng tiêu đề với cột \"Tên sản phẩm\".")
        return [], problems

    def cell(row: list[str], field: str) -> str:
        i = cols.get(field)
        return " ".join((row[i] or "").split()) if i is not None and i < len(row) else ""

    out: list[ExclusionRow] = []
    seen: dict[str, int] = {}
    for n, row in enumerate(values[start:], start=start + 1):
        name = cell(row, "name")
        if not name:
            if cell(row, "sku") or cell(row, "unit"):
                problems.append(f"Dòng {n}: thiếu tên sản phẩm, bỏ qua.")
            continue
        unit = cell(row, "unit")
        if not unit:
            problems.append(f"Dòng {n}: \"{name}\" thiếu đơn vị, chỉ khớp sản phẩm không có đơn vị.")
        item = ExclusionRow(
            n, name, unit, cell(row, "sku"), cell(row, "reason"),
            cell(row, "added_by"), cell(row, "added_on"), cell(row, "no"),
        )  # fmt: skip
        if item.key in seen:
            problems.append(f"Dòng {n}: trùng với dòng {seen[item.key]} (cùng tên và đơn vị).")
        seen.setdefault(item.key, n)
        out.append(item)
    return out, problems


# --- local copy ------------------------------------------------------------------


def save_rows(session: Session, rows: Iterable[ExclusionRow], now: datetime, problems: list[str]) -> None:
    session.execute(delete(ExcludedProduct))
    session.add_all(
        ExcludedProduct(
            sheet_row=r.row, key=r.key, name=r.name, unit=r.unit or None, sku=r.sku or None,
            reason=r.reason or None, added_by=r.added_by or None, added_on=r.added_on or None,
        )
        for r in rows
    )  # fmt: skip
    meta = session.get(AppMeta, _META_KEY) or AppMeta(key=_META_KEY)
    meta.value = {"read_at": ensure_utc(now).isoformat(), "problems": problems}
    session.merge(meta)
    session.flush()


def sync(session: Session, sheet: ExclusionSheet, now: datetime) -> list[str]:
    """Read the sheet into the local copy; returns the row problems."""
    rows, problems = parse_rows(sheet.values())
    save_rows(session, rows, now, problems)
    return problems


def sync_info(session: Session) -> dict:
    """{"read_at": iso str | None, "problems": [...]} of the last read."""
    meta = session.get(AppMeta, _META_KEY)
    return dict(meta.value) if meta and meta.value else {"read_at": None, "problems": []}


def excluded_keys(session: Session) -> set[str]:
    return set(session.scalars(select(ExcludedProduct.key)))


def match_targets(keys: set[str], targets: Mapping[int, TargetVariant]) -> set[int]:
    """vanlieu165 variant ids whose name + unit is excluded."""
    if not keys:
        return set()
    return {vid for vid, t in targets.items() if product_key(t.name, t.unit) in keys}


def excluded_target_ids(session: Session, targets: Mapping[int, TargetVariant]) -> set[int]:
    return match_targets(excluded_keys(session), targets)


# --- changes from the screen ---------------------------------------------------------


def add(
    session: Session, sheet: ExclusionSheet, *, name: str, unit: str | None, sku: str | None,
    reason: str | None, by: str | None, now: datetime,
) -> ExclusionRow:  # fmt: skip
    """Append one product to the sheet (after reading it again), then refresh the copy."""
    name = " ".join((name or "").split())
    if not name:
        raise ExclusionError("Thiếu tên sản phẩm.")
    rows, _ = parse_rows(sheet.values())
    key = product_key(name, unit)
    if any(r.key == key for r in rows):
        raise ExclusionError(f"\"{name}\" ({unit or 'không đơn vị'}) đã có trong danh sách loại trừ.")
    numbers = [int(r.no) for r in rows if r.no.isdigit()]
    no = max([*numbers, len(rows)]) + 1
    sheet.append([
        str(no), sku or "", name, unit or "", (reason or "").strip(),
        (by or "").strip() or DEFAULT_ADDED_BY, format_vn(now)[:10],
    ])  # fmt: skip
    sync(session, sheet, now)
    return next(r for r in parse_rows(sheet.values())[0] if r.key == key)


def remove(session: Session, sheet: ExclusionSheet, key: str, now: datetime) -> int:
    """Delete every sheet row of this product (read again first, rows may have moved)."""
    rows, _ = parse_rows(sheet.values())
    hits = [r.row for r in rows if r.key == key]
    if not hits:
        sync(session, sheet, now)
        raise ExclusionError("Sản phẩm này không còn trong sheet loại trừ (có thể đã bị xóa).")
    sheet.delete_rows(hits)
    sync(session, sheet, now)
    return len(hits)


# --- Google Sheets -------------------------------------------------------------------


class GspreadExclusionSheet:
    def __init__(self, sheet_id: str, tab_title: str, service_account_file):
        self.sheet_id = sheet_id
        self.tab_title = tab_title
        self.service_account_file = service_account_file
        self._book = None

    def _open_book(self):
        from .sheets import open_book

        if self._book is None:
            self._book = open_book(self.sheet_id, self.service_account_file, "sheet loại trừ")
        return self._book

    def _ws(self, create: bool = False):
        import gspread

        book = self._open_book()
        try:
            return book.worksheet(self.tab_title)
        except gspread.exceptions.WorksheetNotFound:
            if not create:
                return None
            ws = book.add_worksheet(self.tab_title, rows=200, cols=len(HEADER))
            ws.append_row(HEADER, value_input_option="RAW")
            return ws

    def _call(self, fn, *args, **kw):
        import gspread

        from .sheets import SheetError

        try:
            return fn(*args, **kw)
        except gspread.exceptions.APIError as exc:
            raise SheetError(f"Google Sheets báo lỗi: {exc}") from exc

    def values(self) -> list[list[str]]:
        ws = self._call(self._ws)
        return [] if ws is None else self._call(ws.get_all_values)

    def append(self, row: list[str]) -> None:
        ws = self._call(self._ws, create=True)
        if not any(_header_map(r) for r in self._call(ws.get_all_values)[:5]):
            self._call(ws.insert_row, HEADER, 1, value_input_option="RAW")
        # RAW: a name like "=..." or "001" stays text.
        self._call(ws.append_row, row, value_input_option="RAW", table_range="A1")

    def delete_rows(self, rows: list[int]) -> None:
        ws = self._call(self._ws)
        if ws is None:
            return
        for r in sorted(set(rows), reverse=True):  # bottom first: rows above keep their number
            self._call(ws.delete_rows, r)


def open_sheet(settings, service_account_file) -> GspreadExclusionSheet:
    return GspreadExclusionSheet(
        settings.sheets.exclusions_id, settings.sheets.exclusions_tab, service_account_file
    )


def refresh(Session, settings, service_account_file, now: datetime) -> str | None:
    """Read the sheet into the local copy before a tool run. On failure the last copy
    is used and a warning (Vietnamese) is returned."""
    from .sheets import SheetError

    try:
        values = open_sheet(settings, service_account_file).values()
    except SheetError as exc:
        with Session() as session:
            read_at = sync_info(session)["read_at"]
        when = f"bản đọc lúc {format_vn(datetime.fromisoformat(read_at))}" if read_at else "chưa có bản nào"
        return f"Không đọc được danh sách loại trừ ({exc}); dùng {when}."
    rows, problems = parse_rows(values)
    with Session() as session:
        save_rows(session, rows, now, problems)
        session.commit()
    if problems:
        return "Danh sách loại trừ: " + "; ".join(problems[:5])
    return None


def main(argv: list[str] | None = None) -> int:
    from .config import load_settings
    from .env import load_env
    from .sheets import SheetError

    sheet = open_sheet(load_settings(), load_env().google_service_account_file)
    try:
        rows, problems = parse_rows(sheet.values())
    except SheetError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    print(f"Danh sách loại trừ: {len(rows)} sản phẩm")
    for r in rows:
        print(f"  {r.row}: {r.name} | {r.unit or '—'} | {r.reason or ''}")
    for p in problems:
        print(f"  ! {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
