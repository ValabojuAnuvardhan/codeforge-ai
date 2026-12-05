
from validation.engine import validate_task, save_evidence

result = validate_task(
    repo_path="validation/demo_repo",
    solution_diff="validation/demo_task/solution/fix.diff",
    new_tests_path="validation/demo_task/tests",
    baseline_test_path="tests"
)

evidence = {
    "repository": "validation/demo_repo (local demo)",
    "branch": "demo",
    "task": {
        "id": "CF-DEMO-001",
        "title": "Handle Empty Input Safely",
        "type": "Bug Fix",
        "description": "Handle None and empty input without crashing.",
        "acceptance_criteria": [
            "Empty input should not crash.",
            "None input should return an empty string.",
            "Valid input should remain unchanged."
        ]
    },
    "checks": result["checks"],
    "validation_passed": result["validation_passed"]
}

path = save_evidence(
    evidence,
    "validation/evidence/demo-validation.json"
)

print("Validation passed:", result["validation_passed"])
print("Evidence saved:", path)
