"""Read the bank statement sheet (Google Sheets, service account).

CLI (read-only):
  python -m sapo_tool.sheets --date 2026-12-08 [--sheet <id>]
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .config import StatementColumns
from .models import StatementLine, make_statement_lines
from .money import format_vnd, parse_vnd
from .timeutil import format_vn, parse_cash_time, parse_statement_time, vn_date_of


class SheetError(Exception):
    pass


@dataclass(frozen=True)
class RowProblem:
    row: int
    message: str


_SHEET_LINK = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]{20,})")
_SHEET_ID = re.compile(r"^[A-Za-z0-9_-]{20,}$")


def sheet_id_from_link(text: str) -> str:
    """Accept a Google Sheets link or a bare ID."""
    text = text.strip()
    m = _SHEET_LINK.search(text)
    if m:
        return m.group(1)
    if _SHEET_ID.match(text):
        return text
    raise SheetError("Link sheet sao kê không hợp lệ (cần link docs.google.com/spreadsheets/d/...)")


def col_index(letter: str) -> int:
    """'A' -> 0, 'AA' -> 26."""
    n = 0
    for ch in letter.strip().upper():
        if not "A" <= ch <= "Z":
            raise ValueError(f"Cột không hợp lệ: {letter!r}")
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _cell(row: list[str], idx: int) -> str:
    return row[idx].strip() if idx < len(row) and row[idx] is not None else ""


def _parse_time(text: str, day: date, kind: str):
    return parse_cash_time(text, day) if kind == "cash" else parse_statement_time(text)


def parse_statement_rows(
    values: list[list[str]], day: date, columns: StatementColumns, kind: str = "transfer"
) -> tuple[list[StatementLine], list[RowProblem]]:
    """Keep incoming-money rows of `day`. Header and empty rows are skipped silently;
    rows that have a credit amount but cannot be read are reported as problems.
    kind "cash": the cash tab, where the time may be rough or missing (decisions #28)."""
    where = "Tab Tiền mặt, " if kind == "cash" else ""
    i_time = col_index(columns.time)
    i_desc = col_index(columns.description)
    i_credit = col_index(columns.credit)
    i_status = col_index(columns.status)

    picked: list[tuple] = []
    problems: list[RowProblem] = []
    for n, row in enumerate(values, start=1):
        credit_text = _cell(row, i_credit)
        time_text = _cell(row, i_time)
        if not credit_text:
            continue  # empty row or outgoing money
        try:
            amount = parse_vnd(credit_text)
        except (ValueError, TypeError):
            if n == 1 or not time_text:
                continue  # header
            problems.append(RowProblem(n, f"{where}số tiền không đọc được: {credit_text!r}"))
            continue
        if amount <= 0:
            continue
        try:
            t = _parse_time(time_text, day, kind)
        except ValueError:
            problems.append(RowProblem(n, f"{where}giờ không đọc được: {time_text!r}"))
            continue
        if vn_date_of(t) != day:
            if kind == "cash":
                # The cash tab is typed by hand: a wrong date is a mistake, not old data.
                problems.append(RowProblem(
                    n, f"{where}ngày {vn_date_of(t):%d-%m-%Y} khác ngày đang xem "
                    f"{day:%d-%m-%Y}, bỏ qua dòng này"))  # fmt: skip
            continue
        picked.append((n, t, amount, _cell(row, i_desc), _cell(row, i_status)))
    return make_statement_lines(picked, kind), problems


def open_book(sheet_id: str, service_account_file: Path | None, what: str = "sheet sao kê"):
    """The spreadsheet, with Google errors turned into SheetError (Vietnamese)."""
    import gspread

    if service_account_file is None:
        raise SheetError("Chưa khai báo GOOGLE_SERVICE_ACCOUNT_FILE trong .env")
    if not service_account_file.exists():
        raise SheetError("Không tìm thấy file service account khai báo trong .env")
    try:
        gc = gspread.service_account(filename=str(service_account_file))
        return gc.open_by_key(sheet_id)
    except gspread.exceptions.SpreadsheetNotFound as exc:
        raise SheetError(
            f"Không mở được {what}: sai ID hoặc chưa share cho email service account"
        ) from exc
    except PermissionError as exc:
        # gspread raises a bare PermissionError on 403; the APIError is the cause.
        cause = exc.__cause__
        if cause is not None and "has not been used in project" in str(cause):
            raise SheetError(
                "Google Sheets API chưa được bật cho project của service account. "
                "Vào Google Cloud → APIs & Services → Library → bật Google Sheets API, "
                "chờ vài phút rồi thử lại."
            ) from exc
        raise SheetError(
            f"Không có quyền mở {what}: hãy share sheet (Editor) cho email service account"
        ) from exc
    except gspread.exceptions.APIError as exc:
        raise SheetError(f"Google Sheets báo lỗi: {exc}") from exc


def open_worksheet(
    sheet_id: str, tab_gid: int, service_account_file: Path | None, title: str | None = None
):
    """The tab with `tab_gid`, or the tab named `title` when given (None if that
    tab does not exist)."""
    import gspread

    book = open_book(sheet_id, service_account_file)
    try:
        if title is not None:
            try:
                return book.worksheet(title)
            except gspread.exceptions.WorksheetNotFound:
                return None
        return book.get_worksheet_by_id(tab_gid)
    except gspread.exceptions.WorksheetNotFound as exc:
        raise SheetError(f"Sheet sao kê không có tab gid={tab_gid}") from exc
    except gspread.exceptions.APIError as exc:
        raise SheetError(f"Google Sheets báo lỗi: {exc}") from exc


class LiveStatement:
    """The statement sheet of one day, for tool 2: find a line by its key and write
    column F (decisions #18) and, if enabled, G. Rows may move while people edit the
    sheet, so the row is checked again right before each write."""

    def __init__(self, ws, day: date, columns: StatementColumns, kind: str = "transfer"):
        self.ws = ws
        self.day = day
        self.columns = columns
        self.kind = kind
        self._by_key: dict[str, StatementLine] | None = None

    def _values(self, fn, *args):
        import gspread

        try:
            return fn(*args)
        except gspread.exceptions.APIError as exc:
            raise SheetError(f"Google Sheets báo lỗi: {exc}") from exc

    def reload(self) -> None:
        lines, _ = parse_statement_rows(
            self._values(self.ws.get_all_values), self.day, self.columns, self.kind
        )
        self._by_key = {x.key: x for x in lines}

    def find(self, key: str) -> StatementLine | None:
        if self._by_key is None:
            self.reload()
        return self._by_key.get(key)

    def _row_matches(self, line: StatementLine) -> bool:
        row = self._values(self.ws.row_values, line.row)
        try:
            amount = parse_vnd(_cell(row, col_index(self.columns.credit)))
            t = _parse_time(_cell(row, col_index(self.columns.time)), self.day, self.kind)
        except (ValueError, TypeError):
            return False
        desc = " ".join(_cell(row, col_index(self.columns.description)).split())
        return t == line.time_utc and amount == line.amount and desc == " ".join(
            line.description.split()
        )

    def read(self, key: str, letters: list[str]) -> dict[str, str]:
        """Cells of this line read fresh from the sheet (not the cached copy)."""
        line = self.find(key)
        if line is not None and not self._row_matches(line):
            self.reload()
            line = self.find(key)
        if line is None:
            raise SheetError("Dòng sao kê không còn trên sheet (bị xóa hoặc sửa).")
        row = self._values(self.ws.row_values, line.row)
        return {x: _cell(row, col_index(x)).strip() for x in letters}

    def write(self, key: str, cells: dict[str, str]) -> None:
        """cells: column letter -> value, e.g. {"F": "Đã tạo"}."""
        line = self.find(key)
        if line is not None and not self._row_matches(line):
            self.reload()
            line = self.find(key)
        if line is None:
            raise SheetError("Dòng sao kê không còn trên sheet (bị xóa hoặc sửa).")
        for letter, value in cells.items():
            self._values(self.ws.update_cell, line.row, col_index(letter) + 1, value)


def open_live_statement(
    sheet_id: str, tab_gid: int, day: date, columns: StatementColumns, service_account_file,
    cash_tab_title: str | None = None,
) -> LiveStatement:
    """The statement tab, or the cash tab when `cash_tab_title` is given."""
    ws = open_worksheet(sheet_id, tab_gid, service_account_file, cash_tab_title)
    if ws is None:
        raise SheetError(f"Sheet sao kê không có tab \"{cash_tab_title}\"")
    return LiveStatement(ws, day, columns, "cash" if cash_tab_title else "transfer")


def read_statement(
    sheet_id: str,
    tab_gid: int,
    day: date,
    columns: StatementColumns,
    service_account_file: Path | None,
    cash_tab_title: str | None = None,
) -> tuple[list[StatementLine], list[RowProblem]]:
    """Statement tab lines, then cash tab lines (if the tab exists, decisions #28)."""
    import gspread

    def values(ws):
        try:
            return ws.get_all_values()
        except gspread.exceptions.APIError as exc:
            raise SheetError(f"Google Sheets báo lỗi: {exc}") from exc

    ws = open_worksheet(sheet_id, tab_gid, service_account_file)
    lines, problems = parse_statement_rows(values(ws), day, columns)
    if cash_tab_title:
        cash_ws = open_worksheet(sheet_id, tab_gid, service_account_file, cash_tab_title)
        if cash_ws is not None:
            cash, cash_problems = parse_statement_rows(values(cash_ws), day, columns, "cash")
            lines += cash
            problems += cash_problems
    return lines, problems


def main(argv: list[str] | None = None) -> int:
    from .config import load_settings
    from .env import load_env

    parser = argparse.ArgumentParser(prog="python -m sapo_tool.sheets")
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    parser.add_argument("--sheet", help="ID file sao kê (mặc định lấy trong settings.yaml)")
    args = parser.parse_args(argv)

    st = load_settings().sheets.statement
    try:
        lines, problems = read_statement(
            sheet_id_from_link(args.sheet) if args.sheet else st.default_id,
            st.tab_gid,
            args.date,
            st.columns,
            load_env().google_service_account_file,
            st.cash_tab_title,
        )
    except SheetError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2

    cash = sum(1 for x in lines if x.kind == "cash")
    print(f"Ngày {args.date:%d-%m-%Y}: {len(lines)} dòng tiền vào ({cash} dòng tiền mặt), "
          f"tổng {format_vnd(sum(x.amount for x in lines))} đ")
    if lines:
        times = [x.time_utc for x in lines]
        print(f"Sớm nhất {format_vn(min(times))} · muộn nhất {format_vn(max(times))}")
    for p in problems:
        print(f"  Dòng {p.row}: {p.message}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
