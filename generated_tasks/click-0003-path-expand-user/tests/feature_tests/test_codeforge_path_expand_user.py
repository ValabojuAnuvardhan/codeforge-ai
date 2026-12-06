from pathlib import Path as StdPath

import pytest

import click


def test_path_can_expand_home_only_when_explicitly_requested(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    target = home / "settings.ini"
    target.write_text("enabled=true\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    expanded = click.Path(exists=True, expand_user=True, path_type=StdPath)
    assert expanded.convert("~/settings.ini", None, None) == target

    with pytest.raises(click.BadParameter):
        click.Path(exists=True).convert("~/settings.ini", None, None)


def test_path_expand_user_keeps_allowed_dash_unchanged():
    path = click.Path(allow_dash=True, expand_user=True)
    assert path.convert("-", None, None) == "-"


def test_path_expand_user_is_exposed_in_info_dict():
    assert click.Path(expand_user=True).to_info_dict()["expand_user"] is True
