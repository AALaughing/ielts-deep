"""Markdown export for local Speaking sessions, without app credentials/settings."""
from __future__ import annotations

from typing import Any


def _quoted(text: Any) -> str:
    value = text if isinstance(text, str) else ""
    if not value.strip():
        return "> （空）"
    return "\n".join("> " + line for line in value.replace("\r", "").split("\n"))


def session_markdown(session: dict[str, Any]) -> str:
    mode = "整场模考" if session.get("mode") == "mock" else "单题练习"
    state = session.get("status", "unknown")
    report = session.get("report") or {}
    report_body = report.get("report") if isinstance(report, dict) else None
    report_snapshot = report.get("inputSnapshot") if isinstance(report, dict) else {}
    report_snapshot = report_snapshot if isinstance(report_snapshot, dict) else {}
    report_sources = {
        item.get("answerId"): item.get("answerTextSourceLabel") or item.get("answerTextSource")
        for item in report_snapshot.get("answerSources", [])
        if isinstance(item, dict) and item.get("answerId")
    }
    top_level_source = report_snapshot.get("answerTextSourceLabel") or report_snapshot.get("answerTextSource")
    if report_snapshot.get("answerId") and top_level_source:
        report_sources[report_snapshot["answerId"]] = top_level_source
    lines = [
        f"# IELTS Speaking · {mode}",
        "",
        f"- 会话：`{session.get('id', '')}`",
        f"- 状态：{state}",
        f"- 套题：{session.get('plan', {}).get('setTitle') or '—'}",
        f"- 开始：{session.get('started_at') or '—'}",
        f"- 结束：{session.get('finished_at') or '—'}",
        "",
        "> 本文件仅包含本地题目快照、回答、转写、准备笔记和已保存反馈；不会导出 Codex 登录信息、密钥或模型配置。",
        "",
        "## 回答记录",
        "",
    ]
    for answer in session.get("answers", []):
        question = answer.get("questionSnapshot") or {}
        part = question.get("part", "?")
        lines.extend([
            f"### 第 {int(answer.get('ordinal', 0)) + 1} 个回答 · Part {part}",
            "",
            f"**话题：** {question.get('topicTitle') or '—'}",
            "",
            "**题目：**",
            _quoted(question.get("prompt", "")),
            "",
        ])
        if report_sources.get(answer.get("id")):
            lines.extend([f"**反馈采用：** {report_sources[answer['id']]}", ""])
        if answer.get("prepNotes"):
            lines.extend(["**Part 2 准备笔记：**", _quoted(answer["prepNotes"]), ""])
        if answer.get("submittedText"):
            lines.extend(["**提交原稿：**", _quoted(answer["submittedText"]), ""])
        if answer.get("transcriptRaw") is not None:
            lines.extend(["**ASR 原始转写：**", _quoted(answer["transcriptRaw"]), ""])
        if answer.get("transcriptCorrected") is not None:
            lines.extend(["**ASR 人工校对稿：**", _quoted(answer["transcriptCorrected"]), ""])
        if answer.get("draftText") and not answer.get("submittedText"):
            lines.extend(["**文字草稿：**", _quoted(answer["draftText"]), ""])
        if answer.get("durationMs") is not None:
            lines.append(f"**录音时长：** {max(0, int(answer['durationMs'])) / 1000:.1f} 秒")
        if answer.get("audioUrl"):
            lines.append(f"**本地录音：** [播放]({answer['audioUrl']})")
        else:
            lines.append("**本地录音：** 无")
        lines.append("")

    if isinstance(report_body, dict):
        lines.extend(["## 已保存反馈", ""])
        if report_body.get("summary"):
            lines.extend(["### 总结", "", _quoted(report_body["summary"]), ""])
        for item in report_body.get("parts", []) if isinstance(report_body.get("parts"), list) else []:
            lines.extend([f"### Part {item.get('part', '?')}", "", _quoted(item.get("summary", "")), ""])
        if report_body.get("strengths"):
            lines.append("### 已有优势")
            lines.extend(f"- {item}" for item in report_body["strengths"] if isinstance(item, str))
            lines.append("")
        priorities = report_body.get("priorities") or []
        if priorities:
            lines.extend(["### 优先改进", ""])
            for item in priorities:
                if not isinstance(item, dict):
                    continue
                ordinal = item.get("answerOrdinal")
                lines.extend([
                    f"#### 回答序号：{ordinal if ordinal is not None else '单题'} · {item.get('issue', '建议')}",
                    "",
                    "原文：",
                    _quoted(item.get("quote", "")),
                    "",
                    f"说明：{item.get('explanation', '')}",
                    "",
                    f"建议：{item.get('suggestion', '')}",
                    "",
                ])
        if report_body.get("simpleRewrite"):
            lines.extend(["### 更简单自然的表达", "", _quoted(report_body["simpleRewrite"]), ""])
        if report_body.get("band7Upgrade"):
            lines.extend(["### 向目标 7 分靠近", "", _quoted(report_body["band7Upgrade"]), ""])
        if report_body.get("practicePlan"):
            lines.append("### 下一步练习")
            lines.extend(f"- {item}" for item in report_body["practicePlan"] if isinstance(item, str))
            lines.append("")
        if report_body.get("retryTask"):
            lines.extend(["### 单题重练建议", "", _quoted(report_body["retryTask"]), ""])
        lines.extend([
            "反馈不是正式雅思成绩，也不评价发音。",
            "",
        ])
    else:
        lines.extend(["## 已保存反馈", "", "尚未生成反馈。", ""])
    messages = session.get("messages") or []
    if isinstance(messages, list) and messages:
        lines.extend(["## 教练追问对话", ""])
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            speaker = "教练" if msg.get("role") == "assistant" else "你"
            lines.extend([f"**{speaker}：**", _quoted(msg.get("text", "")), ""])
    return "\n".join(lines).rstrip() + "\n"
