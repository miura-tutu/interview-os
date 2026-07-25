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
    operation: str
    reason: str
    target: str = ""
    replacement: str = ""
    section: str = ""
    item_index: int | None = None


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
        operation = item.get("operation", "replace_text")
        if operation not in {
            "replace_text",
            "replace_item",
            "insert_item_after",
            "delete_item",
        }:
            raise ResumeGuardError(f"第 {index} 个简历修改 operation 不受支持")
        reason = _required_text(item, "reason")
        if operation == "replace_text":
            target = _required_text(item, "target")
            replacement = _required_text(item, "replacement")
            section = ""
            item_index = None
        else:
            target = ""
            replacement = (
                ""
                if operation == "delete_item"
                else _required_text(item, "replacement")
            )
            section = _required_text(item, "section")
            raw_item_index = item.get("item_index")
            if not isinstance(raw_item_index, int) or raw_item_index < 0:
                raise ResumeGuardError(
                    f"第 {index} 个简历修改 item_index 必须是非负整数"
                )
            item_index = raw_item_index
        edits.append(
            ResumeEdit(
                operation=operation,
                reason=reason,
                target=target,
                replacement=replacement,
                section=section,
                item_index=item_index,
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

    messages: list[str] = []
    candidate = original
    for index, edit in enumerate(edits, start=1):
        replacement_error = _replacement_error(edit.replacement)
        if replacement_error:
            messages.append(f"第 {index} 处{replacement_error}")
            break
        try:
            if edit.operation == "replace_text":
                candidate = _replace_text(candidate, edit)
            else:
                candidate = _edit_item(candidate, edit)
        except ResumeGuardError as exc:
            messages.append(f"第 {index} 处{exc}")
            break

    if messages:
        return ResumeValidation(original, False, tuple(messages))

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


def _replacement_error(replacement: str) -> str | None:
    if "\n" in replacement or "\r" in replacement:
        return " replacement 必须是单段纯文本"
    if _STRUCTURAL_COMMAND.search(replacement):
        return " replacement 不能包含 LaTeX 结构命令"
    if len(replacement) > 600:
        return " replacement 超过 600 字，可能破坏排版"
    return None


def _replace_text(source: str, edit: ResumeEdit) -> str:
    target = edit.target.strip()
    replacement = edit.replacement.strip()
    if len(target) < 4:
        raise ResumeGuardError("target 太短，无法安全定位")
    if _STRUCTURAL_COMMAND.search(target):
        raise ResumeGuardError("试图修改 LaTeX 结构命令")
    occurrences = [match.start() for match in re.finditer(re.escape(target), source)]
    if len(occurrences) != 1:
        raise ResumeGuardError(f"target 在当前简历中出现 {len(occurrences)} 次")
    start = occurrences[0]
    end = start + len(target)
    document_start = source.find(r"\begin{document}")
    document_end = source.rfind(r"\end{document}")
    if start < document_start or end > document_end:
        raise ResumeGuardError("修改位于受保护的模板区域")
    max_length = max(len(target) + 120, math.ceil(len(target) * 1.75))
    if len(replacement) > max_length:
        raise ResumeGuardError("新文案过长，可能破坏排版")
    return source[:start] + escape_latex(replacement) + source[end:]


def _edit_item(source: str, edit: ResumeEdit) -> str:
    if edit.item_index is None:
        raise ResumeGuardError("缺少 item_index")
    itemize_start, itemize_end = _itemize_bounds(source, edit.section)
    item_matches = list(
        re.finditer(r"(?m)^([ \t]*)\\item(?:[ \t]+)?", source[itemize_start:itemize_end])
    )
    if edit.operation == "insert_item_after":
        if edit.item_index >= len(item_matches):
            raise ResumeGuardError(
                f"章节“{edit.section}”只有 {len(item_matches)} 个 item"
            )
    elif edit.item_index >= len(item_matches):
        raise ResumeGuardError(
            f"章节“{edit.section}”只有 {len(item_matches)} 个 item"
        )

    match = item_matches[edit.item_index]
    start = itemize_start + match.start()
    next_start = (
        itemize_start + item_matches[edit.item_index + 1].start()
        if edit.item_index + 1 < len(item_matches)
        else itemize_end
    )
    indent = match.group(1)
    if edit.operation == "replace_item":
        replacement = f"{indent}\\item {escape_latex(edit.replacement.strip())}\n"
        return source[:start] + replacement + source[next_start:]
    if edit.operation == "delete_item":
        return source[:start] + source[next_start:]
    if edit.operation == "insert_item_after":
        addition = f"{indent}\\item {escape_latex(edit.replacement.strip())}\n"
        return source[:next_start] + addition + source[next_start:]
    raise ResumeGuardError("不支持的 item 操作")


def _itemize_bounds(source: str, section: str) -> tuple[int, int]:
    escaped = re.escape(section.strip())
    headers = list(
        re.finditer(
            rf"(?:\\logosection\{{[^{{}}]*\}}\{{{escaped}\}}|"
            rf"\\section\*?\{{{escaped}\}})",
            source,
        )
    )
    if len(headers) != 1:
        raise ResumeGuardError(f"章节“{section}”匹配到 {len(headers)} 次")
    section_start = headers[0].end()
    next_header = re.search(
        r"\\(?:logosection\{[^{}]*\}\{|section\*?\{)", source[section_start:]
    )
    section_end = (
        section_start + next_header.start()
        if next_header
        else source.rfind(r"\end{document}")
    )
    itemize = re.search(
        r"\\begin\{itemize\}(?:\[[^\]]*\])?", source[section_start:section_end]
    )
    if itemize is None:
        raise ResumeGuardError(f"章节“{section}”没有 itemize 列表")
    itemize_start = section_start + itemize.end()
    itemize_end_match = re.search(
        r"\\end\{itemize\}", source[itemize_start:section_end]
    )
    if itemize_end_match is None:
        raise ResumeGuardError(f"章节“{section}”的 itemize 未闭合")
    return itemize_start, itemize_start + itemize_end_match.start()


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
