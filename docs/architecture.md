# Architecture

The factory keeps repository facts and task authoring in separate layers:

1. `repository.git_manager` validates supported GitHub URLs, selects an exact revision, and bounds clone resources.
2. `repository.repo_scanner`, `language_detector`, and `repo_mapper` create the deterministic repository index.
3. `pipeline.recipes` supplies grounded candidate behavior changes. Each recipe declares the real source paths and symbols, feature test, regression test, and a reference transformation.
4. `pipeline.factory` rejects bug fixes, duplicate behavior, missing anchors, dirty checkouts, and mismatched revisions. It emits instruction, patch, tests, metadata, environment, and evidence files.
5. `pipeline.validation` copies the baseline into disposable workspaces and checks regression behavior, feature failure without the solution, patch applicability, and patched behavior.
6. `pipeline.harbor` runs Harbor's static task linter and the official NOP/Oracle matrix while retaining raw logs.
7. `pipeline.cli` exposes each stage and the complete run.

Recipes are provider data, so a future language adapter can supply a different candidate provider and environment builder. The current implemented task provider is Click/Python only.

Harbor packages use the official task sections (`task`, `metadata`, `verifier`, `agent`, and `environment`) and standard `solution/solve.sh`, `tests/test.sh`, and `environment/Dockerfile` files. `fail_to_pass.json` and `pass_to_pass.json` retain the task's feature and regression test IDs for inspection.
