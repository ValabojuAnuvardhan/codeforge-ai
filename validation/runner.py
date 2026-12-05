
import re
import subprocess
import sys
import time
from pathlib import Path


def run_pytest(repo_path, test_path=None, timeout=120):
    """
    Execute Pytest in a trusted repository and capture its results.

    Do not use this host-based runner for untrusted repositories.
    Use Docker isolation for those repositories.
    """

    root = Path(repo_path).resolve()

    if not root.is_dir():
        raise ValueError(f"Repository does not exist: {root}")

    command = [sys.executable, "-m", "pytest", "-q"]

    if test_path:
        target = (root / test_path).resolve()

        if target != root and root not in target.parents:
            raise ValueError("Test path must be inside the repository.")

        if not target.exists():
            raise ValueError(f"Test path does not exist: {target}")

        command.append(str(target))

    start = time.monotonic()

    try:
        result = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False
        )

        duration = round(time.monotonic() - start, 2)
        logs = (result.stdout or "") + "\n" + (result.stderr or "")

        passed = re.search(r"(\d+) passed", logs)
        failed = re.search(r"(\d+) failed", logs)

        return {
            "status": "PASS" if result.returncode == 0 else "FAIL",
            "exit_code": result.returncode,
            "passed": int(passed.group(1)) if passed else 0,
            "failed": int(failed.group(1)) if failed else 0,
            "duration_seconds": duration,
            "logs": logs
        }

    except subprocess.TimeoutExpired as error:
        return {
            "status": "TIMEOUT",
            "exit_code": None,
            "passed": 0,
            "failed": 0,
            "duration_seconds": timeout,
            "logs": f"Test execution exceeded {timeout} seconds."
        }
