
from __future__ import annotations

import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


class LanguageDetectionError(Exception):
    """Raised when repository language detection fails."""


# Extension-based language identification.
LANGUAGE_EXTENSIONS: dict[str, set[str]] = {
    "Python": {".py", ".pyi"},
    "JavaScript": {".js", ".jsx", ".mjs", ".cjs"},
    "TypeScript": {".ts", ".tsx", ".mts", ".cts"},
    "Java": {".java"},
    "C": {".c", ".h"},
    "C++": {".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx"},
    "C#": {".cs"},
    "Go": {".go"},
    "Rust": {".rs"},
    "Ruby": {".rb"},
    "PHP": {".php"},
    "Swift": {".swift"},
    "Kotlin": {".kt", ".kts"},
    "Dart": {".dart"},
    "HTML": {".html", ".htm"},
    "CSS": {".css", ".scss", ".sass", ".less"},
    "Shell": {".sh", ".bash", ".zsh"},
    "PowerShell": {".ps1", ".psm1", ".psd1"},
    "SQL": {".sql"},
    "R": {".r"},
    "Scala": {".scala"},
    "Lua": {".lua"},
    "Perl": {".pl", ".pm"},
    "Elixir": {".ex", ".exs"},
    "Erlang": {".erl", ".hrl"},
    "Clojure": {".clj", ".cljs", ".cljc"},
    "Haskell": {".hs"},
    "OCaml": {".ml", ".mli"},
    "F#": {".fs", ".fsi", ".fsx"},
    "Groovy": {".groovy"},
    "Objective-C": {".m", ".mm"},
    "MATLAB": {".matlab"},
    "Julia": {".jl"},
    "Assembly": {".asm", ".s"},
    "Solidity": {".sol"},
    "Vue": {".vue"},
    "Svelte": {".svelte"},
}

# Directories that should not contribute to repository statistics.
DEFAULT_IGNORED_DIRECTORIES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    "virtualenv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    ".next",
    ".nuxt",
    ".turbo",
    "dist",
    "build",
    "target",
    "vendor",
    "coverage",
    "htmlcov",
    "site-packages",
    "bower_components",
    "Pods",
    "DerivedData",
    ".idea",
    ".vscode",
}

# Files that are not useful for source-language statistics.
IGNORED_FILENAMES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "cargo.lock",
    "poetry.lock",
    "pipfile.lock",
    "gemfile.lock",
    "composer.lock",
    "go.sum",
    "mix.lock",
}

IGNORED_SUFFIXES = (
    ".min.js",
    ".min.css",
    ".map",
    ".generated.py",
    ".g.py",
    ".pb.py",
)

# Extensionless script detection based on the interpreter in the shebang.
SHEBANG_PATTERNS = {
    "Python": re.compile(r"\bpython(?:\d+(?:\.\d+)*)?\b", re.I),
    "JavaScript": re.compile(r"\bnode\b", re.I),
    "Ruby": re.compile(r"\bruby\b", re.I),
    "Perl": re.compile(r"\bperl\b", re.I),
    "PHP": re.compile(r"\bphp\b", re.I),
    "Shell": re.compile(r"\b(?:bash|sh|zsh|dash)\b", re.I),
    "PowerShell": re.compile(r"\b(?:pwsh|powershell)\b", re.I),
}


def _build_extension_map() -> dict[str, str]:
    """Build a normalized extension-to-language lookup."""
    extension_map = {}

    for language, extensions in LANGUAGE_EXTENSIONS.items():
        for extension in extensions:
            normalized = extension.lower()

            if normalized in extension_map:
                raise RuntimeError(
                    f"Duplicate extension mapping: {normalized}"
                )

            extension_map[normalized] = language

    return extension_map


EXTENSION_TO_LANGUAGE = _build_extension_map()


def _detect_shebang(file_path: Path) -> str | None:
    """Identify supported extensionless scripts from their shebang."""
    try:
        with file_path.open("rb") as file:
            first_line = file.readline(256)

        if not first_line.startswith(b"#!"):
            return None

        shebang = first_line.decode("utf-8", errors="ignore")

        for language, pattern in SHEBANG_PATTERNS.items():
            if pattern.search(shebang):
                return language

    except (OSError, ValueError):
        return None

    return None


def _is_ignored_file(filename: str) -> bool:
    """Check whether a file should be excluded from analysis."""
    lower_name = filename.lower()

    if lower_name in IGNORED_FILENAMES:
        return True

    if lower_name.endswith(IGNORED_SUFFIXES):
        return True

    return False


def detect_languages(
    repository_path: str | Path,
    *,
    ignored_directories: set[str] | None = None,
    detect_shebangs: bool = True,
) -> dict[str, Any]:
    """
    Analyze a repository and identify its programming languages.

    Primary language is selected by:
      1. Highest number of source files.
      2. Alphabetical language name when counts are tied.

    Returns file counts, source sizes, percentages, and detection methods.
    """
    root = Path(repository_path).expanduser()

    if not root.exists():
        raise LanguageDetectionError(
            f"Repository path does not exist: {root}"
        )

    if not root.is_dir():
        raise LanguageDetectionError(
            f"Repository path is not a directory: {root}"
        )

    ignored_dirs = (
        DEFAULT_IGNORED_DIRECTORIES
        if ignored_directories is None
        else DEFAULT_IGNORED_DIRECTORIES | ignored_directories
    )

    file_counts: Counter[str] = Counter()
    source_bytes: Counter[str] = Counter()
    detection_methods: dict[str, Counter[str]] = defaultdict(Counter)

    total_source_files = 0
    total_source_bytes = 0

    # Iterative traversal avoids recursion-depth problems.
    pending_directories = [root]

    while pending_directories:
        current_directory = pending_directories.pop()

        try:
            with os.scandir(current_directory) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue

                        if entry.is_dir(follow_symlinks=False):
                            if entry.name not in ignored_dirs:
                                pending_directories.append(
                                    Path(entry.path)
                                )
                            continue

                        if not entry.is_file(follow_symlinks=False):
                            continue

                        if _is_ignored_file(entry.name):
                            continue

                        file_path = Path(entry.path)
                        language = EXTENSION_TO_LANGUAGE.get(
                            file_path.suffix.lower()
                        )
                        method = "extension"

                        # Use shebang only when the extension is unknown.
                        if language is None and detect_shebangs:
                            language = _detect_shebang(file_path)
                            method = "shebang"

                        if language is None:
                            continue

                        file_size = entry.stat(
                            follow_symlinks=False
                        ).st_size

                        file_counts[language] += 1
                        source_bytes[language] += file_size
                        detection_methods[language][method] += 1

                        total_source_files += 1
                        total_source_bytes += file_size

                    except OSError:
                        # Skip inaccessible or changing individual entries.
                        continue

        except OSError as exc:
            raise LanguageDetectionError(
                f"Could not scan directory {current_directory}: {exc}"
            ) from exc

    # Deterministic order: count descending, then name ascending.
    ordered_languages = sorted(
        file_counts,
        key=lambda language: (-file_counts[language], language.lower()),
    )

    primary_language = (
        ordered_languages[0] if ordered_languages else None
    )

    file_count_result = {
        language: file_counts[language]
        for language in ordered_languages
    }

    language_details = {}

    for language in ordered_languages:
        count = file_counts[language]

        percentage = (
            round((count / total_source_files) * 100, 2)
            if total_source_files
            else 0.0
        )

        language_details[language] = {
            "file_count": count,
            "source_bytes": source_bytes[language],
            "percentage": percentage,
            "detection_methods": dict(
                detection_methods[language]
            ),
        }

    return {
        "repository_path": str(root.resolve()),
        "primary_language": primary_language,
        "languages": ordered_languages,
        "file_counts": file_count_result,
        "language_details": language_details,
        "total_source_files": total_source_files,
        "total_source_bytes": total_source_bytes,
        "detection_method": "extension_and_shebang",
    }
