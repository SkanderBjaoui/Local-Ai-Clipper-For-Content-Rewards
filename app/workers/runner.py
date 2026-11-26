"""Single-worker background queue. Jobs are persisted via project.status, so they resume after a restart."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from sqlalchemy import select

from app import database
from app.models import ACTIVE_STATUSES, Clip, Project

log = logging.getLogger("clipforge.worker")


class JobRunner:
    def __init__(self) -> None:
        # One heavy job at a time: Whisper/FFmpeg already saturate CPU/GPU.
        self._pool: ThreadPoolExecutor | None = None
        self._pending: set[tuple] = set()
        self._lock = threading.Lock()
        self.enabled = True

    def start(self) -> None:
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="clipforge-worker")

    def shutdown(self) -> None:
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None

    def _submit(self, key: tuple, fn: Callable[[int], None], arg: int) -> bool:
        if not self.enabled:
            return False
        self.start()
        with self._lock:
            if key in self._pending:
                return False
            self._pending.add(key)

        def run() -> None:
            try:
                fn(arg)
            except Exception:  # noqa: BLE001
                log.exception("Background job %s crashed", key)
            finally:
                with self._lock:
                    self._pending.discard(key)

        assert self._pool is not None
        self._pool.submit(run)
        return True

    def submit_project(self, project_id: int) -> bool:
        from app.services.pipeline import run_project
        return self._submit(("project", project_id), run_project, project_id)

    def submit_rerender(self, clip_id: int) -> bool:
        from app.services.pipeline import rerender_clip
        return self._submit(("clip", clip_id), rerender_clip, clip_id)

    def resume_pending(self) -> int:
        """After a restart, re-queue anything that was mid-flight (stages skip finished work)."""
        n = 0
        with database.SessionLocal() as db:
            for pid in db.scalars(select(Project.id).where(Project.status.in_(ACTIVE_STATUSES))):
                n += self.submit_project(pid)
            for c in db.scalars(select(Clip).where(Clip.status == "rendering")):
                if c.project.status in ("completed", "failed"):  # orphaned re-render
                    c.status = "failed"
                    c.error = "Interrupted by a restart; use Regenerate subtitles to retry."
            db.commit()
        return n


runner = JobRunner()
