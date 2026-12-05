
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from validation.runner import run_pytest


IGNORED = [
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "node_modules"
]


def copy_repository(source, destination):
    shutil.copytree(
        source,
        destination,
        ignore=shutil.ignore_patterns(*IGNORED)
    )


def copy_task_tests(source, repository):
    target = repository / "__codeforge_generated_tests__"

    if target.exists():
        raise ValueError("Generated test folder already exists.")

    if source.is_dir():
        shutil.copytree(source, target)
    else:
        target.mkdir()
        shutil.copy2(source, target / source.name)

    return target.name


def apply_solution(repository, patch):
    command = ["git", "apply", "--check", str(patch)]

    check = subprocess.run(
        command,
        cwd=repository,
        capture_output=True,
        text=True,
        timeout=30
    )

    if check.returncode != 0:
        return False, check.stderr or check.stdout

    result = subprocess.run(
        ["git", "apply", str(patch)],
        cwd=repository,
        capture_output=True,
        text=True,
        timeout=30
    )

    if result.returncode != 0:
        return False, result.stderr or result.stdout

    return True, "Solution patch applied successfully."


def error_result(message):
    return {
        "status": "ERROR",
        "exit_code": None,
        "passed": 0,
        "failed": 0,
        "duration_seconds": 0,
        "logs": message
    }


def validate_task(
    repo_path,
    solution_diff,
    new_tests_path,
    baseline_test_path=None,
    timeout=120
):
    repo = Path(repo_path).resolve()
    patch = Path(solution_diff).resolve()
    tests = Path(new_tests_path).resolve()

    if not repo.is_dir():
        raise ValueError("Repository folder not found.")

    if not patch.is_file():
        raise ValueError("Solution diff file not found.")

    if not tests.exists():
        raise ValueError("Generated tests not found.")

    with tempfile.TemporaryDirectory(
        prefix="codeforge_validation_"
    ) as temporary:
        workspace = Path(temporary)

        original = workspace / "original"
        solved = workspace / "solved"
        unsolved = workspace / "unsolved"

        # Stage 1: Original repository
        copy_repository(repo, original)

        original_result = run_pytest(
            original,
            baseline_test_path,
            timeout
        )

        # Create independent copies
        copy_repository(repo, solved)
        copy_repository(repo, unsolved)

        # Add generated tests to both copies
        test_folder_solved = copy_task_tests(tests, solved)
        test_folder_unsolved = copy_task_tests(tests, unsolved)

        # Stage 2: Apply solution and run generated tests
        applied, patch_logs = apply_solution(solved, patch)

        if applied:
            solution_result = run_pytest(
                solved,
                test_folder_solved,
                timeout
            )
        else:
            solution_result = error_result(patch_logs)

        # Stage 3: Run generated tests without solution
        removed_result = run_pytest(
            unsolved,
            test_folder_unsolved,
            timeout
        )

        original_ok = original_result["status"] == "PASS"
        solution_ok = solution_result["status"] == "PASS"

        removed_ok = (
            removed_result["status"] == "FAIL"
            and removed_result["failed"] > 0
        )

        return {
            "validation_passed": (
                original_ok and solution_ok and removed_ok
            ),
            "checks": {
                "original_tests": original_result,
                "solution_tests": solution_result,
                "removed_solution_tests": removed_result
            }
        }


def save_evidence(result, output_path):
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    output.write_text(
        json.dumps(result, indent=4),
        encoding="utf-8"
    )

    return str(output)
