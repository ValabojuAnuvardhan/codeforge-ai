import json

from pipeline.cli import _print_json
from repository.contracts import ValidationStage


def test_cli_prints_validation_dataclasses_as_structured_json(capsys):
    _print_json(
        {
            "baseline": ValidationStage(
                name="baseline",
                outcome="passed",
                exit_code=0,
                evidence_paths=("stdout.log",),
                summary="passed",
            )
        }
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["baseline"]["outcome"] == "passed"
    assert payload["baseline"]["evidence_paths"] == ["stdout.log"]
