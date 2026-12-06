"""Read-only dashboard queries over real packages and recorded evidence."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_MAX_EVIDENCE_BYTES = 4 * 1024 * 1024
_MAX_LOG_BYTES = 1024 * 1024
_MAX_LOG_COUNT = 300
_SECRET_NAMES = {".env", ".env.local", "credentials.json", "secrets.json"}


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=True).relative_to(root.resolve(strict=True))
    except (OSError, ValueError):
        return False
    return True


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        if path.is_symlink() or path.stat().st_size > _MAX_EVIDENCE_BYTES:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def list_task_packages(root: Path | None = None) -> list[dict[str, Any]]:
    """Find complete task directories without following links or inventing data."""

    base = (root or project_root()).resolve()
    packages: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for collection in (base / "generated_tasks", base / "outputs"):
        if not collection.is_dir() or collection.is_symlink():
            continue
        for evidence_path in collection.rglob("evidence.json"):
            package = evidence_path.parent
            if package in seen or package.is_symlink() or not _inside(evidence_path, base):
                continue
            if not (package / "task.toml").is_file() or not (
                package / "solution" / "reference.patch"
            ).is_file():
                continue
            evidence = read_json(evidence_path)
            if not evidence or not isinstance(evidence.get("task_id"), str):
                continue
            local = evidence.get("local_validation")
            harbor = evidence.get("harbor_validation")
            packages.append({
                **evidence,
                "path": str(package.resolve()),
                "local_validation": local if isinstance(local, dict) else None,
                "harbor_validation": harbor if isinstance(harbor, dict) else {},
                "modified_at": datetime.fromtimestamp(
                    evidence_path.stat().st_mtime, tz=timezone.utc
                ).isoformat(),
            })
            seen.add(package)
    return sorted(packages, key=lambda item: item.get("task_id", ""))


def read_baseline(root: Path | None = None) -> dict[str, Any] | None:
    base = (root or project_root()).resolve()
    return read_json(base / "evidence" / "baseline" / "click-baseline.json")


def dashboard_metrics(tasks: list[dict[str, Any]]) -> dict[str, int | float | None]:
    repositories = {item.get("source_repository") for item in tasks if item.get("source_repository")}
    local_validated = sum(
        item.get("local_validation", {}).get("passed") is True for item in tasks
    )
    harbor_successes = sum(
        run.get("outcome") == "completed" and run.get("reward") in (0.0, 1.0)
        for item in tasks
        for run in (item.get("harbor_validation") or {}).values()
        if isinstance(run, dict)
    )
    return {
        "repositories": len(repositories),
        "tasks": len(tasks),
        "local_validated": local_validated,
        "harbor_successful_runs": harbor_successes,
        "local_validation_rate": round(local_validated / len(tasks) * 100, 1) if tasks else None,
    }


def list_evidence_logs(root: Path | None = None) -> list[dict[str, Any]]:
    base = (root or project_root()).resolve()
    files: list[dict[str, Any]] = []
    for area in (base / "evidence", base / "generated_tasks"):
        if not area.is_dir() or area.is_symlink():
            continue
        for path in area.rglob("*.log"):
            if len(files) >= _MAX_LOG_COUNT:
                return files
            try:
                info = path.stat()
                if path.is_symlink() or info.st_size > _MAX_LOG_BYTES or not _inside(path, base):
                    continue
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            files.append({
                "path": str(path.resolve()),
                "relative_path": path.relative_to(base).as_posix(),
                "size": info.st_size,
                "modified_at": datetime.fromtimestamp(info.st_mtime, tz=timezone.utc).isoformat(),
                "content": content,
            })
    return sorted(files, key=lambda item: item["modified_at"], reverse=True)


def read_task_text(task: dict[str, Any], relative_path: str, *, limit: int = 2_000_000) -> str | None:
    package = Path(str(task.get("path", ""))).resolve()
    try:
        target = (package / relative_path).resolve(strict=True)
        target.relative_to(package)
        if target.is_symlink() or target.stat().st_size > limit:
            return None
        return target.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None


def compare_task_patch(task: dict[str, Any], repository_path: str | Path) -> dict[str, Any]:
    """Apply a recorded patch to a temporary source copy for a real before/after view."""

    repository = Path(repository_path).expanduser().resolve(strict=True)
    expected = str(task.get("base_commit", ""))
    try:
        head = subprocess.run(
            ["git", "-C", str(repository), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=10,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "unavailable", "reason": f"Could not read local checkout HEAD: {exc}"}
    if expected and head.lower() != expected.lower():
        return {"status": "base_mismatch", "expected": expected, "actual": head}

    package = Path(str(task.get("path", ""))).resolve(strict=True)
    patch_path = package / "solution" / "reference.patch"
    try:
        patch = patch_path.read_text(encoding="utf-8")
    except OSError as exc:
        return {"status": "unavailable", "reason": str(exc)}
    source_paths = sorted(set(re.findall(r"^\+\+\+ b/(.+)$", patch, re.MULTILINE)))
    if not source_paths or len(source_paths) > 10:
        return {"status": "invalid_patch", "reason": "Patch has no supported source paths."}
    for relative in source_paths:
        candidate = Path(relative)
        if candidate.is_absolute() or ".." in candidate.parts:
            return {"status": "invalid_patch", "reason": "Patch contains an unsafe source path."}
    with tempfile.TemporaryDirectory(prefix="codeforge-patch-preview-") as temporary:
        workspace = Path(temporary)
        before: dict[str, str] = {}
        for relative in source_paths:
            source = (repository / relative).resolve(strict=True)
            try:
                source.relative_to(repository)
            except ValueError:
                return {"status": "invalid_patch", "reason": "Source path escapes the repository."}
            before[relative] = source.read_text(encoding="utf-8")
            destination = workspace / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        preview_patch = workspace / "reference.patch"
        shutil.copyfile(patch_path, preview_patch)
        try:
            result = subprocess.run(
                ["git", "apply", "--check", str(preview_patch)],
                cwd=workspace,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                timeout=15,
            )
            if result.returncode == 0:
                result = subprocess.run(
                    ["git", "apply", str(preview_patch)],
                    cwd=workspace,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    shell=False,
                    timeout=15,
                )
        except (OSError, subprocess.SubprocessError) as exc:
            return {"status": "invalid_patch", "reason": str(exc)}
        if result.returncode != 0:
            return {"status": "invalid_patch", "reason": (result.stdout + result.stderr)[-2000:]}
        after = {relative: (workspace / relative).read_text(encoding="utf-8") for relative in source_paths}
        return {"status": "ready", "base_commit": head, "before": before, "after": after, "patch": patch}


def make_task_archive(task: dict[str, Any]) -> bytes:
    """Build an in-memory download containing package files and real evidence."""

    package = Path(str(task.get("path", ""))).resolve(strict=True)
    output = io.BytesIO()
    total = 0
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(package.rglob("*")):
            if not path.is_file() or path.is_symlink() or path.name.lower() in _SECRET_NAMES:
                continue
            relative = path.relative_to(package)
            if any(part.lower() in {".venv", "__pycache__", ".git"} for part in relative.parts):
                continue
            size = path.stat().st_size
            if size > _MAX_EVIDENCE_BYTES or total + size > 64 * 1024 * 1024:
                continue
            total += size
            archive.write(path, f"{package.name}/{relative.as_posix()}")
    return output.getvalue()


def load_ui_settings(root: Path | None = None) -> dict[str, Any]:
    base = (root or project_root()).resolve()
    data = read_json(base / ".codeforge" / "ui-settings.json") or {}
    allowed = {"theme", "provider", "model", "repository_path", "base_commit", "docker_cli", "onboarding_complete"}
    return {key: value for key, value in data.items() if key in allowed}


def save_ui_settings(settings: dict[str, Any], root: Path | None = None) -> None:
    base = (root or project_root()).resolve()
    allowed = {"theme", "provider", "model", "repository_path", "base_commit", "docker_cli", "onboarding_complete"}
    stored = {key: value for key, value in settings.items() if key in allowed}
    target = base / ".codeforge" / "ui-settings.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(stored, indent=2) + "\n", encoding="utf-8")
