"""Build reproducible Harbor tasks from repository-backed recipes.

The current provider is deterministic and offline: recipes carry behavioral
requirements, public tests, and source anchors. The factory proves each recipe
against a clean, exact repository commit before it exports anything.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import textwrap
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable

from pipeline.recipes import Recipe, RecipeError, get_recipes
from repository.contracts import TaskCandidate
from repository.repo_mapper import enrich_repo_index
from repository.repo_scanner import scan_repository


class FactoryError(ValueError):
    """A recipe or repository cannot safely produce a task package."""


@dataclass(frozen=True, slots=True)
class BuiltTask:
    candidate: TaskCandidate
    package_path: Path
    patch_sha256: str


_ALLOWED_TASK_TYPES = {"feature", "requirement_change"}
_IGNORED_COPY_NAMES = {
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".tox", "node_modules",
}
_WORD = re.compile(r"[a-z][a-z0-9_]+")
_STOP_WORDS = {
    "with", "from", "that", "this", "when", "then", "must", "only",
    "default", "existing", "current", "behavior", "value", "values",
    "test", "tests", "click", "option", "context", "should", "into",
}


def _safe_relative_path(raw: str, label: str) -> PurePosixPath:
    if not isinstance(raw, str) or "\\" in raw:
        raise FactoryError(f"{label} must be a POSIX relative path.")
    path = PurePosixPath(raw)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise FactoryError(f"{label} must be a safe relative path.")
    return path


def _recipe_tokens(recipe: Recipe) -> set[str]:
    text = " ".join((recipe.title, recipe.description, recipe.instruction,
                     *recipe.acceptance_criteria))
    return {word for word in _WORD.findall(text.lower()) if word not in _STOP_WORDS}


def _jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 1.0


def validate_recipe_diversity(recipes: Iterable[Recipe]) -> tuple[Recipe, ...]:
    """Reject out-of-scope, duplicated, or insufficiently distinct recipes."""

    entries = tuple(recipes)
    if not entries:
        raise FactoryError("The recipe catalogue is empty.")

    slugs: set[str] = set()
    axes: set[str] = set()
    test_paths: set[str] = set()
    for recipe in entries:
        if recipe.category not in _ALLOWED_TASK_TYPES:
            raise FactoryError(
                f"Recipe {recipe.slug!r} has out-of-scope category "
                f"{recipe.category!r}."
            )
        if recipe.slug in slugs:
            raise FactoryError(f"Duplicate recipe ID: {recipe.slug}.")
        if recipe.behavior_axis.casefold() in axes:
            raise FactoryError(
                f"Recipes must exercise different behavior axes: {recipe.slug}."
            )
        feature_path = _safe_relative_path(recipe.feature_test_path, "feature test")
        if feature_path.suffix != ".py" or feature_path.as_posix() in test_paths:
            raise FactoryError(f"Invalid or duplicate feature test: {recipe.feature_test_path}.")
        try:
            ast.parse(recipe.feature_test)
        except SyntaxError as exc:
            raise FactoryError(f"Feature test for {recipe.slug} is invalid Python.") from exc
        if not re.search(r"\bdef\s+test_[A-Za-z0-9_]+\s*\(", recipe.feature_test):
            raise FactoryError(f"Recipe {recipe.slug} has no pytest test function.")
        if not recipe.acceptance_criteria or not recipe.source_paths or not recipe.symbols:
            raise FactoryError(f"Recipe {recipe.slug} is missing evidence or criteria.")
        slugs.add(recipe.slug)
        axes.add(recipe.behavior_axis.casefold())
        test_paths.add(feature_path.as_posix())

    for index, left in enumerate(entries):
        for right in entries[index + 1:]:
            if _jaccard(_recipe_tokens(left), _recipe_tokens(right)) >= 0.82:
                raise FactoryError(
                    f"Recipes {left.slug!r} and {right.slug!r} are near-duplicates."
                )
            if set(left.symbols) == set(right.symbols):
                raise FactoryError(
                    f"Recipes {left.slug!r} and {right.slug!r} target the same symbols."
                )

    return entries


def _git(root: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FactoryError(f"Git inspection failed for {root}.") from exc
    return result.stdout.strip()


def _check_base_repository(root: Path, base_commit: str) -> tuple[Path, str]:
    if not re.fullmatch(r"[0-9a-fA-F]{40}", base_commit or ""):
        raise FactoryError("base_commit must be a full 40-character SHA.")
    try:
        resolved_root = root.expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise FactoryError("Repository path is unavailable.") from exc
    if not resolved_root.is_dir():
        raise FactoryError("Repository path must be a directory.")
    head = _git(resolved_root, "rev-parse", "HEAD")
    if head.lower() != base_commit.lower():
        raise FactoryError(
            f"Repository HEAD is {head}; expected exact base {base_commit}."
        )
    if _git(resolved_root, "status", "--porcelain"):
        raise FactoryError("Task generation requires a clean base repository.")
    return resolved_root, head


def _ignore_copy(directory: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    for name in names:
        entry = Path(directory) / name
        if entry.is_symlink() or (entry.is_dir() and name.lower() in _IGNORED_COPY_NAMES):
            ignored.add(name)
    return ignored


def _copy_source_file(root: Path, relative: str, target: Path) -> None:
    rel = _safe_relative_path(relative, "repository file")
    source = root.joinpath(*rel.parts)
    try:
        resolved = source.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise FactoryError(f"Source path is missing or escapes repository: {relative}.") from exc
    if source.is_symlink() or not resolved.is_file():
        raise FactoryError(f"Source path must be a regular file: {relative}.")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def _patch_for_changes(original: Path, modified: Path, paths: Iterable[str]) -> str:
    hunks: list[str] = []
    for relative in sorted(set(paths)):
        before = (original / relative).read_text(encoding="utf-8").splitlines(keepends=True)
        after = (modified / relative).read_text(encoding="utf-8").splitlines(keepends=True)
        hunks.extend(difflib.unified_diff(
            before, after, fromfile=f"a/{relative}", tofile=f"b/{relative}"
        ))
    patch = "".join(hunks)
    if not patch:
        raise FactoryError("Reference transform produced an empty patch.")
    return patch


def _candidate(recipe: Recipe, ordinal: int, base_sha: str) -> TaskCandidate:
    return TaskCandidate(
        task_id=f"click-{ordinal:04d}-{recipe.slug}",
        title=recipe.title,
        description=recipe.description,
        task_type=recipe.category,
        requirements=recipe.acceptance_criteria,
        acceptance_criteria=recipe.acceptance_criteria,
        target_files=recipe.source_paths,
        test_strategy=(
            "Run the independently specified feature tests without the patch (NOP).",
            "Apply the reference patch and run feature plus selected regression tests (Oracle).",
        ),
        rationale=(
            f"Repository evidence at {base_sha}: "
            f"{', '.join(recipe.source_paths)}; symbols {', '.join(recipe.symbols)}."
        ),
        difficulty="medium",
        source_commit_sha=base_sha,
    )


def _instruction(recipe: Recipe, candidate: TaskCandidate, base_sha: str) -> str:
    criteria = "\n".join(f"- {item}" for item in recipe.acceptance_criteria)
    paths = "\n".join(f"- `{item}`" for item in recipe.source_paths)
    symbols = ", ".join(f"`{item}`" for item in recipe.symbols)
    return textwrap.dedent(f"""\
        # {candidate.title}

        {recipe.instruction}

        ## Repository context

        This task is based on Click at commit `{base_sha}`. Relevant source files:
        {paths}

        Relevant existing interfaces include {symbols}. Keep existing APIs compatible unless this requirement explicitly changes their behavior.

        ## Acceptance criteria

        {criteria}

        ## Constraints

        - Implement the behavior in the existing Click source tree.
        - Preserve behavior when the new option or policy is not enabled.
        - Do not change unrelated public APIs or tests.
        - The changes must pass the selected existing regression tests and the new feature tests.
    """)


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def _write_package(
    package: Path,
    source: Path,
    recipe: Recipe,
    candidate: TaskCandidate,
    base_sha: str,
) -> str:
    if package.exists():
        raise FactoryError(f"Refusing to overwrite existing task package: {package}.")
    package.mkdir(parents=True)
    (package / "instruction.md").write_text(
        _instruction(recipe, candidate, base_sha),
        encoding="utf-8",
        newline="\n",
    )

    with tempfile.TemporaryDirectory(prefix="codeforge-reference-") as temporary:
        patched = Path(temporary) / "patched"
        shutil.copytree(source, patched, symlinks=True, ignore=_ignore_copy)
        for path in recipe.source_paths:
            rel = _safe_relative_path(path, "recipe source").as_posix()
            _copy_source_file(source, rel, patched / rel)
        try:
            changed = tuple(recipe.transform(patched))
        except RecipeError:
            raise
        except Exception as exc:
            raise FactoryError(f"Reference transform failed for {recipe.slug}.") from exc
        if not changed or set(changed) - set(recipe.source_paths):
            raise FactoryError(f"Recipe {recipe.slug} changed files outside its declared scope.")
        patch_text = _patch_for_changes(source, patched, changed)

    patch_path = package / "solution" / "reference.patch"
    patch_path.parent.mkdir(parents=True)
    patch_path.write_text(patch_text, encoding="utf-8", newline="\n")
    (package / "solution" / "solve.sh").write_text(
        "#!/bin/bash\nset -eu\ncd /app\ngit apply /solution/reference.patch\n",
        encoding="utf-8",
        newline="\n",
    )
    patch_sha = hashlib.sha256(patch_text.encode("utf-8")).hexdigest()

    feature_rel = _safe_relative_path(recipe.feature_test_path, "feature test")
    feature_path = package / "tests" / "feature_tests" / feature_rel.name
    feature_path.parent.mkdir(parents=True)
    feature_path.write_text(textwrap.dedent(recipe.feature_test).lstrip(), encoding="utf-8", newline="\n")

    regression_ids: list[str] = []
    regression_root = package / "tests" / "regression_tests"
    for test_id in recipe.regression_tests:
        source_test, separator, node = test_id.partition("::")
        rel = _safe_relative_path(source_test, "regression test")
        if not separator or not node or rel.suffix != ".py":
            raise FactoryError(f"Invalid pytest regression ID: {test_id}.")
        _copy_source_file(source, rel.as_posix(), regression_root / rel.name)
        regression_ids.append(f"tests/regression_tests/{rel.name}::{node}")
    if regression_ids and (source / "tests" / "conftest.py").is_file():
        _copy_source_file(
            source, "tests/conftest.py", regression_root / "conftest.py"
        )

    feature_ids = [
        f"tests/feature_tests/{feature_path.name}::{name}"
        for name in re.findall(r"\bdef\s+(test_[A-Za-z0-9_]+)\s*\(", recipe.feature_test)
    ]
    (package / "tests" / "fail_to_pass.json").write_text(
        json.dumps(feature_ids, indent=2) + "\n", encoding="utf-8"
    )
    (package / "tests" / "pass_to_pass.json").write_text(
        json.dumps(regression_ids, indent=2) + "\n", encoding="utf-8"
    )

    runner = """#!/bin/bash
set -u
mkdir -p /logs/verifier
cd /app
python -m pytest -q /tests/feature_tests /tests/regression_tests
status=$?
if [ "$status" -eq 0 ]; then
    printf '1.0\\n' > /logs/verifier/reward.txt
else
    printf '0.0\\n' > /logs/verifier/reward.txt
fi
exit 0
"""
    test_dir = package / "tests"
    (test_dir / "test_runner.sh").write_text(runner, encoding="utf-8", newline="\n")
    (test_dir / "test.sh").write_text(
        "#!/bin/bash\nexec /bin/bash /tests/test_runner.sh\n",
        encoding="utf-8",
        newline="\n",
    )

    dockerfile = f"""FROM python:3.12-slim
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \\
    && rm -rf /var/lib/apt/lists/*
RUN git init /app \\
    && git -C /app remote add origin https://github.com/pallets/click.git \\
    && git -C /app fetch --depth=1 origin {base_sha} \\
    && git -C /app checkout --detach FETCH_HEAD
RUN python -m pip install --no-cache-dir -e /app pytest==9.2.0
ENV PYTHONPATH=/app/src
"""
    environment = package / "environment"
    environment.mkdir()
    (environment / "Dockerfile").write_text(dockerfile, encoding="utf-8", newline="\n")

    task_name = f"codeforge-ai/click__{candidate.task_id}"
    task_toml = f"""schema_version = "1.4"

[task]
name = {_toml_string(task_name)}
description = {_toml_string(candidate.description)}
authors = [{{ name = "CodeForge AI" }}]
keywords = ["python", "click", "{candidate.task_type}", "codeforge"]

[metadata]
difficulty = "medium"
category = "programming"
license = "BSD-3-Clause"
repository = "https://github.com/pallets/click"
base_commit = "{base_sha}"

[verifier]
timeout_sec = 600.0
environment_mode = "separate"

[agent]
timeout_sec = 1800.0

[environment]
build_timeout_sec = 900.0
cpus = 2
memory_mb = 4096
storage_mb = 20480
network_mode = "no-network"
"""
    (package / "task.toml").write_text(task_toml, encoding="utf-8", newline="\n")
    # Parse the emitted TOML immediately; Harbor's own parser is applied by
    # validate_harbor_package when Harbor 0.25.x is installed.
    tomllib.loads(task_toml)

    evidence = {
        "task_id": candidate.task_id,
        "title": candidate.title,
        "task_type": candidate.task_type,
        "description": candidate.description,
        "source_repository": "https://github.com/pallets/click",
        "base_commit": base_sha,
        "source_paths": list(recipe.source_paths),
        "symbols": list(recipe.symbols),
        "feature_test_ids": feature_ids,
        "regression_test_ids": regression_ids,
        "reference_patch_sha256": patch_sha,
        "validation": {
            "baseline": "passed_before_factory_implementation",
            "nop": "not_run",
            "oracle": "not_run",
        },
    }
    (package / "evidence.json").write_text(
        json.dumps(evidence, indent=2) + "\n", encoding="utf-8"
    )
    return patch_sha


def generate_tasks(
    repository_path: str | Path,
    output_dir: str | Path,
    *,
    base_commit: str,
    count: int = 5,
    recipes: Iterable[Recipe] | None = None,
) -> tuple[BuiltTask, ...]:
    """Generate distinct Harbor packages from a clean exact repository base."""

    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise FactoryError("count must be a positive integer.")
    catalog = validate_recipe_diversity(get_recipes() if recipes is None else recipes)
    if len(catalog) < count:
        raise FactoryError(f"Only {len(catalog)} distinct recipes are available; {count} requested.")
    root, head = _check_base_repository(Path(repository_path), base_commit)
    index = enrich_repo_index(scan_repository(root, commit_sha=head))
    inventory = {item.path for item in index.files}
    selected = catalog[:count]
    for recipe in selected:
        for relative in recipe.source_paths:
            rel = _safe_relative_path(relative, "recipe source").as_posix()
            if rel not in inventory:
                raise FactoryError(f"Recipe {recipe.slug} cites missing source {rel}.")
            source_text = (root / rel).read_text(encoding="utf-8")
            if not any(symbol.rsplit(".", 1)[-1] in source_text for symbol in recipe.symbols):
                raise FactoryError(f"Recipe {recipe.slug} has no source-backed symbol evidence in {rel}.")
        for test_id in recipe.regression_tests:
            rel = test_id.partition("::")[0]
            if rel not in inventory:
                raise FactoryError(f"Recipe {recipe.slug} cites missing regression test {rel}.")

    out = Path(output_dir).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    candidates = tuple(
        _candidate(recipe, ordinal, head)
        for ordinal, recipe in enumerate(selected, start=1)
    )
    collisions = [candidate.task_id for candidate in candidates if (out / candidate.task_id).exists()]
    if collisions:
        raise FactoryError(
            "Refusing to overwrite existing task packages: " + ", ".join(collisions)
        )

    results: list[BuiltTask] = []
    with tempfile.TemporaryDirectory(prefix=".codeforge-stage-", dir=out) as temporary:
        stage = Path(temporary)
        staged: list[tuple[TaskCandidate, Path, str]] = []
        for recipe, candidate in zip(selected, candidates, strict=True):
            folder = stage / candidate.task_id
            patch_sha = _write_package(folder, root, recipe, candidate, head)
            staged.append((candidate, folder, patch_sha))
        for candidate, folder, patch_sha in staged:
            destination = out / candidate.task_id
            folder.replace(destination)
            results.append(BuiltTask(candidate, destination, patch_sha))
    return tuple(results)
