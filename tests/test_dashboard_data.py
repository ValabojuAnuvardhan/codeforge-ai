from __future__ import annotations

import json
import difflib
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "codeforge-ai"))

from dashboard.data import (  # noqa: E402
    dashboard_metrics,
    compare_task_patch,
    list_evidence_logs,
    list_task_packages,
    load_ui_settings,
    make_task_archive,
    save_ui_settings,
)


def _make_task(root: Path, task_id: str, *, local_passed: bool, reward: float | None):
    package = root / "generated_tasks" / task_id
    (package / "solution").mkdir(parents=True)
    (package / "task.toml").write_text('schema_version = "1.4"\n', encoding="utf-8")
    (package / "solution" / "reference.patch").write_text("example patch", encoding="utf-8")
    evidence = {
        "task_id": task_id,
        "title": f"Task {task_id}",
        "task_type": "feature",
        "source_repository": "https://github.com/pallets/click",
        "base_commit": "a" * 40,
        "local_validation": {"passed": local_passed},
        "harbor_validation": {
            "oracle": {"outcome": "completed" if reward is not None else "blocked", "reward": reward}
        },
    }
    (package / "evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
    return package


def test_task_inventory_and_metrics_use_only_recorded_results(tmp_path):
    _make_task(tmp_path, "one", local_passed=True, reward=1.0)
    _make_task(tmp_path, "two", local_passed=False, reward=None)
    incomplete = tmp_path / "generated_tasks" / "partial"
    incomplete.mkdir()
    (incomplete / "evidence.json").write_text('{"task_id":"partial"}', encoding="utf-8")

    tasks = list_task_packages(tmp_path)
    metrics = dashboard_metrics(tasks)

    assert [task["task_id"] for task in tasks] == ["one", "two"]
    assert metrics == {
        "repositories": 1,
        "tasks": 2,
        "local_validated": 1,
        "harbor_successful_runs": 1,
        "local_validation_rate": 50.0,
    }


def test_archive_includes_package_evidence_but_excludes_secret_files(tmp_path):
    package = _make_task(tmp_path, "archive", local_passed=False, reward=None)
    (package / ".env").write_text("TOKEN=do-not-export", encoding="utf-8")
    (package / "instruction.md").write_text("Task instructions", encoding="utf-8")
    task = list_task_packages(tmp_path)[0]

    archive = make_task_archive(task)

    import io

    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        names = set(zipped.namelist())
    assert f"{package.name}/evidence.json" in names
    assert f"{package.name}/instruction.md" in names
    assert not any(name.endswith("/.env") for name in names)


def test_log_search_data_is_bounded_to_actual_log_files(tmp_path):
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / "actual.log").write_text("actual run output", encoding="utf-8")
    logs = list_evidence_logs(tmp_path)

    assert len(logs) == 1
    assert logs[0]["content"] == "actual run output"
    assert logs[0]["relative_path"] == "evidence/actual.log"


def test_settings_never_persist_api_keys_or_unknown_fields(tmp_path):
    save_ui_settings(
        {
            "theme": "dark",
            "provider": "Gemini",
            "model": "gemini-test",
            "api_key": "sensitive-value",
            "unknown": "discard",
        },
        tmp_path,
    )

    settings = load_ui_settings(tmp_path)
    raw = (tmp_path / ".codeforge" / "ui-settings.json").read_text(encoding="utf-8")
    assert settings == {"theme": "dark", "provider": "Gemini", "model": "gemini-test"}
    assert "sensitive-value" not in raw


def test_patch_comparison_shows_actual_before_and_after_at_exact_base(tmp_path):
    repository = tmp_path / "source"
    (repository / "src").mkdir(parents=True)
    source_before = "VALUE = 'old'\n"
    source_after = "VALUE = 'new'\n"
    (repository / "src" / "sample.py").write_text(source_before, encoding="utf-8")
    subprocess.run(["git", "init", str(repository)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repository), "config", "user.name", "test"], check=True)
    subprocess.run(["git", "-C", str(repository), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-m", "base"], check=True, capture_output=True)
    commit = subprocess.run(["git", "-C", str(repository), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    patch = "".join(difflib.unified_diff(source_before.splitlines(keepends=True), source_after.splitlines(keepends=True), fromfile="a/src/sample.py", tofile="b/src/sample.py"))
    package = _make_task(tmp_path, "comparison", local_passed=False, reward=None)
    (package / "solution" / "reference.patch").write_text(patch, encoding="utf-8")
    task = next(item for item in list_task_packages(tmp_path) if item["task_id"] == "comparison")
    task["base_commit"] = commit

    comparison = compare_task_patch(task, repository)

    assert comparison["status"] == "ready"
    assert comparison["before"]["src/sample.py"] == source_before
    assert comparison["after"]["src/sample.py"] == source_after


def test_patch_comparison_refuses_a_different_base_commit(tmp_path):
    repository = tmp_path / "source"
    repository.mkdir()
    subprocess.run(["git", "init", str(repository)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repository), "config", "user.name", "test"], check=True)
    subprocess.run(["git", "-C", str(repository), "config", "user.email", "test@example.com"], check=True)
    (repository / "file.py").write_text("VALUE = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-m", "base"], check=True, capture_output=True)
    package = _make_task(tmp_path, "wrong-base", local_passed=False, reward=None)
    task = next(item for item in list_task_packages(tmp_path) if item["task_id"] == "wrong-base")

    result = compare_task_patch(task, repository)

    assert result["status"] == "base_mismatch"
