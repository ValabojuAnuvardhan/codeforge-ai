
import re
import shutil
import subprocess
import tempfile

from pathlib import Path
from urllib.parse import urlsplit


class RepositoryError(Exception):
    """Raised when a repository operation fails."""


def normalize_github_url(repository_url: str) -> str:
    """Validate and normalize a GitHub HTTPS repository URL."""

    if not isinstance(repository_url, str):
        raise RepositoryError("Repository URL must be a string.")

    parsed = urlsplit(repository_url.strip())

    if parsed.scheme != "https":
        raise RepositoryError("Only HTTPS URLs are supported.")

    if parsed.netloc.lower() not in {
        "github.com",
        "www.github.com"
    }:
        raise RepositoryError("Only GitHub repositories are supported.")

    if parsed.query or parsed.fragment:
        raise RepositoryError("Query strings and fragments are not allowed.")

    parts = parsed.path.strip("/").split("/")

    if len(parts) != 2 or not all(parts):
        raise RepositoryError(
            "Expected: https://github.com/owner/repository"
        )

    owner, repository = parts

    if repository.endswith(".git"):
        repository = repository[:-4]

    valid_name = re.compile(r"^[A-Za-z0-9_.-]+$")

    if not valid_name.fullmatch(owner):
        raise RepositoryError("Invalid GitHub owner.")

    if not valid_name.fullmatch(repository):
        raise RepositoryError("Invalid repository name.")

    if owner in {".", ".."} or repository in {".", ".."}:
        raise RepositoryError("Invalid repository path.")

    return f"https://github.com/{owner}/{repository}.git"


def clone_repository(
    repository_url: str,
    workspace_dir: str = "workspace"
) -> dict:
    """
    Clone a GitHub repository into a unique workspace directory.
    Capture the original commit SHA.
    """

    clone_url = normalize_github_url(repository_url)

    workspace = Path(workspace_dir).resolve()
    workspace.mkdir(parents=True, exist_ok=True)

    repository_name = clone_url.rsplit("/", 1)[-1].removesuffix(".git")

    clone_path = Path(
        tempfile.mkdtemp(
            prefix=f"{repository_name}-",
            dir=str(workspace)
        )
    )

    try:
        subprocess.run(
            [
                "git", "clone",
                "--depth", "1",
                "--",
                clone_url,
                str(clone_path)
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=120
        )

        result = subprocess.run(
            [
                "git", "-C", str(clone_path),
                "rev-parse", "HEAD"
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=15
        )

        return {
            "repository_url": clone_url,
            "repository_name": repository_name,
            "repository_path": str(clone_path),
            "commit_sha": result.stdout.strip(),
            "status": "cloned"
        }

    except subprocess.TimeoutExpired as exc:
        shutil.rmtree(clone_path, ignore_errors=True)
        raise RepositoryError("Repository operation timed out.") from exc

    except subprocess.CalledProcessError as exc:
        shutil.rmtree(clone_path, ignore_errors=True)
        raise RepositoryError(
            f"Git operation failed: {exc.stderr.strip()}"
        ) from exc

    except Exception:
        shutil.rmtree(clone_path, ignore_errors=True)
        raise
