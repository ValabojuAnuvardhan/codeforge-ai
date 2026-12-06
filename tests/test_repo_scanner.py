
import pytest

from repository.repo_scanner import (
    RepositoryScanError,
    ScannerConfig,
    scan_repository,
)


def test_scans_python_repository(tmp_path):
    (tmp_path / "app.py").write_text(
        "def hello():\n    return 'hello'\n",
        encoding="utf-8",
    )
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname = 'demo'\n",
        encoding="utf-8",
    )
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_app.py").write_text(
        "def test_hello(): pass\n",
        encoding="utf-8",
    )

    index = scan_repository(tmp_path)

    assert index.primary_language == "Python"
    assert "Python" in index.languages
    assert "pyproject.toml" in index.manifests
    assert "tests/test_app.py" in index.test_files
    assert len(index.files) == 3


def test_scanner_returns_relative_paths(tmp_path):
    (tmp_path / "app.py").write_text(
        "VALUE = 1\n",
        encoding="utf-8",
    )

    index = scan_repository(tmp_path)

    assert all(
        not item.path.startswith("/")
        for item in index.files
    )


def test_scanner_is_deterministic(tmp_path):
    (tmp_path / "z.py").write_text("Z = 1\n")
    (tmp_path / "a.py").write_text("A = 1\n")
    (tmp_path / "m.py").write_text("M = 1\n")

    first = scan_repository(tmp_path)
    second = scan_repository(tmp_path)

    assert first.files == second.files
    assert first.languages == second.languages


def test_ignores_dependency_directories(tmp_path):
    (tmp_path / "app.py").write_text("VALUE = 1\n")

    dependencies = tmp_path / "node_modules"
    dependencies.mkdir()
    (dependencies / "library.js").write_text(
        "module.exports = {};\n"
    )

    index = scan_repository(tmp_path)

    assert len(index.files) == 1
    assert all(
        "node_modules" not in item.path
        for item in index.files
    )


def test_file_count_limit(tmp_path):
    (tmp_path / "a.py").write_text("A = 1\n")
    (tmp_path / "b.py").write_text("B = 2\n")

    config = ScannerConfig(max_files=1)

    with pytest.raises(RepositoryScanError):
        scan_repository(tmp_path, config=config)


def test_file_size_limit(tmp_path):
    (tmp_path / "large.py").write_text(
        "VALUE = 'this is too large'\n"
    )

    config = ScannerConfig(max_file_bytes=5)

    with pytest.raises(RepositoryScanError):
        scan_repository(tmp_path, config=config)


def test_total_size_limit(tmp_path):
    (tmp_path / "a.py").write_text("A = 12345\n")
    (tmp_path / "b.py").write_text("B = 67890\n")

    config = ScannerConfig(max_total_bytes=10)

    with pytest.raises(RepositoryScanError):
        scan_repository(tmp_path, config=config)


def test_rejects_invalid_repository_path(tmp_path):
    missing = tmp_path / "missing"

    with pytest.raises(RepositoryScanError):
        scan_repository(missing)


def test_rejects_file_as_repository(tmp_path):
    file_path = tmp_path / "app.py"
    file_path.write_text("VALUE = 1\n")

    with pytest.raises(RepositoryScanError):
        scan_repository(file_path)


def test_preserves_repository_metadata(tmp_path):
    (tmp_path / "app.py").write_text("VALUE = 1\n")

    index = scan_repository(
        tmp_path,
        source_url="https://github.com/example/project.git",
        commit_sha="a" * 40,
    )

    assert index.source_url == (
        "https://github.com/example/project.git"
    )
    assert index.commit_sha == "a" * 40


def test_identifies_generated_files(tmp_path):
    generated = tmp_path / "generated"
    generated.mkdir()

    (generated / "model.py").write_text(
        "VALUE = 1\n"
    )

    index = scan_repository(tmp_path)

    assert len(index.files) == 1
    assert index.files[0].is_generated is True


def test_identifies_python_test_files(tmp_path):
    (tmp_path / "test_service.py").write_text(
        "def test_service(): pass\n"
    )

    index = scan_repository(tmp_path)

    assert index.test_files == ("test_service.py",)
