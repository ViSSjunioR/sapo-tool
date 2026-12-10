"""One background job at a time (tool 1 run, catalog download): they share the Chrome
profile and Sapo's rate limit, so never run two (docs/architecture.md)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime

log = logging.getLogger("sapo_tool.backend")

# fn() -> (message for the user, details dict)
JobFn = Callable[[], tuple[str, dict]]


class Busy(Exception):
    pass


class Jobs:
    def __init__(self, user_errors: tuple[type[Exception], ...] = ()):
        self._lock = threading.Lock()
        self._job: dict | None = None
        self._user_errors = user_errors
        self._seq = 0

    def status(self) -> dict | None:
        with self._lock:
            return dict(self._job) if self._job else None

    def start(self, kind: str, label: str, by: str, fn: JobFn, wait: bool = False) -> dict:
        with self._lock:
            if self._job and self._job["state"] == "running":
                raise Busy(f"Đang chạy: {self._job['label']} (do {self._job['by']}). Đợi xong rồi thử lại.")
            self._seq += 1
            self._job = {
                "id": self._seq, "kind": kind, "label": label, "by": by, "state": "running",
                "started_at": datetime.now(UTC).isoformat(), "finished_at": None,
                "message": None, "details": None,
            }  # fmt: skip
            job = dict(self._job)
        thread = threading.Thread(target=self._run, args=(job["id"], fn), daemon=True)
        thread.start()
        if wait:
            thread.join()
        return job

    def _run(self, job_id: int, fn: JobFn) -> None:
        try:
            message, details = fn()
            state = "done"
        except self._user_errors as exc:
            message, details, state = str(exc), None, "error"
        except Exception as exc:
            log.exception("job failed")
            message = f"Lỗi không mong đợi ({type(exc).__name__}): {exc}. Xem data/logs/backend.log."
            details, state = None, "error"
        with self._lock:
            if self._job and self._job["id"] == job_id:
                self._job.update(
                    state=state, message=message, details=details,
                    finished_at=datetime.now(UTC).isoformat(),
                )  # fmt: skip
