"""Local NOP/Oracle-style task checks before Harbor execution."""

from __future__ import annotations

import json
import re
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

from repository.workspace_manager import WorkspaceManager


_IGNORED_DIRS = {
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".tox",
    "node_modules", ".mypy_cache", ".ruff_cache",
}


def _ignore_workspace(directory: str, names: list[str]) -> set[str]:
    return {
        name for name in names
        if name in _IGNORED_DIRS or (Path(directory) / name).is_symlink()
    }


def _pytest(
    workspace: Path,
    package: Path,
    files: list[Path],
    timeout: int,
) -> dict[str, Any]:
    command = [sys.executable, "-m", "pytest", "-q", "--disable-warnings"]
    command.extend(str(path) for path in files)
    env = {
        key: value for key, value in os.environ.items()
        if key in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME", "VIRTUAL_ENV"}
    }
    env["PYTHONPATH"] = str(workspace / "src")
    start = time.monotonic()
    try:
        result = subprocess.run(
            command, cwd=workspace, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", shell=False, timeout=timeout,
        )
        output = (result.stdout or "") + (result.stderr or "")
        counts = {key: 0 for key in ("passed", "failed", "errors", "skipped")}
        for key in counts:
            match = re.search(rf"(\d+) {key}", output)
            if match:
                counts[key] = int(match.group(1))
        return {
            "command": command,
            "exit_code": result.returncode,
            "duration_seconds": round(time.monotonic() - start, 3),
            **counts,
            "output": output,
        }
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return {
            "command": command,
            "exit_code": None,
            "duration_seconds": timeout,
            "passed": 0,
            "failed": 0,
            "errors": 0,
            "skipped": 0,
            "output": stdout + stderr + f"\nTimed out after {timeout} seconds.",
        }


def validate_task_locally(
    repository_path: str | Path,
    task_dir: str | Path,
    evidence_dir: str | Path,
    *,
    timeout_seconds: int = 180,
    on_progress: Callable[[str, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Prove regression pass, feature fail without solution, and patched pass."""

    repository = Path(repository_path).expanduser().resolve(strict=True)
    package = Path(task_dir).expanduser().resolve(strict=True)
    evidence = Path(evidence_dir).expanduser().resolve()
    try:
        evidence.relative_to(repository)
    except ValueError:
        pass
    else:
        raise ValueError("Evidence directory must be outside the source repository.")

    feature_files = sorted((package / "tests" / "feature_tests").glob("test_*.py"))
    regression_files = sorted((package / "tests" / "regression_tests").glob("test_*.py"))
    if not feature_files or not regression_files:
        raise ValueError("Task package needs feature and regression test files.")
    report: dict[str, Any] = {
        "task_id": package.name,
        "repository": str(repository),
        "stages": {},
        "passed": False,
    }

    workspace_manager = WorkspaceManager(prefix="codeforge-task-validation-")
    with workspace_manager.open(("nop", "oracle")) as workspaces:
        nop = workspaces["nop"]
        oracle = workspaces["oracle"]
        workspace_manager.copy_repository(repository, nop, ignore=_ignore_workspace)
        workspace_manager.copy_repository(repository, oracle, ignore=_ignore_workspace)
        report["stages"]["baseline_regression"] = _pytest(
            nop, package, regression_files, timeout_seconds
        )
        if on_progress is not None:
            on_progress("baseline_regression", report["stages"]["baseline_regression"])
        report["stages"]["nop_feature"] = _pytest(
            nop, package, feature_files, timeout_seconds
        )
        if on_progress is not None:
            on_progress("nop_feature", report["stages"]["nop_feature"])

        patch = package / "solution" / "reference.patch"
        check = subprocess.run(
            ["git", "apply", "--check", str(patch)], cwd=oracle,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            shell=False, timeout=30,
        )
        report["patch_check"] = {
            "exit_code": check.returncode,
            "output": (check.stdout or "") + (check.stderr or ""),
        }
        if on_progress is not None:
            on_progress("patch_check", report["patch_check"])
        if check.returncode == 0:
            apply = subprocess.run(
                ["git", "apply", str(patch)], cwd=oracle,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                shell=False, timeout=30,
            )
            report["patch_apply"] = {
                "exit_code": apply.returncode,
                "output": (apply.stdout or "") + (apply.stderr or ""),
            }
        else:
            report["patch_apply"] = {"exit_code": None, "output": "Skipped after patch check failed."}
        if on_progress is not None:
            on_progress("patch_apply", report["patch_apply"])

        if report["patch_apply"]["exit_code"] == 0:
            report["stages"]["oracle_feature"] = _pytest(
                oracle, package, feature_files, timeout_seconds
            )
            if on_progress is not None:
                on_progress("oracle_feature", report["stages"]["oracle_feature"])
            report["stages"]["oracle_regression"] = _pytest(
                oracle, package, regression_files, timeout_seconds
            )
            if on_progress is not None:
                on_progress("oracle_regression", report["stages"]["oracle_regression"])
        else:
            report["stages"]["oracle_feature"] = None
            report["stages"]["oracle_regression"] = None
            if on_progress is not None:
                on_progress("oracle_feature", {"status": "blocked: patch not applied"})
                on_progress("oracle_regression", {"status": "blocked: patch not applied"})

    baseline = report["stages"]["baseline_regression"]
    nop_feature = report["stages"]["nop_feature"]
    oracle_feature = report["stages"]["oracle_feature"]
    oracle_regression = report["stages"]["oracle_regression"]
    report["passed"] = bool(
        baseline["exit_code"] == 0
        and nop_feature["exit_code"] != 0
        and nop_feature["failed"] > 0
        and nop_feature["errors"] == 0
        and report["patch_check"]["exit_code"] == 0
        and report["patch_apply"]["exit_code"] == 0
        and oracle_feature is not None
        and oracle_feature["exit_code"] == 0
        and oracle_regression is not None
        and oracle_regression["exit_code"] == 0
    )

    evidence.mkdir(parents=True, exist_ok=True)
    report_path = evidence / f"{package.name}-local-validation.json"
    package_report_path = package / "evidence" / "local-validation.json"
    report["evidence_path"] = "evidence/local-validation.json"
    report["external_evidence_path"] = str(report_path)
    package_report_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(report, indent=2) + "\n"
    report_path.write_text(serialized, encoding="utf-8")
    package_report_path.write_text(serialized, encoding="utf-8")
    package_evidence = package / "evidence.json"
    if package_evidence.is_file():
        try:
            package_record = json.loads(package_evidence.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            package_record = {}
        package_record["local_validation"] = {
            "passed": report["passed"],
            "evidence_path": "evidence/local-validation.json",
            "external_evidence_path": str(report_path),
            "stages": {
                name: None if stage is None else {
                    key: stage.get(key)
                    for key in ("exit_code", "duration_seconds", "passed", "failed", "errors", "skipped")
                }
                for name, stage in report["stages"].items()
            },
            "patch_check_exit_code": report["patch_check"]["exit_code"],
            "patch_apply_exit_code": report["patch_apply"]["exit_code"],
        }
        validation_record = package_record.setdefault("validation", {})
        if isinstance(validation_record, dict):
            validation_record["baseline"] = (
                "passed" if baseline["exit_code"] == 0 else "failed"
            )
        package_evidence.write_text(json.dumps(package_record, indent=2) + "\n", encoding="utf-8")
    return report
