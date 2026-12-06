"""Lifecycle helpers for isolated disposable repository workspaces."""

from __future__ import annotations

import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Sequence


class WorkspaceError(ValueError):
    """A workspace request is unsafe or outside the managed temporary root."""


_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


class WorkspaceManager:
    """Create named temporary workspaces and remove them on context exit.

    A subprocess workspace is disposable, not a security sandbox. Callers still
    need an actual isolation boundary when executing untrusted project code.
    """

    def __init__(self, *, parent: str | Path | None = None, prefix: str = "codeforge-workspace-"):
        self.parent = Path(parent).expanduser().resolve() if parent is not None else None
        if self.parent is not None:
            self.parent.mkdir(parents=True, exist_ok=True)
        if not prefix or Path(prefix).name != prefix or ".." in prefix:
            raise WorkspaceError("Workspace prefix must be a plain directory-name prefix.")
        self.prefix = prefix
        self._active_root: Path | None = None

    @contextmanager
    def open(self, names: Sequence[str]) -> Iterator[dict[str, Path]]:
        """Create one temporary root with validated named child directories."""

        if self._active_root is not None:
            raise WorkspaceError("This workspace manager already has an active context.")
        if not names or len(set(names)) != len(names):
            raise WorkspaceError("Workspace names must be non-empty and unique.")
        if any(not isinstance(name, str) or not _NAME_PATTERN.fullmatch(name) for name in names):
            raise WorkspaceError("Workspace names may contain only letters, digits, dot, dash, and underscore.")
        with tempfile.TemporaryDirectory(prefix=self.prefix, dir=self.parent) as temporary:
            root = Path(temporary).resolve(strict=True)
            self._active_root = root
            try:
                workspaces = {}
                for name in names:
                    child = root / name
                    child.mkdir()
                    workspaces[name] = child
                yield workspaces
            finally:
                self._active_root = None

    def copy_repository(
        self,
        source: str | Path,
        destination: str | Path,
        *,
        ignore: Callable[[str, list[str]], set[str]] | None = None,
        max_files: int = 20_000,
        max_total_bytes: int = 500 * 1024 * 1024,
        max_file_bytes: int = 10 * 1024 * 1024,
        max_depth: int = 64,
    ) -> Path:
        """Copy a checkout into this manager's active workspace without following links."""

        if self._active_root is None:
            raise WorkspaceError("Repository copies require an active workspace context.")
        source_path = Path(source).expanduser().resolve(strict=True)
        destination_path = Path(destination).resolve()
        try:
            destination_path.relative_to(self._active_root)
        except ValueError as exc:
            raise WorkspaceError("Destination must be inside this manager's active workspace.") from exc
        overlaps_source = False
        try:
            destination_path.relative_to(source_path)
            overlaps_source = True
        except ValueError:
            try:
                source_path.relative_to(destination_path)
                overlaps_source = True
            except ValueError:
                pass
        if not source_path.is_dir() or overlaps_source:
            raise WorkspaceError("Source must be a directory separate from the workspace destination.")
        for name, value in (
            ("max_files", max_files),
            ("max_total_bytes", max_total_bytes),
            ("max_file_bytes", max_file_bytes),
            ("max_depth", max_depth),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise WorkspaceError(f"{name} must be a positive integer.")

        copied_files = 0
        copied_bytes = 0

        def bounded_ignore(directory: str, names: list[str]) -> set[str]:
            excluded = set(ignore(directory, names)) if ignore is not None else set()
            current = Path(directory)
            for name in names:
                entry = current / name
                if entry.is_symlink():
                    excluded.add(name)
                elif entry.is_dir():
                    try:
                        depth = len(entry.relative_to(source_path).parts)
                    except ValueError:
                        excluded.add(name)
                    else:
                        if depth > max_depth:
                            excluded.add(name)
            return excluded

        def bounded_copy(src: str, dst: str) -> str:
            nonlocal copied_files, copied_bytes
            source_file = Path(src)
            try:
                if source_file.is_symlink():
                    raise WorkspaceError("Symlink encountered while copying a repository file.")
                size = source_file.stat(follow_symlinks=False).st_size
            except OSError as exc:
                raise WorkspaceError(f"Could not inspect repository file {source_file.name}.") from exc
            if size > max_file_bytes:
                raise WorkspaceError(f"Workspace file-size limit exceeded: {source_file.name}.")
            copied_files += 1
            copied_bytes += size
            if copied_files > max_files:
                raise WorkspaceError("Workspace file-count limit exceeded.")
            if copied_bytes > max_total_bytes:
                raise WorkspaceError("Workspace total-size limit exceeded.")
            try:
                shutil.copy2(src, dst, follow_symlinks=False)
            except OSError as exc:
                raise WorkspaceError(f"Could not copy repository file {source_file.name}.") from exc
            return dst

        try:
            shutil.copytree(
                source_path,
                destination_path,
                symlinks=True,
                ignore=bounded_ignore,
                copy_function=bounded_copy,
                dirs_exist_ok=True,
            )
        except WorkspaceError:
            raise
        except OSError as exc:
            raise WorkspaceError(f"Could not copy repository into the disposable workspace: {exc}") from exc
        return destination_path
