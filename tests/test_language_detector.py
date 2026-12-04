
from pathlib import Path

import pytest

from repository.language_detector import (
    LanguageDetectionError,
    detect_languages,
)


def create_files(root: Path, files: list[str]) -> None:
    """Create test files and their parent directories."""
    for filename in files:
        file_path = root / filename
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text("# test file", encoding="utf-8")


def test_detect_python_project(tmp_path):
    create_files(
        tmp_path,
        ["main.py", "utils.py", "tests/test_main.py"],
    )

    result = detect_languages(str(tmp_path))

    assert result["primary_language"] == "Python"
    assert result["file_counts"]["Python"] == 3
    assert result["total_source_files"] == 3


def test_detect_multiple_languages(tmp_path):
    create_files(
        tmp_path,
        ["main.py", "app.js", "index.ts"],
    )

    result = detect_languages(str(tmp_path))

    assert result["primary_language"] == "JavaScript"
    assert result["languages"] == ["JavaScript", "Python", "TypeScript"]
    assert result["total_source_files"] == 3


def test_ignore_dependency_and_build_directories(tmp_path):
    create_files(
        tmp_path,
        [
            "main.py",
            ".venv/lib/package.py",
            "node_modules/library/index.js",
            ".git/hooks/script.py",
            "dist/bundle.js",
            "build/generated.py",
        ],
    )

    result = detect_languages(str(tmp_path))

    assert result["file_counts"] == {"Python": 1}
    assert result["total_source_files"] == 1


def test_ignore_non_source_files(tmp_path):
    create_files(
        tmp_path,
        [
            "README.md",
            "config.json",
            "requirements.txt",
            "package-lock.json",
            "main.py",
        ],
    )

    result = detect_languages(str(tmp_path))

    assert result["file_counts"] == {"Python": 1}


def test_primary_language_tie_breaking_is_deterministic(tmp_path):
    create_files(
        tmp_path,
        ["main.py", "app.js"],
    )

    result = detect_languages(str(tmp_path))

    assert result["primary_language"] == "JavaScript"


def test_empty_repository(tmp_path):
    result = detect_languages(str(tmp_path))

    assert result["primary_language"] is None
    assert result["languages"] == []
    assert result["file_counts"] == {}
    assert result["total_source_files"] == 0


def test_invalid_repository_path(tmp_path):
    missing_path = tmp_path / "does_not_exist"

    with pytest.raises(LanguageDetectionError):
        detect_languages(str(missing_path))


def test_repository_path_is_a_file(tmp_path):
    file_path = tmp_path / "not_a_directory"
    file_path.write_text("test", encoding="utf-8")

    with pytest.raises(LanguageDetectionError):
        detect_languages(str(file_path))

def test_detect_extensionless_python_script(tmp_path):
    script = tmp_path / "run_task"
    script.write_text(
        "#!/usr/bin/env python3\nprint('hello')\n",
        encoding="utf-8",
    )

    result = detect_languages(str(tmp_path))

    assert result["primary_language"] == "Python"
    assert result["file_counts"]["Python"] == 1
    assert result["language_details"]["Python"]["detection_methods"] == {
        "shebang": 1
    }


def test_source_size_statistics(tmp_path):
    create_files(tmp_path, ["main.py", "app.js"])

    result = detect_languages(str(tmp_path))

    assert result["total_source_bytes"] > 0
    assert result["language_details"]["Python"]["source_bytes"] > 0
    assert result["language_details"]["JavaScript"]["source_bytes"] > 0


def test_custom_ignored_directory(tmp_path):
    create_files(
        tmp_path,
        ["main.py", "custom_vendor/library.py"],
    )

    result = detect_languages(
        str(tmp_path),
        ignored_directories={"custom_vendor"},
    )

    assert result["file_counts"] == {"Python": 1}


def test_disable_shebang_detection(tmp_path):
    script = tmp_path / "run_task"
    script.write_text(
        "#!/usr/bin/env python3\nprint('hello')\n",
        encoding="utf-8",
    )

    result = detect_languages(
        str(tmp_path),
        detect_shebangs=False,
    )

    assert result["total_source_files"] == 0
    assert result["primary_language"] is None
def test_primary_language_uses_highest_file_count(tmp_path):
    create_files(
        tmp_path,
        [
            "main.py",
            "utils.py",
            "service.py",
            "app.js",
            "index.ts",
        ],
    )

    result = detect_languages(str(tmp_path))

    assert result["primary_language"] == "Python"
    assert result["file_counts"]["Python"] == 3