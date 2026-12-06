import pytest

from repository.workspace_manager import WorkspaceError, WorkspaceManager


def test_named_workspaces_are_disposable_and_repository_copy_is_bounded(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "module.py").write_text("VALUE = 1\n", encoding="utf-8")
    (source / ".venv").mkdir()
    (source / ".venv" / "private.txt").write_text("ignore", encoding="utf-8")
    manager = WorkspaceManager(parent=tmp_path / "scratch")

    with manager.open(("nop", "oracle")) as paths:
        root = paths["nop"].parent
        copied = manager.copy_repository(
            source,
            paths["nop"],
            ignore=lambda directory, names: {".venv"} if ".venv" in names else set(),
        )
        assert copied / "module.py" in copied.iterdir()
        assert not (copied / ".venv").exists()
        assert paths["oracle"].is_dir()

    assert not root.exists()


@pytest.mark.parametrize("names", [(), ("same", "same"), ("../escape",), ("two words",)])
def test_invalid_workspace_names_are_rejected(tmp_path, names):
    manager = WorkspaceManager(parent=tmp_path)

    with pytest.raises(WorkspaceError):
        with manager.open(names):
            pass


def test_copy_requires_active_workspace_and_rejects_outside_destination(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    manager = WorkspaceManager(parent=tmp_path / "scratch")

    with pytest.raises(WorkspaceError, match="active workspace"):
        manager.copy_repository(source, tmp_path / "outside")

    with manager.open(("nop",)) as paths:
        with pytest.raises(WorkspaceError, match="inside"):
            manager.copy_repository(source, tmp_path / "outside")


@pytest.mark.parametrize(
    ("limit_name", "limit"),
    (("max_files", 1), ("max_total_bytes", 1), ("max_file_bytes", 1)),
)
def test_repository_copy_enforces_file_and_storage_limits(tmp_path, limit_name, limit):
    source = tmp_path / "source"
    source.mkdir()
    (source / "one.py").write_text("VALUE = 1\n", encoding="utf-8")
    (source / "two.py").write_text("OTHER = 2\n", encoding="utf-8")
    manager = WorkspaceManager(parent=tmp_path / "scratch")

    with manager.open(("copy",)) as paths:
        with pytest.raises(WorkspaceError, match="limit exceeded"):
            manager.copy_repository(source, paths["copy"], **{limit_name: limit})
