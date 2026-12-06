from __future__ import annotations

import difflib
import json
from pathlib import Path

from pipeline.validation import validate_task_locally


def _fixture_repository_and_task(tmp_path: Path, *, patch_text: str | None = None):
    repository = tmp_path / "repository"
    source = repository / "src"
    source.mkdir(parents=True)
    original = 'def feature_value():\n    return "old"\n\ndef stable_value():\n    return "stable"\n'
    solution = original.replace('return "old"', 'return "new"')
    (source / "sample.py").write_text(original, encoding="utf-8")

    task = tmp_path / "task"
    feature = task / "tests" / "feature_tests"
    regression = task / "tests" / "regression_tests"
    patch_dir = task / "solution"
    feature.mkdir(parents=True)
    regression.mkdir(parents=True)
    patch_dir.mkdir(parents=True)
    (feature / "test_feature.py").write_text(
        "from sample import feature_value\n\n"
        "def test_feature_value_is_new():\n"
        "    assert feature_value() == 'new'\n",
        encoding="utf-8",
    )
    (regression / "test_regression.py").write_text(
        "from sample import stable_value\n\n"
        "def test_stable_value_is_unchanged():\n"
        "    assert stable_value() == 'stable'\n",
        encoding="utf-8",
    )
    patch = "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            solution.splitlines(keepends=True),
            fromfile="a/src/sample.py",
            tofile="b/src/sample.py",
        )
    )
    (patch_dir / "reference.patch").write_text(
        patch if patch_text is None else patch_text, encoding="utf-8"
    )
    return repository, task


def test_three_gates_prove_regression_nop_and_oracle_behavior(tmp_path):
    repository, task = _fixture_repository_and_task(tmp_path)
    events = []

    result = validate_task_locally(
        repository,
        task,
        tmp_path / "evidence",
        on_progress=lambda stage, payload: events.append((stage, payload)),
    )

    assert result["passed"] is True
    assert result["stages"]["baseline_regression"]["exit_code"] == 0
    assert result["stages"]["nop_feature"]["exit_code"] != 0
    assert result["stages"]["nop_feature"]["failed"] == 1
    assert result["patch_check"]["exit_code"] == 0
    assert result["patch_apply"]["exit_code"] == 0
    assert result["stages"]["oracle_feature"]["exit_code"] == 0
    assert result["stages"]["oracle_regression"]["exit_code"] == 0
    assert [name for name, _ in events] == [
        "baseline_regression", "nop_feature", "patch_check", "patch_apply",
        "oracle_feature", "oracle_regression",
    ]
    assert Path(result["external_evidence_path"]).is_file()
    assert json.loads((task / "evidence" / "local-validation.json").read_text())[
        "passed"
    ] is True


def test_invalid_patch_fails_patch_gate_and_skips_oracle_tests(tmp_path):
    repository, task = _fixture_repository_and_task(tmp_path, patch_text="not a patch\n")

    result = validate_task_locally(repository, task, tmp_path / "evidence")

    assert result["passed"] is False
    assert result["patch_check"]["exit_code"] != 0
    assert result["patch_apply"]["exit_code"] is None
    assert result["stages"]["oracle_feature"] is None
    assert result["stages"]["oracle_regression"] is None


def test_regression_failure_rejects_an_otherwise_applicable_patch(tmp_path):
    repository, task = _fixture_repository_and_task(tmp_path)
    regression = task / "tests" / "regression_tests" / "test_regression.py"
    regression.write_text(
        "from sample import stable_value\n\n"
        "def test_regression_failure():\n"
        "    assert stable_value() == 'changed'\n",
        encoding="utf-8",
    )

    result = validate_task_locally(repository, task, tmp_path / "evidence")

    assert result["stages"]["baseline_regression"]["exit_code"] != 0
    assert result["stages"]["oracle_regression"]["exit_code"] != 0
    assert result["passed"] is False


def test_subprocess_timeout_is_reported_without_a_fake_test_failure(tmp_path):
    repository, task = _fixture_repository_and_task(tmp_path)
    feature = task / "tests" / "feature_tests" / "test_feature.py"
    feature.write_text(
        "import time\n"
        "from sample import feature_value\n\n"
        "def test_slow_feature():\n"
        "    time.sleep(5)\n"
        "    assert feature_value() == 'new'\n",
        encoding="utf-8",
    )

    result = validate_task_locally(
        repository, task, tmp_path / "evidence", timeout_seconds=2
    )

    timed_out = result["stages"]["nop_feature"]
    assert timed_out["exit_code"] is None
    assert timed_out["failed"] == 0
    assert "Timed out after 2 seconds" in timed_out["output"]
    assert result["passed"] is False


def test_validation_workspace_is_removed_after_each_gate(tmp_path, monkeypatch):
    import repository.workspace_manager as workspace_manager

    repository, task = _fixture_repository_and_task(tmp_path)
    temporary_paths: list[Path] = []
    original_temporary_directory = workspace_manager.tempfile.TemporaryDirectory

    class TrackingTemporaryDirectory(original_temporary_directory):
        def __enter__(self):
            path = Path(super().__enter__())
            temporary_paths.append(path)
            return str(path)

    monkeypatch.setattr(workspace_manager.tempfile, "TemporaryDirectory", TrackingTemporaryDirectory)

    from pipeline.validation import validate_task_locally

    result = validate_task_locally(repository, task, tmp_path / "evidence")

    assert result["passed"] is True
    assert temporary_paths
    assert all(not path.exists() for path in temporary_paths)
