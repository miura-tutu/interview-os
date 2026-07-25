import json

from backend.app.resume_guard import (
    ResumeEdit,
    apply_resume_edits,
    parse_structured_result,
    render_delivery,
    safe_fallback_delivery,
)


RESUME = r"""\documentclass{article}
\newcommand{\brand}{InterviewOS}
\begin{document}
\section*{Projects}
Built personal Python automation projects.

\section*{Skills}
Python and FastAPI
\end{document}
"""


def test_structured_edits_preserve_template_and_escape_latex() -> None:
    validation = apply_resume_edits(
        RESUME,
        (
            ResumeEdit(
                target="Built personal Python automation projects.",
                replacement="Built InterviewOS for R&D workflows with Python & FastAPI.",
                reason="Match the role",
            ),
        ),
    )

    assert validation.accepted is True
    assert r"\newcommand{\brand}{InterviewOS}" in validation.latex
    assert r"Python \& FastAPI" in validation.latex
    assert "Built personal Python automation projects." not in validation.latex


def test_edit_cannot_touch_preamble() -> None:
    validation = apply_resume_edits(
        RESUME,
        (
            ResumeEdit(
                target=r"\newcommand{\brand}{InterviewOS}",
                replacement="unsafe",
                reason="unsafe",
            ),
        ),
    )

    assert validation.accepted is False
    assert validation.latex == RESUME
    assert any("结构命令" in message for message in validation.messages)


def test_replacement_cannot_inject_latex_structure() -> None:
    validation = apply_resume_edits(
        RESUME,
        (
            ResumeEdit(
                target="Python and FastAPI",
                replacement=r"\renewcommand{\rmdefault}{broken}",
                reason="unsafe",
            ),
        ),
    )

    assert validation.accepted is False
    assert validation.latex == RESUME
    assert any("结构命令" in message for message in validation.messages)


def test_ambiguous_target_falls_back_to_original() -> None:
    duplicate = RESUME.replace(
        "Python and FastAPI", "Python and FastAPI\nPython and FastAPI"
    )

    validation = apply_resume_edits(
        duplicate,
        (
            ResumeEdit(
                target="Python and FastAPI",
                replacement="Python, FastAPI, and HTTPX",
                reason="Match the role",
            ),
        ),
    )

    assert validation.accepted is False
    assert validation.latex == duplicate
    assert any("出现 2 次" in message for message in validation.messages)


def test_parse_and_render_structured_result() -> None:
    raw = json.dumps(
        {
            "jd_analysis": "需要 **Python**。",
            "resume_summary": ["强化项目描述"],
            "resume_edits": [
                {
                    "target": "Python and FastAPI",
                    "replacement": "Python, FastAPI, and HTTPX",
                    "reason": "匹配岗位",
                }
            ],
            "interview_prep": "准备异步编程问题。",
        },
        ensure_ascii=False,
    )

    result = parse_structured_result(raw)
    validation = apply_resume_edits(RESUME, result.resume_edits)
    delivery = render_delivery(result, validation)

    assert delivery.startswith("# JD 分析")
    assert "# 简历定制" in delivery
    assert "## 自动验收：通过" in delivery
    assert "```latex" in delivery
    assert "# 面试准备" in delivery


def test_fallback_never_delivers_untrusted_agent_latex() -> None:
    untrusted = r"\renewcommand{\rmdefault}{broken}"
    delivery = safe_fallback_delivery(untrusted, RESUME, "Agent 未返回合法 JSON")

    assert RESUME in delivery
    assert untrusted not in delivery
    assert "已回退到原简历" in delivery
