# Dashboard

The optional Streamlit app lives at `codeforge-ai/dashboard/app.py` and uses the existing Python pipeline and Harbor package contracts.

## Start

```bash
python -m pip install -r codeforge-ai/dashboard/requirements.txt
python -m streamlit run codeforge-ai/dashboard/app.py
```

## Pages and data

- **Overview** reads task counts, local validation states, completed Harbor runs, pipeline job states, and notifications from saved package/evidence files.
- **Repositories** lists repositories referenced by generated packages and displays the baseline report when present.
- **Repository Intelligence** invokes `python -m pipeline.cli inspect` with the supplied URL/path and exact commit.
- **Task Factory** invokes the existing deterministic generator. Output goes to a new ignored `outputs/` collection so packages already in `generated_tasks/` are not overwritten.
- **Generated Tasks** shows the task instruction, source evidence, tests, reference patch, validation records, and package downloads.
- **Validation Center** separates the four local execution stages, Harbor package lint, NOP, and Oracle.
- **Harbor Runs** presents only captured run outcomes, rewards, exit codes, and logs.
- **Evidence & Reports** previews actual files from `evidence/`.
- **Execution Logs** searches bounded on-disk logs and monitors background pipeline jobs through flushed JSONL stage events.
- **Documentation** displays project docs and troubleshooting notes.
- **Settings** stores theme/provider/model/repository preferences locally. API keys are kept in Streamlit session state only; current factory code does not call a model provider.

The application supports system, dark, and light color preferences; the preference is applied before workspace content renders and is persisted in ignored `.codeforge/ui-settings.json`. Streamlit supplies the responsive sidebar and component layout. Reduced-motion preferences are respected by the small CSS transition layer.

## Operational boundaries

The current task factory uses a deterministic checked-in Click recipe catalog; this dashboard does not add model-based opportunity discovery. A full pipeline run invokes the same CLI and saves real output. Cancellation is available for jobs launched in the current dashboard process; a process that predates an app restart cannot be cancelled from a lost process handle. Harbor execution requires an available Docker daemon. Model provider settings are configuration placeholders until a provider adapter is implemented.

The task patch comparison checks the checkout HEAD against the recorded task base and applies the patch only to a temporary copy. The exported archive is built from one task directory and excludes common secret names, virtual environments, Git metadata, and files above the evidence size limits.
