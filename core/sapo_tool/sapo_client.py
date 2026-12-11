"""Call Sapo's internal admin API from inside a logged-in browser profile.

Cookies stay inside the Chrome profile folder; nothing is exported. Requests are
sequential and spaced (~1/s). The client stops at once on an expired session or a
response that is not the expected JSON (CLAUDE.md conventions).

CLI:
  python -m sapo_tool.sapo_client --login   # open a window, log in to both stores by hand
  python -m sapo_tool.sapo_client --ping    # print variant counts of both stores
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from .config import Settings, load_settings
from .env import load_env


class SapoError(Exception):
    pass


class SessionExpired(SapoError):
    pass


# Shown after "Hết phiên đăng nhập Sapo": the UI has a button that opens the login window.
LOGIN_HINT = (
    "Bấm nút \"Đăng nhập Sapo\" trên giao diện "
    "(hoặc chạy: python -m sapo_tool.sapo_client --login)"
)


class BadResponse(SapoError):
    pass


class UncertainResult(SapoError):
    """A write was sent but we do not know whether Sapo applied it (network error, 5xx).
    Never retry blindly: look the result up first (decisions #8)."""


@dataclass(frozen=True)
class RawResponse:
    status: int
    url: str  # final URL after redirects
    content_type: str
    text: str


# (absolute url, query params) -> RawResponse. Real one wraps Playwright; tests fake it.
Transport = Callable[[str, dict[str, Any]], RawResponse]
# (absolute url, JSON body, extra headers) -> RawResponse
PostTransport = Callable[[str, dict[str, Any], dict[str, str]], RawResponse]

_RETRY_STATUSES = {429, 500, 502, 503, 504}
_LOGIN_MARKERS = ("/login", "/signin", "accounts.sapo.vn", "/authorization")


class Throttle:
    """Keeps at least `interval` seconds between requests (shared by all stores)."""

    def __init__(self, interval: float, clock=time.monotonic, sleep=time.sleep):
        self.interval = interval
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None:
            remaining = self.interval - (self._clock() - self._last)
            if remaining > 0:
                self._sleep(remaining)
        self._last = self._clock()


class SapoStore:
    def __init__(
        self,
        name: str,
        base_url: str,
        transport: Transport,
        throttle: Throttle,
        max_retries: int = 3,
        sleep=time.sleep,
        post_transport: PostTransport | None = None,
    ):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self._transport = transport
        self._post_transport = post_transport
        self._throttle = throttle
        self._max_retries = max_retries
        self._sleep = sleep

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> dict:
        url = self.base_url + path
        params = params or {}
        for attempt in range(self._max_retries + 1):
            self._throttle.wait()
            try:
                resp = self._transport(url, params)
            except SapoError:
                raise
            except Exception as exc:  # network error from the browser
                if attempt >= self._max_retries:
                    raise SapoError(f"[{self.name}] Lỗi mạng khi gọi {path}: {exc}") from exc
                self._sleep(2**attempt)
                continue

            if resp.status in (401, 403) or _looks_like_login(resp.url):
                raise SessionExpired(
                    f"[{self.name}] Hết phiên đăng nhập Sapo. "
                    + LOGIN_HINT
                )
            if resp.status in _RETRY_STATUSES and attempt < self._max_retries:
                self._sleep(2**attempt)
                continue
            if resp.status != 200:
                raise BadResponse(f"[{self.name}] {path} trả về HTTP {resp.status}")
            if "json" not in resp.content_type.lower():
                # Sapo serves the HTML login page with 200 when the session is gone.
                raise SessionExpired(
                    f"[{self.name}] {path} không trả JSON (có thể đã hết phiên). "
                    + LOGIN_HINT
                )
            try:
                data = json.loads(resp.text)
            except json.JSONDecodeError as exc:
                raise BadResponse(f"[{self.name}] {path} trả JSON hỏng") from exc
            if not isinstance(data, dict):
                raise BadResponse(f"[{self.name}] {path} trả JSON sai cấu trúc")
            return data
        raise SapoError(f"[{self.name}] {path} lỗi sau {self._max_retries} lần thử")

    def post_json(
        self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> dict:
        """One POST, never retried (creating an order is not idempotent)."""
        if self._post_transport is None:
            raise SapoError(f"[{self.name}] chưa hỗ trợ gửi dữ liệu")
        self._throttle.wait()
        try:
            resp = self._post_transport(self.base_url + path, body, headers or {})
        except Exception as exc:
            raise UncertainResult(
                f"[{self.name}] Lỗi mạng khi gửi {path}: {exc}. Không rõ Sapo đã nhận chưa."
            ) from exc
        if resp.status in (401, 403) or _looks_like_login(resp.url):
            raise SessionExpired(
                f"[{self.name}] Hết phiên đăng nhập Sapo. "
                + LOGIN_HINT
            )
        data = None
        if "json" in resp.content_type.lower():
            try:
                data = json.loads(resp.text)
            except json.JSONDecodeError:
                data = None
        if resp.status >= 500:
            said = _error_text(data, resp.text if data is not None else "")
            raise UncertainResult(
                f"[{self.name}] {path} trả về HTTP {resp.status}"
                + (f" ({said})" if said else "")
                + ". Không rõ Sapo đã nhận chưa."
            )
        if resp.status not in (200, 201):
            raise BadResponse(f"[{self.name}] Sapo từ chối ({resp.status}): {_error_text(data, resp.text)}")
        if not isinstance(data, dict):
            raise UncertainResult(f"[{self.name}] {path} trả kết quả không đọc được.")
        return data

    def get_pages(
        self, path: str, key: str, params: dict[str, Any] | None = None, limit: int = 250
    ) -> Iterator[dict]:
        """Yield every item of a paged list endpoint (`page`, `limit`, `metadata.total`)."""
        params = dict(params or {})
        page, seen, total = 1, 0, None
        while True:
            data = self.get_json(path, {**params, "page": page, "limit": limit})
            items = data.get(key)
            if not isinstance(items, list):
                raise BadResponse(f"[{self.name}] {path} thiếu danh sách '{key}'")
            meta_total = (data.get("metadata") or {}).get("total")
            if isinstance(meta_total, int):
                total = meta_total
            yield from items
            seen += len(items)
            if len(items) < limit or (total is not None and seen >= total):
                return
            page += 1

    def count(self, path: str) -> int:
        data = self.get_json(path, {"page": 1, "limit": 1})
        total = (data.get("metadata") or {}).get("total")
        if not isinstance(total, int):
            raise BadResponse(f"[{self.name}] {path} thiếu metadata.total")
        return total


def _error_text(data: Any, text: str) -> str:
    """Sapo errors look like {"error": "..."} or {"errors": {"field": ["..."]}}."""
    if isinstance(data, dict):
        if isinstance(data.get("error"), str):
            return data["error"]
        errs = data.get("errors")
        if isinstance(errs, dict):
            return "; ".join(f"{k}: {', '.join(map(str, v)) if isinstance(v, list) else v}"
                             for k, v in errs.items())  # fmt: skip
        if errs:
            return str(errs)[:300]
    return (text or "")[:300]


def _looks_like_login(url: str) -> bool:
    return any(m in url.lower() for m in _LOGIN_MARKERS)


class SapoBrowser:
    """Persistent Playwright context on the tool's own Chrome profile."""

    def __init__(self, settings: Settings, profile_dir: Path, headless: bool = True):
        self.settings = settings
        self.profile_dir = profile_dir
        self.headless = headless
        self._pw = None
        self.context = None
        self.throttle = Throttle(settings.sapo.request_interval_seconds)

    def __enter__(self) -> Self:
        from playwright.sync_api import sync_playwright

        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        try:
            # Installed Chrome, the same binary as --login, so the saved session is readable.
            self.context = self._pw.chromium.launch_persistent_context(
                str(self.profile_dir),
                channel=self.settings.sapo.browser_channel or None,
                headless=self.headless,
            )
        except Exception as exc:
            self._pw.stop()
            raise SapoError(
                "Không mở được hồ sơ trình duyệt của tool (có thể cửa sổ tool khác đang mở): "
                f"{exc}"
            ) from exc
        return self

    def __exit__(self, *exc) -> None:
        if self.context is not None:
            self.context.close()
        if self._pw is not None:
            self._pw.stop()

    def _transport(self, url: str, params: dict[str, Any]) -> RawResponse:
        r = self.context.request.get(url, params=params, headers={"Accept": "application/json"})
        return RawResponse(
            status=r.status,
            url=r.url,
            content_type=r.headers.get("content-type", ""),
            text=r.text(),
        )

    def _post_transport(self, url: str, body: dict[str, Any], headers: dict[str, str]) -> RawResponse:
        r = self.context.request.post(
            url, data=json.dumps(body),
            headers={"Accept": "application/json", "Content-Type": "application/json", **headers},
        )  # fmt: skip
        return RawResponse(
            status=r.status,
            url=r.url,
            content_type=r.headers.get("content-type", ""),
            text=r.text(),
        )

    def store(self, which: str) -> SapoStore:
        cfg = getattr(self.settings.stores, which)
        return SapoStore(
            cfg.name,
            cfg.base_url,
            self._transport,
            self.throttle,
            max_retries=self.settings.sapo.max_retries,
            post_transport=self._post_transport,
        )


_CHROME_CANDIDATES = (
    Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
    / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
    / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("LOCALAPPDATA", ".")) / "Google/Chrome/Application/chrome.exe",
)


def find_chrome() -> Path:
    for p in _CHROME_CANDIDATES:
        if p.is_file():
            return p
    raise SapoError("Không tìm thấy Google Chrome trên máy. Hãy cài Chrome.")


def open_login_window(settings: Settings, profile_dir: Path) -> subprocess.Popen:
    """Open an ordinary Chrome window on the tool profile at both stores' admin pages;
    a person logs in by hand, then closes the window to save the session. Returns at
    once (the UI watches the process)."""
    profile_dir.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        [
            str(find_chrome()),
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            settings.stores.source.base_url + "/admin",
            settings.stores.target.base_url + "/admin",
        ]
    )


def _login(settings: Settings, profile_dir: Path) -> None:
    """Open an ordinary Chrome window on the tool profile; a person logs in by hand."""
    proc = open_login_window(settings, profile_dir)
    print("Đã mở Chrome (hồ sơ riêng của tool). Đăng nhập cả 2 cửa hàng Sapo,")
    print("rồi ĐÓNG HẲN cửa sổ Chrome đó để lưu phiên. Đang chờ...")
    started = time.monotonic()
    proc.wait()
    if time.monotonic() - started < 5:
        print(
            "Chrome đóng ngay: có thể một cửa sổ dùng hồ sơ này đang mở sẵn. "
            "Đóng nó rồi chạy lại."
        )
        return
    print("Đã lưu phiên đăng nhập. Thử: python -m sapo_tool.sapo_client --ping")


def _ping(settings: Settings, profile_dir: Path, headless: bool) -> int:
    with SapoBrowser(settings, profile_dir, headless=headless) as b:
        for which in ("source", "target"):
            store = b.store(which)
            print(f"{store.name}: {store.count('/admin/variants.json'):,} variant")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m sapo_tool.sapo_client")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--login", action="store_true", help="mở cửa sổ để đăng nhập Sapo")
    group.add_argument("--ping", action="store_true", help="kiểm tra phiên: đếm variant")
    parser.add_argument("--headed", action="store_true", help="hiện cửa sổ khi --ping")
    args = parser.parse_args(argv)

    settings = load_settings()
    profile_dir = load_env().chrome_profile_dir
    try:
        if args.login:
            _login(settings, profile_dir)
            return 0
        return _ping(settings, profile_dir, headless=not args.headed)
    except SapoError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
