        # Expose Derived Environment Variables in Option Errors

        When an Option has show_envvar=True and its context has auto_envvar_prefix, include the derived environment-variable name in required-option and conversion error hints. Use Click's existing <PREFIX>_<OPTION_NAME_UPPER> convention. Explicit envvar values retain their current formatting and precedence. Do not disclose a variable when show_envvar is false or automatic environment loading is disabled.

        ## Repository context

        This task is based on Click at commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`. Relevant source files:
        - `src/click/core.py`

        Relevant existing interfaces include `Option.get_error_hint`, `Option.resolve_envvar_value`. Keep existing APIs compatible unless this requirement explicitly changes their behavior.

        ## Acceptance criteria

        - Required-option errors show the derived automatic variable.
- Conversion errors show the same variable.
- Explicit envvar behavior is unchanged.
- Disabled show_envvar does not disclose a variable.

        ## Constraints

        - Implement the behavior in the existing Click source tree.
        - Preserve behavior when the new option or policy is not enabled.
        - Do not change unrelated public APIs or tests.
        - The changes must pass the selected existing regression tests and the new feature tests.
