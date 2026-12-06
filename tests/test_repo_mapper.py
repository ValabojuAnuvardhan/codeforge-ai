
from pathlib import Path

import pytest

from repository.repo_mapper import (
    RepositoryMappingError,
    map_repository_symbols,
)


def test_maps_python_classes_functions_and_methods(tmp_path):
    source = tmp_path / "app.py"

    source.write_text(
        """
class Calculator:
    def add(self, a: int, b: int) -> int:
        return a + b

    async def calculate(self, value):
        return value


def standalone(value):
    return value
""".lstrip(),
        encoding="utf-8",
    )

    symbols = map_repository_symbols(
        tmp_path,
        ["app.py"],
    )

    assert [symbol.name for symbol in symbols] == [
        "Calculator",
        "add",
        "calculate",
        "standalone",
    ]

    assert [symbol.kind for symbol in symbols] == [
        "class",
        "method",
        "method",
        "function",
    ]

    assert symbols[1].qualified_name == "Calculator.add"
    assert symbols[1].signature == "add(self, a: int, b: int) -> int"


def test_maps_nested_functions(tmp_path):
    (tmp_path / "app.py").write_text(
        """
def outer():
    def inner():
        return True
    return inner()
""".lstrip(),
        encoding="utf-8",
    )

    symbols = map_repository_symbols(tmp_path, ["app.py"])

    assert [s.qualified_name for s in symbols] == [
        "outer",
        "outer.inner",
    ]


def test_includes_decorator_line_range(tmp_path):
    (tmp_path / "app.py").write_text(
        "@staticmethod\ndef calculate():\n    return 1\n",
        encoding="utf-8",
    )

    symbols = map_repository_symbols(tmp_path, ["app.py"])

    assert symbols[0].line_start == 1
    assert symbols[0].line_end == 3


def test_skips_unsupported_languages(tmp_path):
    (tmp_path / "app.js").write_text(
        "function hello() {}",
        encoding="utf-8",
    )

    symbols = map_repository_symbols(tmp_path, ["app.js"])

    assert symbols == ()


def test_skips_invalid_python_syntax(tmp_path):
    (tmp_path / "broken.py").write_text(
        "def broken(:\n",
        encoding="utf-8",
    )

    symbols = map_repository_symbols(tmp_path, ["broken.py"])

    assert symbols == ()


def test_rejects_parent_traversal(tmp_path):
    with pytest.raises(RepositoryMappingError):
        map_repository_symbols(tmp_path, ["../outside.py"])


def test_enforces_file_size_limit(tmp_path):
    (tmp_path / "app.py").write_text(
        "def hello():\n    pass\n",
        encoding="utf-8",
    )

    with pytest.raises(RepositoryMappingError):
        map_repository_symbols(
            tmp_path,
            ["app.py"],
            max_file_bytes=5,
        )


def test_enforces_symbol_limit(tmp_path):
    (tmp_path / "app.py").write_text(
        "def one(): pass\ndef two(): pass\n",
        encoding="utf-8",
    )

    with pytest.raises(RepositoryMappingError):
        map_repository_symbols(
            tmp_path,
            ["app.py"],
            max_symbols=1,
        )


def test_mapping_is_deterministic(tmp_path):
    (tmp_path / "b.py").write_text(
        "def beta(): pass\n",
        encoding="utf-8",
    )

    (tmp_path / "a.py").write_text(
        "def alpha(): pass\n",
        encoding="utf-8",
    )

    first = map_repository_symbols(
        tmp_path,
        ["b.py", "a.py"],
    )

    second = map_repository_symbols(
        tmp_path,
        ["a.py", "b.py"],
    )

    assert first == second


def test_ignores_missing_inventory_files(tmp_path):
    symbols = map_repository_symbols(
        tmp_path,
        ["missing.py"],
    )

    assert symbols == ()


def test_rejects_invalid_limits(tmp_path):
    with pytest.raises(ValueError):
        map_repository_symbols(
            tmp_path,
            [],
            max_symbols=0,
        )
