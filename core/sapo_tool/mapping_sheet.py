"""Mapping table shared between machines through its own Google Sheet file
(decisions #33, `sheets.mappings_id`): each sale runs the tool on their own machine, with their own SQLite;
the sheet is where their mappings meet.

One row per bachoavanlieu item. Merging a row, the sheet and the local copy:
- only on one side → copied to the other (a `removed` row only deletes locally);
- on both and different → a person's decision (confirmed, no_match, removed) beats a
  machine's (rule, auto, hold); otherwise the later one wins.

Synced before tool 1 and from the mapping screen; a change on the screen is written to
the sheet at once (a removal first, so it cannot come back from the sheet).

CLI: python -m sapo_tool.mapping_sheet          (sync now)
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import repo
from .db import AppMeta, NameMapping
from .mapping import _ascii
from .timeutil import ensure_utc, format_vn

HEADER = [
    "Mã bachoavanlieu", "Tên bachoavanlieu", "Mã vanlieu165", "Tên vanlieu165",
    "Trạng thái", "Người ghép", "Lúc (UTC)",
]  # fmt: skip
REMOVED = "removed"
PERSON = {"confirmed", "no_match", REMOVED}
STATUSES = {"rule", "auto", "confirmed", "no_match", "hold", "rejected", REMOVED}
_META_KEY = "mappings_sync"
_FIELDS = {
    "ma bachoavanlieu": "sid", "ten bachoavanlieu": "sname", "ma vanlieu165": "tids",
    "ten vanlieu165": "tname", "trang thai": "status", "nguoi ghep": "by", "luc (utc)": "at",
    "luc": "at",
}  # fmt: skip


class MappingSheet(Protocol):
    def values(self) -> list[list[str]]:
        """Every cell of the tab; [] when it does not exist yet."""

    def update_rows(self, rows: dict[int, list[str]]) -> None:
        """Overwrite these 1-based rows (columns A..)."""

    def append_rows(self, rows: list[list[str]]) -> None:
        """Add rows at the end, creating the tab with HEADER if missing."""


@dataclass(frozen=True)
class SheetMapping:
    sid: int
    target_ids: tuple[int, ...]
    status: str
    by: str
    at: datetime
    source_name: str = ""
    target_name: str = ""


@dataclass
class SyncResult:
    pulled: int = 0  # local rows changed from the sheet
    removed: int = 0  # local rows deleted because the sheet says removed
    pushed: int = 0  # sheet rows written
    problems: list[str] = field(default_factory=list)

    def format_vi(self) -> str:
        s = f"Bảng ánh xạ: lấy về {self.pulled}, xóa {self.removed}, đẩy lên {self.pushed}."
        if self.problems:
            s += " " + "; ".join(self.problems[:5])
        return s


# --- rows <-> records ------------------------------------------------------------------


def to_row(m: SheetMapping) -> list[str]:
    return [
        str(m.sid), m.source_name, ",".join(str(i) for i in m.target_ids), m.target_name,
        m.status, m.by, ensure_utc(m.at).isoformat(timespec="seconds"),
    ]  # fmt: skip


def from_local(r: NameMapping) -> SheetMapping:
    ids = tuple(r.target_ids or ([r.target_variant_id] if r.target_variant_id else []))
    return SheetMapping(
        r.source_variant_id, ids, r.status, r.by or "", ensure_utc(r.at),
        r.source_name or "", r.target_name or "",
    )  # fmt: skip


def parse_rows(values: list[list[str]]) -> tuple[dict[int, tuple[int, SheetMapping]], list[str]]:
    """{source id: (1-based row, mapping)}; a later row of the same item wins."""
    problems: list[str] = []
    cols = None
    start = 0
    for i, row in enumerate(values[:5]):
        found = {}
        for j, cell in enumerate(row):
            f = _FIELDS.get(" ".join(_ascii(cell or "").lower().split()))
            if f and f not in found:
                found[f] = j
        if {"sid", "tids", "status", "at"} <= found.keys():
            cols, start = found, i + 1
            break
    if cols is None:
        if any(any((c or "").strip() for c in r) for r in values):
            problems.append("Tab bảng ánh xạ không có dòng tiêu đề đúng mẫu.")
        return {}, problems

    def cell(row, f):
        j = cols.get(f)
        return (row[j] or "").strip() if j is not None and j < len(row) else ""

    out: dict[int, tuple[int, SheetMapping]] = {}
    for n, row in enumerate(values[start:], start=start + 1):
        raw = cell(row, "sid")
        if not raw:
            continue
        try:
            sid = int(raw)
            ids = tuple(int(x) for x in cell(row, "tids").replace(";", ",").split(",") if x.strip())
            at = datetime.fromisoformat(cell(row, "at"))
            at = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
        except ValueError:
            problems.append(f"Dòng {n}: mã hoặc thời gian không đọc được, bỏ qua.")
            continue
        status = cell(row, "status")
        if status not in STATUSES:
            problems.append(f"Dòng {n}: trạng thái \"{status}\" lạ, bỏ qua.")
            continue
        out[sid] = (n, SheetMapping(sid, ids, status, cell(row, "by"), at,
                                    cell(row, "sname"), cell(row, "tname")))  # fmt: skip
    return out, problems


def _wins(a: SheetMapping, b: SheetMapping) -> bool:
    """Does a beat b?"""
    return ((a.status in PERSON), a.at) > ((b.status in PERSON), b.at)


def _same(a: SheetMapping, b: SheetMapping) -> bool:
    return a.status == b.status and a.target_ids == b.target_ids


def _apply_local(session: Session, m: SheetMapping) -> None:
    main = m.target_ids[0] if m.target_ids else 0
    row = repo.set_mapping(
        session, m.sid, main, m.status, m.by or "sheet", m.source_name or None,
        m.target_name or None, list(m.target_ids),
    )  # fmt: skip
    row.at = m.at


# --- sync ---------------------------------------------------------------------------------


def sync(session: Session, sheet: MappingSheet, now: datetime) -> SyncResult:
    """Merge the sheet and the local table both ways (see the module doc)."""
    res = SyncResult()
    remote, res.problems = parse_rows(sheet.values())
    local = {r.source_variant_id: r for r in session.scalars(select(NameMapping))}
    updates: dict[int, list[str]] = {}
    appends: list[list[str]] = []
    for sid in sorted(remote.keys() | local.keys()):
        r = remote.get(sid)
        lrow = local.get(sid)
        if r is None:
            appends.append(to_row(from_local(lrow)))
            continue
        n, s = r
        if lrow is None:
            if s.status != REMOVED:
                _apply_local(session, s)
                res.pulled += 1
            continue
        mine = from_local(lrow)
        if _same(mine, s):
            continue
        if not _wins(mine, s):  # the sheet's, or a tie
            if s.status == REMOVED:
                repo.remove_mapping(session, sid, s.by or "sheet")
                res.removed += 1
            else:
                _apply_local(session, s)
                res.pulled += 1
        else:
            updates[n] = to_row(mine)
    session.flush()
    if updates:
        sheet.update_rows(updates)
    if appends:
        sheet.append_rows(appends)
    res.pushed = len(updates) + len(appends)
    _save_info(session, now, res)
    return res


def push_one(session: Session, sheet: MappingSheet, sid: int, by: str, now: datetime) -> None:
    """Write one item's current mapping to the sheet; `removed` if it has none."""
    remote, _ = parse_rows(sheet.values())
    row = session.get(NameMapping, sid)
    if row is not None:
        m = from_local(row)
    else:
        old = remote.get(sid)
        m = SheetMapping(sid, (), REMOVED, by, ensure_utc(now), old[1].source_name if old else "")
    if sid in remote:
        sheet.update_rows({remote[sid][0]: to_row(m)})
    else:
        sheet.append_rows([to_row(m)])


def _save_info(session: Session, now: datetime, res: SyncResult) -> None:
    meta = session.get(AppMeta, _META_KEY) or AppMeta(key=_META_KEY)
    meta.value = {
        "at": ensure_utc(now).isoformat(), "pulled": res.pulled, "removed": res.removed,
        "pushed": res.pushed, "problems": res.problems,
    }  # fmt: skip
    session.merge(meta)
    session.flush()


def sync_info(session: Session) -> dict | None:
    meta = session.get(AppMeta, _META_KEY)
    return dict(meta.value) if meta and meta.value else None


# --- Google Sheets -------------------------------------------------------------------------


class GspreadMappingSheet:
    def __init__(self, sheet_id: str, tab_title: str, service_account_file):
        self.sheet_id = sheet_id
        self.tab_title = tab_title
        self.service_account_file = service_account_file
        self._book = None

    def _call(self, fn, *args, **kw):
        import gspread

        from .sheets import SheetError

        try:
            return fn(*args, **kw)
        except gspread.exceptions.APIError as exc:
            raise SheetError(f"Google Sheets báo lỗi: {exc}") from exc

    def _ws(self, create: bool = False):
        import gspread

        from .sheets import open_book

        if self._book is None:
            self._book = open_book(self.sheet_id, self.service_account_file, "sheet bảng ánh xạ")
        try:
            return self._book.worksheet(self.tab_title)
        except gspread.exceptions.WorksheetNotFound:
            if not create:
                return None
            ws = self._call(self._book.add_worksheet, self.tab_title, rows=100, cols=len(HEADER))
            self._call(ws.update, [HEADER], "A1", value_input_option="RAW")
            return ws

    def values(self) -> list[list[str]]:
        ws = self._call(self._ws)
        return [] if ws is None else self._call(ws.get_all_values)

    def update_rows(self, rows: dict[int, list[str]]) -> None:
        ws = self._call(self._ws, create=True)
        last = chr(ord("A") + len(HEADER) - 1)
        data = [{"range": f"A{n}:{last}{n}", "values": [v]} for n, v in sorted(rows.items())]
        self._call(ws.batch_update, data, value_input_option="RAW")

    def append_rows(self, rows: list[list[str]]) -> None:
        ws = self._call(self._ws, create=True)
        # RAW: ids stay text, a name like "=..." is not a formula.
        self._call(ws.append_rows, rows, value_input_option="RAW", table_range="A1")


def open_sheet(settings, service_account_file) -> GspreadMappingSheet:
    from .sheets import SheetError

    if not settings.sheets.mappings_id.strip():
        raise SheetError("chưa cấu hình file Google Sheet bảng ánh xạ (sheets.mappings_id)")
    return GspreadMappingSheet(
        settings.sheets.mappings_id.strip(), settings.sheets.mappings_tab, service_account_file
    )


def refresh(Session, settings, service_account_file, now: datetime) -> str | None:
    """Sync before a tool run; on failure the local table is used and a Vietnamese
    warning is returned."""
    from .sheets import SheetError

    try:
        sheet = open_sheet(settings, service_account_file)
        with Session() as session:
            res = sync(session, sheet, now)
            session.commit()
    except SheetError as exc:
        return f"Không đồng bộ được bảng ánh xạ với sheet ({exc}); dùng bảng trên máy này."
    if res.problems:
        return "Bảng ánh xạ trên sheet: " + "; ".join(res.problems[:5])
    return None


def main(argv: list[str] | None = None) -> int:
    from .config import load_settings
    from .db import make_engine, make_session_factory
    from .env import load_env
    from .sheets import SheetError

    env = load_env()
    settings = load_settings()
    Session = make_session_factory(make_engine(env.db_path))
    now = datetime.now(UTC)
    try:
        with Session() as session:
            res = sync(session, open_sheet(settings, env.google_service_account_file), now)
            session.commit()
    except SheetError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    print(f"{format_vn(now)} – {res.format_vi()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
