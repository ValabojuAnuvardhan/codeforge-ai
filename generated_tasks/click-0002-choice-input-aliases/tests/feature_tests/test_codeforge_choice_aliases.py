import pytest

import click
from click.testing import CliRunner


def test_choice_aliases_return_canonical_values_and_keep_help_canonical():
    choice = click.Choice(
        ["development", "production"],
        aliases={"dev": "development", "prod": "production"},
    )

    @click.command()
    @click.option("--environment", type=choice)
    def cli(environment):
        click.echo(environment)

    runner = CliRunner()
    result = runner.invoke(cli, ["--environment", "prod"])
    help_result = runner.invoke(cli, ["--help"])

    assert result.exit_code == 0
    assert result.output == "production\n"
    assert "[development|production]" in help_result.output
    assert "dev|prod" not in help_result.output


def test_choice_aliases_share_normalization_and_reject_invalid_mappings():
    choice = click.Choice(
        ["production"], case_sensitive=False, aliases={"live": "production"}
    )

    assert choice.convert("LIVE", None, None) == "production"

    with pytest.raises(ValueError, match="declared choice"):
        click.Choice(["production"], aliases={"qa": "missing"})

    with pytest.raises(ValueError, match="collide"):
        click.Choice(
            ["production"],
            aliases={"PRODUCTION": "production"},
            case_sensitive=False,
        )

    with pytest.raises(ValueError, match="collide"):
        click.Choice(
            ["production"],
            aliases={"LIVE": "production", "live": "production"},
            case_sensitive=False,
        )

    with pytest.raises(TypeError, match="must be strings"):
        click.Choice(["production"], aliases={1: "production"})
