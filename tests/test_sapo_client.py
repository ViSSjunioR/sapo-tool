import json

import pytest

from sapo_tool.sapo_client import (
    BadResponse,
    RawResponse,
    SapoError,
    SapoStore,
    SessionExpired,
    Throttle,
)


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, params):
        self.calls.append((url, dict(params)))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def ok(data, url="https://x.mysapogo.com/admin/a.json"):
    return RawResponse(200, url, "application/json; charset=utf-8", json.dumps(data))


def store(responses, retries=2):
    t = FakeTransport(responses)
    s = SapoStore("x", "https://x.mysapogo.com/", t, Throttle(0), retries, sleep=lambda _: None)
    return s, t


def test_get_json_ok():
    s, t = store([ok({"a": 1})])
    assert s.get_json("/admin/a.json", {"q": 1}) == {"a": 1}
    assert t.calls == [("https://x.mysapogo.com/admin/a.json", {"q": 1})]


@pytest.mark.parametrize(
    "resp",
    [
        RawResponse(401, "https://x/admin/a.json", "application/json", "{}"),
        RawResponse(200, "https://accounts.sapo.vn/login?x", "text/html", "<html>"),
        RawResponse(200, "https://x/admin/a.json", "text/html", "<html>login</html>"),
    ],
)
def test_session_expired_stops(resp):
    s, t = store([resp, ok({})])
    with pytest.raises(SessionExpired):
        s.get_json("/admin/a.json")
    assert len(t.calls) == 1  # no retry


def test_retries_then_succeeds():
    s, t = store([RawResponse(502, "u", "text/html", ""), ConnectionError("boom"), ok({"a": 1})])
    assert s.get_json("/p") == {"a": 1}
    assert len(t.calls) == 3


def test_gives_up_after_retries():
    s, _ = store([RawResponse(503, "u", "", "")] * 3)
    with pytest.raises(BadResponse):
        s.get_json("/p")


def test_network_error_gives_up():
    s, _ = store([ConnectionError("x")] * 3)
    with pytest.raises(SapoError):
        s.get_json("/p")


@pytest.mark.parametrize("text", ["not json", "[1, 2]"])
def test_bad_json(text):
    s, _ = store([RawResponse(200, "u", "application/json", text)])
    with pytest.raises(BadResponse):
        s.get_json("/p")


def test_pages_until_short_page():
    s, t = store([ok({"orders": [1, 2]}), ok({"orders": [3, 4]}), ok({"orders": [5]})])
    assert list(s.get_pages("/o", "orders", {"f": 1}, limit=2)) == [1, 2, 3, 4, 5]
    assert [c[1]["page"] for c in t.calls] == [1, 2, 3]
    assert all(c[1]["f"] == 1 and c[1]["limit"] == 2 for c in t.calls)


def test_pages_stop_at_metadata_total():
    s, t = store([ok({"orders": [1, 2], "metadata": {"total": 4}}), ok({"orders": [3, 4]})])
    assert list(s.get_pages("/o", "orders", limit=2)) == [1, 2, 3, 4]
    assert len(t.calls) == 2


def test_pages_missing_key():
    s, _ = store([ok({"items": []})])
    with pytest.raises(BadResponse):
        list(s.get_pages("/o", "orders"))


def test_count():
    s, _ = store([ok({"variants": [], "metadata": {"total": 6164}})])
    assert s.count("/admin/variants.json") == 6164


def test_throttle_spaces_calls():
    now = [0.0]
    slept = []
    th = Throttle(1.0, clock=lambda: now[0], sleep=lambda d: (slept.append(d), now.__setitem__(0, now[0] + d)))
    th.wait()
    now[0] += 0.3
    th.wait()
    assert slept == [pytest.approx(0.7)]
