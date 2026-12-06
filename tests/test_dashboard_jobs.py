from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "codeforge-ai"))

import dashboard.jobs as jobs  # noqa: E402


class FakeProcess:
    _next_pid = 2000

    def __init__(self, command, **kwargs):
        self.command = command
        self.kwargs = kwargs
        self.pid = FakeProcess._next_pid
        FakeProcess._next_pid += 1
        self.returncode = None
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15


def test_job_runs_existing_cli_without_a_shell_or_inheriting_api_keys(tmp_path, monkeypatch):
    repository = tmp_path / "repo"
    repository.mkdir()
    processes = []

    def popen(command, **kwargs):
        process = FakeProcess(command, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(jobs.subprocess, "Popen", popen)
    monkeypatch.setenv("GEMINI_API_KEY", "must-not-be-forwarded")

    started = jobs.start_pipeline_job(tmp_path, repository, "a" * 40, count=5)

    assert started["status"] == "running"
    assert processes[0].command[1:4] == ["-m", "pipeline.cli", "run"]
    assert processes[0].kwargs["shell"] is False
    assert "GEMINI_API_KEY" not in processes[0].kwargs["env"]
    assert Path(started["log_path"]).is_file()
    assert jobs.list_jobs(tmp_path)[0]["status"] == "running"


def test_jobs_can_cancel_running_work_and_retry_as_a_new_job(tmp_path, monkeypatch):
    repository = tmp_path / "repo"
    repository.mkdir()
    processes = []

    def popen(command, **kwargs):
        process = FakeProcess(command, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(jobs.subprocess, "Popen", popen)
    monkeypatch.setattr(jobs.subprocess, "run", lambda *args, **kwargs: None)

    first = jobs.start_pipeline_job(tmp_path, repository, "b" * 40)
    cancelled = jobs.cancel_pipeline_job(tmp_path, first["job_id"])
    assert cancelled["status"] == "cancelled"
    assert processes[0].terminated is True

    record = json.loads((tmp_path / ".codeforge" / "jobs.json").read_text())[0]
    record["status"] = "failed"
    (tmp_path / ".codeforge" / "jobs.json").write_text(json.dumps([record]), encoding="utf-8")
    retried = jobs.retry_pipeline_job(tmp_path, first["job_id"])

    assert retried["job_id"] != first["job_id"]
    assert retried["base_commit"] == first["base_commit"]
    assert retried["status"] == "running"


def test_invalid_commit_and_running_job_retry_are_rejected(tmp_path, monkeypatch):
    repository = tmp_path / "repo"
    repository.mkdir()

    import pytest

    with pytest.raises(jobs.JobError, match="40-character"):
        jobs.start_pipeline_job(tmp_path, repository, "short")

    monkeypatch.setattr(jobs.subprocess, "Popen", lambda command, **kwargs: FakeProcess(command, **kwargs))
    started = jobs.start_pipeline_job(tmp_path, repository, "c" * 40)
    with pytest.raises(jobs.JobError, match="cannot be retried"):
        jobs.retry_pipeline_job(tmp_path, started["job_id"])
