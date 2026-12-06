        # Add Canonical Choice Input Aliases

        Extend click.Choice with an optional aliases mapping from accepted input strings to declared choice values. An alias must target a declared choice. Conversion returns the canonical choice, alias matching follows existing context normalization and case-sensitivity rules, and aliases must not collide with canonical choices or one another after normalization. Help and metavars must list canonical choices only.

        ## Repository context

        This task is based on Click at commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`. Relevant source files:
        - `src/click/types.py`

        Relevant existing interfaces include `Choice.__init__`, `Choice.convert`, `Choice.normalize_choice`. Keep existing APIs compatible unless this requirement explicitly changes their behavior.

        ## Acceptance criteria

        - Aliases resolve to declared canonical values.
- Case-insensitive choices normalize aliases identically.
- Invalid targets and normalized collisions raise construction errors.
- Help lists canonical choices only.

        ## Constraints

        - Implement the behavior in the existing Click source tree.
        - Preserve behavior when the new option or policy is not enabled.
        - Do not change unrelated public APIs or tests.
        - The changes must pass the selected existing regression tests and the new feature tests.
