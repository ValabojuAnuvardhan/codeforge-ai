
"""Shared, versioned data contracts for the CodeForge AI pipeline.

These contracts connect repository intelligence, task synthesis,
reference implementation generation, and validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal


SCHEMA_VERSION = "1.0"


def _require_text(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string.")


def _validate_relative_path(value: str, field: str) -> None:
    _require_text(value, field)

    path = PurePosixPath(value)

    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{field} must be a safe relative path.")


@dataclass(frozen=True, slots=True)
class RepoFile:
    """A discovered repository file."""

    path: str
    extension: str
    size_bytes: int
    language: str | None = None
    is_test: bool = False
    is_generated: bool = False

    def __post_init__(self) -> None:
        _validate_relative_path(self.path, "path")

        if self.size_bytes < 0:
            raise ValueError("size_bytes cannot be negative.")


@dataclass(frozen=True, slots=True)
class RepoSymbol:
    """A source-code symbol discovered by the repository mapper."""

    path: str
    name: str
    qualified_name: str
    kind: Literal[
        "class",
        "function",
        "method",
        "interface",
        "enum",
        "variable",
        "unknown",
    ]
    line_start: int
    line_end: int
    signature: str | None = None

    def __post_init__(self) -> None:
        _validate_relative_path(self.path, "path")
        _require_text(self.name, "name")
        _require_text(self.qualified_name, "qualified_name")

        if self.line_start < 1 or self.line_end < self.line_start:
            raise ValueError("Invalid symbol line range.")


@dataclass(frozen=True, slots=True)
class RepoIndex:
    """Canonical repository inventory shared across pipeline stages."""

    repository_path: str
    source_url: str | None
    commit_sha: str | None

    primary_language: str | None
    languages: tuple[str, ...]

    files: tuple[RepoFile, ...]
    manifests: tuple[str, ...]
    test_files: tuple[str, ...]
    symbols: tuple[RepoSymbol, ...]

    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _require_text(self.repository_path, "repository_path")

        if self.schema_version != SCHEMA_VERSION:
            raise ValueError("Unsupported RepoIndex schema version.")

        if len(self.languages) != len(set(self.languages)):
            raise ValueError("languages must not contain duplicates.")

        if self.primary_language is not None:
            if self.primary_language not in self.languages:
                raise ValueError(
                    "primary_language must exist in languages."
                )

        file_paths = [item.path for item in self.files]

        if len(file_paths) != len(set(file_paths)):
            raise ValueError("Repository file paths must be unique.")

        for path in self.manifests:
            _validate_relative_path(path, "manifest path")

        for path in self.test_files:
            _validate_relative_path(path, "test file path")

        if not set(self.test_files).issubset(set(file_paths)):
            raise ValueError(
                "Every test file must exist in the repository inventory."
            )


@dataclass(frozen=True, slots=True)
class TaskCandidate:
    """A proposed engineering task generated from repository context."""

    task_id: str
    title: str
    description: str

    task_type: Literal[
        "feature",
        "requirement_change",
    ]

    requirements: tuple[str, ...]
    acceptance_criteria: tuple[str, ...]

    target_files: tuple[str, ...]
    test_strategy: tuple[str, ...]

    rationale: str
    difficulty: Literal["easy", "medium", "hard"]

    source_commit_sha: str
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        for field in (
            "task_id",
            "title",
            "description",
            "rationale",
            "source_commit_sha",
        ):
            _require_text(getattr(self, field), field)

        if not self.requirements:
            raise ValueError("A task needs at least one requirement.")

        if not self.acceptance_criteria:
            raise ValueError(
                "A task needs acceptance criteria."
            )

        if not self.test_strategy:
            raise ValueError("A task needs a test strategy.")

        if self.task_type not in {"feature", "requirement_change"}:
            raise ValueError(
                "Only feature and requirement_change tasks are in scope."
            )

        for path in self.target_files:
            _validate_relative_path(path, "target file")

        if self.schema_version != SCHEMA_VERSION:
            raise ValueError("Unsupported TaskCandidate schema version.")


@dataclass(frozen=True, slots=True)
class ValidationStage:
    """Evidence from one isolated validation state."""

    name: Literal[
        "baseline",
        "patched",
        "feature_removed",
    ]

    outcome: Literal[
        "passed",
        "failed",
        "error",
        "skipped",
    ]

    exit_code: int | None
    evidence_paths: tuple[str, ...]
    summary: str

    def __post_init__(self) -> None:
        _require_text(self.summary, "summary")

        if self.exit_code is not None and self.exit_code < 0:
            raise ValueError("exit_code cannot be negative.")

        for path in self.evidence_paths:
            _validate_relative_path(path, "evidence path")


@dataclass(frozen=True, slots=True)
class ValidationReport:
    """Three-state validation result for a generated task package."""

    task_id: str
    repository_commit: str

    stages: tuple[ValidationStage, ...]

    repair_attempts: int = 0
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _require_text(self.task_id, "task_id")
        _require_text(self.repository_commit, "repository_commit")

        if self.repair_attempts < 0:
            raise ValueError("repair_attempts cannot be negative.")

        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(
                "Unsupported ValidationReport schema version."
            )

        names = [stage.name for stage in self.stages]

        if len(names) != len(set(names)):
            raise ValueError("Validation stages must be unique.")

    @property
    def passed(self) -> bool:
        """True only when all three validation gates behave correctly."""

        outcomes = {
            stage.name: stage.outcome
            for stage in self.stages
        }

        return (
            outcomes.get("baseline") == "passed"
            and outcomes.get("patched") == "passed"
            and outcomes.get("feature_removed") == "failed"
        )
