"""Command line interface for CodeForge AI."""

from __future__ import annotations

import argparse
from dataclasses import asdict, is_dataclass
import json
import shutil
import subprocess
import sys
from pathlib import Path

from pipeline.factory import FactoryError, generate_tasks
from pipeline.harbor import HarborValidationError, run_official_matrix, validate_task_package
from pipeline.validation import validate_task_locally
from repository.baseline_runner import run_baseline_tests
from repository.git_manager import clone_repository
from repository.repo_mapper import enrich_repo_index
from repository.repo_scanner import scan_repository


DEFAULT_CLICK_COMMIT = "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"
DEFAULT_CLICK_URL = "https://github.com/pallets/click"


def _root_from_arg(repo: str, commit: str, workspace: str) -> tuple[Path, str]:
    path = Path(repo).expanduser()
    if path.exists():
        root = path.resolve(strict=True)
        try:
            head = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                check=True, capture_output=True, text=True, shell=False, timeout=30,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError) as exc:
            raise FactoryError("The selected local path is not a Git checkout.") from exc
        if commit and head.lower() != commit.lower():
            raise FactoryError(f"Local checkout is at {head}, not requested commit {commit}.")
        return root, head
    result = clone_repository(repo, workspace_dir=workspace, commit=commit or None)
    return Path(result["repository_path"]), result["commit_sha"]


def _print_json(value: object) -> None:
    def normalize(item: object) -> object:
        if is_dataclass(item) and not isinstance(item, type):
            return normalize(asdict(item))
        if isinstance(item, dict):
            return {str(key): normalize(nested) for key, nested in item.items()}
        if isinstance(item, (tuple, list)):
            return [normalize(nested) for nested in item]
        if isinstance(item, Path):
            return str(item)
        return item

    print(json.dumps(normalize(value), indent=2, default=str))


def _emit_event(event: str, **fields: object) -> None:
    """Write one flushed JSONL event for live CLI and dashboard monitoring."""

    print(json.dumps({"event": event, **fields}, default=str), flush=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="codeforge", description="Repository-grounded coding task factory")
    commands = parser.add_subparsers(dest="command", required=True)

    inspect = commands.add_parser("inspect", help="Analyze a repository at an exact commit")
    inspect.add_argument("--repo", required=True)
    inspect.add_argument("--commit", default="")
    inspect.add_argument("--workspace", default="workspace")

    baseline = commands.add_parser("verify-baseline", help="Run indexed repository tests in a disposable copy")
    baseline.add_argument("--workspace", required=True)
    baseline.add_argument("--evidence", default="evidence/baseline")

    generate = commands.add_parser("generate", help="Generate repository-grounded Harbor task packages")
    generate.add_argument("--repo", default="workspace/pallets-click-8.5.1")
    generate.add_argument("--commit", default=DEFAULT_CLICK_COMMIT)
    generate.add_argument("--count", type=int, default=5)
    generate.add_argument("--output", default="generated_tasks")
    generate.add_argument("--workspace", default="workspace")

    validate = commands.add_parser("validate", help="Run local checks and Harbor NOP/Oracle")
    validate.add_argument("--task-dir", required=True)
    validate.add_argument("--repo", default="workspace/pallets-click-8.5.1")
    validate.add_argument("--output", default="evidence/harbor")
    validate.add_argument("--skip-harbor", action="store_true")

    export = commands.add_parser("export", help="Copy generated Harbor tasks to a submission directory")
    export.add_argument("--output", required=True)
    export.add_argument("--source", default="generated_tasks")

    run = commands.add_parser("run", help="Verify baseline, generate, and validate all requested tasks")
    run.add_argument("--repo", default="workspace/pallets-click-8.5.1")
    run.add_argument("--commit", default=DEFAULT_CLICK_COMMIT)
    run.add_argument("--count", type=int, default=5)
    run.add_argument("--output", default="generated_tasks")
    run.add_argument("--evidence", default="evidence")
    run.add_argument("--workspace", default="workspace")
    run.add_argument("--skip-harbor", action="store_true")
    return parser


def _inspect(repo: str, commit: str, workspace: str) -> int:
    root, sha = _root_from_arg(repo, commit, workspace)
    index = enrich_repo_index(scan_repository(root, source_url=repo, commit_sha=sha))
    _print_json({
        "repository_path": root,
        "source_url": repo,
        "commit_sha": sha,
        "primary_language": index.primary_language,
        "languages": index.languages,
        "file_count": len(index.files),
        "manifests": index.manifests,
        "test_file_count": len(index.test_files),
        "symbol_count": len(index.symbols),
    })
    return 0


def _run_generation(args: argparse.Namespace) -> int:
    root, sha = _root_from_arg(args.repo, args.commit, args.workspace)
    built = generate_tasks(root, args.output, base_commit=sha, count=args.count)
    _print_json([{
        "task_id": task.candidate.task_id,
        "title": task.candidate.title,
        "type": task.candidate.task_type,
        "base_commit": task.candidate.source_commit_sha,
        "package": task.package_path,
        "patch_sha256": task.patch_sha256,
    } for task in built])
    return 0


def _run_validation(task_dir: str, repo: str, output: str, skip_harbor: bool) -> int:
    package = Path(task_dir).resolve(strict=True)
    package_check = validate_task_package(package)
    root = Path(repo).expanduser().resolve(strict=True)
    local = validate_task_locally(
        root, package, Path(output).resolve() / "local", timeout_seconds=180
    )
    report: dict[str, object] = {"package": package_check, "local": local}
    if not skip_harbor:
        report["harbor"] = run_official_matrix(package, output)
    _print_json(report)
    harbor_runs = report.get("harbor", {}).get("runs", {})
    harbor_passed = skip_harbor or (
        harbor_runs.get("nop", {}).get("outcome") == "completed"
        and harbor_runs.get("nop", {}).get("reward") == 0.0
        and harbor_runs.get("oracle", {}).get("outcome") == "completed"
        and harbor_runs.get("oracle", {}).get("reward") == 1.0
    )
    return 0 if local["passed"] and harbor_passed else 1


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "inspect":
            return _inspect(args.repo, args.commit, args.workspace)
        if args.command == "verify-baseline":
            root = Path(args.workspace).expanduser().resolve(strict=True)
            index = enrich_repo_index(scan_repository(root))
            stage = run_baseline_tests(index, Path(args.evidence).resolve(), allow_execution=True)
            _print_json(stage)
            return 0 if stage.outcome == "passed" else 1
        if args.command == "generate":
            return _run_generation(args)
        if args.command == "validate":
            return _run_validation(args.task_dir, args.repo, args.output, args.skip_harbor)
        if args.command == "export":
            source = Path(args.source).expanduser().resolve(strict=True)
            destination = Path(args.output).expanduser().resolve()
            if destination.exists():
                raise FactoryError(f"Refusing to overwrite export directory: {destination}.")
            packages = [item for item in source.iterdir() if item.is_dir()]
            if not packages:
                raise FactoryError("No generated task packages were found.")
            destination.mkdir(parents=True)
            for package in packages:
                validate_task_package(package)
                shutil.copytree(package, destination / package.name)
            print(f"Exported {len(packages)} packages to {destination}")
            return 0
        if args.command == "run":
            root, sha = _root_from_arg(args.repo, args.commit, args.workspace)
            _emit_event("baseline_started", repository=str(root), base_commit=sha)
            index = enrich_repo_index(scan_repository(root, source_url=args.repo, commit_sha=sha))
            baseline = run_baseline_tests(
                index, Path(args.evidence).resolve() / "baseline", allow_execution=True
            )
            _emit_event("baseline_completed", outcome=baseline.outcome)
            if baseline.outcome != "passed":
                _print_json({"baseline": baseline, "stopped": True})
                return 1
            built = generate_tasks(root, args.output, base_commit=sha, count=args.count)
            _emit_event("task_generation_completed", count=len(built), base_commit=sha)
            results = []
            for task in built:
                try:
                    _emit_event("task_validation_started", task_id=task.candidate.task_id)
                    package_check = validate_task_package(task.package_path)
                    _emit_event(
                        "harbor_package_linted",
                        task_id=task.candidate.task_id,
                        status=package_check.get("harbor_parser", {}).get("status"),
                    )
                    local_result = validate_task_locally(
                        root,
                        task.package_path,
                        Path(args.evidence).resolve() / "local",
                        on_progress=lambda stage, result, task_id=task.candidate.task_id: _emit_event(
                            "local_validation_stage",
                            task_id=task_id,
                            stage=stage,
                            exit_code=result.get("exit_code"),
                            passed=result.get("passed"),
                            failed=result.get("failed"),
                            errors=result.get("errors"),
                            status=result.get("status"),
                        ),
                    )
                    harbor_result = None if args.skip_harbor else run_official_matrix(
                        task.package_path,
                        Path(args.evidence).resolve() / "harbor",
                        on_progress=lambda agent, result, task_id=task.candidate.task_id: _emit_event(
                            "harbor_run_completed",
                            task_id=task_id,
                            agent=agent,
                            outcome=result.get("outcome"),
                            exit_code=result.get("exit_code"),
                            reward=result.get("reward"),
                        ),
                    )
                    results.append({
                        "task_id": task.candidate.task_id,
                        "package": package_check,
                        "local": local_result,
                        "harbor": harbor_result,
                    })
                except (FactoryError, HarborValidationError, OSError) as exc:
                    results.append({"task_id": task.candidate.task_id, "error": str(exc)})
            _print_json({"baseline": baseline, "tasks": results})
            all_local = len(results) == args.count and all(
                item.get("local", {}).get("passed", False) for item in results
            )
            if args.skip_harbor:
                return 0 if all_local else 1
            all_harbor = all(
                item.get("harbor") is not None
                and item["harbor"].get("runs", {}).get("nop", {}).get("outcome") == "completed"
                and item["harbor"].get("runs", {}).get("nop", {}).get("reward") == 0.0
                and item["harbor"].get("runs", {}).get("oracle", {}).get("outcome") == "completed"
                and item["harbor"].get("runs", {}).get("oracle", {}).get("reward") == 1.0
                for item in results
            )
            return 0 if all_local and all_harbor else 1
    except (FactoryError, HarborValidationError, OSError, ValueError) as exc:
        print(f"codeforge: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
