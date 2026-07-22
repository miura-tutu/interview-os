# InterviewOS

InterviewOS is a personal interview-preparation product powered by Hermes as
its agent runtime. The first workflow gives one autonomous Hermes orchestrator
the interview goal; it delegates work to isolated specialist subagents, reviews
their results, and delivers the JD analysis, tailored LaTeX resume, and likely
interview questions.

## Current scope

This initial scaffold includes:

- a FastAPI application;
- a responsive single-page product shell;
- a health endpoint;
- sample JD and LaTeX resume fixtures;
- baseline HTTP tests.

The agent collaboration model is:

```text
InterviewOS -- one Runs API call --> Hermes orchestrator
                                      |
                                      +-- delegate_task --> specialist agents
                                      |
                                      +-- review and final synthesis
```

## Local development

Create a virtual environment and install the project:

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

Start the application:

```bash
.venv/bin/uvicorn backend.app.main:app --reload
```

Open <http://127.0.0.1:8000> and check the backend at
<http://127.0.0.1:8000/health>.

InterviewOS submits runs to a separately running Hermes API. Start Hermes on
port `8642`, then load the environment values before starting InterviewOS:

```bash
cp .env.example .env
set -a; source .env; set +a
```

The browser sends `company`, `position`, `jd`, and the UTF-8 `.tex` `resume` to
`POST /api/workflows`, then polls `GET /api/workflows/{workflow_id}`. InterviewOS
creates one top-level Hermes run. The orchestrator uses Hermes' `delegate_task`
tool to plan and execute specialist work, parallelizing independent tasks.
InterviewOS subscribes to `GET /v1/runs/{run_id}/events` to display real tool
and delegation lifecycle activity, falling back to status polling if the SSE
stream is unavailable. Hermes intentionally does not expose child-agent inner
progress through this Runs stream, so the UI does not invent per-child states.

Run tests:

```bash
.venv/bin/pytest
```

## Runtime boundary

InterviewOS owns the product UI, workflow state, validation, result diffing,
and Hermes integration. Hermes remains an independently running open-source
agent service and will be accessed through its Runs API; it is not bundled or
represented as original InterviewOS code.
