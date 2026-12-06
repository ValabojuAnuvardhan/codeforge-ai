import click
from click.testing import CliRunner


def test_auto_envvar_is_shown_in_required_and_conversion_errors():
    @click.command(context_settings={"auto_envvar_prefix": "my-app"})
    @click.option("--port", required=True, type=int, show_envvar=True)
    def cli(port):
        click.echo(port)

    runner = CliRunner()
    missing = runner.invoke(cli, [])
    invalid = runner.invoke(cli, ["--port", "not-an-int"])

    assert missing.exit_code == 2
    assert invalid.exit_code == 2
    assert "env var: 'MY_APP_PORT'" in missing.output
    assert "env var: 'MY_APP_PORT'" in invalid.output


def test_auto_envvar_hints_respect_explicit_names_and_disclosure_settings():
    @click.command(context_settings={"auto_envvar_prefix": "my-app"})
    @click.option("--explicit", required=True, envvar="SERVICE_PORT", show_envvar=True)
    @click.option("--hidden", required=True, show_envvar=False)
    @click.option("--disabled", required=True, show_envvar=True, allow_from_autoenv=False)
    def cli(explicit, hidden, disabled):
        pass

    result = CliRunner().invoke(cli, [])
    assert result.exit_code == 2
    assert "SERVICE_PORT" in result.output
    assert "MY_APP_EXPLICIT" not in result.output
    assert "MY_APP_HIDDEN" not in result.output
    assert "MY_APP_DISABLED" not in result.output
