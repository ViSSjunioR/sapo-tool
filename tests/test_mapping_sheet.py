from datetime import UTC, datetime

import pytest

from sapo_tool import repo
from sapo_tool.db import NameMapping, make_engine, make_session_factory
from sapo_tool.mapping_sheet import HEADER, parse_rows, push_one, sync

T0 = datetime(2026, 12, 11, 1, tzinfo=UTC)
T1 = datetime(2026, 12, 11, 2, tzinfo=UTC)


class FakeMappingSheet:
    def __init__(self, rows=None):
        self.rows = [list(HEADER), *(rows or [])]

    def values(self):
        return [list(r) for r in self.rows]

    def update_rows(self, rows):
        for n, v in rows.items():
            self.rows[n - 1] = list(v)

    def append_rows(self, rows):
        self.rows.extend(list(r) for r in rows)


def row(sid, tids, status, by, at, name="SP"):
    return [str(sid), name, tids, "", status, by, at.isoformat()]


@pytest.fixture
def session(tmp_path):
    with make_session_factory(make_engine(tmp_path / "a.db"))() as s:
        yield s


def _set(s, sid, tid, status, by, at, ids=None):
    m = repo.set_mapping(s, sid, tid, status, by, "SP", None, ids)
    m.at = at
    s.flush()


def test_first_sync_pushes_everything_then_nothing(session):
    _set(session, 1, 10, "auto", "claude", T0, [10, 11])
    _set(session, 2, 0, "hold", "claude", T0)
    sheet = FakeMappingSheet()
    r = sync(session, sheet, T1)
    assert r.pushed == 2 and r.pulled == 0
    got, problems = parse_rows(sheet.values())
    assert not problems and got[1][1].target_ids == (10, 11) and got[2][1].status == "hold"
    assert sync(session, sheet, T1).pushed == 0


def test_pull_from_sheet_and_person_beats_machine(session):
    _set(session, 1, 10, "confirmed", "sale01", T0)
    _set(session, 2, 20, "auto", "claude", T1)
    sheet = FakeMappingSheet([
        row(1, "12", "auto", "claude", T1),  # newer but a machine's: the sale's stays
        row(2, "21,22", "confirmed", "sale02", T0),  # older but a person's: wins
        row(3, "30", "confirmed", "sale02", T0),  # new here
    ])  # fmt: skip
    r = sync(session, sheet, T1)
    assert (r.pulled, r.pushed) == (2, 1)
    assert session.get(NameMapping, 1).target_variant_id == 10
    assert session.get(NameMapping, 2).target_ids == [21, 22]
    assert repo.mapping_lookup(session)(3) == 30
    assert parse_rows(sheet.values())[0][1][1].target_ids == (10,)


def test_later_person_decision_wins_and_removed_deletes(session):
    _set(session, 1, 10, "confirmed", "sale01", T0)
    _set(session, 2, 20, "confirmed", "sale01", T1)
    sheet = FakeMappingSheet([
        row(1, "", "removed", "sale02", T1),
        row(2, "", "removed", "sale02", T0),  # older removal: the local mapping wins
    ])  # fmt: skip
    r = sync(session, sheet, T1)
    assert r.removed == 1 and session.get(NameMapping, 1) is None
    assert session.get(NameMapping, 2).target_variant_id == 20
    assert parse_rows(sheet.values())[0][2][1].status == "confirmed"


def test_push_one_updates_or_marks_removed(session):
    sheet = FakeMappingSheet()
    _set(session, 1, 10, "confirmed", "sale01", T0)
    push_one(session, sheet, 1, "sale01", T0)
    repo.remove_mapping(session, 1, "sale01")
    session.flush()
    push_one(session, sheet, 1, "sale01", T1)
    got, _ = parse_rows(sheet.values())
    assert len(sheet.rows) == 2 and got[1][1].status == "removed"


def test_bad_rows_are_reported():
    sheet = FakeMappingSheet([["x", "", "", "", "auto", "", "nope"], row(2, "1", "weird", "a", T0)])
    got, problems = parse_rows(sheet.values())
    assert not got and len(problems) == 2
