
"""Opt-in, bounded Python baseline execution in a disposable copy.

This is a workspace-isolation measure, not an OS security sandbox.
For untrusted repositories, run this inside a container or VM with
restricted network, filesystem, and resource access.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from repository.contracts import RepoIndex, ValidationStage


class BaselineRunnerError(Exception):
    """Raised when baseline execution cannot be configured safely."""


@dataclass(frozen=True, slots=True)
class BaselineRunnerConfig:
    timeout_seconds: int = 300
    max_output_bytes: int = 1_000_000
    max_workspace_files: int = 20_000
    max_workspace_bytes: int = 500 * 1024 * 1024
    max_file_bytes: int = 10 * 1024 * 1024

    def __post_init__(self) -> None:
        for name in (
            "timeout_seconds",
            "max_output_bytes",
            "max_workspace_files",
            "max_workspace_bytes",
            "max_file_bytes",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer.")


class _BoundedCapture:
    """Thread-safe stream reader retaining at most limit bytes."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.data = bytearray()
        self.lock = threading.Lock()
        self.truncated = False

    def read_from(self, stream) -> None:
        try:
            while True:
                chunk = stream.read(8192)
                if not chunk:
                    break

                with self.lock:
                    remaining = self.limit - len(self.data)
                    if remaining > 0:
                        self.data.extend(chunk[:remaining])
                    if len(chunk) > remaining:
                        self.truncated = True
        finally:
            stream.close()

    def text(self) -> str:
        with self.lock:
            value = bytes(self.data).decode("utf-8", errors="replace")
            if self.truncated:
                value += "\n[Output truncated at configured byte limit.]"
            return value


_IGNORED_DIRECTORIES = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    "node_modules",
}


def _validate_paths(
    repository_path: str | Path,
    evidence_dir: str | Path,
) -> tuple[Path, Path]:
    try:
        root = Path(repository_path).expanduser().resolve(strict=True)
        evidence = Path(evidence_dir).expanduser().resolve()
    except (OSError, RuntimeError) as exc:
        raise BaselineRunnerError("Could not resolve runner paths.") from exc

    if not root.is_dir():
        raise BaselineRunnerError("Repository path must be a directory.")

    try:
        evidence.relative_to(root)
    except ValueError:
        pass
    else:
        raise BaselineRunnerError(
            "Evidence directory must be outside the source repository."
        )

    try:
        evidence.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BaselineRunnerError("Could not create evidence directory.") from exc

    return root, evidence


def _validated_test_paths(
    root: Path,
    index: RepoIndex,
) -> tuple[str, ...]:
    """Validate every selected test path against the indexed repository."""

    result: list[str] = []

    for raw_path in sorted(index.test_files):
        relative = PurePosixPath(raw_path)

        if (
            relative.is_absolute()
            or not relative.parts
            or ".." in relative.parts
            or "\\" in raw_path
        ):
            raise BaselineRunnerError(
                f"Unsafe test path in repository index: {raw_path}"
            )

        if relative.suffix.lower() != ".py":
            continue

        # Repository scanners may classify every Python file under a `tests/`
        # directory as a test candidate. Pytest's default file patterns are
        # narrower: explicitly executing typing examples, conftest modules,
        # and test helpers can run unsupported scripts or hang the baseline.
        if not (
            relative.name.startswith("test_")
            or relative.name.endswith("_test.py")
        ):
            continue

        candidate = root.joinpath(*relative.parts)

        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(root)
        except (OSError, RuntimeError, ValueError) as exc:
            raise BaselineRunnerError(
                f"Indexed test file is missing or outside repository: {raw_path}"
            ) from exc

        if candidate.is_symlink() or not resolved.is_file():
            raise BaselineRunnerError(
                f"Indexed test path is not a regular file: {raw_path}"
            )

        result.append(relative.as_posix())

    return tuple(result)


def _copy_repository(
    source: Path,
    destination: Path,
    config: BaselineRunnerConfig,
) -> None:
    """Copy source into a disposable workspace with bounded resources."""

    file_count = 0
    total_bytes = 0

    def ignore_entries(directory: str, names: list[str]) -> set[str]:
        ignored: set[str] = set()

        for name in names:
            entry = Path(directory) / name

            if entry.is_symlink():
                ignored.add(name)
            elif entry.is_dir() and name.lower() in _IGNORED_DIRECTORIES:
                ignored.add(name)

        return ignored

    def copy_limited(src: str, dst: str) -> str:
        nonlocal file_count, total_bytes

        source_file = Path(src)

        try:
            if source_file.is_symlink():
                raise BaselineRunnerError(
                    f"Symlink encountered during workspace copy: {src}"
                )

            size = source_file.stat(follow_symlinks=False).st_size
        except OSError as exc:
            raise BaselineRunnerError(
                f"Could not inspect source file: {src}"
            ) from exc

        if size > config.max_file_bytes:
            raise BaselineRunnerError(
                f"Workspace file-size limit exceeded: {source_file.name}"
            )

        file_count += 1
        total_bytes += size

        if file_count > config.max_workspace_files:
            raise BaselineRunnerError("Workspace file-count limit exceeded.")

        if total_bytes > config.max_workspace_bytes:
            raise BaselineRunnerError("Workspace storage limit exceeded.")

        try:
            shutil.copy2(src, dst, follow_symlinks=False)
        except OSError as exc:
            raise BaselineRunnerError(
                f"Could not copy source file: {source_file.name}"
            ) from exc

        return dst

    try:
        shutil.copytree(
            source,
            destination,
            symlinks=False,
            ignore=ignore_entries,
            copy_function=copy_limited,
        )
    except BaselineRunnerError:
        raise
    except OSError as exc:
        raise BaselineRunnerError(
            "Could not create disposable repository workspace."
        ) from exc


def _select_command(test_files: tuple[str, ...]) -> tuple[str, ...]:
    """Select a known Python runner; never execute manifest-defined scripts."""

    if not test_files:
        return ()

    if importlib.util.find_spec("pytest") is not None:
        return (sys.executable, "-m", "pytest", "-q", *test_files)

    return (sys.executable, "-m", "unittest", "discover", "-v")


def _kill_process_tree(process: subprocess.Popen) -> None:
    """Best-effort termination of the process and its descendants."""

    if process.poll() is not None:
        return

    if os.name == "nt":
        try:
            subprocess.run(
                [
                    "taskkill",
                    "/PID",
                    str(process.pid),
                    "/T",
                    "/F",
                ],
                shell=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            pass

    if process.poll() is None:
        process.kill()

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _run_bounded(
    command: tuple[str, ...],
    *,
    cwd: Path,
    timeout_seconds: int,
    max_output_bytes: int,
) -> tuple[int | None, str, str, bool]:
    """Run without a shell, with bounded output and process-tree cleanup."""

    stdout_capture = _BoundedCapture(max_output_bytes)
    stderr_capture = _BoundedCapture(max_output_bytes)

    creation_options: dict = {}

    if os.name == "nt":
        creation_options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        creation_options["start_new_session"] = True

    try:
        process = subprocess.Popen(
            list(command),
            cwd=str(cwd),
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={
                key: value
                for key, value in os.environ.items()
                if key in {
                    "PATH",
                    "SYSTEMROOT",
                    "WINDIR",
                    "TEMP",
                    "TMP",
                    "USERPROFILE",
                    "HOME",
                    "VIRTUAL_ENV",
                }
            },
            **creation_options,
        )
    except OSError as exc:
        return None, "", str(exc), False

    stdout_thread = threading.Thread(
        target=stdout_capture.read_from,
        args=(process.stdout,),
        daemon=True,
    )
    stderr_thread = threading.Thread(
        target=stderr_capture.read_from,
        args=(process.stderr,),
        daemon=True,
    )
    stdout_thread.start()
    stderr_thread.start()

    timed_out = False

    try:
        process.wait(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_process_tree(process)

    stdout_thread.join(timeout=5)
    stderr_thread.join(timeout=5)

    # Do not leave reader threads blocked indefinitely if a descendant
    # escaped process-group cleanup and retained an inherited pipe handle.
    for stream in (process.stdout, process.stderr):
        if stream is not None and not stream.closed:
            stream.close()

    return (
        process.returncode,
        stdout_capture.text(),
        stderr_capture.text(),
        timed_out,
    )


def run_baseline_tests(
    index: RepoIndex,
    evidence_dir: str | Path,
    *,
    allow_execution: bool = False,
    config: BaselineRunnerConfig | None = None,
) -> ValidationStage:
    """Run indexed Python tests in a temporary copy of the repository.

    Execution is disabled by default because tests execute repository code.
    The temporary workspace is removed after execution.
    """

    if not isinstance(index, RepoIndex):
        raise TypeError("index must be a RepoIndex instance.")

    if not isinstance(allow_execution, bool):
        raise TypeError("allow_execution must be a bool.")

    config = config or BaselineRunnerConfig()
    root, evidence = _validate_paths(index.repository_path, evidence_dir)
    test_files = _validated_test_paths(root, index)

    if not test_files:
        return ValidationStage(
            name="baseline",
            outcome="skipped",
            exit_code=None,
            evidence_paths=(),
            summary="No Python test files were found in the repository inventory.",
        )

    if not allow_execution:
        return ValidationStage(
            name="baseline",
            outcome="skipped",
            exit_code=None,
            evidence_paths=(),
            summary=(
                "Python tests were discovered, but execution was disabled. "
                "Set allow_execution=True only for a repository you trust."
            ),
        )

    command = _select_command(test_files)

    if not command:
        return ValidationStage(
            name="baseline",
            outcome="skipped",
            exit_code=None,
            evidence_paths=(),
            summary="No supported Python test command was selected.",
        )

    started = time.monotonic()
    exit_code: int | None = None
    stdout = ""
    stderr = ""
    timed_out = False
    preparation_error: str | None = None
    try:
        # The temporary workspace is a sibling of the evidence directory,
        # never a child of the indexed source repository.
        with tempfile.TemporaryDirectory(
            prefix="codeforge-baseline-",
            dir=str(evidence.parent),
        ) as temporary_directory:
            working_copy = Path(temporary_directory) / "repository"

            _copy_repository(root, working_copy, config)

            exit_code, stdout, stderr, timed_out = _run_bounded(
                command,
                cwd=working_copy,
                timeout_seconds=config.timeout_seconds,
                max_output_bytes=config.max_output_bytes,
            )

    except (OSError, BaselineRunnerError) as exc:
        preparation_error = str(exc)
        stderr = preparation_error
        exit_code = None

    duration = time.monotonic() - started

    try:
        (evidence / "stdout.log").write_text(stdout, encoding="utf-8")
        (evidence / "stderr.log").write_text(stderr, encoding="utf-8")
        (evidence / "command.txt").write_text(
            "\n".join(command),
            encoding="utf-8",
        )
    except OSError as exc:
        raise BaselineRunnerError("Could not write baseline evidence.") from exc

    if timed_out:
        outcome = "error"
        summary = (
            f"Baseline test execution timed out after "
            f"{config.timeout_seconds} seconds."
        )
    elif exit_code is None:
        outcome = "error"
        detail = preparation_error or stderr.strip() or "Unknown execution error."
        summary = f"Baseline execution could not be completed: {detail}"
    elif exit_code == 0:
        outcome = "passed"
        summary = f"Baseline tests passed in {duration:.2f} seconds."
    else:
        outcome = "failed"
        summary = f"Baseline tests failed with exit code {exit_code}."

    safe_exit_code = abs(exit_code) if exit_code is not None else None

    return ValidationStage(
        name="baseline",
        outcome=outcome,
        exit_code=safe_exit_code,
        evidence_paths=(
            "stdout.log",
            "stderr.log",
            "command.txt",
        ),
        summary=summary,
    )
