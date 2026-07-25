from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any


class ResumeGuardError(ValueError):
    pass


@dataclass(frozen=True)
class ResumeEdit:
    target: str
    replacement: str
    reason: str


@dataclass(frozen=True)
class StructuredResult:
    jd_analysis: str
    resume_summary: tuple[str, ...]
    resume_edits: tuple[ResumeEdit, ...]
    interview_prep: str


@dataclass(frozen=True)
class ResumeValidation:
    latex: str
    accepted: bool
    messages: tuple[str, ...]


_FENCE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL | re.IGNORECASE)
_STRUCTURAL_COMMAND = re.compile(
    r"\\(?:begin|end|documentclass|usepackage|newcommand|renewcommand|"
    r"def|input|include|write|openout|catcode)\b",
    re.IGNORECASE,
)
_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def parse_structured_result(raw: str) -> StructuredResult:
    candidate = raw.strip()
    match = _FENCE.search(candidate)
    if match:
        candidate = match.group(1)
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise ResumeGuardError("Agent 未返回合法 JSON") from exc
    if not isinstance(data, dict):
        raise ResumeGuardError("Agent 结果必须是 JSON 对象")

    jd_analysis = _required_text(data, "jd_analysis")
    interview_prep = _required_text(data, "interview_prep")
    summary_data = data.get("resume_summary", [])
    if not isinstance(summary_data, list) or not all(
        isinstance(item, str) and item.strip() for item in summary_data
    ):
        raise ResumeGuardError("resume_summary 必须是非空字符串数组")

    edits_data = data.get("resume_edits", [])
    if not isinstance(edits_data, list):
        raise ResumeGuardError("resume_edits 必须是数组")
    if len(edits_data) > 12:
        raise ResumeGuardError("单次最多允许 12 处简历修改")

    edits: list[ResumeEdit] = []
    for index, item in enumerate(edits_data, start=1):
        if not isinstance(item, dict):
            raise ResumeGuardError(f"第 {index} 个简历修改不是对象")
        edits.append(
            ResumeEdit(
                target=_required_text(item, "target"),
                replacement=_required_text(item, "replacement"),
                reason=_required_text(item, "reason"),
            )
        )
    return StructuredResult(
        jd_analysis=jd_analysis,
        resume_summary=tuple(item.strip() for item in summary_data),
        resume_edits=tuple(edits),
        interview_prep=interview_prep,
    )


def apply_resume_edits(original: str, edits: tuple[ResumeEdit, ...]) -> ResumeValidation:
    document_start = original.find(r"\begin{document}")
    document_end = original.rfind(r"\end{document}")
    if document_start < 0 or document_end < document_start:
        return ResumeValidation(original, False, ("原简历缺少完整 document 环境",))

    replacements: list[tuple[int, int, str]] = []
    messages: list[str] = []
    for index, edit in enumerate(edits, start=1):
        target = edit.target.strip()
        replacement = edit.replacement.strip()
        if len(target) < 4:
            messages.append(f"第 {index} 处 target 太短，无法安全定位")
            continue
        if "\n" in replacement or "\r" in replacement:
            messages.append(f"第 {index} 处 replacement 必须是单段纯文本")
            continue
        if _STRUCTURAL_COMMAND.search(target) or _STRUCTURAL_COMMAND.search(replacement):
            messages.append(f"第 {index} 处试图修改 LaTeX 结构命令")
            continue
        occurrences = [match.start() for match in re.finditer(re.escape(target), original)]
        if len(occurrences) != 1:
            messages.append(f"第 {index} 处 target 在原简历中出现 {len(occurrences)} 次")
            continue
        start = occurrences[0]
        end = start + len(target)
        if start < document_start or end > document_end:
            messages.append(f"第 {index} 处修改位于受保护的模板区域")
            continue
        max_length = max(len(target) + 80, math.ceil(len(target) * 1.5))
        if len(replacement) > max_length:
            messages.append(f"第 {index} 处新文案过长，可能破坏排版")
            continue
        replacements.append((start, end, escape_latex(replacement)))

    if messages:
        return ResumeValidation(original, False, tuple(messages))

    ordered = sorted(replacements)
    for previous, current in zip(ordered, ordered[1:]):
        if previous[1] > current[0]:
            return ResumeValidation(original, False, ("简历修改目标彼此重叠",))

    candidate = original
    for start, end, replacement in reversed(ordered):
        candidate = candidate[:start] + replacement + candidate[end:]

    if candidate[:document_start] != original[:document_start]:
        return ResumeValidation(original, False, ("LaTeX 导言区发生变化",))
    if _environment_signature(candidate) != _environment_signature(original):
        return ResumeValidation(original, False, ("LaTeX 环境结构发生变化",))

    compile_messages = _compile_if_possible(original, candidate)
    if compile_messages:
        return ResumeValidation(original, False, compile_messages)
    accepted_message = (
        f"已通过结构保护并安全应用 {len(edits)} 处内容修改"
        if edits
        else "Agent 未请求修改简历，保留原始 LaTeX"
    )
    return ResumeValidation(candidate, True, (accepted_message,))


def render_delivery(result: StructuredResult, validation: ResumeValidation) -> str:
    summary = "\n".join(f"- {item}" for item in result.resume_summary)
    if not summary:
        summary = "- 未提供修改摘要"
    validation_lines = "\n".join(f"- {item}" for item in validation.messages)
    status = "通过" if validation.accepted else "未通过，已回退到原简历"
    return (
        "# JD 分析\n\n"
        f"{result.jd_analysis.strip()}\n\n"
        "# 简历定制\n\n"
        f"{summary}\n\n"
        f"## 自动验收：{status}\n\n"
        f"{validation_lines}\n\n"
        "```latex\n"
        f"{validation.latex.rstrip()}\n"
        "```\n\n"
        "# 面试准备\n\n"
        f"{result.interview_prep.strip()}"
    )


def safe_fallback_delivery(raw: str, original: str, reason: str) -> str:
    return (
        "# JD 分析\n\n"
        "Agent 的结构化结果未通过系统验收，未采用其中的简历修改。\n\n"
        "# 简历定制\n\n"
        "## 自动验收：未通过，已回退到原简历\n\n"
        f"- {reason}\n"
        "- 为避免破坏排版，下面保留用户上传的原始 LaTeX。\n\n"
        "```latex\n"
        f"{original.rstrip()}\n"
        "```\n\n"
        "# 面试准备\n\n"
        "本次结果格式异常，请重新运行任务。原始 Agent 输出已被安全拦截，"
        f"长度为 {len(raw)} 个字符。"
    )


def escape_latex(value: str) -> str:
    return "".join(_LATEX_ESCAPES.get(char, char) for char in value)


def _required_text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ResumeGuardError(f"{key} 必须是非空字符串")
    return value.strip()


def _environment_signature(source: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    begins = tuple(re.findall(r"\\begin\{([^{}]+)\}", source))
    ends = tuple(re.findall(r"\\end\{([^{}]+)\}", source))
    return begins, ends


def _compile_if_possible(original: str, candidate: str) -> tuple[str, ...]:
    compiler = shutil.which("xelatex")
    if compiler is None:
        return ()
    original_ok, _ = _compile(compiler, original)
    if not original_ok:
        return ()
    candidate_ok, log = _compile(compiler, candidate)
    if not candidate_ok:
        return ("候选简历未通过 XeLaTeX 编译", _brief_compile_error(log))
    if "Overfull \\hbox" in log or "Overfull \\vbox" in log:
        return ("候选简历出现内容溢出（Overfull box）",)
    return ()


def _compile(compiler: str, source: str) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(prefix="interviewos-latex-") as directory:
        tex_path = Path(directory) / "resume.tex"
        tex_path.write_text(source, encoding="utf-8")
        completed = subprocess.run(
            [
                compiler,
                "-interaction=nonstopmode",
                "-halt-on-error",
                "-no-shell-escape",
                tex_path.name,
            ],
            cwd=directory,
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        log_path = Path(directory) / "resume.log"
        log = (
            log_path.read_text(encoding="utf-8", errors="replace")
            if log_path.exists()
            else completed.stdout + completed.stderr
        )
        return completed.returncode == 0, log


def _brief_compile_error(log: str) -> str:
    for line in log.splitlines():
        if line.startswith("!"):
            return line[:240]
    return "编译器未提供简短错误信息"
