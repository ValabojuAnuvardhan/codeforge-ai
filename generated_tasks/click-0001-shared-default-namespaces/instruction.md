        # Support Shared Nested Command Defaults

        Add a reserved "*" namespace to nested Context.default_map values. When creating a direct child context, copy the mapping under "*" first, then overlay the mapping keyed by the subcommand name. Preserve named-only map behavior, never mutate the parent map, and keep command-line and environment precedence unchanged.

        ## Repository context

        This task is based on Click at commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`. Relevant source files:
        - `src/click/core.py`

        Relevant existing interfaces include `Context.__init__`, `Context.default_map`. Keep existing APIs compatible unless this requirement explicitly changes their behavior.

        ## Acceptance criteria

        - A '*' mapping supplies defaults to a direct child command.
- A named child mapping overrides matching shared keys.
- The parent mapping remains unchanged after invocation.
- Named-only default maps retain current behavior.

        ## Constraints

        - Implement the behavior in the existing Click source tree.
        - Preserve behavior when the new option or policy is not enabled.
        - Do not change unrelated public APIs or tests.
        - The changes must pass the selected existing regression tests and the new feature tests.
