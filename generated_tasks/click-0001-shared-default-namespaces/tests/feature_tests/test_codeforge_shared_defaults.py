import click
from click.testing import CliRunner


def test_shared_defaults_merge_with_command_overrides_without_mutation():
    @click.group()
    def cli():
        pass

    @cli.command()
    @click.option("--region")
    @click.option("--retries", type=int)
    def deploy(region, retries):
        click.echo(f"{region}/{retries}")

    defaults = {
        "*": {"region": "global", "retries": 2},
        "deploy": {"region": "eu"},
    }
    result = CliRunner().invoke(cli, ["deploy"], default_map=defaults)

    assert result.exit_code == 0
    assert result.output == "eu/2\n"
    assert defaults == {
        "*": {"region": "global", "retries": 2},
        "deploy": {"region": "eu"},
    }


def test_command_line_and_environment_keep_precedence_over_shared_defaults():
    @click.group()
    def cli():
        pass

    @cli.command()
    @click.option("--region", envvar="DEPLOY_REGION")
    def deploy(region):
        click.echo(region)

    defaults = {"*": {"region": "default"}}
    runner = CliRunner()
    from_environment = runner.invoke(
        cli, ["deploy"], default_map=defaults, env={"DEPLOY_REGION": "env"}
    )
    from_command_line = runner.invoke(
        cli,
        ["deploy", "--region", "cli"],
        default_map=defaults,
        env={"DEPLOY_REGION": "env"},
    )

    assert from_environment.output == "env\n"
    assert from_command_line.output == "cli\n"
