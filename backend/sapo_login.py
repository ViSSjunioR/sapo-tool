"""The "Đăng nhập Sapo" button: open the login window of the tool's Chrome profile on
the machine running the app, and tell the UI whether it is still open. While it is
open no Sapo job may start (they need the same profile)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class SapoLogin:
    def __init__(self, open_window: Callable[[], object], settle_seconds: float = 3.0):
        """open_window() -> a process object with poll() (subprocess.Popen)."""
        self._open = open_window
        self._settle = settle_seconds
        self._lock = threading.Lock()
        self._proc = None

    def is_open(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def start(self) -> dict:
        """Open the window (unless open already). If Chrome exits within a few seconds,
        it handed the pages to a window already open on this profile."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return {"state": "open"}
            self._proc = self._open()
        time.sleep(self._settle)
        with self._lock:
            if self._proc.poll() is not None:
                self._proc = None
                return {"state": "failed"}
        return {"state": "open"}

    def status(self) -> dict:
        with self._lock:
            if self._proc is None:
                return {"state": "none"}
            return {"state": "open" if self._proc.poll() is None else "closed"}

    def guard(self) -> str | None:
        if self.is_open():
            return ("Cửa sổ đăng nhập Sapo đang mở: đăng nhập xong rồi ĐÓNG HẲN cửa sổ Chrome "
                    "đó trước, sau đó thử lại.")  # fmt: skip
        return None
