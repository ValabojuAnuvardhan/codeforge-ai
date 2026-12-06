
import pytest

from repository.contracts import (
    RepoFile,
    RepoIndex,
    RepoSymbol,
    TaskCandidate,
    ValidationStage,
    ValidationReport,
)


@pytest.fixture
def sample_repo():
    files = (
        RepoFile(
            path="app.py",
            extension=".py",
            size_bytes=120,
            language="Python",
        ),
        RepoFile(
            path="tests/test_app.py",
            extension=".py",
            size_bytes=80,
            language="Python",
            is_test=True,
        ),
    )

    return RepoIndex(
        repository_path="/workspace/project",
        source_url="https://github.com/example/project.git",
        commit_sha="a" * 40,
        primary_language="Python",
        languages=("Python",),
        files=files,
        manifests=("pyproject.toml",),
        test_files=("tests/test_app.py",),
        symbols=(
            RepoSymbol(
                path="app.py",
                name="calculate",
                qualified_name="calculate",
                kind="function",
                line_start=1,
                line_end=5,
                signature="calculate(value: int)",
            ),
        ),
    )


def test_repo_index_contract(sample_repo):
    assert sample_repo.primary_language == "Python"
    assert len(sample_repo.files) == 2
    assert sample_repo.test_files == ("tests/test_app.py",)


def test_repo_index_rejects_duplicate_files():
    file = RepoFile("app.py", ".py", 10)

    with pytest.raises(ValueError):
        RepoIndex(
            repository_path="/workspace/project",
            source_url=None,
            commit_sha=None,
            primary_language=None,
            languages=(),
            files=(file, file),
            manifests=(),
            test_files=(),
            symbols=(),
        )


def test_repo_index_rejects_unknown_test_file():
    with pytest.raises(ValueError):
        RepoIndex(
            repository_path="/workspace/project",
            source_url=None,
            commit_sha=None,
            primary_language=None,
            languages=(),
            files=(),
            manifests=(),
            test_files=("tests/test_missing.py",),
            symbols=(),
        )


def test_repo_file_rejects_parent_traversal():
    with pytest.raises(ValueError):
        RepoFile("../outside.py", ".py", 10)


def test_repo_symbol_validates_line_range():
    with pytest.raises(ValueError):
        RepoSymbol(
            path="app.py",
            name="calculate",
            qualified_name="calculate",
            kind="function",
            line_start=10,
            line_end=5,
        )


def test_task_candidate_contract():
    task = TaskCandidate(
        task_id="task-001",
        title="Add input validation",
        description="Validate incoming numeric values.",
        task_type="feature",
        requirements=("Reject invalid input.",),
        acceptance_criteria=("Invalid values raise ValueError.",),
        target_files=("app.py",),
        test_strategy=("Add unit tests.",),
        rationale="Improve reliability.",
        difficulty="easy",
        source_commit_sha="a" * 40,
    )

    assert task.task_type == "feature"
    assert task.target_files == ("app.py",)


def test_task_candidate_requires_acceptance_criteria():
    with pytest.raises(ValueError):
        TaskCandidate(
            task_id="task-002",
            title="Example",
            description="Example task.",
            task_type="bugfix",
            requirements=("Fix the bug.",),
            acceptance_criteria=(),
            target_files=("app.py",),
            test_strategy=("Add regression test.",),
            rationale="Prevent regressions.",
            difficulty="medium",
            source_commit_sha="a" * 40,
        )


def test_task_candidate_rejects_out_of_scope_bug_fixes():
    with pytest.raises(ValueError, match="Only feature"):
        TaskCandidate(
            task_id="task-bugfix",
            title="Fix a defect",
            description="Repair existing behavior.",
            task_type="bugfix",
            requirements=("Correct the defect.",),
            acceptance_criteria=("The defect no longer occurs.",),
            target_files=("app.py",),
            test_strategy=("Add a regression test.",),
            rationale="Prevent the defect.",
            difficulty="easy",
            source_commit_sha="a" * 40,
        )


def test_validation_report_requires_all_three_gates():
    report = ValidationReport(
        task_id="task-001",
        repository_commit="a" * 40,
        stages=(
            ValidationStage(
                name="baseline",
                outcome="passed",
                exit_code=0,
                evidence_paths=("evidence/baseline.log",),
                summary="Original tests passed.",
            ),
            ValidationStage(
                name="patched",
                outcome="passed",
                exit_code=0,
                evidence_paths=("evidence/patched.log",),
                summary="Patched tests passed.",
            ),
            ValidationStage(
                name="feature_removed",
                outcome="failed",
                exit_code=1,
                evidence_paths=("evidence/ablation.log",),
                summary="Feature-specific tests failed.",
            ),
        ),
    )

    assert report.passed is True


def test_validation_report_rejects_false_success():
    report = ValidationReport(
        task_id="task-001",
        repository_commit="a" * 40,
        stages=(
            ValidationStage(
                name="baseline",
                outcome="passed",
                exit_code=0,
                evidence_paths=(),
                summary="Passed.",
            ),
            ValidationStage(
                name="patched",
                outcome="failed",
                exit_code=1,
                evidence_paths=(),
                summary="Failed.",
            ),
            ValidationStage(
                name="feature_removed",
                outcome="failed",
                exit_code=1,
                evidence_paths=(),
                summary="Failed.",
            ),
        ),
    )

    assert report.passed is False


def test_validation_report_rejects_duplicate_stages():
    stage = ValidationStage(
        name="baseline",
        outcome="passed",
        exit_code=0,
        evidence_paths=(),
        summary="Passed.",
    )

    with pytest.raises(ValueError):
        ValidationReport(
            task_id="task-001",
            repository_commit="a" * 40,
            stages=(stage, stage),
        )
