import pytest

from pipeline.harbor import HarborValidationError, validate_task_package


def test_harbor_package_validator_rejects_missing_instruction(tmp_path):
    with pytest.raises(HarborValidationError, match="Missing required"):
        validate_task_package(tmp_path)


def test_harbor_reward_is_never_inferred_from_unrelated_output(tmp_path):
    from pipeline.harbor import _extract_reward

    (tmp_path / "trace.json").write_text('{"status": "passed"}', encoding="utf-8")
    assert _extract_reward("job completed", "", tmp_path) is None


def test_official_run_records_docker_as_blocked_without_a_reward(tmp_path, monkeypatch):
    import subprocess
    import pipeline.harbor as harbor

    monkeypatch.setattr(harbor.shutil, "which", lambda name: "harbor.exe" if name == "harbor" else None)
    monkeypatch.setattr(
        harbor.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 1, "", "Docker is not installed or not on PATH."
        ),
    )
    task = tmp_path / "task"
    task.mkdir()

    result = harbor.run_harbor_agent(task, "nop", tmp_path / "output")

    assert result.outcome == "blocked: docker unavailable"
    assert result.exit_code == 1
    assert result.reward is None
    assert "-a" in result.command and "nop" in result.command
    assert "--no-delete" in result.command and "-y" in result.command
