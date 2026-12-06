# Demo script

1. Show the audit and the clean Click 8.5.1 base commit.
2. Run `codeforge inspect` and show the detected language, manifests, tests, and symbols.
3. Run `codeforge verify-baseline` and inspect the evidence JSON.
4. Run `codeforge generate --count 5`; open each Harbor package and compare the distinct behavior axes.
5. Run `codeforge validate` on one task and show the no-patch failure, clean patch application, and patched pass.
6. With Docker running, run the full Harbor NOP/Oracle matrix and show the raw logs and rewards.
7. Close with [limitations](limitations.md), especially that task authoring is deterministic and recipe-based in this version.

Do not present a skipped Harbor run or missing Docker daemon as successful evidence.
