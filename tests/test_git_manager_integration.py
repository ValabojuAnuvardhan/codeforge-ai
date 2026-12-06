
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from repository.git_manager import (
    CloneConfig,
    RepositoryError,
    clone_repository,
    _clone_local_repository_for_tests,
)


@pytest.fixture
def local_repository(tmp_path: Path) -> dict:
    """Create a temporary repository with two commits, branch and tag."""

    source = tmp_path / "source"
    source.mkdir()

    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=source,
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )
        return result.stdout.strip()

    git("init", "-b", "main")
    git("config", "user.name", "CodeForge Tests")
    git("config", "user.email", "tests@codeforge.local")

    (source / "app.py").write_text(
        "VERSION = 1\n",
        encoding="utf-8",
    )

    git("add", ".")
    git("commit", "-m", "Initial commit")
    first_commit = git("rev-parse", "HEAD")

    git("tag", "v1.0")

    (source / "app.py").write_text(
        "VERSION = 2\n",
        encoding="utf-8",
    )

    git("add", ".")
    git("commit", "-m", "Second commit")
    second_commit = git("rev-parse", "HEAD")

    git("branch", "feature/test")

    return {
        "path": source,
        "first_commit": first_commit,
        "second_commit": second_commit,
    }


def clone_local(
    repository: dict,
    workspace: Path,
    **kwargs,
) -> dict:
    """Use the private adapter for trusted local test fixtures."""

    return _clone_local_repository_for_tests(
        repository["path"],
        workspace,
        **kwargs,
    )


def test_local_repository_clone(tmp_path, local_repository):
    result = clone_local(
        local_repository,
        tmp_path / "workspace",
    )

    clone_path = Path(result["repository_path"])

    assert result["status"] == "cloned"
    assert result["commit_sha"] == local_repository["second_commit"]
    assert (clone_path / "app.py").exists()
    assert result["resources"]["file_count"] == 1


def test_public_api_rejects_file_url(tmp_path, local_repository):
    """Production API must remain HTTPS GitHub-only."""

    with pytest.raises(RepositoryError) as error:
        clone_repository(
            local_repository["path"].as_uri(),
            str(tmp_path / "workspace"),
        )

    assert error.value.code == "INVALID_URL"


def test_branch_selection(tmp_path, local_repository):
    result = clone_local(
        local_repository,
        tmp_path / "workspace",
        branch="feature/test",
    )

    clone_path = Path(result["repository_path"])

    assert result["status"] == "cloned"
    assert result["ref_type"] == "branch"
    assert result["commit_sha"] == local_repository["second_commit"]

    branch = subprocess.run(
        ["git", "-C", str(clone_path), "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    ).stdout.strip()

    assert branch == "feature/test"


def test_tag_selection(tmp_path, local_repository):
    result = clone_local(
        local_repository,
        tmp_path / "workspace",
        tag="v1.0",
    )

    clone_path = Path(result["repository_path"])

    assert result["status"] == "cloned"
    assert result["ref_type"] == "tag"
    assert result["commit_sha"] == local_repository["first_commit"]

    branch = subprocess.run(
        ["git", "-C", str(clone_path), "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    ).stdout.strip()

    assert branch == ""


def test_commit_selection(tmp_path, local_repository):
    result = clone_local(
        local_repository,
        tmp_path / "workspace",
        commit=local_repository["first_commit"],
    )

    assert result["status"] == "cloned"
    assert result["ref_type"] == "commit"
    assert result["commit_sha"] == local_repository["first_commit"]


def test_invalid_branch_cleans_workspace(tmp_path, local_repository):
    workspace = tmp_path / "workspace"

    with pytest.raises(RepositoryError):
        clone_local(
            local_repository,
            workspace,
            branch="missing-branch",
        )

    assert workspace.is_dir()
    assert list(workspace.iterdir()) == []


def test_file_count_limit_cleans_clone(tmp_path, local_repository):
    source = local_repository["path"]

    (source / "extra.py").write_text(
        "VALUE = 1\n",
        encoding="utf-8",
    )

    subprocess.run(
        ["git", "add", "."],
        cwd=source,
        check=True,
        capture_output=True,
        timeout=15,
    )

    subprocess.run(
        ["git", "commit", "-m", "Add extra file"],
        cwd=source,
        check=True,
        capture_output=True,
        timeout=15,
    )

    workspace = tmp_path / "workspace"
    config = CloneConfig(max_files=1)

    with pytest.raises(RepositoryError) as error:
        clone_local(
            local_repository,
            workspace,
            config=config,
        )

    assert error.value.code == "FILE_LIMIT_EXCEEDED"
    assert workspace.is_dir()
    assert list(workspace.iterdir()) == []


def test_file_size_limit_cleans_clone(tmp_path, local_repository):
    workspace = tmp_path / "workspace"
    config = CloneConfig(max_file_bytes=5)

    with pytest.raises(RepositoryError) as error:
        clone_local(
            local_repository,
            workspace,
            config=config,
        )

    assert error.value.code == "FILE_SIZE_LIMIT_EXCEEDED"
    assert workspace.is_dir()
    assert list(workspace.iterdir()) == []


def test_storage_limit_cleans_clone(tmp_path, local_repository):
    workspace = tmp_path / "workspace"
    config = CloneConfig(max_repository_bytes=5)

    with pytest.raises(RepositoryError) as error:
        clone_local(
            local_repository,
            workspace,
            config=config,
        )

    assert error.value.code == "DISK_LIMIT_EXCEEDED"
    assert workspace.is_dir()
    assert list(workspace.iterdir()) == []


def test_invalid_ref_is_rejected(tmp_path, local_repository):
    with pytest.raises(RepositoryError) as error:
        clone_local(
            local_repository,
            tmp_path / "workspace",
            branch="../invalid",
        )

    assert error.value.code == "INVALID_REF"


def test_multiple_refs_are_rejected(tmp_path, local_repository):
    with pytest.raises(RepositoryError) as error:
        clone_local(
            local_repository,
            tmp_path / "workspace",
            branch="main",
            tag="v1.0",
        )

    assert error.value.code == "INVALID_REF"
