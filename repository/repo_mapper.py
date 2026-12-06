
"""Deterministic, bounded source-code symbol mapping for CodeForge AI."""

from __future__ import annotations
from dataclasses import replace
import ast
from pathlib import Path, PurePosixPath
from typing import Iterable

from repository.contracts import RepoFile, RepoIndex, RepoSymbol


class RepositoryMappingError(Exception):
    """Raised when repository symbol mapping cannot safely proceed."""


SUPPORTED_EXTENSIONS = {".py", ".pyi"}

DEFAULT_MAX_FILE_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_SYMBOLS = 20_000


class _SymbolVisitor(ast.NodeVisitor):
    """Extract Python classes, functions and methods with source locations."""

    def __init__(self, relative_path: str) -> None:
        self.relative_path = relative_path
        self.symbols: list[RepoSymbol] = []
        self.scope: list[str] = []
        self.scope_kinds: list[str] = []

    def _qualified_name(self, name: str) -> str:
        return ".".join([*self.scope, name])

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._add_symbol(node, "class")

        self.scope.append(node.name)
        self.scope_kinds.append("class")

        try:
            self.generic_visit(node)
        finally:
            self.scope.pop()
            self.scope_kinds.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def _visit_function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
    ) -> None:
        kind = (
            "method"
            if self.scope_kinds and self.scope_kinds[-1] == "class"
            else "function"
        )

        self._add_symbol(node, kind)

        self.scope.append(node.name)
        self.scope_kinds.append(kind)

        try:
            self.generic_visit(node)
        finally:
            self.scope.pop()
            self.scope_kinds.pop()

    def _add_symbol(
        self,
        node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
        kind: str,
    ) -> None:
        start = node.lineno

        # Include decorators in the reported source range.
        if node.decorator_list:
            start = min(
                start,
                *(decorator.lineno for decorator in node.decorator_list),
            )

        end = node.end_lineno or node.lineno

        signature = None

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            arguments = ast.unparse(node.args)
            prefix = "async " if isinstance(
                node, ast.AsyncFunctionDef
            ) else ""

            signature = f"{prefix}{node.name}({arguments})"

            if node.returns is not None:
                signature += f" -> {ast.unparse(node.returns)}"

        self.symbols.append(
            RepoSymbol(
                path=self.relative_path,
                name=node.name,
                qualified_name=self._qualified_name(node.name),
                kind=kind,
                line_start=start,
                line_end=end,
                signature=signature,
            )
        )


def map_repository_symbols(
    repository_path: str | Path,
    files: Iterable[RepoFile | str],
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_symbols: int = DEFAULT_MAX_SYMBOLS,
) -> tuple[RepoSymbol, ...]:
    """Map Python classes, functions and methods in an existing inventory.

    Only files supplied by repository intelligence are considered.

    Unsupported languages are skipped. Invalid Python syntax is skipped,
    because an incomplete repository should not prevent inventory creation.

    Filesystem errors and resource-limit violations raise
    RepositoryMappingError.
    """

    if (
        isinstance(max_file_bytes, bool)
        or not isinstance(max_file_bytes, int)
        or max_file_bytes <= 0
    ):
        raise ValueError("max_file_bytes must be a positive integer.")

    if (
        isinstance(max_symbols, bool)
        or not isinstance(max_symbols, int)
        or max_symbols <= 0
    ):
        raise ValueError("max_symbols must be a positive integer.")

    root = Path(repository_path).expanduser().resolve()

    if not root.exists() or not root.is_dir():
        raise RepositoryMappingError(
            "Repository path must be an existing directory."
        )

    normalized_paths: set[str] = set()

    for item in files:
        relative_path = item.path if isinstance(item, RepoFile) else item

        if not isinstance(relative_path, str) or not relative_path.strip():
            raise RepositoryMappingError("Invalid inventory file path.")

        relative = PurePosixPath(relative_path)

        if relative.is_absolute() or ".." in relative.parts:
            raise RepositoryMappingError(
                f"Unsafe repository path: {relative_path}"
            )

        normalized_paths.add(relative.as_posix())

    all_symbols: list[RepoSymbol] = []

    for relative_path in sorted(normalized_paths):
        relative = PurePosixPath(relative_path)

        if relative.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue

        file_path = root.joinpath(*relative.parts)

        try:
            if file_path.is_symlink():
                continue

            resolved = file_path.resolve(strict=True)
            resolved.relative_to(root)

            if not resolved.is_file():
                continue

            size = resolved.stat().st_size

            if size > max_file_bytes:
                raise RepositoryMappingError(
                    f"Source file exceeds size limit: {relative_path}"
                )

            source = resolved.read_text(encoding="utf-8")

        except UnicodeDecodeError:
            # Binary or non-UTF-8 files are not Python source candidates.
            continue

        except FileNotFoundError:
            continue

        except OSError as exc:
            raise RepositoryMappingError(
                f"Could not read {relative_path}: {exc}"
            ) from exc

        try:
            tree = ast.parse(source, filename=relative_path)
        except SyntaxError:
            continue

        visitor = _SymbolVisitor(relative_path)
        visitor.visit(tree)

        if len(all_symbols) + len(visitor.symbols) > max_symbols:
            raise RepositoryMappingError(
                "Repository symbol-count limit exceeded."
            )

        all_symbols.extend(visitor.symbols)

    return tuple(
        sorted(
            all_symbols,
            key=lambda symbol: (
                symbol.path,
                symbol.line_start,
                symbol.qualified_name,
            ),
        )
    )
def enrich_repo_index(
    index: RepoIndex,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_symbols: int = DEFAULT_MAX_SYMBOLS,
) -> RepoIndex:
    """Return a new RepoIndex enriched with discovered source symbols.

    The original RepoIndex is never modified.
    Existing repository metadata and schema version are preserved.
    Generated files are excluded from symbol extraction.
    """

    if not isinstance(index, RepoIndex):
        raise TypeError("index must be a RepoIndex instance.")

    source_files = (
        item
        for item in index.files
        if not item.is_generated
    )

    symbols = map_repository_symbols(
        index.repository_path,
        source_files,
        max_file_bytes=max_file_bytes,
        max_symbols=max_symbols,
    )

    return replace(index, symbols=symbols)