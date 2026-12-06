"""Harbor task structure checks and official NOP/Oracle execution."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable


class HarborValidationError(ValueError):
    """A task package is malformed or Harbor could not be invoked."""


@dataclass(frozen=True, slots=True)
class HarborRun:
    agent: str
    command: tuple[str, ...]
    exit_code: int | None
    reward: float | None
    outcome: str
    stdout: str
    stderr: str


def validate_task_package(task_dir: str | Path) -> dict[str, Any]:
    """Validate Harbor's required task files and core manifest values."""

    root = Path(task_dir).expanduser().resolve(strict=True)
    required = (
        "instruction.md",
        "task.toml",
        "solution/solve.sh",
        "solution/reference.patch",
        "environment/Dockerfile",
        "tests/test.sh",
        "tests/test_runner.sh",
        "tests/fail_to_pass.json",
        "tests/pass_to_pass.json",
    )
    missing = [name for name in required if not (root / name).is_file()]
    if missing:
        raise HarborValidationError(f"Missing required Harbor files: {', '.join(missing)}")
    try:
        manifest = tomllib.loads((root / "task.toml").read_text(encoding="utf-8"))
        fail_to_pass = json.loads((root / "tests/fail_to_pass.json").read_text(encoding="utf-8"))
        pass_to_pass = json.loads((root / "tests/pass_to_pass.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        raise HarborValidationError("Harbor task metadata or test manifest is invalid.") from exc

    task = manifest.get("task", {})
    metadata = manifest.get("metadata", {})
    if manifest.get("schema_version") != "1.4":
        raise HarborValidationError("Unsupported task.toml schema_version.")
    if not isinstance(task.get("name"), str) or not task["name"].strip():
        raise HarborValidationError("task.toml requires a task.name.")
    if metadata.get("category") != "programming":
        raise HarborValidationError("Harbor task category must be programming.")
    if not re.fullmatch(r"[0-9a-f]{40}", str(metadata.get("base_commit", ""))):
        raise HarborValidationError("metadata.base_commit must be a full lowercase SHA.")
    if not isinstance(fail_to_pass, list) or not fail_to_pass:
        raise HarborValidationError("fail_to_pass.json must contain feature test IDs.")
    if not isinstance(pass_to_pass, list) or not pass_to_pass:
        raise HarborValidationError("pass_to_pass.json must contain regression test IDs.")
    if not (root / "solution/reference.patch").read_text(encoding="utf-8").strip():
        raise HarborValidationError("Reference patch is empty.")
    parser_state: dict[str, Any] = {"status": "not_installed"}
    executable = shutil.which("harbor")
    if executable is None:
        import os

        sibling = Path(sys.executable).parent / ("harbor.exe" if os.name == "nt" else "harbor")
        if sibling.is_file():
            executable = str(sibling)
    if executable is not None:
        try:
            lint = subprocess.run(
                [executable, "lint", "--json", str(root)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                timeout=120,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise HarborValidationError("Harbor's task parser/linter could not run.") from exc
        parser_state = {
            "status": "passed" if lint.returncode == 0 else "failed",
            "exit_code": lint.returncode,
            "stdout": lint.stdout,
            "stderr": lint.stderr,
        }
        if lint.returncode != 0:
            raise HarborValidationError(
                "Harbor 0.25.x rejected the task package: "
                f"{(lint.stdout + lint.stderr)[-3000:]}"
            )
    return {
        "task_name": task["name"],
        "base_commit": metadata["base_commit"],
        "feature_test_count": len(fail_to_pass),
        "regression_test_count": len(pass_to_pass),
        "harbor_package_structure": "valid",
        "harbor_parser": parser_state,
    }


def _extract_reward(stdout: str, stderr: str, output_dir: Path) -> float | None:
    candidates: list[float] = []
    combined = f"{stdout}\n{stderr}"
    for match in re.finditer(r"(?i)reward\s*[:=]\s*(0(?:\.\d+)?|1(?:\.0+)?)", combined):
        candidates.append(float(match.group(1)))
    for result_file in output_dir.rglob("*.json") if output_dir.exists() else ():
        try:
            value = json.loads(result_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        stack = [value]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                for key, nested in item.items():
                    if key.lower() in {"reward", "mean_reward"} and isinstance(nested, (float, int)):
                        if 0 <= nested <= 1:
                            candidates.append(float(nested))
                    elif isinstance(nested, (dict, list)):
                        stack.append(nested)
            elif isinstance(item, list):
                stack.extend(item)
    return candidates[-1] if candidates else None


def run_harbor_agent(
    task_dir: str | Path,
    agent: str,
    output_dir: str | Path,
    *,
    timeout_seconds: int = 1800,
) -> HarborRun:
    """Invoke the requested Harbor agent and preserve its real output."""

    root = Path(task_dir).expanduser().resolve(strict=True)
    out = Path(output_dir).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    harbor = shutil.which("harbor")
    if harbor is None:
        import os

        sibling = Path(sys.executable).parent / ("harbor.exe" if os.name == "nt" else "harbor")
        if sibling.is_file():
            harbor = str(sibling)
    if harbor is None:
        return HarborRun(agent, (), None, None, "blocked: harbor not installed", "", "harbor executable not found")
    command = (
        harbor, "run", "-p", str(root), "-a", agent, "-k", "1",
        "-o", str(out), "--no-delete", "-y",
    )
    try:
        result = subprocess.run(
            list(command), capture_output=True, text=True, encoding="utf-8",
            errors="replace", shell=False, timeout=timeout_seconds,
        )
        stdout, stderr, code = result.stdout, result.stderr, result.returncode
        reward = _extract_reward(stdout, stderr, out)
        if code == 0 and reward is not None:
            outcome = "completed"
        elif "docker" in (stdout + stderr).lower() and any(
            marker in (stdout + stderr).lower()
            for marker in ("not found", "not installed", "cannot connect", "not running", "daemon")
        ):
            outcome = "blocked: docker unavailable"
        elif code == 0:
            outcome = "completed: reward not parsed"
        else:
            outcome = "failed"
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        code, reward, outcome = None, None, "timeout"
    except OSError as exc:
        stdout, stderr, code, reward, outcome = "", str(exc), None, None, "error"
    return HarborRun(agent, command, code, reward, outcome, stdout, stderr)


def run_official_matrix(
    task_dir: str | Path,
    output_root: str | Path,
    *,
    timeout_seconds: int = 1800,
    on_progress: Callable[[str, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run Harbor NOP and Oracle, writing each command's actual output."""

    root = Path(task_dir).expanduser().resolve(strict=True)
    output = Path(output_root).expanduser().resolve()
    report: dict[str, Any] = {"task_dir": str(root), "runs": {}}
    for agent in ("nop", "oracle"):
        run_dir = output / root.name / agent
        run = run_harbor_agent(root, agent, run_dir, timeout_seconds=timeout_seconds)
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "stdout.log").write_text(run.stdout, encoding="utf-8")
        (run_dir / "stderr.log").write_text(run.stderr, encoding="utf-8")
        package_run_dir = root / "evidence" / "harbor" / agent
        package_run_dir.mkdir(parents=True, exist_ok=True)
        (package_run_dir / "stdout.log").write_text(run.stdout, encoding="utf-8")
        (package_run_dir / "stderr.log").write_text(run.stderr, encoding="utf-8")
        payload = asdict(run)
        payload["command"] = list(run.command)
        report["runs"][agent] = payload
        if on_progress is not None:
            on_progress(agent, payload)
    package_evidence = root / "evidence.json"
    if package_evidence.is_file():
        try:
            package_record = json.loads(package_evidence.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            package_record = {}
        package_record["harbor_validation"] = {
            agent: {
                "outcome": result["outcome"],
                "exit_code": result["exit_code"],
                "reward": result["reward"],
                "evidence_dir": f"evidence/harbor/{agent}",
                "external_evidence_dir": str(output / root.name / agent),
            }
            for agent, result in report["runs"].items()
        }
        validation_record = package_record.setdefault("validation", {})
        if isinstance(validation_record, dict):
            for agent, result in report["runs"].items():
                validation_record[agent] = result["outcome"]
        package_evidence.write_text(json.dumps(package_record, indent=2) + "\n", encoding="utf-8")
    report_path = output / root.name / "validation.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_text = json.dumps(report, indent=2) + "\n"
    report_path.write_text(report_text, encoding="utf-8")
    (root / "evidence" / "harbor" / "validation.json").write_text(report_text, encoding="utf-8")
    return report
