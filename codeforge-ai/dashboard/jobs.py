"""Bounded background pipeline job controls for the local dashboard."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_COMMIT_LENGTH = 40
_LOCK = threading.RLock()
_PROCESSES: dict[str, subprocess.Popen] = {}


class JobError(ValueError):
    """A pipeline job request is invalid or unavailable."""


def _store_path(root: Path) -> Path:
    return root / ".codeforge" / "jobs.json"


def _read_jobs(root: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(_store_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _write_jobs(root: Path, jobs: list[dict[str, Any]]) -> None:
    target = _store_path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(jobs[-100:], indent=2) + "\n", encoding="utf-8")


def list_jobs(root: str | Path) -> list[dict[str, Any]]:
    base = Path(root).resolve(strict=True)
    with _LOCK:
        jobs = _read_jobs(base)
        changed = False
        for job in jobs:
            process = _PROCESSES.get(job["job_id"])
            if process is None:
                continue
            code = process.poll()
            if code is None:
                job["status"] = "running"
            elif job.get("status") not in {"cancelled"}:
                job["status"] = "completed" if code == 0 else "failed"
                job["exit_code"] = code
                job["finished_at"] = datetime.now(timezone.utc).isoformat()
                changed = True
                _PROCESSES.pop(job["job_id"], None)
        if changed:
            _write_jobs(base, jobs)
        return sorted(jobs, key=lambda item: item.get("started_at", ""), reverse=True)


def start_pipeline_job(
    root: str | Path,
    repository_path: str | Path,
    base_commit: str,
    *,
    count: int = 5,
) -> dict[str, Any]:
    base = Path(root).resolve(strict=True)
    repository = Path(repository_path).expanduser().resolve(strict=True)
    if not repository.is_dir():
        raise JobError("Repository path must be a local directory.")
    if len(base_commit) != _COMMIT_LENGTH or any(char not in "0123456789abcdef" for char in base_commit.lower()):
        raise JobError("Base commit must be a full 40-character hexadecimal SHA.")
    if isinstance(count, bool) or not 1 <= count <= 5:
        raise JobError("Task count must be between 1 and 5.")

    job_id = uuid.uuid4().hex[:12]
    output_root = base / "outputs" / "jobs" / job_id
    log_path = base / "evidence" / "jobs" / f"{job_id}.log"
    output_root.mkdir(parents=True, exist_ok=False)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, "-m", "pipeline.cli", "run",
        "--repo", str(repository), "--commit", base_commit,
        "--count", str(count), "--output", str(output_root / "tasks"),
        "--evidence", str(output_root / "evidence"),
        "--workspace", str(base / "workspace"),
    ]
    env = {
        key: value for key, value in os.environ.items()
        if key in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME", "VIRTUAL_ENV"}
    }
    env["PYTHONPATH"] = str(base)
    env.pop("OPENAI_API_KEY", None)
    env.pop("GEMINI_API_KEY", None)
    env.pop("GOOGLE_API_KEY", None)
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    try:
        with log_path.open("wb") as log_file:
            process = subprocess.Popen(
                command,
                cwd=base,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                shell=False,
                creationflags=flags,
                start_new_session=(os.name != "nt"),
            )
    except OSError as exc:
        raise JobError(f"Could not start the CodeForge CLI: {exc}") from exc

    record = {
        "job_id": job_id,
        "status": "running",
        "repository_path": str(repository),
        "base_commit": base_commit,
        "count": count,
        "output_dir": str(output_root),
        "log_path": str(log_path),
        "process_id": process.pid,
        "command": command,
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    with _LOCK:
        jobs = _read_jobs(base)
        jobs.append(record)
        _write_jobs(base, jobs)
        _PROCESSES[job_id] = process
    return record


def cancel_pipeline_job(root: str | Path, job_id: str) -> dict[str, Any]:
    base = Path(root).resolve(strict=True)
    with _LOCK:
        jobs = _read_jobs(base)
        record = next((item for item in jobs if item.get("job_id") == job_id), None)
        if record is None:
            raise JobError("Pipeline job was not found.")
        process = _PROCESSES.get(job_id)
        if record.get("status") != "running" or process is None or process.poll() is not None:
            raise JobError("Only a running job in this dashboard session can be cancelled.")
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    check=False,
                    capture_output=True,
                    timeout=10,
                    shell=False,
                )
                if process.poll() is None:
                    process.terminate()
            else:
                os.killpg(process.pid, signal.SIGTERM)
        except (OSError, subprocess.SubprocessError):
            process.terminate()
        record["status"] = "cancelled"
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        _write_jobs(base, jobs)
        _PROCESSES.pop(job_id, None)
        return record


def retry_pipeline_job(root: str | Path, job_id: str) -> dict[str, Any]:
    base = Path(root).resolve(strict=True)
    record = next((item for item in _read_jobs(base) if item.get("job_id") == job_id), None)
    if record is None:
        raise JobError("Pipeline job was not found.")
    if record.get("status") == "running":
        raise JobError("A running pipeline job cannot be retried.")
    return start_pipeline_job(
        base,
        record["repository_path"],
        record["base_commit"],
        count=record["count"],
    )


def read_job_events(log_path: str | Path) -> list[dict[str, Any]]:
    """Extract only actual JSONL progress events from a job's captured output."""

    path = Path(log_path)
    events: list[dict[str, Any]] = []
    try:
        if path.is_symlink() or path.stat().st_size > 8 * 1024 * 1024:
            return events
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-1000:]
    except OSError:
        return events
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and isinstance(record.get("event"), str):
            events.append(record)
    return events[-100:]
