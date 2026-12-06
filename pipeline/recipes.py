"""Grounded Click 8.5.1 requirement-change recipes for the CodeForge factory."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


class RecipeError(ValueError):
    """A recipe anchor did not match the expected base revision."""


Transform = Callable[[Path], tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class Recipe:
    slug: str
    title: str
    category: str
    behavior_axis: str
    description: str
    instruction: str
    acceptance_criteria: tuple[str, ...]
    source_paths: tuple[str, ...]
    symbols: tuple[str, ...]
    regression_tests: tuple[str, ...]
    feature_test_path: str
    feature_test: str
    transform: Transform


def _swap(root: Path, relative_path: str, before: str, after: str) -> None:
    path = root / relative_path
    text = path.read_text(encoding="utf-8")
    count = text.count(before)

    if count != 1:
        raise RecipeError(
            f"Expected one exact anchor in {relative_path}, found {count}."
        )

    path.write_text(text.replace(before, after, 1), encoding="utf-8", newline="\n")


def _shared_default_namespace(root: Path) -> tuple[str, ...]:
    _swap(
        root,
        "src/click/core.py",
        '''        if (
            default_map is None
            and info_name is not None
            and parent is not None
            and parent.default_map is not None
        ):
            default_map = parent.default_map.get(info_name)

        self.default_map = default_map
''',
        '''        if (
            default_map is None
            and info_name is not None
            and parent is not None
            and parent.default_map is not None
        ):
            shared_defaults = parent.default_map.get("*")
            command_defaults = parent.default_map.get(info_name)

            if isinstance(shared_defaults, abc.Mapping):
                default_map = dict(shared_defaults)

                if isinstance(command_defaults, abc.Mapping):
                    default_map.update(command_defaults)
            else:
                default_map = command_defaults

        self.default_map = default_map
''',
    )
    return ("src/click/core.py",)


def _choice_aliases(root: Path) -> tuple[str, ...]:
    path = "src/click/types.py"
    _swap(
        root,
        path,
        '''    def __init__(
        self, choices: cabc.Iterable[_ValueT_co], case_sensitive: bool = True
    ) -> None:
        self.choices = tuple(choices)
        self.case_sensitive = case_sensitive
''',
        '''    def __init__(
        self,
        choices: cabc.Iterable[_ValueT_co],
        case_sensitive: bool = True,
        aliases: cabc.Mapping[str, _ValueT_co] | None = None,
    ) -> None:
        self.choices = tuple(choices)
        self.case_sensitive = case_sensitive
        self.aliases = dict(aliases or {})

        for alias, choice in self.aliases.items():
            if not isinstance(alias, str):
                raise TypeError("Choice aliases must be strings.")
            if choice not in self.choices:
                raise ValueError("A choice alias must target a declared choice.")

        self._normalized_alias_mapping()
''',
    )
    _swap(
        root,
        path,
        '''        return {
            choice: self.normalize_choice(
                choice=choice,
                ctx=ctx,
            )
            for choice in self.choices
        }

    def normalize_choice(self, choice: object, ctx: Context | None) -> str:
''',
        '''        return {
            choice: self.normalize_choice(
                choice=choice,
                ctx=ctx,
            )
            for choice in self.choices
        }

    def _normalized_alias_mapping(
        self, ctx: Context | None = None
    ) -> cabc.Mapping[str, _ValueT_co]:
        canonical = set(self._normalized_mapping(ctx=ctx).values())
        result: dict[str, _ValueT_co] = {}

        for alias, choice in self.aliases.items():
            normalized = self.normalize_choice(choice=alias, ctx=ctx)

            if normalized in canonical or normalized in result:
                raise ValueError(
                    "Choice aliases must not collide with choices or aliases."
                )

            result[normalized] = choice

        return result

    def normalize_choice(self, choice: object, ctx: Context | None) -> str:
''',
    )
    _swap(
        root,
        path,
        '''        normed_value = self.normalize_choice(choice=value, ctx=ctx)
        normalized_mapping = self._normalized_mapping(ctx=ctx)

        try:
            return next(
''',
        '''        normed_value = self.normalize_choice(choice=value, ctx=ctx)
        normalized_mapping = self._normalized_mapping(ctx=ctx)
        normalized_aliases = self._normalized_alias_mapping(ctx=ctx)

        if normed_value in normalized_aliases:
            return normalized_aliases[normed_value]

        try:
            return next(
''',
    )
    return (path,)


def _path_expand_user(root: Path) -> tuple[str, ...]:
    path = "src/click/types.py"
    _swap(root, path, "    resolve_path: bool\n    allow_dash: bool\n", "    resolve_path: bool\n    expand_user: bool\n    allow_dash: bool\n")
    _swap(
        root,
        path,
        '''        readable: bool = True,
        resolve_path: bool = False,
        allow_dash: bool = False,
''',
        '''        readable: bool = True,
        resolve_path: bool = False,
        expand_user: bool = False,
        allow_dash: bool = False,
''',
    )
    _swap(
        root,
        path,
        '''        self.executable = executable
        self.resolve_path = resolve_path
        self.allow_dash = allow_dash
''',
        '''        self.executable = executable
        self.resolve_path = resolve_path
        self.expand_user = expand_user
        self.allow_dash = allow_dash
''',
    )
    _swap(
        root,
        path,
        '''            "readable": self.readable,
            "allow_dash": self.allow_dash,
''',
        '''            "readable": self.readable,
            "expand_user": self.expand_user,
            "allow_dash": self.allow_dash,
''',
    )
    _swap(
        root,
        path,
        '''        if not is_dash:
            if self.resolve_path:
                rv = os.path.realpath(rv)
''',
        '''        if not is_dash:
            if self.expand_user:
                rv = os.path.expanduser(rv)

            if self.resolve_path:
                rv = os.path.realpath(rv)
''',
    )
    _swap(root, path, "os.access(value, os.X_OK)", "os.access(rv, os.X_OK)")
    return (path,)


def _auto_envvar_error_hints(root: Path) -> tuple[str, ...]:
    _swap(
        root,
        "src/click/core.py",
        '''    def get_error_hint(self, ctx: Context | None) -> str:
        result = super().get_error_hint(ctx)
        if self.show_envvar and self.envvar:
            envvars = [self.envvar] if isinstance(self.envvar, str) else self.envvar
            # An environment variable is allowed to feature a space or a comma on all
            # platforms, hence the quotes around each.
            var_str = ", ".join(f"'{var}'" for var in envvars)
            result += f" (env var: {var_str})"
        return result
''',
        '''    def get_error_hint(self, ctx: Context | None) -> str:
        result = super().get_error_hint(ctx)
        envvars = self.envvar

        if (
            not envvars
            and ctx is not None
            and self.allow_from_autoenv
            and ctx.auto_envvar_prefix is not None
            and self.name
        ):
            envvars = (f"{ctx.auto_envvar_prefix}_{self.name.upper()}",)

        if self.show_envvar and envvars:
            envvars = [envvars] if isinstance(envvars, str) else envvars
            # An environment variable is allowed to feature a space or a comma on all
            # platforms, hence the quotes around each.
            var_str = ", ".join(f"'{var}'" for var in envvars)
            result += f" (env var: {var_str})"
        return result
''',
    )
    return ("src/click/core.py",)


def _collection_conflict_policy(root: Path) -> tuple[str, ...]:
    path = "src/click/core.py"
    _swap(
        root,
        path,
        '''    sources: list[Group]

    def __init__(
        self,
        name: str | None = None,
        sources: list[Group] | None = None,
        **kwargs: t.Any,
    ) -> None:
        super().__init__(name, **kwargs)
        #: The list of registered groups.
        self.sources = sources or []
''',
        '''    sources: list[Group]
    collision_policy: str

    def __init__(
        self,
        name: str | None = None,
        sources: list[Group] | None = None,
        collision_policy: str = "first",
        **kwargs: t.Any,
    ) -> None:
        super().__init__(name, **kwargs)

        if collision_policy not in {"first", "error"}:
            raise ValueError("collision_policy must be 'first' or 'error'.")

        #: The list of registered groups.
        self.sources = sources or []
        self.collision_policy = collision_policy
''',
    )
    _swap(
        root,
        path,
        '''    def get_command(self, ctx: Context, cmd_name: str) -> Command | None:
        rv = super().get_command(ctx, cmd_name)

        if rv is not None:
            return rv

        for source in self.sources:
            rv = source.get_command(ctx, cmd_name)

            if rv is not None:
                if self.chain:
                    _check_nested_chain(self, cmd_name, rv)

                return rv

        return None
''',
        '''    def _source_matches(
        self, ctx: Context, cmd_name: str
    ) -> list[tuple[Group, Command]]:
        return [
            (source, command)
            for source in self.sources
            if (command := source.get_command(ctx, cmd_name)) is not None
        ]

    def resolve_command(
        self, ctx: Context, args: list[str]
    ) -> tuple[str | None, Command | None, list[str]]:
        cmd_name = make_str(args[0])

        if super().get_command(ctx, cmd_name) is None:
            if ctx.token_normalize_func is not None:
                cmd_name = ctx.token_normalize_func(cmd_name)

            matches = self._source_matches(ctx, cmd_name)

            if self.collision_policy == "error" and len(matches) > 1:
                names = ", ".join(source.name or "<unnamed>" for source, _ in matches)
                ctx.fail(
                    _(
                        "Command {name!r} is provided by multiple sources: {names}."
                    ).format(name=cmd_name, names=names)
                )

        return super().resolve_command(ctx, args)

    def get_command(self, ctx: Context, cmd_name: str) -> Command | None:
        rv = super().get_command(ctx, cmd_name)

        if rv is not None:
            return rv

        matches = self._source_matches(ctx, cmd_name)

        if matches:
            rv = matches[0][1]

            if self.chain:
                _check_nested_chain(self, cmd_name, rv)

            return rv

        return None
''',
    )
    return (path,)


RECIPES: tuple[Recipe, ...] = (
    Recipe(
        slug="shared-default-namespaces",
        title="Support Shared Nested Command Defaults",
        category="requirement_change",
        behavior_axis="configuration inheritance",
        description="Merge a shared child-default namespace with a named child override.",
        instruction="""Add a reserved "*" namespace to nested Context.default_map values. When creating a direct child context, copy the mapping under "*" first, then overlay the mapping keyed by the subcommand name. Preserve named-only map behavior, never mutate the parent map, and keep command-line and environment precedence unchanged.""",
        acceptance_criteria=(
            "A '*' mapping supplies defaults to a direct child command.",
            "A named child mapping overrides matching shared keys.",
            "The parent mapping remains unchanged after invocation.",
            "Named-only default maps retain current behavior.",
        ),
        source_paths=("src/click/core.py",),
        symbols=("Context.__init__", "Context.default_map"),
        regression_tests=("tests/test_defaults.py::test_default_map_source",),
        feature_test_path="tests/test_codeforge_shared_defaults.py",
        feature_test=r"""import click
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
""",
        transform=_shared_default_namespace,
    ),
    Recipe(
        slug="choice-input-aliases",
        title="Add Canonical Choice Input Aliases",
        category="feature",
        behavior_axis="accepted value vocabulary",
        description="Accept concise values while returning only a declared canonical Choice value.",
        instruction="""Extend click.Choice with an optional aliases mapping from accepted input strings to declared choice values. An alias must target a declared choice. Conversion returns the canonical choice, alias matching follows existing context normalization and case-sensitivity rules, and aliases must not collide with canonical choices or one another after normalization. Help and metavars must list canonical choices only.""",
        acceptance_criteria=(
            "Aliases resolve to declared canonical values.",
            "Case-insensitive choices normalize aliases identically.",
            "Invalid targets and normalized collisions raise construction errors.",
            "Help lists canonical choices only.",
        ),
        source_paths=("src/click/types.py",),
        symbols=("Choice.__init__", "Choice.convert", "Choice.normalize_choice"),
        regression_tests=("tests/test_types/test_Choice.py::test_choice_get_invalid_choice_message",),
        feature_test_path="tests/test_codeforge_choice_aliases.py",
        feature_test=r"""import pytest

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
""",
        transform=_choice_aliases,
    ),
    Recipe(
        slug="path-expand-user",
        title="Add Opt-In Home Directory Expansion for Paths",
        category="feature",
        behavior_axis="filesystem argument normalization",
        description="Expand a leading home-directory marker only when the caller opts in.",
        instruction="""Add an expand_user boolean parameter to click.Path. It defaults to False to preserve current shell-only "~" behavior. When true, expand a leading "~" with os.path.expanduser before resolution and every path check. Preserve path_type conversion, leave an allowed "-" standard-stream value unchanged, and include the setting in Path.to_info_dict.""",
        acceptance_criteria=(
            "expand_user=True expands a leading '~' before validation.",
            "The default remains False.",
            "path_type conversion still applies after expansion.",
            "An allowed '-' is unchanged.",
        ),
        source_paths=("src/click/types.py",),
        symbols=("Path.__init__", "Path.convert", "Path.to_info_dict"),
        regression_tests=("tests/test_types/test_Path.py::test_path_type",),
        feature_test_path="tests/test_codeforge_path_expand_user.py",
        feature_test=r"""from pathlib import Path as StdPath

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
""",
        transform=_path_expand_user,
    ),
    Recipe(
        slug="auto-envvar-error-hints",
        title="Expose Derived Environment Variables in Option Errors",
        category="requirement_change",
        behavior_axis="configuration diagnostics",
        description="Show the auto-derived environment variable in option errors when it is already shown in help.",
        instruction="""When an Option has show_envvar=True and its context has auto_envvar_prefix, include the derived environment-variable name in required-option and conversion error hints. Use Click's existing <PREFIX>_<OPTION_NAME_UPPER> convention. Explicit envvar values retain their current formatting and precedence. Do not disclose a variable when show_envvar is false or automatic environment loading is disabled.""",
        acceptance_criteria=(
            "Required-option errors show the derived automatic variable.",
            "Conversion errors show the same variable.",
            "Explicit envvar behavior is unchanged.",
            "Disabled show_envvar does not disclose a variable.",
        ),
        source_paths=("src/click/core.py",),
        symbols=("Option.get_error_hint", "Option.resolve_envvar_value"),
        regression_tests=("tests/test_options.py::test_missing_envvar_sequence",),
        feature_test_path="tests/test_codeforge_auto_envvar_hints.py",
        feature_test=r"""import click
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
""",
        transform=_auto_envvar_error_hints,
    ),
    Recipe(
        slug="command-collection-collision-policy",
        title="Make CommandCollection Source Collisions Explicit",
        category="requirement_change",
        behavior_axis="multi-source command composition",
        description="Allow a composed command collection to reject source-order ambiguity.",
        instruction="""Add a collision_policy argument to click.CommandCollection. It accepts "first" (the default) and "error". The default preserves existing first-source resolution. With "error", invoking a name present in more than one source must fail deterministically and identify the command and source group names. A command registered directly on the collection takes precedence. Reject invalid policy values at construction, and retain usable help output with each command listed once.""",
        acceptance_criteria=(
            "The default policy retains first-source resolution.",
            "The error policy rejects an ambiguous source command.",
            "A directly registered command wins over sources.",
            "Invalid policies fail at construction and help remains usable.",
        ),
        source_paths=("src/click/core.py",),
        symbols=("CommandCollection.__init__", "CommandCollection.get_command", "CommandCollection.resolve_command"),
        regression_tests=("tests/test_commands.py::test_group_add_command_name",),
        feature_test_path="tests/test_codeforge_collection_collisions.py",
        feature_test=r"""import pytest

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
""",
        transform=_collection_conflict_policy,
    ),
)


def get_recipes() -> tuple[Recipe, ...]:
    """Return recipes in stable submission order."""
    return RECIPES
