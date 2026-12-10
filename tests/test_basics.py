from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from sapo_tool.config import PROJECT_ROOT, ConfigError, load_settings
from sapo_tool.models import make_statement_lines, statement_key
from sapo_tool.money import format_vnd, line_amount, parse_vnd
from sapo_tool.timeutil import (
    format_vn,
    parse_sapo_time,
    parse_statement_time,
    to_sapo_iso,
    vn_date_of,
    vn_day_bounds,
)


# --- money ---
@pytest.mark.parametrize(
    "raw, expected",
    [
        ("276,000.00", 276000),
        ("1,276,000.00", 1276000),
        ("276000", 276000),
        ("276.000", 276000),
        ("1.276.000,00", 1276000),
        (" 50,000 đ ", 50000),
        (276000, 276000),
        (276000.0, 276000),
        (Decimal("276000.00"), 276000),
    ],
)
def test_parse_vnd(raw, expected):
    assert parse_vnd(raw) == expected


@pytest.mark.parametrize("raw", ["", "abc", "276,000.50", 1.5, "27,60,00"])
def test_parse_vnd_rejects(raw):
    with pytest.raises(ValueError):
        parse_vnd(raw)


@pytest.mark.parametrize("raw", [True, None, [1]])
def test_parse_vnd_rejects_types(raw):
    with pytest.raises(TypeError):
        parse_vnd(raw)


def test_line_amount_rounds_half_up():
    assert line_amount(Decimal("1.5"), 10001) == 15002  # 15001.5 -> 15002
    assert line_amount(Decimal(3), 26000) == 78000


def test_format_vnd():
    assert format_vnd(1276000) == "1.276.000"


# --- time ---
def test_statement_time_vn_to_utc():
    assert parse_statement_time("08-12-2026 08:15:30") == datetime(2026, 12, 8, 1, 15, 30, tzinfo=UTC)
    assert parse_statement_time("08/12/2026 06:00") == datetime(2026, 12, 7, 23, 0, tzinfo=UTC)


def test_statement_time_rejects_garbage():
    with pytest.raises(ValueError):
        parse_statement_time("2026-12-08")


def test_sapo_time_roundtrip():
    dt = parse_sapo_time("2026-12-08T10:41:16Z")
    assert dt == datetime(2026, 12, 8, 10, 41, 16, tzinfo=UTC)
    assert to_sapo_iso(dt) == "2026-12-08T10:41:16Z"


def test_vn_day_bounds_matches_sapo_doc():
    start, end = vn_day_bounds(date(2026, 12, 8))
    assert to_sapo_iso(start) == "2026-12-07T17:00:00Z"
    assert to_sapo_iso(end) == "2026-12-08T17:00:00Z"


def test_vn_date_and_format():
    dt = datetime(2026, 12, 7, 17, 30, tzinfo=UTC)
    assert vn_date_of(dt) == date(2026, 12, 8)
    assert format_vn(dt) == "08-12-2026 00:30:00"


# --- statement key ---
def test_statement_key_stable_and_whitespace_insensitive():
    t = datetime(2026, 12, 8, 1, 0, tzinfo=UTC)
    assert statement_key(t, 1000, "NGUYEN  VAN A") == statement_key(t, 1000, "NGUYEN VAN A ")
    assert statement_key(t, 1000, "A") != statement_key(t, 1001, "A")


def test_identical_lines_get_distinct_keys_independent_of_row():
    t = datetime(2026, 12, 8, 1, 0, tzinfo=UTC)
    first = make_statement_lines([(2, t, 1000, "A"), (3, t, 1000, "A")])
    # Same content shifted down by an inserted row above: same keys.
    shifted = make_statement_lines([(5, t, 1000, "A"), (6, t, 1000, "A")])
    assert first[0].key != first[1].key
    assert [x.key for x in first] == [x.key for x in shifted]


# --- config ---
def test_example_settings_load():
    s = load_settings(PROJECT_ROOT / "config" / "settings.example.yaml")
    assert s.stores.target.location_id == 785056
    assert s.matching.window_before_minutes == 60
    assert s.matching.fetch_overlap_minutes == 15


def test_missing_settings_message(tmp_path):
    with pytest.raises(ConfigError, match="settings.example.yaml"):
        load_settings(tmp_path / "nope.yaml")
