        # Add Opt-In Home Directory Expansion for Paths

        Add an expand_user boolean parameter to click.Path. It defaults to False to preserve current shell-only "~" behavior. When true, expand a leading "~" with os.path.expanduser before resolution and every path check. Preserve path_type conversion, leave an allowed "-" standard-stream value unchanged, and include the setting in Path.to_info_dict.

        ## Repository context

        This task is based on Click at commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`. Relevant source files:
        - `src/click/types.py`

        Relevant existing interfaces include `Path.__init__`, `Path.convert`, `Path.to_info_dict`. Keep existing APIs compatible unless this requirement explicitly changes their behavior.

        ## Acceptance criteria

        - expand_user=True expands a leading '~' before validation.
- The default remains False.
- path_type conversion still applies after expansion.
- An allowed '-' is unchanged.

        ## Constraints

        - Implement the behavior in the existing Click source tree.
        - Preserve behavior when the new option or policy is not enabled.
        - Do not change unrelated public APIs or tests.
        - The changes must pass the selected existing regression tests and the new feature tests.
