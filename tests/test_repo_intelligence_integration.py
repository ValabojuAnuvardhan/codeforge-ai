from pathlib import Path

from repository.repo_mapper import enrich_repo_index
from repository.repo_scanner import scan_repository


def test_scanner_and_mapper_produce_complete_repo_index(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.py").write_text(
        """
class UserService:
    def create_user(self, name: str):
        return name


def calculate_total(items):
    return sum(items)
""",
        encoding="utf-8",
    )

    index = scan_repository(tmp_path)
    enriched = enrich_repo_index(index)

    assert index.symbols == ()
    assert len(enriched.symbols) == 3

    names = {symbol.name for symbol in enriched.symbols}

    assert names == {
        "UserService",
        "create_user",
        "calculate_total",
    }


def test_enrichment_preserves_repository_metadata(
    tmp_path: Path,
) -> None:
    (tmp_path / "main.py").write_text(
        "def main():\n    return True\n",
        encoding="utf-8",
    )

    original = scan_repository(
        tmp_path,
        source_url="https://github.com/example/project",
        commit_sha="abc123",
    )

    enriched = enrich_repo_index(original)

    assert enriched.repository_path == original.repository_path
    assert enriched.source_url == original.source_url
    assert enriched.commit_sha == original.commit_sha
    assert enriched.primary_language == original.primary_language
    assert enriched.languages == original.languages
    assert enriched.files == original.files
    assert enriched.manifests == original.manifests
    assert enriched.test_files == original.test_files
    assert enriched.schema_version == original.schema_version

    assert len(enriched.symbols) == 1


def test_generated_python_files_are_excluded(
    tmp_path: Path,
) -> None:
    generated_dir = tmp_path / "generated"
    generated_dir.mkdir()

    (generated_dir / "models.py").write_text(
        "class GeneratedModel:\n    pass\n",
        encoding="utf-8",
    )

    (tmp_path / "app.py").write_text(
        "class Application:\n    pass\n",
        encoding="utf-8",
    )

    index = scan_repository(tmp_path)
    enriched = enrich_repo_index(index)

    names = {symbol.name for symbol in enriched.symbols}

    assert "Application" in names
    assert "GeneratedModel" not in names


def test_enrichment_is_deterministic(
    tmp_path: Path,
) -> None:
    (tmp_path / "service.py").write_text(
        """
class Service:
    def run(self):
        pass

def helper():
    pass
""",
        encoding="utf-8",
    )

    index = scan_repository(tmp_path)

    first = enrich_repo_index(index)
    second = enrich_repo_index(index)

    assert first.symbols == second.symbols


def test_enrichment_does_not_mutate_original_index(
    tmp_path: Path,
) -> None:
    (tmp_path / "main.py").write_text(
        "def execute():\n    pass\n",
        encoding="utf-8",
    )

    original = scan_repository(tmp_path)
    enriched = enrich_repo_index(original)

    assert original.symbols == ()
    assert len(enriched.symbols) == 1
    assert enriched is not original