"""Tiny background job registry with log capture (setup, builds, flashes)."""
from __future__ import annotations

import subprocess
import threading
import time
import uuid
from typing import Callable


class Job:
    def __init__(self, name: str):
        self.id = uuid.uuid4().hex[:10]
        self.name = name
        self.status = "running"  # running | done | error
        self.log: list[str] = []
        self.started = time.time()
        self.ended: float | None = None
        self._lock = threading.Lock()

    def write(self, line: str) -> None:
        with self._lock:
            self.log.append(line.rstrip("\n"))
            if len(self.log) > 4000:
                del self.log[:1000]

    def to_dict(self, since: int = 0) -> dict:
        with self._lock:
            return {
                "id": self.id,
                "name": self.name,
                "status": self.status,
                "lines": self.log[since:],
                "next": len(self.log),
                "started": self.started,
                "ended": self.ended,
            }


JOBS: dict[str, Job] = {}


def start(name: str, fn: Callable[[Job], None]) -> Job:
    job = Job(name)
    JOBS[job.id] = job

    def runner():
        try:
            fn(job)
            if job.status == "running":
                job.status = "done"
        except Exception as e:  # noqa: BLE001
            job.write(f"ERROR: {e}")
            job.status = "error"
        finally:
            job.ended = time.time()

    threading.Thread(target=runner, daemon=True).start()
    return job


def run_cmd(job: Job, cmd: list[str], cwd=None, env=None) -> int:
    job.write("$ " + " ".join(str(c) for c in cmd))
    proc = subprocess.Popen(
        cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, errors="replace",
    )
    assert proc.stdout
    for line in proc.stdout:
        job.write(line)
    rc = proc.wait()
    job.write(f"[exit {rc}]")
    return rc
