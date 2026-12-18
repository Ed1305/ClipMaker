"""Background workers. Heavy work runs one job at a time per lane so a 4K export never starves
the UI or fights another export for the GPU encoder."""
from __future__ import annotations

import queue
import threading
import traceback
from typing import Callable

from . import db

_lanes: dict[str, "Lane"] = {}
_cancels: dict[str, threading.Event] = {}


class Lane:
    def __init__(self, name: str):
        self.name = name
        self.q: "queue.Queue[tuple[str, Callable]]" = queue.Queue()
        self.t = threading.Thread(target=self._loop, name=f"lane-{name}", daemon=True)
        self.t.start()

    def _loop(self):
        while True:
            job_id, fn = self.q.get()
            ev = _cancels.setdefault(job_id, threading.Event())
            if ev.is_set():
                set_job(job_id, status="cancelled")
                continue
            set_job(job_id, status="running", progress=0.0)
            try:
                result = fn(job_id, ev)
                set_job(job_id, status="done", progress=1.0, result_json=db.jdump(result or {}))
            except Exception as e:  # noqa
                from .ffmpeg import Cancelled
                if isinstance(e, Cancelled) or ev.is_set():
                    set_job(job_id, status="cancelled", error="Cancelled")
                else:
                    traceback.print_exc()
                    set_job(job_id, status="failed", error=str(e)[:2000])
            finally:
                _cancels.pop(job_id, None)


def lane(name: str) -> Lane:
    if name not in _lanes:
        _lanes[name] = Lane(name)
    return _lanes[name]


def set_job(job_id: str, **patch):
    patch["updated_at"] = db.now()
    db.update("jobs", job_id, patch)


def submit(kind: str, ref_id: str, fn: Callable, lane_name: str) -> str:
    job_id = db.new_id("job_")
    db.insert("jobs", {"id": job_id, "kind": kind, "ref_id": ref_id, "status": "queued", "progress": 0,
                       "detail": "", "error": None, "result_json": None, "created_at": db.now(),
                       "updated_at": db.now()})
    _cancels[job_id] = threading.Event()
    lane(lane_name).q.put((job_id, fn))
    return job_id


def cancel(job_id: str) -> bool:
    ev = _cancels.get(job_id)
    if ev:
        ev.set()
        return True
    return False


def cancel_ref(ref_id: str) -> int:
    n = 0
    for j in db.q("SELECT id FROM jobs WHERE ref_id=? AND status IN ('queued','running')", [ref_id]):
        n += cancel(j["id"])
    return n


def progress(job_id: str, p: float, detail: str | None = None):
    patch = {"progress": round(float(p), 4)}
    if detail is not None:
        patch["detail"] = detail
    set_job(job_id, **patch)
