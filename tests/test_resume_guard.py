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

ITEM_RESUME = r"""\documentclass{article}
\begin{document}
\section*{Projects}
\begin{itemize}
  \item Built personal Python automation projects.
\end{itemize}
\end{document}
"""


def test_structured_edits_preserve_template_and_escape_latex() -> None:
    validation = apply_resume_edits(
        RESUME,
        (
            ResumeEdit(
                operation="replace_text",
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
                operation="replace_text",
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
                operation="replace_text",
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
                operation="replace_text",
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
                    "operation": "replace_text",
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


def test_more_than_twelve_edits_are_not_rejected_during_parsing() -> None:
    raw = json.dumps(
        {
            "jd_analysis": "analysis",
            "resume_summary": ["summary"],
            "resume_edits": [
                {
                    "operation": "replace_text",
                    "target": f"target-{index}",
                    "replacement": f"replacement-{index}",
                    "reason": "match JD",
                }
                for index in range(13)
            ],
            "interview_prep": "prep",
        }
    )

    assert len(parse_structured_result(raw).resume_edits) == 13


def test_multiline_item_content_is_allowed_and_escaped() -> None:
    validation = apply_resume_edits(
        ITEM_RESUME,
        (
            ResumeEdit(
                operation="replace_item",
                section="Projects",
                item_index=0,
                replacement="Built the workflow with Python & FastAPI.\n"
                "Added validation for 100% of generated patches.",
                reason="match JD",
            ),
        ),
    )

    assert validation.accepted is True
    assert "Python \\& FastAPI" in validation.latex
    assert "100\\%" in validation.latex
    assert validation.latex.count(r"\begin{itemize}") == 1
    assert validation.latex.count(r"\end{itemize}") == 1


def test_can_replace_and_insert_items_without_changing_environments() -> None:
    validation = apply_resume_edits(
        ITEM_RESUME,
        (
            ResumeEdit(
                operation="replace_item",
                section="Projects",
                item_index=0,
                replacement="Built a guarded resume workflow with Python & FastAPI.",
                reason="Tailor the first project bullet",
            ),
            ResumeEdit(
                operation="insert_item_after",
                section="Projects",
                item_index=0,
                replacement="Added deterministic LaTeX validation with 12 tests.",
                reason="Add relevant evidence",
            ),
        ),
    )

    assert validation.accepted is True
    assert validation.latex.count(r"\begin{itemize}") == ITEM_RESUME.count(
        r"\begin{itemize}"
    )
    assert validation.latex.count(r"\end{itemize}") == ITEM_RESUME.count(
        r"\end{itemize}"
    )
    assert validation.latex.count(r"\item ") == 2
    assert r"Python \& FastAPI" in validation.latex


def test_fallback_never_delivers_untrusted_agent_latex() -> None:
    untrusted = r"\renewcommand{\rmdefault}{broken}"
    delivery = safe_fallback_delivery(untrusted, RESUME, "Agent 未返回合法 JSON")

    assert RESUME in delivery
    assert untrusted not in delivery
    assert "已回退到原简历" in delivery
