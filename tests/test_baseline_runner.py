
from pathlib import Path

import pytest

from repository.baseline_runner import (
    BaselineRunnerConfig,
    BaselineRunnerError,
    _validated_test_paths,
    run_baseline_tests,
)
from repository.repo_mapper import enrich_repo_index
from repository.repo_scanner import scan_repository


def make_index(root: Path):
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_sample.py").write_text(
        "def test_sample():\n    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )
    return enrich_repo_index(scan_repository(root))


def test_execution_is_disabled_by_default(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    index = make_index(root)

    stage = run_baseline_tests(index, tmp_path / "evidence")

    assert stage.name == "baseline"
    assert stage.outcome == "skipped"
    assert stage.exit_code is None


def test_successful_python_baseline(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    index = make_index(root)

    stage = run_baseline_tests(
        index,
        tmp_path / "evidence",
        allow_execution=True,
    )

    assert stage.name == "baseline"
    assert stage.outcome == "passed"
    assert stage.exit_code == 0
    assert (tmp_path / "evidence" / "stdout.log").exists()
    assert (tmp_path / "evidence" / "stderr.log").exists()
    assert (tmp_path / "evidence" / "command.txt").exists()


def test_failing_python_baseline(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "tests").mkdir()
    (root / "tests" / "test_failure.py").write_text(
        "def test_failure():\n    assert False\n",
        encoding="utf-8",
    )
    index = enrich_repo_index(scan_repository(root))

    stage = run_baseline_tests(
        index,
        tmp_path / "evidence",
        allow_execution=True,
    )

    assert stage.outcome == "failed"
    assert stage.exit_code != 0


def test_no_python_tests_is_skipped(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    index = scan_repository(root)

    stage = run_baseline_tests(
        index,
        tmp_path / "evidence",
        allow_execution=True,
    )

    assert stage.outcome == "skipped"
    assert stage.exit_code is None


def test_baseline_uses_pytest_test_module_patterns_not_helpers(tmp_path):
    root = tmp_path / "repo"
    (root / "tests" / "typing").mkdir(parents=True)
    (root / "tests" / "test_feature.py").write_text("def test_feature(): pass\n", encoding="utf-8")
    (root / "tests" / "conftest.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "tests" / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "tests" / "typing" / "typing_prompt.py").write_text("VALUE = 1\n", encoding="utf-8")
    index = scan_repository(root)

    assert _validated_test_paths(root, index) == ("tests/test_feature.py",)


def test_evidence_directory_cannot_be_inside_repository(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    index = make_index(root)

    with pytest.raises(BaselineRunnerError):
        run_baseline_tests(
            index,
            root / "evidence",
            allow_execution=True,
        )


def test_runner_config_rejects_invalid_limits():
    with pytest.raises(ValueError):
        BaselineRunnerConfig(timeout_seconds=0)

    with pytest.raises(ValueError):
        BaselineRunnerConfig(max_output_bytes=-1)


def test_output_is_bounded(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    index = make_index(root)

    stage = run_baseline_tests(
        index,
        tmp_path / "evidence",
        allow_execution=True,
        config=BaselineRunnerConfig(max_output_bytes=128),
    )

    assert stage.outcome == "passed"
    stdout = (tmp_path / "evidence" / "stdout.log").read_text(
        encoding="utf-8"
    )
    assert len(stdout.encode("utf-8")) < 512

def test_test_code_cannot_modify_original_repository(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "tests").mkdir()

    (root / "tests" / "test_write.py").write_text(
        """
from pathlib import Path

def test_write_marker():
    Path("created-by-test.txt").write_text("modified", encoding="utf-8")
""",
        encoding="utf-8",
    )

    index = enrich_repo_index(scan_repository(root))

    stage = run_baseline_tests(
        index,
        tmp_path / "evidence",
        allow_execution=True,
    )

    assert stage.outcome == "passed"
    assert not (root / "created-by-test.txt").exists()


def test_timeout_returns_error_and_cleans_workspace(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "tests").mkdir()

    (root / "tests" / "test_slow.py").write_text(
        """
import time

def test_slow():
    time.sleep(10)
""",
        encoding="utf-8",
    )

    index = enrich_repo_index(scan_repository(root))
    evidence = tmp_path / "evidence"

    stage = run_baseline_tests(
        index,
        evidence,
        allow_execution=True,
        config=BaselineRunnerConfig(timeout_seconds=1),
    )

    assert stage.outcome == "error"
    assert "timed out" in stage.summary.lower()
    assert list(tmp_path.glob("codeforge-baseline-*")) == []


def test_workspace_file_limit_returns_error(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    index = make_index(root)

    (root / "README.md").write_text(
        "CodeForge test repository",
        encoding="utf-8",
    )

    # Re-scan so the index includes README.md.
    index = enrich_repo_index(scan_repository(root))

    stage = run_baseline_tests(
        index,
        tmp_path / "evidence",
        allow_execution=True,
        config=BaselineRunnerConfig(max_workspace_files=1),
    )

    assert stage.outcome == "error"
    assert "file-count limit" in stage.summary.lower()
