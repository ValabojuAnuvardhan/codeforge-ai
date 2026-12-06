"""Premium local workspace for real CodeForge packages and execution evidence."""

from __future__ import annotations

import json
import html
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dashboard.data import (
    compare_task_patch,
    dashboard_metrics,
    list_evidence_logs,
    list_task_packages,
    load_ui_settings,
    make_task_archive,
    project_root,
    read_baseline,
    read_json,
    read_task_text,
    save_ui_settings,
)
from dashboard.jobs import (
    JobError,
    cancel_pipeline_job,
    list_jobs,
    read_job_events,
    retry_pipeline_job,
    start_pipeline_job,
)


ROOT = project_root()
CLICK_SHA = "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"
CLICK_URL = "https://github.com/pallets/click"
PAGES = (
    "Overview",
    "Repositories",
    "Repository Intelligence",
    "Task Factory",
    "Generated Tasks",
    "Validation Center",
    "Harbor Runs",
    "Evidence & Reports",
    "Execution Logs",
    "Documentation",
    "Settings",
)

st.set_page_config(page_title="CodeForge AI", page_icon="⌘", layout="wide", initial_sidebar_state="expanded")


def _safe_env() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if key in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME", "VIRTUAL_ENV"}
    }


def _run_command(command: list[str], *, timeout: int = 180) -> dict[str, object]:
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=_safe_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=timeout,
        )
        return {
            "exit_code": result.returncode,
            "stdout": (result.stdout or "")[-100_000:],
            "stderr": (result.stderr or "")[-100_000:],
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "exit_code": None,
            "stdout": str(exc.stdout or "")[-100_000:],
            "stderr": f"Command timed out after {timeout} seconds.",
        }
    except OSError as exc:
        return {"exit_code": None, "stdout": "", "stderr": str(exc)}


def _evidence_summary() -> dict:
    return read_json(ROOT / "evidence" / "submission-validation.json") or {}


def _task_validation_entry(task_id: str) -> dict:
    for item in _evidence_summary().get("tasks", []):
        if item.get("task_id") == task_id:
            return item
    return {}


def _notifications(tasks: list[dict], jobs: list[dict]) -> list[dict[str, str]]:
    events: list[dict[str, str]] = []
    baseline = read_baseline(ROOT)
    if baseline and baseline.get("outcome") not in (None, "passed"):
        events.append({"kind": "error", "text": "The recorded repository baseline did not pass."})
    for task in tasks:
        local = task.get("local_validation")
        if isinstance(local, dict) and local.get("passed") is False:
            events.append({"kind": "error", "text": f"Local gates failed for {task['task_id']}."})
        for agent, run in (task.get("harbor_validation") or {}).items():
            if isinstance(run, dict) and str(run.get("outcome", "")).startswith("blocked"):
                events.append({"kind": "blocked", "text": f"Harbor {agent.upper()} is blocked for {task['task_id']}: {run['outcome']}."})
    for job in jobs:
        if job.get("status") in {"failed", "cancelled"}:
            events.append({"kind": "error", "text": f"Pipeline job {job.get('job_id')} {job['status']}."})
    return events


def _apply_theme(theme: str) -> None:
    palettes = {
        "dark": ("#0b0d12", "#11141b", "#222735", "#f4f6fb", "#a4adbd", "#8b83ff"),
        "light": ("#f5f6fa", "#ffffff", "#e2e5ec", "#181b24", "#687184", "#5c54d8"),
    }
    if theme == "system":
        dark = palettes["dark"]
        light = palettes["light"]
        css = f"""
        <style>
        :root {{ color-scheme: light dark; }}
        @media (prefers-color-scheme: dark) {{
          :root {{ --cf-bg:{dark[0]}; --cf-card:{dark[1]}; --cf-border:{dark[2]}; --cf-text:{dark[3]}; --cf-muted:{dark[4]}; --cf-accent:{dark[5]}; }}
        }}
        @media (prefers-color-scheme: light) {{
          :root {{ --cf-bg:{light[0]}; --cf-card:{light[1]}; --cf-border:{light[2]}; --cf-text:{light[3]}; --cf-muted:{light[4]}; --cf-accent:{light[5]}; }}
        }}
        </style>
        """
    else:
        values = palettes[theme]
        css = f"""<style>:root {{ color-scheme:{theme}; --cf-bg:{values[0]}; --cf-card:{values[1]}; --cf-border:{values[2]}; --cf-text:{values[3]}; --cf-muted:{values[4]}; --cf-accent:{values[5]}; }}</style>"""
    st.markdown(
        css
        + """
        <style>
        .stApp, [data-testid="stAppViewContainer"] { background:var(--cf-bg); color:var(--cf-text); transition:background .18s ease,color .18s ease; }
        [data-testid="stSidebar"] { background:var(--cf-card); border-right:1px solid var(--cf-border); }
        [data-testid="stMainBlockContainer"] { max-width:1480px; padding-left:clamp(1rem,3vw,3rem); padding-right:clamp(1rem,3vw,3rem); }
        [data-testid="stHeader"] { background:transparent; }
        h1,h2,h3,p,label,span { color:var(--cf-text); }
        [data-testid="stCaptionContainer"], .stCaption { color:var(--cf-muted); }
        [data-testid="stMetric"] { background:var(--cf-card); border:1px solid var(--cf-border); border-radius:14px; padding:16px 18px; }
        [data-testid="stMetricValue"] { letter-spacing:-.04em; }
        div[data-testid="stVerticalBlockBorderWrapper"] { border-color:var(--cf-border); border-radius:16px; background:var(--cf-card); }
        button, [role="button"] { transition:transform .12s ease,border-color .12s ease,filter .12s ease; }
        button:hover, [role="button"]:hover { border-color:var(--cf-accent); }
        button:active { transform:translateY(1px); }
        a { color:var(--cf-accent); }
        :focus-visible { outline:2px solid var(--cf-accent) !important; outline-offset:2px !important; }
        .cf-eyebrow { color:var(--cf-accent); font-size:.76rem; letter-spacing:.12em; text-transform:uppercase; font-weight:700; }
        .cf-hero { padding:22px 26px; border:1px solid var(--cf-border); border-radius:18px; background:linear-gradient(120deg,rgba(112,101,255,.12),transparent 70%),var(--cf-card); margin:8px 0 22px; }
        .cf-hero h1 { margin:.2rem 0 .45rem; letter-spacing:-.045em; }
        .cf-muted { color:var(--cf-muted); }
        .cf-pill { border:1px solid var(--cf-border); border-radius:999px; padding:3px 9px; font-size:.75rem; }
        @media (prefers-reduced-motion: reduce) { *,*::before,*::after { transition:none !important; animation:none !important; scroll-behavior:auto !important; } }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_status(label: str, tone: str = "neutral") -> None:
    colors = {"good": "#27ae78", "bad": "#e35b68", "blocked": "#e5a33a", "neutral": "#8791a2"}
    color = colors.get(tone, colors["neutral"])
    st.markdown(
        f'<span class="cf-pill" style="border-color:{color};color:{color}">{html.escape(label)}</span>',
        unsafe_allow_html=True,
    )


def _status_for_run(run: dict | None, expected: float | None = None) -> tuple[str, str]:
    if not isinstance(run, dict):
        return "Not recorded", "neutral"
    outcome = str(run.get("outcome", "not recorded"))
    reward = run.get("reward")
    if outcome == "completed" and (expected is None or reward == expected):
        return f"Completed · reward {reward}", "good"
    if outcome.startswith("blocked"):
        return outcome, "blocked"
    if outcome == "not recorded":
        return outcome, "neutral"
    return f"{outcome} · reward {reward if reward is not None else 'not reported'}", "bad"


def _render_onboarding(settings: dict) -> None:
    if settings.get("onboarding_complete") or st.session_state.get("onboarding_closed"):
        return
    if "onboarding_step" not in st.session_state:
        st.session_state.onboarding_step = 0

    @st.dialog("Welcome to CodeForge AI")
    def wizard():
        steps = [
            ("Build from a real repository", "CodeForge analyzes an exact Git commit, discovers behavior changes, and writes reusable coding-task packages."),
            ("Choose your verified baseline", "The current workspace targets Click at cf19179e8e2fd54c601378cec9e0d21bb12b6fb1. Repository paths and commits are checked before generation."),
            ("Understand validation status", "Local validation, Harbor package lint, and Docker-backed Harbor execution are shown separately. Missing integrations stay marked as unavailable."),
        ]
        step = st.session_state.onboarding_step
        title, body = steps[step]
        st.progress((step + 1) / len(steps))
        st.caption(f"Step {step + 1} of {len(steps)}")
        st.subheader(title)
        st.write(body)
        left, right = st.columns(2)
        if step:
            if left.button("Back", use_container_width=True):
                st.session_state.onboarding_step -= 1
                st.rerun()
        if step < len(steps) - 1:
            if right.button("Continue", type="primary", use_container_width=True):
                st.session_state.onboarding_step += 1
                st.rerun()
        elif right.button("Open workspace", type="primary", use_container_width=True):
            settings["onboarding_complete"] = True
            save_ui_settings(settings, ROOT)
            st.rerun()
        if st.button("Skip introduction", key="skip_onboarding"):
            settings["onboarding_complete"] = True
            save_ui_settings(settings, ROOT)
            st.rerun()

    wizard()


def _global_header(settings: dict, tasks: list[dict], notifications: list[dict]) -> None:
    left, right = st.columns([4, 2])
    with left:
        st.markdown('<div class="cf-eyebrow">Autonomous engineering workspace</div>', unsafe_allow_html=True)
        st.title(st.session_state.get("page", "Overview"))
    with right:
        cols = st.columns([3, 1])
        current = settings.get("theme", "system")
        theme = cols[0].selectbox("Appearance", ("system", "dark", "light"), index=("system", "dark", "light").index(current) if current in ("system", "dark", "light") else 0, label_visibility="collapsed")
        if theme != settings.get("theme", "system"):
            settings["theme"] = theme
            save_ui_settings(settings, ROOT)
            st.rerun()
        if notifications:
            with cols[1].popover(f"◉ {len(notifications)}", help="Notifications derived from recorded evidence"):
                st.markdown("**Recorded events**")
                for event in notifications:
                    st.write(event["text"])
        else:
            cols[1].button("◉ 0", help="No recorded notifications", disabled=True, key="notification_count")
    query = st.text_input("⌕ Command palette · Ctrl+K", placeholder="Search pages and actions", key="command_query", label_visibility="collapsed")
    components.html(
        """<script>
        document.addEventListener('keydown', function(e) {
          if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
            e.preventDefault();
            try {
              const input = window.parent.document.querySelector('input[aria-label="⌕ Command palette · Ctrl+K"]');
              if (input) input.focus();
            } catch (_) {}
          }
        });
        </script>""",
        height=0,
    )
    commands = [(f"Open {page}", page) for page in PAGES]
    commands.extend((("Inspect selected repository", "__inspect__"), ("Start a new factory run", "__run__")))
    matches = [item for item in commands if not query or query.casefold() in item[0].casefold()]
    if query:
        if not matches:
            st.caption("No matching commands.")
        else:
            selection = st.selectbox("Commands", matches, format_func=lambda item: item[0], label_visibility="collapsed", key="command_selection")
            if st.button("Open command", key="run_command"):
                if selection[1].startswith("__"):
                    st.session_state.page = "Repository Intelligence" if selection[1] == "__inspect__" else "Task Factory"
                else:
                    st.session_state.page = selection[1]
                st.rerun()


def _render_pipeline_stepper(tasks: list[dict], baseline: dict | None, validation: dict) -> None:
    all_local = bool(tasks) and all(
        isinstance(task.get("local_validation"), dict) and task["local_validation"].get("passed") is True
        for task in tasks
    )
    all_linted = bool(tasks) and all(
        next((entry for entry in validation.get("tasks", []) if entry.get("task_id") == task.get("task_id")), {}).get("harbor_package", {}).get("harbor_parser", {}).get("status") == "passed"
        for task in tasks
    )
    stages = [
        ("Repository baseline", "completed" if baseline and baseline.get("outcome") == "passed" else "pending"),
        ("Repository analysis", "completed" if any(task.get("source_paths") for task in tasks) else "pending"),
        ("Task synthesis", "completed" if tasks else "pending"),
        ("Reference patches", "completed" if tasks and all(task.get("reference_patch_sha256") for task in tasks) else "pending"),
        ("Feature tests", "completed" if tasks and all((Path(task["path"]) / "tests" / "feature_tests").is_dir() for task in tasks) else "pending"),
        ("Local validation", "completed" if all_local else "pending"),
        ("Harbor package lint", "completed" if all_linted else "pending"),
    ]
    cols = st.columns(len(stages))
    for col, (label, state) in zip(cols, stages):
        col.markdown(f"**{'✓' if state == 'completed' else '·'} {label}**")
        col.caption(state.title())


def _markdown_section(markdown: str, heading: str) -> str | None:
    lines = markdown.splitlines()
    target = None
    for index, line in enumerate(lines):
        if line.strip().casefold() == heading.casefold():
            target = index + 1
            break
    if target is None:
        return None
    selected = []
    for line in lines[target:]:
        if line.startswith("#"):
            break
        selected.append(line)
    return "\n".join(selected).strip()


def _render_overview(tasks: list[dict], metrics: dict, validation: dict, baseline: dict | None, notifications: list[dict], jobs: list[dict]) -> None:
    st.markdown(
        '<section class="cf-hero"><div class="cf-eyebrow">CodeForge AI</div><h1>Build. Validate. Ship.</h1><div class="cf-muted">Turn real repositories into verified engineering challenges.</div></section>',
        unsafe_allow_html=True,
    )
    latest_job = jobs[0] if jobs else None
    latest_execution = latest_job.get("status", "unknown") if latest_job else "—"
    columns = st.columns(6)
    metric_specs = (
        ("Repositories analyzed", metrics["repositories"]),
        ("Tasks generated", metrics["tasks"]),
        ("Locally validated", metrics["local_validated"]),
        ("Harbor successful runs", metrics["harbor_successful_runs"]),
        ("Local validation rate", "—" if metrics["local_validation_rate"] is None else f"{metrics['local_validation_rate']}%"),
        ("Latest pipeline run", latest_execution),
    )
    for col, (label, value) in zip(columns, metric_specs):
        col.metric(label, value)
    if not tasks:
        st.info("No complete task packages are recorded yet. Inspect a repository or open Task Factory to begin.")
    else:
        st.subheader("Task status distribution")
        counts = {"Local passed": 0, "Harbor complete": 0, "Blocked or pending": 0}
        for task in tasks:
            if task.get("local_validation", {}).get("passed") is True:
                counts["Local passed"] += 1
            harbor = task.get("harbor_validation", {})
            if any(run.get("outcome") == "completed" for run in harbor.values() if isinstance(run, dict)):
                counts["Harbor complete"] += 1
            if not harbor or any(str(run.get("outcome", "")).startswith("blocked") for run in harbor.values() if isinstance(run, dict)):
                counts["Blocked or pending"] += 1
        chart_rows = [{"status": label, "tasks": value} for label, value in counts.items()]
        st.bar_chart(chart_rows, x="status", y="tasks", color="#8278f2", height=180)
    st.subheader("Pipeline progress")
    _render_pipeline_stepper(tasks, baseline, validation)
    left, right = st.columns(2)
    with left:
        st.subheader("Latest recorded task results")
        for task in tasks[:5]:
            local = task.get("local_validation") or {}
            status = "Local gates passed" if local.get("passed") is True else "Local validation not passed"
            st.write(f"**{task.get('title', task['task_id'])}** · {status}")
            st.caption(f"{task['task_id']} · base `{task.get('base_commit', 'not recorded')}` · {task.get('modified_at', 'timestamp unavailable')}")
    with right:
        st.subheader("Notifications")
        if not notifications:
            st.caption("No recorded failures or blocked runs.")
        else:
            for event in notifications[:8]:
                if event["kind"] == "error":
                    st.error(event["text"])
                else:
                    st.warning(event["text"])
        if jobs:
            st.caption(f"Latest execution job: {jobs[0].get('status')} · {jobs[0].get('job_id')}")


def _repository_defaults(settings: dict) -> tuple[str, str]:
    local = str(settings.get("repository_path", ROOT / "workspace" / "pallets-click-8.5.1"))
    commit = str(settings.get("base_commit", CLICK_SHA))
    return local, commit


def _render_repositories(tasks: list[dict], settings: dict) -> None:
    st.subheader("Repository workspace")
    local_path, default_sha = _repository_defaults(settings)
    repos: dict[str, dict] = {}
    for task in tasks:
        url = task.get("source_repository")
        if url:
            repos.setdefault(url, task)
    if not repos:
        st.info("No repository analysis is recorded yet.")
    for url, task in repos.items():
        with st.container(border=True):
            st.markdown(f"**{url.rsplit('/', 1)[-1]}** · GitHub")
            st.code(task.get("base_commit", "No commit recorded"), language="text")
            st.caption(f"Repository · {url} · Task source evidence from {task.get('task_id')}")
            st.caption(f"Local checkout · {local_path}")
            st.caption("Python · pytest · baseline details appear only when a baseline report exists.")
    baseline = read_baseline(ROOT)
    st.subheader("Baseline verification")
    if baseline is None:
        st.info("No baseline execution report is stored.")
    else:
        st.json(baseline, expanded=False)

    st.subheader("Add or inspect a repository")
    with st.form("repository_inspect_form"):
        repo_input = st.text_input("GitHub URL or existing local checkout", value=CLICK_URL)
        commit_input = st.text_input("Full commit SHA", value=default_sha)
        inspect = st.form_submit_button("Inspect repository", type="primary")
    if inspect:
        result = _run_command([sys.executable, "-m", "pipeline.cli", "inspect", "--repo", repo_input, "--commit", commit_input, "--workspace", str(ROOT / "workspace")], timeout=300)
        if result["exit_code"] == 0:
            st.success("Repository inspection completed. This output is the CLI's actual response.")
        else:
            st.error("Repository inspection failed or was blocked.")
        st.code(str(result["stdout"]) + str(result["stderr"]), language="json")


def _render_intelligence(settings: dict) -> None:
    st.write("Repository analysis runs through the existing CodeForge CLI. The dashboard does not invent source summaries.")
    local, commit = _repository_defaults(settings)
    with st.form("intelligence_form"):
        repo = st.text_input("Repository URL or local path", value=local)
        sha = st.text_input("Exact commit", value=commit)
        run = st.form_submit_button("Run repository analysis", type="primary")
    if run:
        with st.spinner("Inspecting repository manifests, files, tests, and symbols…"):
            result = _run_command([sys.executable, "-m", "pipeline.cli", "inspect", "--repo", repo, "--commit", sha, "--workspace", str(ROOT / "workspace")], timeout=300)
        if result["exit_code"] == 0:
            st.success("Repository intelligence completed.")
        else:
            st.error("Repository intelligence failed or was blocked.")
        st.code(str(result["stdout"]) + str(result["stderr"]), language="json")


def _render_factory(settings: dict) -> None:
    st.write("Generate from a clean local checkout and an exact commit. Factory output is written to a new `outputs/` collection so existing task packages are preserved.")
    local, commit = _repository_defaults(settings)
    with st.form("factory_form"):
        repo = st.text_input("Local repository checkout", value=local)
        sha = st.text_input("Verified full base commit", value=commit)
        count = st.slider("Number of tasks", min_value=1, max_value=5, value=5)
        generate = st.form_submit_button("Generate task packages", type="primary")
    if generate:
        collection = ROOT / "outputs" / f"factory-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
        command = [sys.executable, "-m", "pipeline.cli", "generate", "--repo", repo, "--commit", sha, "--count", str(count), "--output", str(collection)]
        with st.spinner("Checking the base SHA, source evidence, task novelty, patches, and Harbor files…"):
            result = _run_command(command, timeout=600)
        if result["exit_code"] == 0:
            st.success(f"The CLI generated packages in `{collection.relative_to(ROOT).as_posix()}`.")
        else:
            st.error("Task generation stopped. Existing generated packages were not overwritten.")
        st.code(str(result["stdout"]) + str(result["stderr"]), language="json")
    st.divider()
    st.subheader("Full pipeline jobs")
    st.caption("Runs baseline verification, repository analysis, task generation, local validation, Harbor lint, and Harbor NOP/Oracle. Missing Docker is recorded as blocked.")
    with st.form("pipeline_job_form"):
        job_repo = st.text_input("Repository path for the run", value=local, key="job_repo")
        job_sha = st.text_input("Base SHA for the run", value=commit, key="job_sha")
        job_count = st.slider("Task count for the run", 1, 5, 5, key="job_count")
        start = st.form_submit_button("Start pipeline job", type="primary")
    if start:
        try:
            job = start_pipeline_job(ROOT, job_repo, job_sha, count=job_count)
            st.success(f"Started job `{job['job_id']}`. Monitor it under Execution Logs.")
        except (JobError, OSError) as exc:
            st.error(str(exc))


def _task_cards(tasks: list[dict]) -> None:
    if not tasks:
        st.info("No complete task packages found in `generated_tasks/` or `outputs/`.")
        return
    query = st.text_input("Filter generated tasks", placeholder="Title, task ID, category, or source path")
    filtered = [task for task in tasks if query.casefold() in json.dumps(task, default=str).casefold()]
    if not filtered:
        st.info("No tasks match this filter.")
    for task in filtered:
        local = task.get("local_validation") or {}
        with st.container(border=True):
            st.markdown(f"### {task.get('title', task['task_id'])}")
            st.caption(f"{task['task_id']} · {task.get('task_type', 'type not recorded')} · base {task.get('base_commit', 'unknown')}")
            st.write(task.get("description", "No description recorded."))
            paths = task.get("source_paths", [])
            st.caption(f"{len(paths)} source path(s) · {len(task.get('feature_test_ids', []))} feature test(s)")
            status = "Local gates passed" if local.get("passed") is True else "Local gates not passed"
            _render_status(status, "good" if local.get("passed") is True else "neutral")
            st.caption(f"Patch SHA-256 · `{task.get('reference_patch_sha256', 'not recorded')}`")


def _render_task_detail(task: dict, settings: dict) -> None:
    st.subheader(task.get("title", task["task_id"]))
    st.caption(f"{task['task_id']} · {task.get('task_type', 'not recorded')} · {task.get('base_commit', 'not recorded')}")
    tabs = st.tabs(("Overview", "Requirements", "Acceptance Criteria", "Repository Evidence", "Reference Patch", "Feature Tests", "Regression Tests", "Validation", "Export"))
    instruction = read_task_text(task, "instruction.md") or "Instruction is unavailable."
    with tabs[0]:
        st.write(task.get("description", "No description was stored."))
        st.write(f"Repository: {task.get('source_repository', 'not recorded')}")
        st.write(f"Base commit: `{task.get('base_commit', 'not recorded')}`")
    with tabs[1]:
        st.markdown(instruction)
    with tabs[2]:
        criteria = _markdown_section(instruction, "## Acceptance criteria")
        if criteria:
            st.markdown(criteria)
        else:
            st.info("No separately headed acceptance criteria were stored. The complete requirement is available in the Requirements tab.")
    with tabs[3]:
        st.write("**Paths**")
        st.write(task.get("source_paths", []))
        st.write("**Symbols**")
        st.write(task.get("symbols", []))
        st.write("**Base commit**")
        st.code(task.get("base_commit", "not recorded"))
    with tabs[4]:
        patch = read_task_text(task, "solution/reference.patch")
        if patch is None:
            st.warning("Reference patch is unavailable.")
        else:
            before_col, after_col = st.columns(2)
            repository = Path(str(settings.get("repository_path", ROOT / "workspace" / "pallets-click-8.5.1"))).resolve()
            comparison = compare_task_patch(task, repository)
            if comparison.get("status") == "ready":
                for relative in comparison["before"]:
                    before_col.markdown(f"**Base · `{relative}`**")
                    before_col.code(comparison["before"][relative][:30_000], language="python")
                    after_col.markdown(f"**Patched · `{relative}`**")
                    after_col.code(comparison["after"][relative][:30_000], language="python")
                with st.expander("Raw reference patch"):
                    st.code(patch, language="diff")
            else:
                st.warning(f"Side-by-side comparison unavailable: {comparison.get('status')} · {comparison.get('reason', comparison.get('actual', ''))}")
                st.code(patch, language="diff")
            st.caption("The reference solution is shown only in this review area and is not part of the task instruction.")
    with tabs[5]:
        feature_dir = Path(task["path"]) / "tests" / "feature_tests"
        feature_files = sorted(feature_dir.glob("test_*.py")) if feature_dir.is_dir() else []
        if not feature_files:
            st.info("No generated feature tests are stored.")
        for path in feature_files:
            st.markdown(f"**{path.name}**")
            st.code(path.read_text(encoding="utf-8", errors="replace"), language="python")
    with tabs[6]:
        regression_dir = Path(task["path"]) / "tests" / "regression_tests"
        regression_files = sorted(regression_dir.glob("test_*.py")) if regression_dir.is_dir() else []
        if not regression_files:
            st.info("No regression test selection is stored.")
        for path in regression_files:
            st.markdown(f"**{path.name}**")
            st.code(path.read_text(encoding="utf-8", errors="replace"), language="python")
    with tabs[7]:
        record = _task_validation_entry(task["task_id"])
        st.json({"local_validation": task.get("local_validation"), "harbor_package": record.get("harbor_package"), "harbor_execution": task.get("harbor_validation")}, expanded=True)
    with tabs[8]:
        archive = make_task_archive(task)
        st.download_button("Download complete Harbor package", archive, file_name=f"{task['task_id']}.zip", mime="application/zip")
        st.download_button("Download reference patch", read_task_text(task, "solution/reference.patch") or "", file_name=f"{task['task_id']}.patch", mime="text/x-diff")
        st.caption("The archive contains the package and recorded evidence files only.")


def _render_generated_tasks(tasks: list[dict], settings: dict) -> None:
    _task_cards(tasks)
    if tasks:
        choice = st.selectbox("Open task details", tasks, format_func=lambda task: f"{task.get('title', task['task_id'])} · {task['task_id']}")
        _render_task_detail(choice, settings)


def _render_validation(tasks: list[dict], validation: dict) -> None:
    st.write("Local three-gate results and Harbor results are separate. A blocked Harbor run is not a test failure or a reward.")
    if not tasks:
        st.info("No task packages are available for validation review.")
        return
    chosen = st.selectbox("Task", tasks, format_func=lambda task: task["task_id"], key="validation_task")
    local = chosen.get("local_validation") or {}
    local_stages = local.get("stages", {})
    stage_labels = (
        ("baseline_regression", "Gate 1 · baseline regressions"),
        ("nop_feature", "Gate 2 · feature tests without solution"),
        ("oracle_feature", "Gate 3 · feature tests with solution"),
        ("oracle_regression", "Gate 3 · regression tests with solution"),
    )
    st.subheader("Local validation")
    cols = st.columns(2)
    for index, (name, title) in enumerate(stage_labels):
        stage = local_stages.get(name)
        with cols[index % 2]:
            with st.container(border=True):
                st.markdown(f"**{title}**")
                if not isinstance(stage, dict):
                    _render_status("Not recorded")
                    continue
                if name == "nop_feature":
                    passed = stage.get("exit_code") not in (0, None) and stage.get("failed", 0) > 0 and stage.get("errors", 0) == 0
                    _render_status("Expected feature failure" if passed else "Unexpected result", "good" if passed else "bad")
                else:
                    _render_status("Passed" if stage.get("exit_code") == 0 else "Failed or timed out", "good" if stage.get("exit_code") == 0 else "bad")
                st.caption(f"{stage.get('passed', 0)} passed · {stage.get('failed', 0)} failed · {stage.get('errors', 0)} errors · {stage.get('duration_seconds', '—')}s · exit {stage.get('exit_code')}")
    if local.get("external_evidence_path"):
        st.caption(f"Full local logs and counts: `{local['external_evidence_path']}`")
    st.subheader("Harbor 0.25.x package lint and execution")
    entry = _task_validation_entry(chosen["task_id"])
    parser = entry.get("harbor_package", {}).get("harbor_parser", {})
    if parser:
        _render_status(f"Parser/linter {parser.get('status', 'unknown')} · exit {parser.get('exit_code', '—')}", "good" if parser.get("status") == "passed" else "bad")
        st.code(f"stdout:\n{parser.get('stdout', '')}\nstderr:\n{parser.get('stderr', '')}")
    else:
        st.info("Harbor parser output is not recorded for this package.")
    harbor = chosen.get("harbor_validation", {})
    nop, oracle = st.columns(2)
    for col, agent, expected in ((nop, "nop", 0.0), (oracle, "oracle", 1.0)):
        run = harbor.get(agent)
        with col:
            st.markdown(f"**Harbor {agent.upper()}**")
            label, tone = _status_for_run(run, expected)
            _render_status(label, tone)
            if isinstance(run, dict):
                st.caption(f"Actual reward: {run.get('reward') if run.get('reward') is not None else 'none recorded'} · exit: {run.get('exit_code')}")
                st.caption(f"Output: {run.get('external_evidence_dir', run.get('evidence_dir', 'not recorded'))}")


def _render_harbor(tasks: list[dict]) -> None:
    st.write("This page displays only actual Harbor records. Package lint is distinct from Docker-backed NOP and Oracle execution.")
    if not tasks:
        st.info("No task package results are recorded.")
        return
    rows = []
    for task in tasks:
        record = _task_validation_entry(task["task_id"])
        lint = record.get("harbor_package", {}).get("harbor_parser", {}).get("status", "not recorded")
        for agent in ("nop", "oracle"):
            run = task.get("harbor_validation", {}).get(agent, {})
            rows.append({"Task": task["task_id"], "Agent": agent, "Package lint": lint, "Outcome": run.get("outcome", "not recorded"), "Reward": run.get("reward"), "Exit": run.get("exit_code"), "Evidence": run.get("evidence_dir")})
    st.dataframe(rows, use_container_width=True, hide_index=True)
    selected = st.selectbox("Open run logs", [(task, agent) for task in tasks for agent in ("nop", "oracle")], format_func=lambda item: f"{item[0]['task_id']} · {item[1].upper()}")
    task, agent = selected
    log_dir = Path(task["path"]) / "evidence" / "harbor" / agent
    if log_dir.is_dir():
        st.code((log_dir / "stdout.log").read_text(encoding="utf-8", errors="replace") or "(stdout was empty)")
        st.code((log_dir / "stderr.log").read_text(encoding="utf-8", errors="replace") or "(stderr was empty)")


def _render_reports() -> None:
    st.write("Evidence viewer for recorded baseline, task, and validation outputs.")
    files = [path for path in (ROOT / "evidence").rglob("*") if path.is_file() and not path.is_symlink() and path.stat().st_size < 4_000_000]
    if not files:
        st.info("No evidence files are recorded.")
        return
    chosen = st.selectbox("Evidence file", files, format_func=lambda path: path.relative_to(ROOT).as_posix())
    content = chosen.read_text(encoding="utf-8", errors="replace")
    st.download_button("Download evidence", content, file_name=chosen.name, mime="application/json" if chosen.suffix == ".json" else "text/plain")
    if chosen.suffix == ".json":
        try:
            st.json(json.loads(content), expanded=False)
        except json.JSONDecodeError:
            st.code(content)
    else:
        st.code(content)


def _render_logs(tasks: list[dict]) -> None:
    st.write("Search captured CodeForge and Harbor output. Each result is an on-disk log file.")
    search = st.text_input("Search log content or path", placeholder="Docker, failed, task ID…")
    logs = list_evidence_logs(ROOT)
    matches = [item for item in logs if search.casefold() in (item["relative_path"] + item["content"]).casefold()]
    st.caption(f"{len(matches)} matching logs from {len(logs)} bounded evidence logs.")
    if matches:
        selected = st.selectbox("Log file", matches, format_func=lambda item: f"{item['relative_path']} · {item['size']} bytes")
        st.caption(f"Last modified: {selected['modified_at']}")
        st.code(selected["content"] or "(empty output)", language="text")
    else:
        st.info("No matching log is available.")

    st.subheader("Live pipeline jobs")
    _render_live_jobs()


@st.fragment(run_every="3s")
def _render_live_jobs() -> None:
    jobs = list_jobs(ROOT)
    if not jobs:
        st.caption("No pipeline jobs have been started from this dashboard.")
        return
    for job in jobs[:20]:
        with st.container(border=True):
            st.markdown(f"**{job.get('job_id')}** · {job.get('status', 'unknown')} · {job.get('count')} task(s)")
            st.caption(f"Base `{job.get('base_commit')}` · started {job.get('started_at')} · log `{Path(job['log_path']).relative_to(ROOT).as_posix()}`")
            events = read_job_events(job["log_path"])
            if events:
                latest = events[-1]
                st.write(f"Latest actual stage: **{latest.get('event')}** · {latest.get('task_id', '')} · {latest.get('stage', latest.get('outcome', ''))}")
                st.json(events[-8:], expanded=False)
            log_path = Path(job["log_path"])
            if log_path.is_file():
                with st.expander("Current process output"):
                    st.code(log_path.read_text(encoding="utf-8", errors="replace")[-20_000:])
            actions = st.columns(2)
            if job.get("status") == "running" and actions[0].button("Cancel safely", key=f"cancel-{job['job_id']}"):
                try:
                    cancel_pipeline_job(ROOT, job["job_id"])
                    st.warning("Cancellation was requested for this process tree.")
                    st.rerun()
                except JobError as exc:
                    st.error(str(exc))
            if job.get("status") != "running" and actions[1].button("Retry as new job", key=f"retry-{job['job_id']}"):
                try:
                    retried = retry_pipeline_job(ROOT, job["job_id"])
                    st.success(f"Started retry job {retried['job_id']}.")
                    st.rerun()
                except (JobError, OSError) as exc:
                    st.error(str(exc))


def _render_documentation() -> None:
    st.write("Project documentation and troubleshooting from this checkout.")
    docs = sorted((ROOT / "docs").glob("*.md"))
    docs.append(ROOT / "README.md")
    options = [path for path in docs if path.is_file()]
    if not options:
        st.info("No project documentation was found.")
        return
    selected = st.selectbox("Documentation", options, format_func=lambda path: path.relative_to(ROOT).as_posix())
    st.markdown(selected.read_text(encoding="utf-8", errors="replace")[:100_000])
    with st.expander("Troubleshooting"):
        st.markdown("""
        - **Harbor cannot start:** install Harbor 0.25.x and ensure Docker Desktop is installed, running, and reachable from the same shell.
        - **Baseline rejected:** verify that the Click checkout is clean and exactly at the full SHA shown in the task metadata.
        - **Repository clone fails:** check network access and Git authentication; CodeForge does not embed credentials in the package.
        - **No model activity:** task discovery currently uses deterministic checked-in recipes. Provider settings are informational and are not used by generation yet.
        - **Dashboard package missing:** install `codeforge-ai/dashboard/requirements.txt` in the environment used to run Streamlit.
        """)


def _render_settings(settings: dict) -> None:
    st.write("Settings are local to this checkout. Provider keys remain in memory for this dashboard session and are never saved or passed to the current offline task factory.")
    local, commit = _repository_defaults(settings)
    with st.form("settings_form"):
        theme_options = {"System preference": "system", "☾ Dark": "dark", "☀ Light": "light"}
        current_theme = settings.get("theme", "system")
        theme_label = next((label for label, value in theme_options.items() if value == current_theme), "System preference")
        theme = theme_options[st.selectbox("Theme", tuple(theme_options), index=tuple(theme_options).index(theme_label))]
        provider = st.selectbox("AI provider", ("Not configured", "Google Gemini", "OpenAI-compatible"), index=("Not configured", "Google Gemini", "OpenAI-compatible").index(settings.get("provider", "Not configured")) if settings.get("provider", "Not configured") in ("Not configured", "Google Gemini", "OpenAI-compatible") else 0)
        model = st.text_input("Model identifier", value=str(settings.get("model", "")), placeholder="Set the model used when an AI provider is integrated")
        repo = st.text_input("Default repository checkout", value=local)
        commit = st.text_input("Default full base SHA", value=commit)
        docker_path = st.text_input("Docker CLI path", value=str(settings.get("docker_cli", shutil.which("docker") or "docker")))
        key_name = "GOOGLE_API_KEY" if provider == "Google Gemini" else "OPENAI_API_KEY" if provider == "OpenAI-compatible" else ""
        api_key = st.text_input("Provider API key · session memory only", type="password", key="provider_api_key_input", disabled=not key_name)
        save = st.form_submit_button("Save preferences", type="primary")
    if save:
        settings.update({"theme": theme, "provider": provider, "model": model, "repository_path": repo, "base_commit": commit, "docker_cli": docker_path})
        save_ui_settings(settings, ROOT)
        if key_name and api_key:
            st.session_state["provider_key_configured"] = True
        st.success("Preferences saved. The API key was kept in session state only and was not written to disk.")
        st.rerun()
    configured = bool(st.session_state.get("provider_key_configured"))
    st.caption(f"Provider key entered this session: {'yes' if configured else 'no'}. Model calls by the current factory: unavailable.")
    st.subheader("Docker readiness")
    docker = str(settings.get("docker_cli", shutil.which("docker") or "docker"))
    st.caption(f"Configured CLI: {docker} · discovered on PATH: {shutil.which(docker) or 'no'}")
    if st.button("Check Docker daemon"):
        result = _run_command([docker, "info"], timeout=15)
        if result["exit_code"] == 0:
            st.success("Docker daemon responded to `docker info`.")
        else:
            st.error("Docker is unavailable or its daemon is not running.")
        st.code(str(result["stdout"]) + str(result["stderr"]))


def main() -> None:
    settings = load_ui_settings(ROOT)
    tasks = list_task_packages(ROOT)
    metrics = dashboard_metrics(tasks)
    validation = _evidence_summary()
    baseline = read_baseline(ROOT)
    jobs = list_jobs(ROOT)
    notifications = _notifications(tasks, jobs)
    _apply_theme(str(settings.get("theme", "system")))

    st.sidebar.markdown("# ⌘ CodeForge AI")
    st.sidebar.caption("Repository-grounded coding task factory")
    if notifications:
        st.sidebar.warning(f"{len(notifications)} recorded notification(s)")
    page = st.sidebar.radio("Workspace", PAGES, key="page", label_visibility="collapsed")
    st.sidebar.divider()
    st.sidebar.caption(f"{metrics['tasks']} task packages · {metrics['local_validated']} local passes · {metrics['harbor_successful_runs']} Harbor completed runs")
    st.sidebar.caption("⌃K opens command search")

    _global_header(settings, tasks, notifications)
    _render_onboarding(settings)

    if page == "Overview":
        _render_overview(tasks, metrics, validation, baseline, notifications, jobs)
    elif page == "Repositories":
        _render_repositories(tasks, settings)
    elif page == "Repository Intelligence":
        _render_intelligence(settings)
    elif page == "Task Factory":
        _render_factory(settings)
    elif page == "Generated Tasks":
        _render_generated_tasks(tasks, settings)
    elif page == "Validation Center":
        _render_validation(tasks, validation)
    elif page == "Harbor Runs":
        _render_harbor(tasks)
    elif page == "Evidence & Reports":
        _render_reports()
    elif page == "Execution Logs":
        _render_logs(tasks)
    elif page == "Documentation":
        _render_documentation()
    elif page == "Settings":
        _render_settings(settings)


if __name__ == "__main__":
    main()
