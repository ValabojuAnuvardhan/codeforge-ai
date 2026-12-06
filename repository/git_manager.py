
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
import stat

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


# ============================================================
# ERRORS
# ============================================================

class RepositoryError(Exception):
    """Structured error for repository operations."""

    def __init__(
        self,
        message: str,
        code: str = "GIT_OPERATION_FAILED",
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ============================================================
# CONFIGURATION
# ============================================================

@dataclass(frozen=True)
class CloneConfig:
    clone_timeout: int = 120
    command_timeout: int = 15
    max_files: int = 20_000
    max_repository_bytes: int = 500 * 1024 * 1024
    max_file_bytes: int = 10 * 1024 * 1024
    depth: int = 1

    def __post_init__(self) -> None:
        for name in (
            "clone_timeout",
            "command_timeout",
            "max_files",
            "max_repository_bytes",
            "max_file_bytes",
            "depth",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")


DEFAULT_CONFIG = CloneConfig()
_CLONE_SEMAPHORE = threading.BoundedSemaphore(2)

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")
_REF_PATTERN = re.compile(r"^[A-Za-z0-9_./-]+$")
_COMMIT_PATTERN = re.compile(r"^(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})$")


# ============================================================
# PUBLIC URL VALIDATION
# ============================================================

def normalize_github_url(repository_url: str) -> str:
    """Accept only canonical HTTPS GitHub repository URLs."""

    if not isinstance(repository_url, str):
        raise RepositoryError("URL must be a string.", "INVALID_URL")

    value = repository_url.strip()

    if not value or any(ord(char) < 32 for char in value):
        raise RepositoryError("Invalid repository URL.", "INVALID_URL")

    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise RepositoryError("Malformed URL.", "INVALID_URL") from exc

    if parsed.scheme.lower() != "https":
        raise RepositoryError("Only HTTPS URLs are supported.", "INVALID_URL")

    if parsed.username or parsed.password:
        raise RepositoryError(
            "Credentials in URLs are forbidden.",
            "INVALID_URL",
        )

    if hostname not in {"github.com", "www.github.com"}:
        raise RepositoryError(
            "Only official GitHub repositories are supported.",
            "INVALID_URL",
        )

    if port is not None:
        raise RepositoryError("Explicit ports are forbidden.", "INVALID_URL")

    if parsed.query or parsed.fragment:
        raise RepositoryError(
            "Query strings and fragments are forbidden.",
            "INVALID_URL",
        )

    if "%" in parsed.path or "\\" in parsed.path:
        raise RepositoryError("Invalid repository path.", "INVALID_URL")

    parts = parsed.path.strip("/").split("/")

    if len(parts) != 2 or not all(parts):
        raise RepositoryError(
            "Expected https://github.com/owner/repository",
            "INVALID_URL",
        )

    owner, repository = parts

    if repository.endswith(".git"):
        repository = repository[:-4]

    if (
        not _NAME_PATTERN.fullmatch(owner)
        or not _NAME_PATTERN.fullmatch(repository)
        or owner in {".", ".."}
        or repository in {".", ".."}
    ):
        raise RepositoryError("Invalid repository name.", "INVALID_URL")

    return f"https://github.com/{owner}/{repository}.git"


# ============================================================
# REF VALIDATION
# ============================================================

def _validate_ref(
    branch: str | None,
    tag: str | None,
    commit: str | None,
) -> tuple[str | None, str | None]:

    if sum(value is not None for value in (branch, tag, commit)) > 1:
        raise RepositoryError(
            "Select only one branch, tag or commit.",
            "INVALID_REF",
        )

    ref = branch if branch is not None else tag

    if ref is not None:
        if (
            not isinstance(ref, str)
            or not ref
            or len(ref) > 250
            or not _REF_PATTERN.fullmatch(ref)
            or ref.startswith(("-", "/"))
            or ref.endswith(("/", ".", ".lock"))
            or "//" in ref
            or ".." in ref
            or "@{" in ref
            or any(part.startswith(".") for part in ref.split("/"))
        ):
            raise RepositoryError("Invalid branch or tag.", "INVALID_REF")

        return ref, "branch" if branch is not None else "tag"

    if commit is not None:
        if (
            not isinstance(commit, str)
            or not _COMMIT_PATTERN.fullmatch(commit)
        ):
            raise RepositoryError(
                "Commit must be a full 40 or 64 character SHA.",
                "INVALID_REF",
            )

        return commit, "commit"

    return None, None


# ============================================================
# ISOLATED GIT ENVIRONMENT
# ============================================================

def _build_git_environment(
    config_dir: Path,
    *,
    allowed_protocols: tuple[str, ...] = ("https",),
) -> dict[str, str]:
    """
    Construct an isolated Git environment.

    Production calls use HTTPS only.
    The local test adapter explicitly requests file transport.
    """

    supported = {"https", "file"}

    if (
        not allowed_protocols
        or len(set(allowed_protocols)) != len(allowed_protocols)
        or any(protocol not in supported for protocol in allowed_protocols)
    ):
        raise ValueError("Unsupported Git transport policy.")

    env: dict[str, str] = {}

    for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
        value = os.environ.get(key)
        if value:
            env[key] = value

    env.update({
        "HOME": str(config_dir),
        "USERPROFILE": str(config_dir),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
        "SSH_ASKPASS": "",
        "GIT_ALLOW_PROTOCOL": ":".join(allowed_protocols),
        "GIT_PROTOCOL_FROM_USER": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
    })

    return env


# ============================================================
# GIT COMMAND EXECUTION
# ============================================================

def _run_git(
    command: list[str],
    *,
    env: dict[str, str],
    timeout: int,
) -> subprocess.CompletedProcess:
    """Execute Git without a shell and with a bounded timeout."""

    try:
        return subprocess.run(
            command,
            env=env,
            shell=False,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )

    except subprocess.TimeoutExpired as exc:
        raise RepositoryError(
            "Git operation timed out.",
            "CLONE_TIMEOUT",
        ) from exc

    except FileNotFoundError as exc:
        raise RepositoryError(
            "Git executable was not found.",
            "GIT_NOT_INSTALLED",
        ) from exc

    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").lower()

        if any(term in stderr for term in (
            "repository not found",
            "authentication failed",
            "could not read username",
            "access denied",
        )):
            code = "REPOSITORY_UNAVAILABLE"

        elif any(term in stderr for term in (
            "could not resolve",
            "failed to connect",
            "connection timed out",
            "network is unreachable",
            "unable to access",
        )):
            code = "NETWORK_ERROR"

        elif any(term in stderr for term in (
            "no space left",
            "disk quota exceeded",
            "not enough space",
        )):
            code = "DISK_LIMIT_EXCEEDED"

        else:
            code = "GIT_OPERATION_FAILED"

        raise RepositoryError(
            "Git operation failed.",
            code,
            {
                "return_code": exc.returncode,
                "stderr": (exc.stderr or "")[-2000:],
            },
        ) from exc

    except OSError as exc:
        raise RepositoryError(
            "Git process could not be started.",
            "PROCESS_ERROR",
        ) from exc


# ============================================================
# RESOURCE VALIDATION
# ============================================================

def _validate_repository_resources(
    repository_path: Path,
    config: CloneConfig,
) -> dict[str, int]:
    """Validate checked-out files and total on-disk repository size."""

    file_count = 0
    total_bytes = 0

    for current_root, directories, files in os.walk(
        repository_path,
        followlinks=False,
    ):
        directories[:] = [
            name
            for name in directories
            if not (Path(current_root) / name).is_symlink()
        ]

        for filename in files:
            file_path = Path(current_root) / filename

            try:
                if file_path.is_symlink() or not file_path.is_file():
                    continue

                size = file_path.stat().st_size

            except OSError:
                continue

            relative_parts = file_path.relative_to(
                repository_path
            ).parts

            is_git_metadata = ".git" in relative_parts
            total_bytes += size

            if not is_git_metadata:
                file_count += 1

                if file_count > config.max_files:
                    raise RepositoryError(
                        "Repository file-count limit exceeded.",
                        "FILE_LIMIT_EXCEEDED",
                    )

                if size > config.max_file_bytes:
                    raise RepositoryError(
                        "Individual source-file limit exceeded.",
                        "FILE_SIZE_LIMIT_EXCEEDED",
                    )

            if total_bytes > config.max_repository_bytes:
                raise RepositoryError(
                    "Repository storage budget exceeded.",
                    "DISK_LIMIT_EXCEEDED",
                )

    return {
        "file_count": file_count,
        "repository_bytes": total_bytes,
    }


# ============================================================
# SHARED CLONE ENGINE
# ============================================================

def _cleanup_clone_safely(clone_path: Path) -> str | None:
    """
    Remove a failed clone, including read-only files on Windows.

    Returns a cleanup error instead of hiding it or replacing
    the original repository operation error.
    """

    def remove_readonly(func, path, exc):
        os.chmod(path, stat.S_IWRITE)
        func(path)

    try:
        if clone_path.exists():
            shutil.rmtree(clone_path, onexc=remove_readonly)
        return None
    except OSError as exc:
        return str(exc)

def _clone_repository_source(
    source: str,
    repository_name: str,
    workspace_dir: str | Path,
    *,
    selected_ref: str | None,
    ref_type: str | None,
    config: CloneConfig,
    allowed_protocols: tuple[str, ...],
    clone_depth: int | None,
) -> dict[str, Any]:
    """
    Shared clone implementation.

    This is an internal function. The public API controls its source
    and protocol policy; the test adapter supplies local fixtures.
    """

    if not _CLONE_SEMAPHORE.acquire(blocking=False):
        raise RepositoryError(
            "Maximum concurrent clone capacity reached.",
            "CONCURRENCY_LIMIT",
        )

    clone_path: Path | None = None

    try:
        workspace = Path(workspace_dir).expanduser().resolve()
        workspace.mkdir(parents=True, exist_ok=True)

        if not workspace.is_dir():
            raise RepositoryError(
                "Workspace is not a directory.",
                "INVALID_WORKSPACE",
            )

        with tempfile.TemporaryDirectory(
            prefix="codeforge-git-config-"
        ) as config_directory:

            config_path = Path(config_directory)
            hooks_dir = config_path / "hooks"
            template_dir = config_path / "templates"

            hooks_dir.mkdir()
            template_dir.mkdir()

            env = _build_git_environment(
                config_path,
                allowed_protocols=allowed_protocols,
            )

            clone_path = Path(
                tempfile.mkdtemp(
                    prefix=f"{repository_name}-",
                    dir=str(workspace),
                )
            )

            command = [
                "git",
                "-c",
                f"core.hooksPath={hooks_dir}",
                "clone",
            ]

            if clone_depth is not None:
                command.extend(["--depth", str(clone_depth)])

            command.extend([
                "--no-recurse-submodules",
                "--template",
                str(template_dir),
            ])

            if selected_ref and ref_type in {"branch", "tag"}:
                command.extend([
                    "--branch",
                    selected_ref,
                    "--single-branch",
                ])

            command.extend([
                "--",
                source,
                str(clone_path),
            ])

            _run_git(
                command,
                env=env,
                timeout=config.clone_timeout,
            )

            if ref_type == "commit":
                _run_git(
                    [
                        "git",
                        "-C", str(clone_path),
                        "fetch",
                        "--no-tags",
                        "--depth", "1",
                        "origin",
                        selected_ref,
                    ],
                    env=env,
                    timeout=config.clone_timeout,
                )

                _run_git(
                    [
                        "git",
                        "-C", str(clone_path),
                        "checkout",
                        "--detach",
                        "FETCH_HEAD",
                    ],
                    env=env,
                    timeout=config.command_timeout,
                )

            result = _run_git(
                [
                    "git",
                    "-C", str(clone_path),
                    "rev-parse",
                    "HEAD",
                ],
                env=env,
                timeout=config.command_timeout,
            )

            commit_sha = result.stdout.strip()

            if not _COMMIT_PATTERN.fullmatch(commit_sha):
                raise RepositoryError(
                    "Git returned an invalid commit SHA.",
                    "INVALID_COMMIT_SHA",
                )

            if (
                ref_type == "commit"
                and commit_sha.lower() != selected_ref.lower()
            ):
                raise RepositoryError(
                    "Checked out commit does not match requested SHA.",
                    "COMMIT_MISMATCH",
                )

            resource_stats = _validate_repository_resources(
                clone_path,
                config,
            )

            return {
                "repository_url": source,
                "repository_name": repository_name,
                "repository_path": str(clone_path),
                "commit_sha": commit_sha,
                "selected_ref": selected_ref,
                "ref_type": ref_type,
                "status": "cloned",
                "resources": resource_stats,
            }
    except RepositoryError as exc:
        # Preserve the original repository error while attempting cleanup.
        if clone_path is not None:
            cleanup_error = _cleanup_clone_safely(clone_path)

            if cleanup_error:
                exc.details["cleanup_error"] = cleanup_error

        raise

    except OSError as exc:
        # Filesystem errors must also clean up partial clones.
        cleanup_error = None

        if clone_path is not None:
            cleanup_error = _cleanup_clone_safely(clone_path)

        details = {}

        if cleanup_error:
            details["cleanup_error"] = cleanup_error

        raise RepositoryError(
            "Repository filesystem operation failed.",
            "FILESYSTEM_ERROR",
            details,
        ) from exc

    except Exception:
        # Preserve unexpected exceptions after attempting cleanup.
        if clone_path is not None:
            _cleanup_clone_safely(clone_path)

        raise

    finally:
        _CLONE_SEMAPHORE.release()




# ============================================================
# PUBLIC PRODUCTION API
# ============================================================

def clone_repository(
    repository_url: str,
    workspace_dir: str = "workspace",
    *,
    branch: str | None = None,
    tag: str | None = None,
    commit: str | None = None,
    config: CloneConfig | None = None,
) -> dict[str, Any]:
    """
    Clone an HTTPS GitHub repository.

    This public entry point never accepts file:// or other protocols.
    """

    selected_ref, ref_type = _validate_ref(branch, tag, commit)
    clone_url = normalize_github_url(repository_url)
    config = config or DEFAULT_CONFIG

    repository_name = clone_url.rsplit("/", 1)[-1].removesuffix(".git")

    return _clone_repository_source(
        clone_url,
        repository_name,
        workspace_dir,
        selected_ref=selected_ref,
        ref_type=ref_type,
        config=config,
        allowed_protocols=("https",),
        clone_depth=config.depth,
    )


# ============================================================
# PRIVATE LOCAL INTEGRATION-TEST ADAPTER
# ============================================================


def _clone_local_repository_for_tests(
    source_path: str | Path,
    workspace_dir: str | Path,
    *,
    branch: str | None = None,
    tag: str | None = None,
    commit: str | None = None,
    config: CloneConfig | None = None,
) -> dict[str, Any]:
    """
    Clone a trusted temporary local repository for integration tests.

    This private adapter permits local file transport only.
    Never expose it through an API, CLI, or user-controlled input.
    """

    selected_ref, ref_type = _validate_ref(branch, tag, commit)

    # Convert the supplied path without resolving it first.
    try:
        source_candidate = Path(source_path).expanduser()

        # Reject a symbolic link or Windows junction at the supplied path.
        if source_candidate.is_symlink() or source_candidate.is_junction():
            raise RepositoryError(
                "Local test source must be a real directory, not a link.",
                "INVALID_TEST_SOURCE",
            )

        # Resolve only after checking the original path.
        source = source_candidate.resolve(strict=True)

    except RepositoryError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise RepositoryError(
            "Local test source could not be resolved.",
            "INVALID_TEST_SOURCE",
        ) from exc

    if not source.is_dir():
        raise RepositoryError(
            "Local test source must be a directory.",
            "INVALID_TEST_SOURCE",
        )

    # A Git repository can have either a .git directory or a .git file
    # (for example, a linked worktree). Reject links to either.
    marker = source / ".git"

    try:
        if marker.is_symlink() or marker.is_junction():
            raise RepositoryError(
                "Local test source has an invalid Git metadata link.",
                "INVALID_TEST_SOURCE",
            )

        if not (marker.is_dir() or marker.is_file()):
            raise RepositoryError(
                "Local test source is not a Git repository.",
                "INVALID_TEST_SOURCE",
            )

    except RepositoryError:
        raise
    except OSError as exc:
        raise RepositoryError(
            "Could not inspect local Git metadata.",
            "INVALID_TEST_SOURCE",
        ) from exc

    config = config or DEFAULT_CONFIG

    repository_name = source.name
    source_url = source.as_uri()

    return _clone_repository_source(
        source_url,
        repository_name,
        workspace_dir,
        selected_ref=selected_ref,
        ref_type=ref_type,
        config=config,
        allowed_protocols=("file",),
        # Full history is needed for deterministic local commit tests.
        clone_depth=None,
    )
