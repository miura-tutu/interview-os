from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.workflows import stabilize_latex_output, workflow_service


def test_health() -> None:
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "interview-os"}


def test_index_serves_product_shell() -> None:
    response = TestClient(app).get("/")

    assert response.status_code == 200
    assert "InterviewOS" in response.text
    assert "自治编排 Agent" in response.text


def test_workflow_rejects_non_tex_resume() -> None:
    response = TestClient(app).post(
        "/api/workflows",
        data={"company": "Acme", "position": "Engineer", "jd": "Build agents"},
        files={"resume": ("resume.pdf", b"not a tex file", "application/pdf")},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "简历必须是 .tex 文件"


def test_workflow_runs_one_autonomous_orchestrator(monkeypatch) -> None:
    calls: list[dict[str, str]] = []

    async def fake_run(
        self, *, input_text: str, instructions: str, session_id: str, on_event=None
    ) -> str:
        calls.append({
            "input_text": input_text,
            "instructions": instructions,
            "session_id": session_id,
        })
        on_event({"event": "tool.started", "tool": "delegate_task", "preview": "batch"})
        on_event({"event": "tool.completed", "tool": "delegate_task", "duration": 1.2})
        return "# JD 分析\n结果\n# 简历定制\n结果\n# 面试准备\n结果"

    monkeypatch.setattr("backend.app.workflows.HermesClient.run", fake_run)
    response = TestClient(app).post(
        "/api/workflows",
        data={
            "company": "Acme",
            "position": "Engineer",
            "jd": "Build agents",
            "related_work": "负责过 Agent 评测平台，覆盖 100 个测试场景",
        },
        files={"resume": ("resume.tex", b"\\documentclass{article}", "text/plain")},
    )
    assert response.status_code == 202
    workflow = workflow_service.get(response.json()["id"])
    assert workflow is not None
    assert workflow.status == "completed"
    assert list(workflow.agents) == ["orchestrator"]
    assert workflow.agents["orchestrator"].status == "completed"
    assert workflow.agents["orchestrator"].output.startswith("# JD 分析")
    assert len(calls) == 1
    assert calls[0]["session_id"].endswith("-orchestrator")
    assert "delegate_task" in calls[0]["instructions"]
    assert "至少两个" in calls[0]["instructions"]
    assert "仅允许修改" in calls[0]["instructions"]
    assert "不得修改导言区、宏定义、命令名、LaTeX 控制字符" in calls[0]["instructions"]
    assert "原有 LaTeX 命令必须逐字保留" in calls[0]["instructions"]
    assert "XeLaTeX compile" in calls[0]["instructions"]
    assert "负责过 Agent 评测平台" in calls[0]["input_text"]
    assert [event["event"] for event in workflow.agents["orchestrator"].events] == [
        "tool.started",
        "tool.completed",
    ]


def test_unknown_workflow_is_404() -> None:
    response = TestClient(app).get("/api/workflows/missing")
    assert response.status_code == 404


def test_stabilize_latex_preserves_preamble_and_repairs_template_commands() -> None:
    original = r"""\documentclass{article}
\newcommand{\name}[1]{\textbf{#1}}
\newcommand{\logosection}[2]{\section{#2}}
\begin{document}
\name{Original}
\logosection{icon}{Experience}
\begin{itemize}
\item Original item
\end{itemize}
\end{document}
"""
    agent_output = r"""# JD 分析

分析结果

# 简历定制

```latex
\documentclass{book}
renewcommand{\familydefault}{\sfdefault}
\begin{document}
name{Candidate}
logosection{icon}{Experience}
\begin{itemize}
\item Modified item
\end{itemize}
\end{document}
```

# 面试准备

准备内容
"""

    result = stabilize_latex_output(agent_output, original)

    assert r"\documentclass{article}" in result
    assert r"\documentclass{book}" not in result
    assert r"\newcommand{\name}[1]{\textbf{#1}}" in result
    assert r"\name{Candidate}" in result
    assert r"\logosection{icon}{Experience}" in result
    assert r"\item Modified item" in result
    assert "Original item" not in result
