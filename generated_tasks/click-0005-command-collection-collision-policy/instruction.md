        # Make CommandCollection Source Collisions Explicit

        Add a collision_policy argument to click.CommandCollection. It accepts "first" (the default) and "error". The default preserves existing first-source resolution. With "error", invoking a name present in more than one source must fail deterministically and identify the command and source group names. A command registered directly on the collection takes precedence. Reject invalid policy values at construction, and retain usable help output with each command listed once.

        ## Repository context

        This task is based on Click at commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`. Relevant source files:
        - `src/click/core.py`

        Relevant existing interfaces include `CommandCollection.__init__`, `CommandCollection.get_command`, `CommandCollection.resolve_command`. Keep existing APIs compatible unless this requirement explicitly changes their behavior.

        ## Acceptance criteria

        - The default policy retains first-source resolution.
- The error policy rejects an ambiguous source command.
- A directly registered command wins over sources.
- Invalid policies fail at construction and help remains usable.

        ## Constraints

        - Implement the behavior in the existing Click source tree.
        - Preserve behavior when the new option or policy is not enabled.
        - Do not change unrelated public APIs or tests.
        - The changes must pass the selected existing regression tests and the new feature tests.
