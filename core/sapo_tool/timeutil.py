"""Times are stored as aware UTC datetimes and shown in Vietnam time (UTC+7, no DST)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7), "ICT")

_STATEMENT_FORMATS = ("%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d/%m/%Y %H:%M")


def parse_statement_time(text: str) -> datetime:
    """Parse a statement time (VN local, 'dd-mm-yyyy hh:mm:ss') into UTC."""
    s = text.strip()
    for fmt in _STATEMENT_FORMATS:
        try:
            local = datetime.strptime(s, fmt)
        except ValueError:
            continue
        return local.replace(tzinfo=VN_TZ).astimezone(UTC)
    raise ValueError(f"Giờ sao kê không hợp lệ: {text!r}")


_CLOCK_FORMATS = ("%H:%M:%S", "%H:%M", "%Hh%M", "%Hh")


def parse_cash_time(text: str, day: date) -> datetime:
    """Time on the cash tab: a full statement time, or only a clock time on `day`, or
    empty (start of `day`). Market sales are written down roughly (decisions #28)."""
    s = text.strip()
    if not s:
        return datetime.combine(day, datetime.min.time(), VN_TZ).astimezone(UTC)
    try:
        return parse_statement_time(s)
    except ValueError:
        pass
    for fmt in _CLOCK_FORMATS:
        try:
            clock = datetime.strptime(s.lower(), fmt).time()
        except ValueError:
            continue
        return datetime.combine(day, clock, VN_TZ).astimezone(UTC)
    raise ValueError(f"Giờ bán không hợp lệ: {text!r}")


def parse_sapo_time(text: str) -> datetime:
    """Parse a Sapo ISO time such as '2026-12-08T10:41:16Z' into UTC."""
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError(f"Giờ Sapo thiếu múi giờ: {text!r}")
    return dt.astimezone(UTC)


def to_sapo_iso(dt: datetime) -> str:
    """UTC datetime -> '2026-12-07T17:00:00Z' for Sapo query params."""
    return ensure_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("Datetime must be timezone-aware")
    return dt.astimezone(UTC)


def vn_day_bounds(day: date) -> tuple[datetime, datetime]:
    """[start, end) of a Vietnam calendar day, in UTC."""
    start = datetime(day.year, day.month, day.day, tzinfo=VN_TZ).astimezone(UTC)
    return start, start + timedelta(days=1)


def vn_date_of(dt: datetime) -> date:
    return ensure_utc(dt).astimezone(VN_TZ).date()


def format_vn(dt: datetime) -> str:
    return ensure_utc(dt).astimezone(VN_TZ).strftime("%d-%m-%Y %H:%M:%S")
