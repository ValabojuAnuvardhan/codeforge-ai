import pytest

import click
from click.testing import CliRunner


def _source(name, message):
    source = click.Group(name)

    @source.command()
    def status():
        click.echo(message)

    return source


def test_command_collection_can_reject_ambiguous_source_commands():
    first = _source("first", "first-status")
    second = _source("second", "second-status")
    runner = CliRunner()

    legacy = click.CommandCollection(sources=[first, second])
    strict = click.CommandCollection(
        sources=[first, second], collision_policy="error"
    )

    assert runner.invoke(legacy, ["status"]).output == "first-status\n"

    conflict = runner.invoke(strict, ["status"])
    assert conflict.exit_code == 2
    assert "multiple sources: first, second" in conflict.output
    assert runner.invoke(strict, ["--help"]).exit_code == 0


def test_collection_collision_policy_validates_and_direct_commands_win():
    source = _source("source", "source-status")
    collection = click.CommandCollection(
        sources=[source], collision_policy="error"
    )

    @collection.command()
    def status():
        click.echo("local-status")

    assert CliRunner().invoke(collection, ["status"]).output == "local-status\n"

    with pytest.raises(ValueError, match="collision_policy"):
        click.CommandCollection(collision_policy="last")
