
import streamlit as st
import json

st.set_page_config(
    page_title="CodeForge AI",
    page_icon="🛠️",
    layout="wide"
)

# Demonstration data: replace with real validation output later
DEMO_DATA = {
    "repository": "https://github.com/example/sample-repo",
    "branch": "main",
    "task": {
        "id": "CF-001",
        "title": "Handle Empty Input Safely",
        "type": "Bug Fix",
        "description": "Update the input parser to handle empty input without crashing.",
        "acceptance_criteria": [
            "Empty input should not crash the application.",
            "A clear validation message should be returned.",
            "Existing valid inputs should continue working."
        ]
    },
    "checks": {
        "original_tests": {
            "status": "PASS",
            "passed": 18,
            "failed": 0,
            "logs": "Original repository tests completed successfully."
        },
        "solution_tests": {
            "status": "PASS",
            "passed": 22,
            "failed": 0,
            "logs": "Solution applied. All new tests passed."
        },
        "removed_solution_tests": {
            "status": "FAIL",
            "passed": 18,
            "failed": 4,
            "logs": "Solution removed. Four new tests failed as expected."
        }
    }
}


def valid_data(data):
    required = [
        "original_tests",
        "solution_tests",
        "removed_solution_tests"
    ]

    return (
        isinstance(data, dict)
        and isinstance(data.get("task"), dict)
        and isinstance(data.get("checks"), dict)
        and all(
            isinstance(data["checks"].get(key), dict)
            for key in required
        )
    )


# Sidebar
st.sidebar.title("🛠️ CodeForge AI")
st.sidebar.caption("Coding Challenge Generator")
st.sidebar.divider()

uploaded_file = st.sidebar.file_uploader(
    "Upload validation evidence (JSON)",
    type=["json"]
)

data = DEMO_DATA

if uploaded_file:
    try:
        uploaded_data = json.load(uploaded_file)

        if valid_data(uploaded_data):
            data = uploaded_data
            st.sidebar.success("Validation data loaded!")
        else:
            st.sidebar.error("Invalid validation JSON structure.")
    except (json.JSONDecodeError, UnicodeDecodeError):
        st.sidebar.error("Unable to read JSON file.")

st.sidebar.divider()
st.sidebar.caption("CodeForge AI | Hackathon Project")

# Main heading
st.title("🛠️ CodeForge AI Dashboard")
st.write(
    "Monitor generated coding challenges and "
    "their automated validation results."
)

if data is DEMO_DATA:
    st.info("Demo mode: These are sample results, not actual test execution.")

task = data["task"]
checks = data["checks"]

# Repository information
st.subheader("Repository Information")

col1, col2 = st.columns(2)

with col1:
    st.write("**Repository**")
    st.code(data.get("repository", "Not provided"))

with col2:
    st.write("**Branch**")
    st.code(data.get("branch", "Not provided"))

st.divider()

# Validation calculation
original = checks["original_tests"]
solution = checks["solution_tests"]
removed = checks["removed_solution_tests"]

original_ok = original.get("status") == "PASS"
solution_ok = solution.get("status") == "PASS"
removed_ok = removed.get("status") == "FAIL"

validation_passed = original_ok and solution_ok and removed_ok

total_passed = sum(
    item.get("passed", 0)
    for item in [original, solution, removed]
)

total_failed = sum(
    item.get("failed", 0)
    for item in [original, solution, removed]
)

# Metrics
st.subheader("Validation Overview")

m1, m2, m3, m4 = st.columns(4)

m1.metric("Coding Task", task.get("id", "N/A"))
m2.metric("Tests Passed", total_passed)
m3.metric("Tests Failed", total_failed)
m4.metric("Validation", "PASS" if validation_passed else "FAIL")

st.divider()

# Task details
st.subheader("Generated Coding Task")

st.markdown(f"### {task.get('title', 'Untitled Task')}")
st.caption(
    f"Task ID: {task.get('id', 'N/A')} | "
    f"Type: {task.get('type', 'N/A')}"
)

st.write(task.get("description", "No description available."))

st.write("**Acceptance Criteria**")

for criterion in task.get("acceptance_criteria", []):
    st.markdown(f"- {criterion}")

st.divider()

# Validation checks
st.subheader("Three-Step Validation")

validation_rows = [
    {
        "Step": "Original repository",
        "Expected": "PASS",
        "Actual": original.get("status", "UNKNOWN"),
        "Result": "PASS" if original_ok else "FAIL"
    },
    {
        "Step": "Solution applied",
        "Expected": "PASS",
        "Actual": solution.get("status", "UNKNOWN"),
        "Result": "PASS" if solution_ok else "FAIL"
    },
    {
        "Step": "Solution removed",
        "Expected": "FAIL",
        "Actual": removed.get("status", "UNKNOWN"),
        "Result": "PASS" if removed_ok else "FAIL"
    }
]

st.table(validation_rows)

if validation_passed:
    st.success("All three validation conditions are satisfied!")
else:
    st.error("Validation failed. Check the individual test results.")

st.divider()

# Execution logs
st.subheader("Execution Logs")

log_items = [
    ("Original Repository", original),
    ("Solution Applied", solution),
    ("Solution Removed", removed)
]

for label, result in log_items:
    with st.expander(label):
        st.write("Status:", result.get("status", "UNKNOWN"))
        st.write("Tests passed:", result.get("passed", 0))
        st.write("Tests failed:", result.get("failed", 0))
        st.code(result.get("logs", "No logs available."))

st.divider()

st.caption("CodeForge AI | Testing & Validation Dashboard")