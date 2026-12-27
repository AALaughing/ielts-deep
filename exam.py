"""Exam state machine, clock, drafts, submission and reporting."""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from db import dumps, iso, loads, log_event, parse_ts, utcnow, write_tx
from modules.exam.snapshots import (
    has_snapshot_table,
    item_dedup_signature,
    load_attempt_snapshot,
    merge_compatible_review,
    resolve_compatible_review_entry,
    save_attempt_snapshot,
)
from modules.history.statistics import build_score_summary
from papers import get_paper_version, paper_summary, public_paper
from scoring import SCORER_VERSION, all_items, item_section, score_section, section_items, word_count

SECTIONS = ("listening", "reading", "writing")
STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_PAUSED = "paused"
STATUS_INTERRUPTED = "interrupted"
STATUS_COMPLETED = "completed"
UNFINISHED = (STATUS_PENDING, STATUS_RUNNING, STATUS_PAUSED, STATUS_INTERRUPTED)
GAP_LIMIT_MS = 10_000


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _as_int(value: Any, name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(f"{name} 必须是整数") from None


def _as_float(value: Any, name: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ApiError(f"{name} 必须是数字") from None


def _utf16_offset(text: str, index: int) -> int:
    """Translate a Python character index to the UTF-16 offsets used by JS."""
    return len(text[:index].encode("utf-16-le", errors="surrogatepass")) // 2


def _utf16_index(text: str, offset: int) -> int:
    """Translate a JS UTF-16 offset to a Python index, rejecting split pairs."""
    if offset < 0:
        raise ApiError("高亮范围非法")
    units = 0
    for index, char in enumerate(text):
        if units == offset:
            return index
        units += 2 if ord(char) > 0xFFFF else 1
        if units > offset:
            raise ApiError("高亮范围不能拆分一个字符")
    if units == offset:
        return len(text)
    raise ApiError("高亮范围超出原文")


ANNOTATION_COLOR_ALIASES = {
    "yellow": "yellow",
    "orange": "yellow",
    "red": "yellow",
    "blue": "blue",
    "green": "blue",
    "cyan": "blue",
    "pink": "pink",
    "none": "none",
}
VALID_ANNOTATION_COLORS = frozenset(ANNOTATION_COLOR_ALIASES)
ANNOTATION_COLOR_GROUPS = {
    "yellow": ("yellow", "orange", "red"),
    "blue": ("blue", "green", "cyan"),
    "pink": ("pink",),
    "none": ("none",),
}


def normalize_annotation_color(color: Any, default: str = "yellow") -> str:
    value = str(color or default)
    if value not in ANNOTATION_COLOR_ALIASES:
        raise ApiError("高亮颜色非法")
    return ANNOTATION_COLOR_ALIASES[value]


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _casefold_range(text: str, target: str, *, whole_word: bool = False) -> tuple[int, int] | None:
    """Find a case-insensitive match and return its Python character range."""
    needle = target.casefold()
    if not needle:
        return None
    folded_parts: list[str] = []
    source_indexes: list[int] = []
    for index, char in enumerate(text):
        folded = char.casefold()
        folded_parts.append(folded)
        source_indexes.extend([index] * len(folded))
    haystack = "".join(folded_parts)
    pos = 0
    while True:
        start = haystack.find(needle, pos)
        if start < 0:
            return None
        end = start + len(needle)
        if end > len(source_indexes):
            return None
        src_start = source_indexes[start]
        src_end = source_indexes[end - 1] + 1
        if not whole_word:
            return src_start, src_end
        left_ok = src_start == 0 or not _is_word_char(text[src_start - 1])
        right_ok = src_end >= len(text) or not _is_word_char(text[src_end])
        if left_ok and right_ok:
            return src_start, src_end
        pos = start + 1


# ---------------------------------------------------------------- lookups


def attempt_row(conn, attempt_id: int):
    row = conn.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
    if not row:
        raise ApiError("考试记录不存在", 404)
    return row


def paper_for_attempt(conn, attempt: Any):
    row, live_paper = get_paper_version(conn, attempt["paper_version_id"])
    if not row or not live_paper:
        raise ApiError("试卷版本不存在", 404)
    snap_paper, snap_scorer = load_attempt_snapshot(conn, attempt["id"])
    if snap_paper is not None:
        paper = merge_compatible_review(snap_paper, live_paper)
        paper["_has_snapshot"] = True
        paper["_snapshot_scorer_version"] = snap_scorer
    else:
        paper = live_paper
        paper["_has_snapshot"] = False
        paper["_snapshot_scorer_version"] = None
    paper["_asset_root"] = row["asset_root"]
    return row, paper


def attempt_sections(attempt: Any) -> list[str]:
    return [s for s in loads(attempt["sections_json"], []) if s in SECTIONS]


def attempt_selection(attempt: Any) -> dict[str, list[str]]:
    selection = loads(attempt["selection_json"], {}) or {}
    return {
        "partIds": list(selection.get("partIds") or []),
        "passageIds": list(selection.get("passageIds") or []),
        "taskIds": list(selection.get("taskIds") or []),
        "itemIds": list(selection.get("itemIds") or []),
    }


def effective_selection(paper: dict[str, Any], attempt: Any) -> dict[str, list[str]]:
    """Resolve part/passage scope into concrete item ids for rendering + scoring."""
    selection = attempt_selection(attempt)
    ids = set(selection["itemIds"])
    if not ids:
        for part in paper.get("listening", {}).get("parts", []):
            if part.get("id") in selection["partIds"]:
                for group in paper.get("groups", []):
                    if group.get("id") in part.get("groupIds", []):
                        ids.update(item["id"] for item in group.get("items", []))
        for passage in paper.get("reading", {}).get("passages", []):
            if passage.get("id") in selection["passageIds"]:
                for group in paper.get("groups", []):
                    if group.get("id") in passage.get("groupIds", []):
                        ids.update(item["id"] for item in group.get("items", []))
    if ids:
        order = [item["id"] for _group, item in section_items(paper, "listening") + section_items(paper, "reading") if item["id"] in ids]
        selection["itemIds"] = order
    return selection


def timeline_for_selection(paper: dict[str, Any], mode: str, selection: dict[str, Any]) -> list[dict[str, Any]]:
    timeline = list(paper.get("listening", {}).get("timeline", []))
    if mode != "practice" or not selection.get("partIds"):
        return timeline
    parts = paper.get("listening", {}).get("parts", [])
    audio_segments = [segment for segment in timeline if segment.get("kind") == "audio"]
    chosen = []
    for index, part in enumerate(parts):
        if part.get("id") in selection["partIds"] and index < len(audio_segments):
            chosen.append(audio_segments[index])
    if not chosen:
        return timeline
    checks = [segment for segment in timeline if segment.get("kind") == "silence"]
    return chosen + checks


def effective_timeline(paper: dict[str, Any], attempt: Any) -> list[dict[str, Any]]:
    return timeline_for_selection(paper, attempt["mode"], attempt_selection(attempt))


def section_run(conn, attempt_id: int, section: str):
    return conn.execute(
        "SELECT * FROM section_runs WHERE attempt_id=? AND section=?", (attempt_id, section)
    ).fetchone()


def _timeline(paper: dict[str, Any]) -> list[dict[str, Any]]:
    return list(paper.get("listening", {}).get("timeline", []))


def _duration_for(
    paper: dict[str, Any],
    section: str,
    mode: str,
    selection: dict[str, Any],
    override: int | None,
    timeline: list[dict[str, Any]] | None = None,
) -> int | None:
    if override:
        return int(override)
    if section == "listening":
        return sum(int(s.get("durationMs", 0)) for s in (timeline or _timeline(paper))) or None
    if section == "reading":
        passages = paper.get("reading", {}).get("passages", [])
        if mode == "practice" and len(selection.get("passageIds") or []) == 1:
            return 20 * 60 * 1000
        return int(paper.get("reading", {}).get("durationMs") or 3600000)
    if section == "writing":
        tasks = paper.get("writing", {}).get("tasks", [])
        if mode == "practice" and len(selection.get("taskIds") or []) == 1:
            task = next((t for t in tasks if t.get("id") == selection["taskIds"][0]), None)
            return (40 if task and int(task.get("minWords", 0)) >= 250 else 20) * 60 * 1000
        return int(paper.get("writing", {}).get("durationMs") or 3600000)
    return None


def _remaining(run: Any, elapsed: int, timed: bool) -> int | None:
    if not timed:
        return None
    duration = run["duration_ms"]
    if duration is None:
        return None
    return max(0, int(duration) - int(elapsed))


def _settle(run: Any, now: datetime) -> tuple[int, bool]:
    elapsed = int(run["elapsed_ms"] or 0)
    checkpoint = parse_ts(run["checkpoint_at"])
    if checkpoint is None:
        return elapsed, False
    gap = max(0.0, (now - checkpoint).total_seconds() * 1000.0)
    if gap > GAP_LIMIT_MS:
        return elapsed, True
    elapsed += int(gap)
    duration = run["duration_ms"]
    if duration is not None:
        elapsed = min(elapsed, int(duration))
    return elapsed, False


def _set_clock(conn, attempt_id: int, section: str, elapsed: int, checkpoint: datetime | None, state: str | None = None, **extra) -> None:
    fields = ["elapsed_ms=?", "checkpoint_at=?"]
    params: list[Any] = [int(elapsed), iso(checkpoint) if checkpoint else None]
    if state:
        fields.append("state=?")
        params.append(state)
    for key, value in extra.items():
        fields.append(f"{key}=?")
        params.append(value)
    params.extend([attempt_id, section])
    conn.execute(f"UPDATE section_runs SET {', '.join(fields)} WHERE attempt_id=? AND section=?", params)


# ---------------------------------------------------------------- answers


def _answers(conn, attempt_id: int) -> dict[str, Any]:
    return {r["item_id"]: loads(r["value_json"], {}) for r in conn.execute(
        "SELECT item_id,value_json FROM answers WHERE attempt_id=?", (attempt_id,)
    )}


def _essays(conn, attempt_id: int) -> dict[str, Any]:
    return {r["task_id"]: {"text": r["text"], "wordCount": r["word_count"]} for r in conn.execute(
        "SELECT task_id,text,word_count FROM essays WHERE attempt_id=?", (attempt_id,)
    )}


def _marks(conn, attempt_id: int) -> dict[str, bool]:
    return {r["item_id"]: bool(r["flagged"]) for r in conn.execute(
        "SELECT item_id,flagged FROM marks WHERE attempt_id=?", (attempt_id,)
    )}


def _views(conn, attempt_id: int) -> dict[str, Any]:
    return {
        r["part_id"]: {"leftScroll": r["left_scroll"], "rightScroll": r["right_scroll"], "focusedItem": r["focused_item"]}
        for r in conn.execute("SELECT * FROM view_positions WHERE attempt_id=?", (attempt_id,))
    }


def _review_positions(conn, attempt_id: int) -> dict[str, Any]:
    return {
        r["section"]: {
            "attemptId": r["attempt_id"],
            "section": r["section"],
            "partIndex": int(r["part_index"] or 0),
            "anchorType": r["anchor_type"] or "part",
            "anchorId": r["anchor_id"] or "",
            "qNum": r["q_num"],
            "label": r["label"] or "",
            "scrollY": float(r["scroll_y"] or 0),
            "updatedAt": r["updated_at"],
        }
        for r in conn.execute("SELECT * FROM review_positions WHERE attempt_id=?", (attempt_id,))
    }


def _part_timings(conn, attempt_id: int) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for r in conn.execute(
        "SELECT section, part_index, elapsed_seconds FROM part_timings WHERE attempt_id=?",
        (attempt_id,),
    ):
        sec_map = out.setdefault(r["section"], {})
        sec_map[str(r["part_index"])] = round(float(r["elapsed_seconds"] or 0), 2)
    return out


def _save_part_timings(conn, attempt_id: int, section: str, timings_payload: Any) -> None:
    if section not in SECTIONS or not isinstance(timings_payload, dict):
        return
    now_iso = iso()
    for raw_idx, raw_sec in timings_payload.items():
        try:
            part_index = int(raw_idx)
            elapsed_seconds = float(raw_sec)
        except (TypeError, ValueError):
            continue
        if part_index < 0 or not math.isfinite(elapsed_seconds) or elapsed_seconds < 0:
            continue
        elapsed_seconds = min(round(elapsed_seconds, 2), 86400.0)
        conn.execute(
            "INSERT INTO part_timings(attempt_id, section, part_index, elapsed_seconds, updated_at) "
            "VALUES(?,?,?,?,?) "
            "ON CONFLICT(attempt_id, section, part_index) DO UPDATE SET "
            "elapsed_seconds=MAX(part_timings.elapsed_seconds, excluded.elapsed_seconds), "
            "updated_at=excluded.updated_at",
            (attempt_id, section, part_index, elapsed_seconds, now_iso),
        )


_WORD_JOINERS = {"'", "’", "-", "_"}


def _is_word_char(ch: str) -> bool:
    return bool(ch) and (ch.isalnum() or ch in _WORD_JOINERS)


def expand_to_word_bounds(text: str, start_index: int, end_index: int) -> tuple[int, int]:
    start = max(0, min(len(text), int(start_index)))
    end = max(start, min(len(text), int(end_index)))
    if start > 0 and start < len(text) and _is_word_char(text[start]) and _is_word_char(text[start - 1]):
        while start > 0 and _is_word_char(text[start - 1]):
            start -= 1
    if 0 < end < len(text) and _is_word_char(text[end - 1]) and _is_word_char(text[end]):
        while end < len(text) and _is_word_char(text[end]):
            end += 1
    return start, end


def repair_truncated_annotations(conn, attempt_id: int | None = None) -> int:
    if attempt_id is None:
        rows = conn.execute("SELECT id, attempt_id, block_id, start_offset, end_offset, quote FROM annotations").fetchall()
    else:
        rows = conn.execute(
            "SELECT id, attempt_id, block_id, start_offset, end_offset, quote FROM annotations WHERE attempt_id=?",
            (attempt_id,),
        ).fetchall()
    if not rows:
        return 0
    papers_by_attempt: dict[int, dict[str, str]] = {}
    updates: list[tuple[int, int, str, int]] = []
    for row in rows:
        aid = int(row["attempt_id"])
        if aid not in papers_by_attempt:
            try:
                attempt = attempt_row(conn, aid)
                _, paper = paper_for_attempt(conn, attempt)
                papers_by_attempt[aid] = _block_texts(paper)
            except Exception:
                papers_by_attempt[aid] = {}
        text = papers_by_attempt[aid].get(row["block_id"])
        if not text:
            continue
        try:
            start_index = _utf16_index(text, int(row["start_offset"]))
            end_index = _utf16_index(text, int(row["end_offset"]))
        except ApiError:
            continue
        new_start, new_end = expand_to_word_bounds(text, start_index, end_index)
        if (new_start, new_end) == (start_index, end_index):
            continue
        updates.append((
            _utf16_offset(text, new_start),
            _utf16_offset(text, new_end),
            text[new_start:new_end],
            int(row["id"]),
        ))
    if not updates:
        return 0
    with write_tx(conn):
        conn.executemany(
            "UPDATE annotations SET start_offset=?, end_offset=?, quote=? WHERE id=?",
            updates,
        )
    return len(updates)


def _annotations(conn, attempt_id: int) -> list[dict[str, Any]]:
    repair_truncated_annotations(conn, attempt_id)
    return [
        {
            "id": r["id"],
            "blockId": r["block_id"],
            "startOffset": r["start_offset"],
            "endOffset": r["end_offset"],
            "quote": r["quote"],
            "note": r["note"],
            "color": ANNOTATION_COLOR_ALIASES.get(r["color"], "yellow"),
        }
        for r in conn.execute("SELECT * FROM annotations WHERE attempt_id=? ORDER BY id", (attempt_id,))
    ]


def _validate_answer(item: dict[str, Any], value: Any) -> dict[str, Any]:
    kind = item.get("input")
    if not isinstance(value, dict):
        raise ApiError(f"答案格式错误：{item['id']}")
    if kind == "text":
        if value.get("kind") != "text" or not isinstance(value.get("value", ""), str):
            raise ApiError(f"答案格式错误：{item['id']}")
        text = value.get("value", "")
        if len(text) > 20000:
            raise ApiError("答案过长")
        return {"kind": "text", "value": text}
    if kind == "single":
        if value.get("kind") != "single":
            raise ApiError(f"答案格式错误：{item['id']}")
        option_id = value.get("optionId")
        valid = {o["id"] for o in item.get("options", [])}
        if option_id not in valid and option_id is not None:
            raise ApiError(f"选项不存在：{option_id}")
        return {"kind": "single", "optionId": option_id}
    if kind == "multi":
        if value.get("kind") != "multi" or not isinstance(value.get("optionIds", []), list):
            raise ApiError(f"答案格式错误：{item['id']}")
        ids = [str(x) for x in value.get("optionIds", [])]
        if len(ids) != len(set(ids)):
            raise ApiError("多选答案不能重复")
        valid = {o["id"] for o in item.get("options", [])}
        if any(x not in valid for x in ids):
            raise ApiError("多选选项不存在")
        if len(ids) > int(item.get("maxSelections", len(ids))):
            raise ApiError("多选数量超过上限")
        return {"kind": "multi", "optionIds": ids}
    raise ApiError(f"未知题型：{kind}")


def _merge_draft(conn, attempt: Any, paper: dict[str, Any], payload: dict[str, Any]) -> int:
    section = attempt["current_section"]
    if section not in SECTIONS:
        raise ApiError("考试已结束")
    run = section_run(conn, attempt["id"], section)
    if run and run["state"] == "submitted":
        raise ApiError("本模块已提交，不能修改", 409)
    items = all_items(paper)
    selected_items = set(effective_selection(paper, attempt)["itemIds"])
    answers = payload.get("answers") or {}
    essays = payload.get("essays") or {}
    marks = payload.get("marks") or {}
    if not isinstance(answers, dict) or not isinstance(essays, dict) or not isinstance(marks, dict):
        raise ApiError("草稿格式错误")
    changed = False
    now = iso()
    for item_id, value in answers.items():
        item = items.get(item_id)
        if not item:
            raise ApiError(f"题目不存在：{item_id}")
        if item_section(paper, item_id) != section:
            raise ApiError("不能修改其他模块的答案")
        if selected_items and item_id not in selected_items:
            raise ApiError("该题目不在本场练习范围内")
        normalized = _validate_answer(item, value)
        conn.execute(
            "INSERT INTO answers(attempt_id,item_id,value_json,updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(attempt_id,item_id) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
            (attempt["id"], item_id, dumps(normalized), now),
        )
        changed = True
    for task_id, value in essays.items():
        if section != "writing":
            raise ApiError("当前不是写作模块")
        task = next((t for t in paper.get("writing", {}).get("tasks", []) if t.get("id") == task_id), None)
        if not task:
            raise ApiError(f"写作任务不存在：{task_id}")
        selected_tasks = set(attempt_selection(attempt)["taskIds"])
        if selected_tasks and task_id not in selected_tasks:
            raise ApiError("该写作任务不在本场练习范围内")
        text = value.get("text", "") if isinstance(value, dict) else str(value)
        if not isinstance(text, str) or len(text) > 50000:
            raise ApiError("作文内容非法")
        conn.execute(
            "INSERT INTO essays(attempt_id,task_id,text,word_count,updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(attempt_id,task_id) DO UPDATE SET text=excluded.text, word_count=excluded.word_count, updated_at=excluded.updated_at",
            (attempt["id"], task_id, text, word_count(text), now),
        )
        changed = True
    for item_id, flagged in marks.items():
        if item_id not in items:
            raise ApiError(f"题目不存在：{item_id}")
        if item_section(paper, item_id) != section:
            raise ApiError("不能标记其他模块的题目")
        if selected_items and item_id not in selected_items:
            raise ApiError("该题目不在本场练习范围内")
        conn.execute(
            "INSERT INTO marks(attempt_id,item_id,flagged) VALUES(?,?,?) "
            "ON CONFLICT(attempt_id,item_id) DO UPDATE SET flagged=excluded.flagged",
            (attempt["id"], item_id, 1 if flagged else 0),
        )
        changed = True
    if changed:
        conn.execute("UPDATE attempts SET revision=revision+1 WHERE id=?", (attempt["id"],))
    row = conn.execute("SELECT revision FROM attempts WHERE id=?", (attempt["id"],)).fetchone()
    return int(row["revision"])


# ---------------------------------------------------------------- snapshot


def snapshot(conn, attempt_id: int) -> dict[str, Any]:
    attempt = attempt_row(conn, attempt_id)
    row, paper = paper_for_attempt(conn, attempt)
    sections = attempt_sections(attempt)
    current = attempt["current_section"]
    run = section_run(conn, attempt_id, current) if current else None
    now = utcnow()
    elapsed = int(run["elapsed_ms"]) if run else 0
    gap_interrupted = False
    if run and attempt["status"] == STATUS_RUNNING:
        elapsed, gap_interrupted = _settle(run, now)
    remaining = _remaining(run, elapsed, bool(attempt["timed"])) if run else None
    return {
        "attemptId": attempt["id"],
        "versionId": attempt["paper_version_id"],
        "mode": attempt["mode"],
        "status": attempt["status"],
        "sections": sections,
        "selection": effective_selection(paper, attempt),
        "timed": bool(attempt["timed"]),
        "durationOverrideMs": attempt["duration_override_ms"],
        "currentSection": current,
        "sectionState": run["state"] if run else None,
        "elapsedMs": elapsed,
        "remainingMs": remaining,
        "durationMs": run["duration_ms"] if run else None,
        "segmentId": run["segment_id"] if run else None,
        "mediaPositionMs": run["media_position_ms"] if run else 0,
        "resumeState": run["resume_state"] if run else None,
        "revision": attempt["revision"],
        "interrupted": bool(attempt["interrupted"]),
        "gapInterrupted": gap_interrupted,
        "createdAt": attempt["created_at"],
        "finishedAt": attempt["finished_at"],
        "serverNow": iso(now),
        "paper": public_paper(paper),
        "activeTimeline": effective_timeline(paper, attempt) if current == "listening" else [],
        "paperSummary": paper_summary(paper),
        "answers": _answers(conn, attempt_id),
        "essays": _essays(conn, attempt_id),
        "marks": _marks(conn, attempt_id),
        "views": _views(conn, attempt_id),
        "annotations": _annotations(conn, attempt_id),
        "partTimings": _part_timings(conn, attempt_id),
        "hasKeys": False,
    }


# ---------------------------------------------------------------- create/start/clock


def _validate_selection(paper: dict[str, Any], mode: str, sections: list[str], selection: dict[str, Any]) -> None:
    part_ids = {part["id"] for part in paper.get("listening", {}).get("parts", [])}
    passage_ids = {passage["id"] for passage in paper.get("reading", {}).get("passages", [])}
    task_ids = {task["id"] for task in paper.get("writing", {}).get("tasks", [])}
    item_ids = set(all_items(paper))
    if selection.get("partIds") and "listening" not in sections:
        raise ApiError("听力 Part 不属于本场模块")
    if selection.get("passageIds") and "reading" not in sections:
        raise ApiError("阅读文章不属于本场模块")
    if selection.get("taskIds") and "writing" not in sections:
        raise ApiError("写作任务不属于本场模块")
    for part_id in selection.get("partIds", []):
        if part_id not in part_ids:
            raise ApiError(f"听力 Part 不存在：{part_id}")
    for passage_id in selection.get("passageIds", []):
        if passage_id not in passage_ids:
            raise ApiError(f"阅读文章不存在：{passage_id}")
    for task_id in selection.get("taskIds", []):
        if task_id not in task_ids:
            raise ApiError(f"写作任务不存在：{task_id}")
    for item_id in selection.get("itemIds", []):
        if item_id not in item_ids:
            raise ApiError(f"题目不存在：{item_id}")
        if item_section(paper, item_id) not in sections:
            raise ApiError(f"题目不属于本场模块：{item_id}")
    if selection.get("itemIds") and selection.get("partIds"):
        allowed = set()
        for part in paper.get("listening", {}).get("parts", []):
            if part.get("id") in selection["partIds"]:
                for group in paper.get("groups", []):
                    if group.get("id") in part.get("groupIds", []):
                        allowed.update(item["id"] for item in group.get("items", []))
        listening_selected = {iid for iid in selection["itemIds"] if item_section(paper, iid) == "listening"}
        missing = listening_selected - allowed
        if missing:
            raise ApiError(f"题目不属于所选听力 Part：{', '.join(sorted(missing))}")
    if selection.get("itemIds") and selection.get("passageIds"):
        allowed = set()
        for passage in paper.get("reading", {}).get("passages", []):
            if passage.get("id") in selection["passageIds"]:
                for group in paper.get("groups", []):
                    if group.get("id") in passage.get("groupIds", []):
                        allowed.update(item["id"] for item in group.get("items", []))
        reading_selected = {iid for iid in selection["itemIds"] if item_section(paper, iid) == "reading"}
        missing = reading_selected - allowed
        if missing:
            raise ApiError(f"题目不属于所选阅读文章：{', '.join(sorted(missing))}")
    if mode == "full":
        selection.update({"partIds": [], "passageIds": [], "taskIds": [], "itemIds": []})


def create_attempt(
    conn,
    version_id: int,
    mode: str,
    sections: list[str] | None,
    timed: bool = True,
    selection: dict[str, Any] | None = None,
    duration_override_ms: int | None = None,
    parent_attempt_id: int | None = None,
) -> int:
    row, paper = get_paper_version(conn, version_id)
    if not row or not paper:
        raise ApiError("试卷版本不存在", 404)
    if mode not in {"full", "practice"}:
        raise ApiError("mode 非法")
    if sections is not None and not isinstance(sections, list):
        raise ApiError("sections 必须是数组")
    if selection is not None and not isinstance(selection, dict):
        raise ApiError("selection 必须是对象")
    for key in ("partIds", "passageIds", "taskIds", "itemIds"):
        if not isinstance((selection or {}).get(key, []), list):
            raise ApiError(f"selection.{key} 必须是数组")
    available = []
    if paper.get("listening", {}).get("parts"):
        available.append("listening")
    if paper.get("reading", {}).get("passages"):
        available.append("reading")
    if paper.get("writing", {}).get("tasks"):
        available.append("writing")
    if mode == "full":
        chosen = [s for s in SECTIONS if s in available]
        if chosen != list(SECTIONS):
            raise ApiError("该试卷不完整，不能开始全真模拟")
    else:
        chosen = [s for s in (sections or []) if s in available]
        if not chosen:
            raise ApiError("请至少选择一个模块")
        if len(set(chosen)) != len(chosen):
            raise ApiError("模块重复")
    selection = selection or {}
    normalized_selection = {
        "partIds": [str(x) for x in selection.get("partIds", [])],
        "passageIds": [str(x) for x in selection.get("passageIds", [])],
        "taskIds": [str(x) for x in selection.get("taskIds", [])],
        "itemIds": [str(x) for x in selection.get("itemIds", [])],
    }
    if duration_override_ms is not None:
        if not isinstance(duration_override_ms, int) or duration_override_ms < 1000 or duration_override_ms > 5 * 3600 * 1000:
            raise ApiError("durationMsOverride 非法")
    _validate_selection(paper, mode, chosen, normalized_selection)
    created_ts = iso()
    with write_tx(conn):
        cur = conn.execute(
            "INSERT INTO attempts(paper_version_id,mode,sections_json,selection_json,timed,duration_override_ms,status,current_section,revision,interrupted,created_at,parent_attempt_id) "
            "VALUES(?,?,?,?,?,?,?,?,0,0,?,?)",
            (
                version_id,
                mode,
                dumps(chosen),
                dumps(normalized_selection),
                1 if timed else 0,
                duration_override_ms,
                STATUS_PENDING,
                chosen[0],
                created_ts,
                parent_attempt_id,
            ),
        )
        attempt_id = int(cur.lastrowid)
        save_attempt_snapshot(conn, attempt_id, paper, SCORER_VERSION, created_ts)
        selected_timeline = timeline_for_selection(paper, mode, normalized_selection)
        for section in chosen:
            duration = _duration_for(
                paper, section, mode, normalized_selection, duration_override_ms,
                selected_timeline if section == "listening" else None,
            )
            conn.execute(
                "INSERT INTO section_runs(attempt_id,section,state,elapsed_ms,duration_ms,media_position_ms) VALUES(?,?,?,0,?,0)",
                (attempt_id, section, "pending", duration),
            )
        log_event(conn, attempt_id, "created", {"mode": mode, "sections": chosen, "timed": timed})
    return attempt_id


def start_attempt(conn, attempt_id: int, media_ready: bool = False) -> dict[str, Any]:
    with write_tx(conn):
        attempt = attempt_row(conn, attempt_id)
        if attempt["status"] != STATUS_PENDING:
            raise ApiError("考试已经开始", 409)
        section = attempt["current_section"]
        if section == "listening" and not media_ready:
            raise ApiError("请先成功播放听力音频")
        listening_paper = paper_for_attempt(conn, attempt)[1] if section == "listening" else None
        now = utcnow()
        conn.execute(
            "UPDATE attempts SET status=?, interrupted=0 WHERE id=?",
            (STATUS_RUNNING, attempt_id),
        )
        extra = {}
        if section == "listening":
            timeline = effective_timeline(listening_paper, attempt)
            if timeline:
                extra = {"segment_id": timeline[0]["id"], "media_position_ms": 0}
        _set_clock(conn, attempt_id, section, 0, now, "running", resume_state="active", **extra)
        log_event(conn, attempt_id, "started", {"section": section, "mediaReady": media_ready})
    return snapshot(conn, attempt_id)


def heartbeat(conn, attempt_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    with write_tx(conn):
        attempt = attempt_row(conn, attempt_id)
        if attempt["status"] != STATUS_RUNNING:
            raise ApiError("考试当前不在运行状态", 409)
        section = attempt["current_section"]
        run = section_run(conn, attempt_id, section)
        now = utcnow()
        elapsed, gap_interrupted = _settle(run, now)
        remaining = _remaining(run, elapsed, bool(attempt["timed"]))
        if gap_interrupted:
            _set_clock(conn, attempt_id, section, elapsed, now, "interrupted")
            conn.execute("UPDATE attempts SET status=?, interrupted=1 WHERE id=?", (STATUS_INTERRUPTED, attempt_id))
            log_event(conn, attempt_id, "gap_interrupted", {"gapLimitMs": GAP_LIMIT_MS})
            return {"status": STATUS_INTERRUPTED, "interrupted": True, "elapsedMs": elapsed, "remainingMs": remaining}
        segment_id = payload.get("segmentId")
        position = payload.get("positionMs")
        extra = {}
        if segment_id is not None:
            extra["segment_id"] = str(segment_id)
        if isinstance(position, (int, float)):
            extra["media_position_ms"] = max(0, int(position))
        if isinstance(payload.get("partTimings"), dict):
            _save_part_timings(conn, attempt_id, section, payload["partTimings"])
        _set_clock(conn, attempt_id, section, elapsed, now, "running", **extra)
    return {
        "status": STATUS_RUNNING,
        "interrupted": False,
        "elapsedMs": elapsed,
        "remainingMs": remaining,
        "expired": bool(remaining is not None and remaining <= 0),
        "serverNow": iso(now),
    }


def delete_attempt(conn, attempt_id: int) -> dict[str, Any]:
    attempt = attempt_row(conn, attempt_id)
    if attempt["status"] == STATUS_RUNNING:
        raise ApiError("运行中的考试不能删除，请先保存退出或提交", 409)
    with write_tx(conn):
        # Delete children explicitly. SQLite's cascade path can fail on some
        # WAL/foreign-key combinations with "unable to open database file".
        child_tables = [
            "section_runs", "answers", "essays", "marks", "annotations",
            "view_positions", "review_positions", "part_timings", "results",
            "events", "essay_revisions",
        ]
        if has_snapshot_table(conn):
            child_tables.append("attempt_paper_snapshots")
        for table in child_tables:
            conn.execute(f"DELETE FROM {table} WHERE attempt_id=?", (attempt_id,))
        # Keep retry children, but do not leave a dangling parent reference.
        conn.execute("UPDATE attempts SET parent_attempt_id=NULL WHERE parent_attempt_id=?", (attempt_id,))
        conn.execute("DELETE FROM attempts WHERE id=?", (attempt_id,))
    return {"deleted": True, "attemptId": attempt_id}


def pause_attempt(conn, attempt_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    with write_tx(conn):
        attempt = attempt_row(conn, attempt_id)
        if attempt["mode"] != "practice" and attempt["current_section"] != "listening":
            raise ApiError("全真模拟仅听力模块支持暂停，其他模块请使用保存并退出")
        if attempt["status"] != STATUS_RUNNING:
            raise ApiError("当前不能暂停", 409)
        section = attempt["current_section"]
        run = section_run(conn, attempt_id, section)
        now = utcnow()
        elapsed, _ = _settle(run, now)
        extra: dict[str, Any] = {}
        if section == "listening" and isinstance(payload, dict):
            segment_id = payload.get("segmentId")
            position = payload.get("positionMs")
            if segment_id is not None:
                extra["segment_id"] = str(segment_id)
            if isinstance(position, (int, float)):
                extra["media_position_ms"] = max(0, int(position))
        if isinstance(payload, dict) and isinstance(payload.get("partTimings"), dict):
            _save_part_timings(conn, attempt_id, section, payload["partTimings"])
        _set_clock(conn, attempt_id, section, elapsed, now, "paused", resume_state="paused", **extra)
        conn.execute("UPDATE attempts SET status=? WHERE id=?", (STATUS_PAUSED, attempt_id))
        log_event(conn, attempt_id, "paused")
    return snapshot(conn, attempt_id)


def resume_attempt(conn, attempt_id: int) -> dict[str, Any]:
    now = utcnow()
    with write_tx(conn):
        attempt = attempt_row(conn, attempt_id)
        if attempt["status"] not in (STATUS_RUNNING, STATUS_INTERRUPTED, STATUS_PAUSED):
            raise ApiError("当前没有需要恢复的考试", 409)
        section = attempt["current_section"]
        run = section_run(conn, attempt_id, section)
        # Paused/interrupted/offline time is never credited to the exam clock.
        elapsed = int(run["elapsed_ms"] or 0) if run else 0
        conn.execute("UPDATE attempts SET status=? WHERE id=?", (STATUS_RUNNING, attempt_id))
        _set_clock(conn, attempt_id, section, elapsed, now, "running", resume_state="resumed")
        log_event(conn, attempt_id, "resumed")
    return snapshot(conn, attempt_id)


def interrupt_attempt(
    conn,
    attempt_id: int,
    payload: dict[str, Any] | None = None,
    part_timings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    with write_tx(conn):
        attempt = attempt_row(conn, attempt_id)
        if attempt["status"] == STATUS_COMPLETED:
            raise ApiError("考试已完成", 409)
        _, paper = paper_for_attempt(conn, attempt)
        section = attempt["current_section"]
        if payload:
            _merge_draft(conn, attempt, paper, payload)
        effective_timings = part_timings if isinstance(part_timings, dict) else (payload.get("partTimings") if isinstance(payload, dict) else None)
        if isinstance(effective_timings, dict):
            _save_part_timings(conn, attempt_id, section, effective_timings)
        run = section_run(conn, attempt_id, section)
        now = utcnow()
        elapsed, _ = _settle(run, now)
        _set_clock(conn, attempt_id, section, elapsed, now, "interrupted", resume_state="interrupted")
        conn.execute("UPDATE attempts SET status=?, interrupted=1 WHERE id=?", (STATUS_INTERRUPTED, attempt_id))
        log_event(conn, attempt_id, "interrupted", {"section": section})
    return {"ok": True, "status": STATUS_INTERRUPTED}


# ---------------------------------------------------------------- submit/report


def _upsert_result(conn, attempt_id: int, section: str, scored: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO results(attempt_id,section,raw_score,max_score,details_json,scorer_version,conversion_version,estimated_band) "
        "VALUES(?,?,?,?,?,?,NULL,NULL) "
        "ON CONFLICT(attempt_id,section) DO UPDATE SET raw_score=excluded.raw_score, max_score=excluded.max_score, "
        "details_json=excluded.details_json, scorer_version=excluded.scorer_version",
        (attempt_id, section, int(scored["rawScore"]), int(scored["maxScore"]), dumps(scored), SCORER_VERSION),
    )


def _submit_current(conn, attempt: Any, paper: dict[str, Any]) -> dict[str, Any]:
    attempt_id = attempt["id"]
    section = attempt["current_section"]
    run = section_run(conn, attempt_id, section)
    if run["state"] == "submitted":
        result = conn.execute("SELECT raw_score,max_score FROM results WHERE attempt_id=? AND section=?", (attempt_id, section)).fetchone()
        return {"completed": attempt["status"] == STATUS_COMPLETED, "nextSection": attempt["current_section"], "result": dict(result) if result else None}
    now = utcnow()
    elapsed, gap_interrupted = _settle(run, now)
    if gap_interrupted:
        conn.execute("UPDATE attempts SET interrupted=1 WHERE id=?", (attempt_id,))
    _set_clock(conn, attempt_id, section, elapsed, now, "submitted", submitted_at=iso(now))
    if section in ("listening", "reading"):
        scored = score_section(paper, section, _answers(conn, attempt_id), effective_selection(paper, attempt))
    else:
        scored = {"section": section, "rawScore": 0, "maxScore": 0, "items": [], "scorerVersion": SCORER_VERSION, "ungraded": True}
    _upsert_result(conn, attempt_id, section, scored)
    sections = attempt_sections(attempt)
    index = sections.index(section) if section in sections else -1
    next_section = sections[index + 1] if 0 <= index < len(sections) - 1 else None
    if next_section:
        conn.execute(
            "UPDATE attempts SET status=?, current_section=? WHERE id=?",
            (STATUS_RUNNING, next_section, attempt_id),
        )
        next_run = section_run(conn, attempt_id, next_section)
        if next_run:
            _set_clock(conn, attempt_id, next_section, 0, now, "running", resume_state="active", media_position_ms=0)
        log_event(conn, attempt_id, "section_submitted", {"section": section, "next": next_section})
    else:
        conn.execute(
            "UPDATE attempts SET status=?, current_section=NULL, finished_at=? WHERE id=?",
            (STATUS_COMPLETED, iso(now), attempt_id),
        )
        log_event(conn, attempt_id, "completed", {"section": section})
    return {
        "completed": next_section is None,
        "nextSection": next_section,
        "result": {"rawScore": scored["rawScore"], "maxScore": scored["maxScore"], "ungraded": bool(scored.get("ungraded"))},
    }


def save_draft(conn, attempt_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    with write_tx(conn):
        attempt = attempt_row(conn, attempt_id)
        if attempt["status"] not in (STATUS_RUNNING, STATUS_PAUSED):
            raise ApiError("考试当前不能保存", 409)
        _, paper = paper_for_attempt(conn, attempt)
        revision = _merge_draft(conn, attempt, paper, payload)
    return {"revision": revision, "savedAt": iso()}


def _submitted_result(conn, attempt: Any, section: str) -> dict[str, Any] | None:
    run = section_run(conn, attempt["id"], section)
    if not run or run["state"] != "submitted":
        return None
    result = conn.execute(
        "SELECT raw_score,max_score,details_json FROM results WHERE attempt_id=? AND section=?", (attempt["id"], section)
    ).fetchone()
    return {
        "completed": attempt["status"] == STATUS_COMPLETED,
        "nextSection": attempt["current_section"],
        "result": (
            {
                "rawScore": result["raw_score"],
                "maxScore": result["max_score"],
                "ungraded": bool(loads(result["details_json"], {}).get("ungraded")),
            }
            if result
            else None
        ),
        "duplicate": True,
    }


def submit_section(
    conn,
    attempt_id: int,
    payload: dict[str, Any] | None = None,
    requested_section: str | None = None,
    part_timings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    with write_tx(conn):
        attempt = attempt_row(conn, attempt_id)
        if requested_section:
            if requested_section not in attempt_sections(attempt):
                raise ApiError("请求的模块不属于本场考试")
            existing = _submitted_result(conn, attempt, requested_section)
            if existing:
                return existing
            if requested_section != attempt["current_section"]:
                raise ApiError("该模块当前不能提交", 409)
        if attempt["status"] == STATUS_COMPLETED:
            raise ApiError("考试已完成", 409)
        if attempt["status"] != STATUS_RUNNING:
            raise ApiError("考试当前不能提交", 409)
        _, paper = paper_for_attempt(conn, attempt)
        if payload:
            _merge_draft(conn, attempt, paper, payload)
        effective_timings = part_timings if isinstance(part_timings, dict) else (payload.get("partTimings") if isinstance(payload, dict) else None)
        if isinstance(effective_timings, dict):
            _save_part_timings(conn, attempt_id, attempt["current_section"], effective_timings)
        attempt = attempt_row(conn, attempt_id)
        return _submit_current(conn, attempt, paper)


def audio_next(conn, attempt_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    with write_tx(conn):
        attempt = attempt_row(conn, attempt_id)
        if attempt["status"] != STATUS_RUNNING or attempt["current_section"] != "listening":
            raise ApiError("当前不在听力考试中", 409)
        _, paper = paper_for_attempt(conn, attempt)
        timeline = effective_timeline(paper, attempt)
        if not timeline:
            raise ApiError("听力时间线为空")
        if payload.get("finalDraft"):
            _merge_draft(conn, attempt, paper, payload["finalDraft"])
        run = section_run(conn, attempt_id, "listening")
        current_id = run["segment_id"] or timeline[0]["id"]
        requested_segment = payload.get("segmentId")
        if requested_segment and requested_segment != current_id:
            raise ApiError("音频段已变化，请刷新当前题目", 409)
        current_index = next((i for i, seg in enumerate(timeline) if seg["id"] == current_id), 0)
        now = utcnow()
        elapsed, gap_interrupted = _settle(run, now)
        if gap_interrupted:
            conn.execute("UPDATE attempts SET interrupted=1 WHERE id=?", (attempt_id,))
        next_index = current_index + 1
        if next_index < len(timeline):
            segment = timeline[next_index]
            _set_clock(
                conn,
                attempt_id,
                "listening",
                elapsed,
                now,
                "running",
                segment_id=segment["id"],
                media_position_ms=0,
            )
            return {
                "completed": False,
                "segment": segment,
                "segmentIndex": next_index,
                "remainingMs": _remaining(run, elapsed, bool(attempt["timed"])),
            }
        _set_clock(conn, attempt_id, "listening", elapsed, now, "running", segment_id=current_id, media_position_ms=0)
        return _submit_current(conn, attempt_row(conn, attempt_id), paper)


def _review_targets(item: dict[str, Any], key: dict[str, Any]) -> list[str]:
    kind = key.get("kind")
    if kind == "text":
        return [str(x).strip() for x in key.get("accepted", []) if len(str(x).strip()) >= 2]
    option_ids = []
    if kind == "single":
        allowed = key.get("allowedOptionIds")
        if allowed:
            option_ids = [str(x) for x in allowed]
        elif key.get("correctOptionId"):
            option_ids = [str(key["correctOptionId"])]
    elif kind == "unordered":
        option_ids = [str(x) for x in key.get("correctOptionIds", [])]
    options = {str(o.get("id")): str(o.get("text") or "") for o in item.get("options", [])}
    values = []
    for option_id in option_ids:
        text = options.get(option_id, "")
        if text and text.upper() not in {"TRUE", "FALSE", "NOT GIVEN", "YES", "NO"} and len(text) >= 3:
            values.append(text)
    return values


def _answer_display(item: dict[str, Any], key: dict[str, Any]) -> str:
    kind = key.get("kind")
    if kind == "text":
        return " / ".join(str(x) for x in key.get("accepted", [])[:4])
    options = {str(o.get("id")): str(o.get("text") or "") for o in item.get("options", [])}
    if kind == "single":
        allowed = key.get("allowedOptionIds")
        if allowed:
            parts = []
            for option_id in allowed:
                oid = str(option_id)
                text = options.get(oid, "")
                parts.append(f"{oid} — {text}" if text and text != oid else oid)
            return " / ".join(parts) + "（顺序可互换）"
        option_id = str(key.get("correctOptionId") or "")
        text = options.get(option_id, "")
        return f"{option_id} — {text}" if text and text != option_id else option_id
    if kind == "unordered":
        parts = []
        for option_id in key.get("correctOptionIds", []):
            text = options.get(str(option_id), "")
            parts.append(f"{option_id} — {text}" if text and text != option_id else str(option_id))
        return "；".join(parts)
    return ""


def _passages_for_item(paper: dict[str, Any], item_id: str | None) -> list[dict[str, Any]]:
    passages = paper.get("reading", {}).get("passages", [])
    if not item_id:
        return passages
    owner_groups = {
        group.get("id")
        for group in paper.get("groups", [])
        if any(candidate.get("id") == item_id for candidate in group.get("items", []))
    }
    matched = [
        passage for passage in passages
        if any(gid in owner_groups for gid in passage.get("groupIds", []))
    ]
    return matched or passages


_LISTEN_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "but", "of", "to", "in", "on", "at", "by", "for", "from", "with",
    "is", "are", "was", "were", "be", "been", "being", "am", "has", "have", "had", "do", "does", "did",
    "this", "that", "these", "those", "it", "its", "they", "them", "their", "he", "she", "his", "her",
    "we", "you", "your", "i", "my", "who", "which", "what", "when", "where", "why", "how", "as", "into",
    "about", "more", "most", "much", "many", "some", "any", "all", "one", "two", "three", "can", "could",
    "will", "would", "should", "may", "might", "must", "not", "no", "very", "too", "so", "than", "then",
    "if", "there", "here", "make", "made", "makes", "get", "gets", "got", "say", "says", "said", "think",
    "thinks", "speaker", "students", "student", "woman", "man", "both", "following", "write",
    "according", "statement", "statements", "true", "false", "given", "yes", "choose", "letters",
    "way", "ways", "thing", "things", "something", "someone", "anyone", "people", "person",
})


def _listen_stem(word: str) -> str:
    if word.isdigit():
        return word
    for suffix in ("ations", "ation", "ments", "ment", "ness", "ings", "ing", "ies", "ied", "ers", "ed", "es", "ly", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            word = word[: -len(suffix)]
            break
    if len(word) >= 5 and word.endswith("e") and word[-2] not in "aeiou":
        word = word[:-1]
    return word


def _listen_tokens(text: str) -> list[str]:
    out: list[str] = []
    for raw in re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)?", text.casefold()):
        word = raw.split("'")[0]
        if len(word) < 2 or word in _LISTEN_STOPWORDS:
            continue
        out.append(word)
    return out


def _gap_context_map(paper: dict[str, Any]) -> dict[str, str]:
    """Collect nearby text runs around completion/table gaps as prompt context."""
    ctx: dict[str, str] = {}

    def collect_runs(runs: list[dict[str, Any]] | None) -> None:
        if not runs:
            return
        text_all = " ".join(str(r.get("text") or "") for r in runs if r.get("type") == "text").strip()
        if not text_all:
            return
        for r in runs:
            if r.get("type") == "gap" and r.get("itemId"):
                iid = str(r["itemId"])
                ctx[iid] = f"{ctx.get(iid, '')} {text_all}".strip()

    for group in paper.get("groups", []):
        for block in group.get("blocks", []):
            collect_runs(block.get("runs"))
            for row in block.get("rows", []):
                row_texts = []
                row_gaps = []
                for cell in row:
                    for r in (cell or {}).get("runs", []):
                        if r.get("type") == "text" and r.get("text"):
                            row_texts.append(str(r["text"]))
                        elif r.get("type") == "gap" and r.get("itemId"):
                            row_gaps.append(str(r["itemId"]))
                joined = " ".join(row_texts).strip()
                if joined:
                    for iid in row_gaps:
                        ctx[iid] = f"{ctx.get(iid, '')} {joined}".strip()
            for node in block.get("nodes", []):
                collect_runs(node.get("runs"))
    return ctx


def _listening_item_segment_map(paper: dict[str, Any]) -> dict[str, str]:
    audio_segs = [
        str(s.get("id"))
        for s in paper.get("listening", {}).get("timeline", [])
        if s.get("kind") == "audio" and s.get("id")
    ]
    groups = {g.get("id"): g for g in paper.get("groups", []) if isinstance(g, dict)}
    mapping: dict[str, str] = {}
    for idx, part in enumerate(paper.get("listening", {}).get("parts", [])):
        if idx >= len(audio_segs):
            break
        seg_id = audio_segs[idx]
        for gid in part.get("groupIds", []):
            for item in groups.get(gid, {}).get("items", []):
                if item.get("id"):
                    mapping[str(item["id"])] = seg_id
    return mapping


def _listening_block_evidence(block: dict[str, Any]) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "segmentId": block.get("segmentId"),
        "startMs": int(block.get("startMs") or 0),
        "endMs": int(block.get("endMs") or 0),
    }
    if block.get("id"):
        ev["blockId"] = block["id"]
    return ev


def _listening_item_clues(
    item: dict[str, Any],
    key: dict[str, Any],
    gap_ctx: dict[str, str],
) -> tuple[list[str], list[str], list[list[str]]]:
    kind = key.get("kind")
    prompt = str(item.get("prompt") or "").strip() or gap_ctx.get(str(item.get("id") or ""), "")
    p_toks = _listen_tokens(prompt)
    opt_map = {str(o.get("id")): str(o.get("text") or "") for o in item.get("options", [])}
    if kind == "text":
        accepted = [str(x).strip() for x in key.get("accepted", []) if str(x).strip()]
        expanded: list[str] = []
        for acc in accepted:
            expanded.append(acc)
            stripped = acc.lstrip("£$€")
            if stripped and stripped != acc:
                expanded.append(stripped)
        o_lists = [_listen_tokens(" ".join(expanded))] if expanded else []
        return expanded, p_toks, o_lists
    if kind == "single":
        allowed = key.get("allowedOptionIds")
        if allowed:
            texts = [opt_map.get(str(oid), "") for oid in allowed]
            texts = [t for t in texts if t]
            return texts, p_toks, [_listen_tokens(t) for t in texts]
        opt = opt_map.get(str(key.get("correctOptionId") or ""), "")
        return ([opt] if opt else []), p_toks, ([_listen_tokens(opt)] if opt else [])
    if kind == "unordered":
        texts = [opt_map.get(str(oid), "") for oid in key.get("correctOptionIds", [])]
        texts = [t for t in texts if t]
        return texts, p_toks, [_listen_tokens(t) for t in texts]
    return [], p_toks, []


def _align_listening_segment(
    blocks: list[dict[str, Any]],
    part_items: list[dict[str, Any]],
    keys: dict[str, Any],
    gap_ctx: dict[str, str],
) -> dict[str, list[dict[str, Any]]]:
    """Monotonic IDF-weighted sequence alignment of listening items to a Part's transcript."""
    block_count = len(blocks)
    if not block_count or not part_items:
        return {}
    raw_texts = [_block_text(b) for b in blocks]
    b_exact: list[set[str]] = []
    b_stem: list[set[str]] = []
    df: dict[str, int] = {}
    for txt in raw_texts:
        toks = _listen_tokens(txt)
        exact = set(toks)
        stems = {_listen_stem(w) for w in toks}
        b_exact.append(exact)
        b_stem.append(stems)
        for st in stems:
            df[st] = df.get(st, 0) + 1
    idf = {st: math.log((block_count + 1) / (cnt + 0.5)) + 0.3 for st, cnt in df.items()}

    def score_at(idx: int, p_toks: list[str], o_toks: list[str], span: int = 2) -> float:
        if idx == 0 and raw_texts[0].strip().upper().startswith("PART "):
            return -5.0
        win_exact: set[str] = set()
        win_stem: set[str] = set()
        for j in range(idx, min(block_count, idx + span)):
            win_exact |= b_exact[j]
            win_stem |= b_stem[j]
        score = 0.0
        for w in set(p_toks):
            sw = _listen_stem(w)
            w_idf = idf.get(sw, 1.5)
            if w in b_exact[idx]:
                score += (3.2 if w.isdigit() else 1.5) * w_idf
            elif sw in b_stem[idx]:
                score += 1.0 * w_idf
            elif w in win_exact:
                score += (1.6 if w.isdigit() else 0.6) * w_idf
        for w in set(o_toks):
            sw = _listen_stem(w)
            w_idf = idf.get(sw, 1.5)
            if w in b_exact[idx]:
                score += 2.0 * w_idf
            elif sw in b_stem[idx]:
                score += 1.2 * w_idf
            elif w in win_exact:
                score += 0.65 * w_idf
            elif sw in win_stem:
                score += 0.35 * w_idf
        return score

    all_nums = [n for it in part_items for n in (it.get("numbers") or [0])]
    min_q, max_q = min(all_nums), max(all_nums)
    q_span = max(1, max_q - min_q)
    item_count = len(part_items)
    scores = [[0.0] * block_count for _ in range(item_count)]
    lexical_scores = [[0.0] * block_count for _ in range(item_count)]
    meta: list[tuple[dict[str, Any], dict[str, Any], list[str], list[str], list[list[str]]]] = []

    for k_idx, item in enumerate(part_items):
        iid = str(item.get("id") or "")
        key = keys.get(iid, {})
        ans_texts, p_toks, o_lists = _listening_item_clues(item, key, gap_ctx)
        meta.append((item, key, ans_texts, p_toks, o_lists))
        nums = item.get("numbers") or [k_idx]
        exp_i = ((nums[0] - min_q + 0.5) / (q_span + 1)) * max(1, block_count - 1)
        kind = key.get("kind")
        is_multi = kind == "unordered" and len(o_lists) > 1
        for i in range(block_count):
            if i == 0 and raw_texts[0].strip().upper().startswith("PART "):
                scores[k_idx][i] = -5.0
                continue
            lex = 0.0
            if kind == "text":
                for target in ans_texts:
                    if _casefold_range(raw_texts[i], target, whole_word=True):
                        lex += 18.0
                        break
                    if len(target) >= 4 and _casefold_range(raw_texts[i], target):
                        lex += 10.0
                        break
            if is_multi:
                opt_sc = [score_at(i, p_toks, ot, span=4) for ot in o_lists]
                lex += sum(opt_sc) / len(opt_sc) + 0.4 * max(opt_sc)
            else:
                lex += score_at(i, p_toks, o_lists[0] if o_lists else [], span=2)
            lexical_scores[k_idx][i] = lex
            scores[k_idx][i] = lex - 0.05 * abs(i - exp_i)

    dp = [[0.0] * block_count for _ in range(item_count)]
    prev = [[0] * block_count for _ in range(item_count)]
    for i in range(block_count):
        dp[0][i] = scores[0][i]
    for k_idx in range(1, item_count):
        for i in range(block_count):
            best_val = -1e9
            best_j = 0
            for j in range(i + 1):
                val = dp[k_idx - 1][j] - (0.6 if j == i else 0.0)
                if val > best_val:
                    best_val = val
                    best_j = j
            dp[k_idx][i] = best_val + scores[k_idx][i]
            prev[k_idx][i] = best_j

    path = [0] * item_count
    path[item_count - 1] = max(range(block_count), key=lambda i: dp[item_count - 1][i])
    for k_idx in range(item_count - 2, -1, -1):
        path[k_idx] = prev[k_idx + 1][path[k_idx + 1]]

    start_floor = 1 if (block_count > 1 and raw_texts[0].strip().upper().startswith("PART ")) else 0
    results: dict[str, list[dict[str, Any]]] = {}
    for k_idx, (item, key, _ans, p_toks, o_lists) in enumerate(meta):
        anchor = path[k_idx]
        if max(lexical_scores[k_idx]) < 0.8:
            continue
        lo = start_floor
        if k_idx > 0:
            lo = max(lo, path[k_idx - 1] + (1 if path[k_idx - 1] < anchor else 0))
        hi = max(lo, path[k_idx + 1] if k_idx + 1 < item_count else block_count - 1)
        if key.get("kind") == "unordered" and len(o_lists) > 1:
            chosen: list[int] = []
            seen: set[int] = set()
            for ot in o_lists:
                best_i = max(range(lo, hi + 1), key=lambda idx: score_at(idx, p_toks, ot, span=2) - 0.02 * abs(idx - anchor))
                if best_i not in seen and score_at(best_i, p_toks, ot, span=2) >= 0.8:
                    seen.add(best_i)
                    chosen.append(best_i)
            if not chosen:
                chosen = [anchor]
            chosen.sort()
            results[str(item["id"])] = [_listening_block_evidence(blocks[idx]) for idx in chosen]
        else:
            results[str(item["id"])] = [_listening_block_evidence(blocks[anchor])]
    return results


def _listening_auto_audio_map(paper: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    transcript = paper.get("transcript", [])
    if not transcript:
        return {}
    by_seg: dict[str, list[dict[str, Any]]] = {}
    for block in transcript:
        seg_id = str(block.get("segmentId") or "")
        by_seg.setdefault(seg_id, []).append(block)
    audio_segs = [
        str(s.get("id"))
        for s in paper.get("listening", {}).get("timeline", [])
        if s.get("kind") == "audio" and s.get("id")
    ]
    groups = {g.get("id"): g for g in paper.get("groups", []) if isinstance(g, dict)}
    keys = paper.get("keys", {})
    gap_ctx = _gap_context_map(paper)
    out: dict[str, list[dict[str, Any]]] = {}
    for idx, part in enumerate(paper.get("listening", {}).get("parts", [])):
        seg_id = audio_segs[idx] if idx < len(audio_segs) else ""
        blocks = by_seg.get(seg_id, []) if seg_id else transcript
        part_items = [
            item
            for gid in part.get("groupIds", [])
            for item in groups.get(gid, {}).get("items", [])
            if item.get("id")
        ]
        out.update(_align_listening_segment(blocks, part_items, keys, gap_ctx))
    return out


def _listening_snippet(paper: dict[str, Any], audio_evidence: list[dict[str, Any]]) -> str:
    transcript = paper.get("transcript", [])
    by_id = {b.get("id"): _block_text(b) for b in transcript if b.get("id")}
    parts: list[str] = []
    seen: set[str] = set()
    for ev in audio_evidence:
        txt = ""
        if ev.get("blockId") and ev["blockId"] in by_id:
            txt = by_id[ev["blockId"]]
        else:
            seg_id = ev.get("segmentId")
            s_ms, e_ms = int(ev.get("startMs") or 0), int(ev.get("endMs") or 0)
            for b in transcript:
                if b.get("segmentId") == seg_id and int(b.get("startMs") or 0) == s_ms and int(b.get("endMs") or 0) == e_ms:
                    txt = _block_text(b)
                    break
        if txt and txt not in seen:
            seen.add(txt)
            parts.append(txt)
    return " / ".join(parts)[:240]


def _auto_review_entry(
    paper: dict[str, Any],
    item: dict[str, Any],
    key: dict[str, Any],
    section: str,
    *,
    precomputed_audio: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    targets = _review_targets(item, key)
    answer = _answer_display(item, key)
    explanation = f"正确答案：{answer}。"
    evidence: list[dict[str, Any]] = []
    audio_evidence: list[dict[str, Any]] = []
    if section == "listening":
        if precomputed_audio is not None:
            audio_evidence = list(precomputed_audio)
        else:
            seg_map = _listening_item_segment_map(paper)
            seg_id = seg_map.get(str(item.get("id") or ""))
            blocks = [
                b for b in paper.get("transcript", [])
                if not seg_id or b.get("segmentId") == seg_id
            ]
            aligned = _align_listening_segment(blocks, [item], {str(item.get("id") or ""): key}, _gap_context_map(paper))
            audio_evidence = aligned.get(str(item.get("id") or ""), [])
        snippet = _listening_snippet(paper, audio_evidence)
        if snippet:
            explanation += f" 听力原文：{snippet}"
    elif section == "reading" and targets:
        target_passages = _passages_for_item(paper, item.get("id"))
        for whole_word in (True, False):
            for passage in target_passages:
                for block in passage.get("blocks", []):
                    text = _block_text(block)
                    for target in targets:
                        match = _casefold_range(text, target, whole_word=whole_word)
                        if match:
                            start, end = match
                            evidence.append({
                                "blockId": block.get("id"),
                                "start": _utf16_offset(text, start),
                                "end": _utf16_offset(text, end),
                            })
                            explanation += f" 原文：{text[max(0, start - 60): end + 100]}"
                            break
                    if evidence:
                        break
                if evidence:
                    break
            if evidence:
                break
    return {"explanation": explanation, "evidence": evidence, "audioEvidence": audio_evidence}


def _format_review_explanation(
    review_entry: dict[str, Any],
    item: dict[str, Any],
    key: dict[str, Any],
    detail: dict[str, Any] | None,
) -> str:
    """Attach targeted mistake diagnostics from commonTraps when the user's answer matches."""
    base = str(review_entry.get("explanation") or "")
    if not detail or detail.get("reason") == "correct":
        return base
    reason = str(detail.get("reason") or "")
    user_ans = detail.get("userAnswer")
    user_display = _user_display(item, user_ans)
    traps = review_entry.get("commonTraps")
    trap_map: dict[str, str] = {}
    if isinstance(traps, dict):
        for tk, tv in traps.items():
            if isinstance(tv, str) and tv.strip():
                trap_map[str(tk).strip().casefold()] = tv.strip()

    matched_notes: list[str] = []
    if isinstance(user_ans, dict):
        ukind = user_ans.get("kind")
        if ukind == "text":
            raw_val = str(user_ans.get("value") or "").strip()
            norm = raw_val.casefold()
            if norm and norm in trap_map:
                matched_notes.append(trap_map[norm])
            elif norm.lstrip("£$€") in trap_map:
                matched_notes.append(trap_map[norm.lstrip("£$€")])
            if reason == "word_limit":
                matched_notes.append("【超字数提示】本题有明确字数限制（如 ONE WORD ONLY），超过规定词数即判错。")
        elif ukind == "single":
            oid = str(user_ans.get("optionId") or "").strip().casefold()
            if oid and oid in trap_map:
                matched_notes.append(trap_map[oid])
            elif oid and reason == "wrong" and oid in {str(x).casefold() for x in key.get("allowedOptionIds", [])}:
                matched_notes.append("【重复选择陷阱】本题与另一空构成无序互换组合（需各选一次且不可重复），该选项名额已被另一空占用。")
        elif ukind == "multi":
            correct_ids = {str(x).strip().casefold() for x in key.get("correctOptionIds", [])}
            chosen = [str(x).strip() for x in (user_ans.get("optionIds") or [])]
            for oid in chosen:
                ok = oid.casefold()
                if ok not in correct_ids and ok in trap_map:
                    matched_notes.append(f"• 误选 {oid}：{trap_map[ok]}")
            if not chosen and "_blank" in trap_map:
                matched_notes.append(trap_map["_blank"])
    if reason == "blank" and "_blank" in trap_map and not matched_notes:
        matched_notes.append(trap_map["_blank"])

    diag_parts: list[str] = []
    if matched_notes:
        header = f"【你的作答诊断】你填/选了「{user_display}」：" if user_display else "【你的作答诊断】未作答："
        diag_parts.append(header + "\n" + "\n".join(matched_notes))
    elif reason != "blank" and user_display:
        correct_txt = _answer_display(item, key)
        if base and not base.startswith("正确答案："):
            diag_parts.append(f"【你的作答】「{user_display}」（正确答案：{correct_txt}）")

    if diag_parts and base:
        return "\n\n".join(diag_parts) + "\n\n" + base
    if diag_parts:
        return "\n\n".join(diag_parts)
    return base


def _reading_pacing(
    conn,
    attempt_id: int,
    paper: dict[str, Any],
    selection: dict[str, Any],
    reading_details: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if reading_details is None:
        return None
    passages = paper.get("reading", {}).get("passages", [])
    selected_passage_ids = set(selection.get("passageIds") or [])
    selected_item_ids = set(selection.get("itemIds") or [])
    timings = _part_timings(conn, attempt_id).get("reading", {})
    groups_by_id = {g.get("id"): g for g in paper.get("groups", []) if isinstance(g, dict)}
    detail_by_item = {
        str(d.get("itemId")): d
        for d in (reading_details.get("items") or [])
        if d.get("itemId")
    }
    rows: list[dict[str, Any]] = []
    total_tracked = 0.0
    for idx, passage in enumerate(passages):
        pid = passage.get("id")
        if selected_passage_ids and pid not in selected_passage_ids:
            continue
        p_items = [
            item
            for gid in passage.get("groupIds", [])
            for item in groups_by_id.get(gid, {}).get("items", [])
            if not selected_item_ids or item.get("id") in selected_item_ids
        ]
        nums = sorted({int(n) for item in p_items for n in (item.get("numbers") or [])})
        q_count = len(nums) if nums else len(p_items)
        correct_count = sum(
            int(detail_by_item.get(item.get("id"), {}).get("score") or 0)
            for item in p_items
        )
        max_score = sum(
            int(detail_by_item.get(item.get("id"), {}).get("maxScore") or 1)
            for item in p_items
        )
        elapsed_sec = float(timings.get(str(idx), 0.0) or 0.0)
        total_tracked += elapsed_sec
        if elapsed_sec <= 0:
            status = "untracked"
        elif elapsed_sec <= 1080:
            status = "fast"
        elif elapsed_sec <= 1320:
            status = "on_target"
        else:
            status = "slow"
        rows.append({
            "passageId": pid,
            "passageIndex": idx,
            "title": passage.get("title") or f"Passage {idx + 1}",
            "questionRange": f"Q{min(nums)}-{max(nums)}" if nums else "",
            "questionCount": q_count,
            "correctCount": correct_count,
            "maxScore": max_score or q_count,
            "elapsedSeconds": round(elapsed_sec, 1),
            "recommendedSeconds": 1200,
            "secondsPerQuestion": round(elapsed_sec / q_count, 1) if (q_count and elapsed_sec > 0) else None,
            "status": status,
        })
    run = section_run(conn, attempt_id, "reading")
    return {
        "passages": rows,
        "totalTrackedSeconds": round(total_tracked, 1),
        "sectionElapsedMs": int(run["elapsed_ms"]) if run and run["elapsed_ms"] is not None else None,
    }


def report(conn, attempt_id: int) -> dict[str, Any]:
    attempt = attempt_row(conn, attempt_id)
    if attempt["status"] != STATUS_COMPLETED:
        raise ApiError("整套考试完成后才能查看报告", 409)
    _, paper = paper_for_attempt(conn, attempt)
    results = {
        r["section"]: r
        for r in conn.execute("SELECT * FROM results WHERE attempt_id=?", (attempt_id,))
    }
    if not results:
        raise ApiError("报告尚未生成", 409)
    items = all_items(paper)
    keys = paper.get("keys", {})
    highlight_count = len(_annotations(conn, attempt_id))
    review_map = paper.get("review", {})
    listening_auto_map = _listening_auto_audio_map(paper) if "listening" in results else {}
    details = {
        section: loads(row["details_json"], {})
        for section, row in results.items()
    }
    review_items: dict[str, Any] = {}
    for section, scored in details.items():
        for detail in scored.get("items", []):
            item_id = detail["itemId"]
            item = items.get(item_id, {})
            key = keys.get(item_id, {})
            precomputed = listening_auto_map.get(item_id, []) if section == "listening" else None
            review_entry = review_map.get(item_id) or _auto_review_entry(
                paper, item, key, section, precomputed_audio=precomputed
            )
            correct = _correct_answer(item, key)
            review_items[item_id] = {
                **detail,
                "section": section,
                "prompt": item.get("prompt", ""),
                "input": item.get("input"),
                "options": item.get("options", []),
                "correctAnswer": correct,
                "userDisplay": _user_display(item, detail.get("userAnswer")),
                "explanation": _format_review_explanation(review_entry, item, key, detail),
                "evidence": review_entry.get("evidence", []),
                "audioEvidence": review_entry.get("audioEvidence", []),
            }
    essays = _essays(conn, attempt_id)
    selection = effective_selection(paper, attempt)
    selected_tasks = set(attempt_selection(attempt)["taskIds"])
    if selected_tasks:
        essays = {task_id: value for task_id, value in essays.items() if task_id in selected_tasks}
    revisions = [
        {
            "id": r["id"],
            "taskId": r["task_id"],
            "text": r["text"],
            "note": r["note"],
            "createdAt": r["created_at"],
        }
        for r in conn.execute("SELECT * FROM essay_revisions WHERE attempt_id=? ORDER BY id", (attempt_id,))
    ]
    return {
        "attempt": {
            "id": attempt["id"],
            "versionId": attempt["paper_version_id"],
            "mode": attempt["mode"],
            "status": attempt["status"],
            "timed": bool(attempt["timed"]),
            "interrupted": bool(attempt["interrupted"]),
            "createdAt": attempt["created_at"],
            "finishedAt": attempt["finished_at"],
            "sections": attempt_sections(attempt),
            "selection": selection,
        },
        "paper": public_paper(paper),
        "results": {
            section: {
                "rawScore": row["raw_score"],
                "maxScore": row["max_score"],
                "scorerVersion": row["scorer_version"],
                "estimatedBand": row["estimated_band"],
                "ungraded": bool(loads(row["details_json"], {}).get("ungraded")),
            }
            for section, row in results.items()
        },
        "reviewItems": review_items,
        "highlightCount": highlight_count,
        "essays": essays,
        "essayRevisions": revisions,
        "transcript": _report_transcript(paper, attempt),
        "reviewPositions": _review_positions(conn, attempt_id),
        "readingPacing": _reading_pacing(conn, attempt_id, paper, selection, details.get("reading")),
        "writingUngraded": True,
        "overallBand": None,
        "snapshotMeta": {
            "hasSnapshot": bool(paper.get("_has_snapshot")),
            "scorerVersion": paper.get("_snapshot_scorer_version"),
            "notice": None if paper.get("_has_snapshot") else "历史记录未保存当时的完整答案，当前题库答案仅供参考",
        },
    }


def export_highlights(conn, attempt_id: int, export_format: str | None = None) -> str:
    if export_format not in (None, "", "compact", "detailed"):
        raise ApiError("导出格式必须是 compact 或 detailed")
    attempt = attempt_row(conn, attempt_id)
    if attempt["status"] != STATUS_COMPLETED:
        raise ApiError("完成考试后才能导出高亮", 409)
    report_data = report(conn, attempt_id)
    paper = report_data["paper"]
    annotations = _annotations(conn, attempt_id)
    block_info: dict[str, tuple[int, int, str]] = {}
    for passage_index, passage in enumerate(paper.get("reading", {}).get("passages", [])):
        for block_index, block in enumerate(passage.get("blocks", [])):
            block_info[block["id"]] = (
                passage_index,
                block_index,
                passage.get("title") or f"Passage {passage_index + 1}",
            )
    for task_index, task in enumerate(paper.get("writing", {}).get("tasks", [])):
        for block_index, block in enumerate(task.get("blocks", [])):
            block_info[block["id"]] = (
                10**5,
                task_index * 10**3 + block_index,
                f"Writing Task {task_index + 1}",
            )

    evidence: dict[str, list[dict[str, Any]]] = {}
    for item in report_data.get("reviewItems", {}).values():
        for ev in item.get("evidence", []):
            block_id = ev.get("blockId")
            if block_id:
                evidence.setdefault(block_id, []).append({
                    "start": int(ev.get("start", 0)),
                    "end": int(ev.get("end", 0)),
                    "numbers": item.get("numbers", []),
                })

    item_annotation_map: dict[str, dict[str, Any]] = {}
    group_annotation_map: dict[str, dict[str, Any]] = {}
    group_by_block_id: dict[str, dict[str, Any]] = {}
    for group in paper.get("groups", []):
        group_annotation_map[f"group:{group['id']}"] = group
        for item in group.get("items", []):
            item_annotation_map[f"question:{item['id']}"] = item
            for option in item.get("options", []):
                option_id = str(option.get("id") or "")
                if option_id:
                    item_annotation_map[f"question-option:{item['id']}:{option_id}"] = item
        for block in group.get("blocks", []):
            group_by_block_id[block["id"]] = group
        for option in (group.get("items") or [{}])[0].get("options", []):
            option_id = str(option.get("id") or "")
            if option_id:
                group_annotation_map[f"question-bank:{group['id']}:{option_id}"] = group

    rows = []
    for annotation in annotations:
        block_id = annotation["blockId"]
        if block_id in item_annotation_map:
            item = item_annotation_map[block_id]
            numbers = [int(n) for n in item.get("numbers", [])]
            rows.append({
                "annotation": annotation,
                "numbers": sorted(numbers),
                "passageIndex": 10**5,
                "blockIndex": min(numbers) if numbers else 0,
                "title": "题目与说明",
                "sortNumber": min(numbers) if numbers else 10**6,
            })
            continue
        group = group_annotation_map.get(block_id) or group_by_block_id.get(block_id)
        if group:
            numbers = [int(n) for item in group.get("items", []) for n in item.get("numbers", [])]
            rows.append({
                "annotation": annotation,
                "numbers": sorted(set(numbers)),
                "passageIndex": 10**5,
                "blockIndex": min(numbers) if numbers else 0,
                "title": "题目与说明",
                "sortNumber": min(numbers) if numbers else 10**6,
            })
            continue
        info = block_info.get(block_id)
        numbers: set[int] = set()
        for ev in evidence.get(block_id, []):
            if annotation["startOffset"] < ev["end"] and annotation["endOffset"] > ev["start"]:
                numbers.update(int(n) for n in ev["numbers"])
        passage_index, block_index, title = info or (10**6, 10**6, "未定位")
        rows.append({
            "annotation": annotation,
            "numbers": sorted(numbers),
            "passageIndex": passage_index,
            "blockIndex": block_index,
            "title": title,
            "sortNumber": min(numbers) if numbers else 10**6,
        })
    rows.sort(key=lambda row: (
        row["passageIndex"], row["sortNumber"], row["blockIndex"],
        row["annotation"]["startOffset"], row["annotation"]["id"],
    ))

    use_compact = (export_format == "compact") if export_format else (os.name == "nt")
    if use_compact:
        # Compact study list: selected text followed by its note.
        rows.sort(key=lambda row: (
            row["passageIndex"], row["blockIndex"],
            row["annotation"]["startOffset"], row["annotation"]["id"],
        ))
        lines = [
            "# 高亮汇总",
            "",
            f"- 试卷：{paper.get('title') or '未命名试卷'}",
            "",
        ]
        if not rows:
            lines.append("本场没有高亮或笔记。")
            return "\n".join(lines) + "\n"
        for index, row in enumerate(rows, start=1):
            annotation = row["annotation"]
            quote_lines = str(annotation.get("quote") or "").splitlines() or [""]
            lines.append(f"{index}. **{quote_lines[0]}**")
            lines.extend(f"   {line}" for line in quote_lines[1:])
            note_lines = str(annotation.get("note") or "").strip().splitlines() or ["未填写"]
            lines.append(f"   注释：{note_lines[0]}")
            lines.extend(f"   {line}" for line in note_lines[1:])
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    color_names = {
        "yellow": "不理解",
        "orange": "不理解",
        "red": "不理解",
        "blue": "做题关键",
        "green": "做题关键",
        "cyan": "做题关键",
        "pink": "句中单词",
        "none": "仅注释（无高亮）",
    }
    lines = [
        "# 高亮汇总",
        "",
        f"- 试卷：{paper.get('title', '')}",
        f"- 模式：{'全真模拟' if attempt['mode'] == 'full' else '单项练习'}",
        f"- 完成时间：{attempt['finished_at'] or '—'}",
        f"- 导出时间：{iso()}",
        f"- 高亮数量：{len(rows)}",
        "",
    ]
    if not rows:
        lines.append("本场没有高亮或笔记。")
        return "\n".join(lines) + "\n"

    current_title = None
    for index, row in enumerate(rows, start=1):
        if row["title"] != current_title:
            current_title = row["title"]
            lines.extend(["", f"## {current_title}", ""])
        annotation = row["annotation"]
        number_text = "、".join(f"Q{n}" for n in row["numbers"]) if row["numbers"] else "未关联题号"
        color = color_names.get(normalize_annotation_color(annotation["color"]), annotation["color"])
        lines.append(f"{index}. **{number_text}** · {color}")
        lines.append(f"   > {annotation['quote']}")
        if annotation.get("note"):
            lines.append(f"   笔记：{annotation['note']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _completed_paper_rank(conn) -> dict[str, int]:
    rows = conn.execute(
        "SELECT pv.paper_id AS paper_id, MIN(a.finished_at) AS first_done "
        "FROM attempts a JOIN paper_versions pv ON pv.id = a.paper_version_id "
        "WHERE a.status='completed' GROUP BY pv.paper_id "
        "ORDER BY first_done, pv.paper_id"
    ).fetchall()
    return {row["paper_id"]: index for index, row in enumerate(rows, start=1)}


def _highlights_desktop_dir() -> Path:
    home = Path(os.environ.get("USERPROFILE", str(Path.home())))
    candidates = [
        home / "Desktop",
        home / "OneDrive" / "Desktop",
        Path.home() / "Desktop",
    ]
    for candidate in candidates:
        if candidate.exists():
            folder = candidate / "雅思错题"
            folder.mkdir(parents=True, exist_ok=True)
            return folder
    folder = (home / "Desktop") / "雅思错题"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _paper_id_for_attempt(conn, attempt_id: int) -> str:
    row = conn.execute(
        "SELECT pv.paper_id AS paper_id FROM attempts a "
        "JOIN paper_versions pv ON pv.id = a.paper_version_id WHERE a.id=?",
        (attempt_id,),
    ).fetchone()
    return row["paper_id"] if row else ""


_SECTION_TAG_ZH = {"listening": "听力", "reading": "阅读", "writing": "写作"}
_CAMBRIDGE_TITLE_RE = re.compile(
    r"(?:Cambridge\s+IELTS|剑(?:桥|雅)?)\s*(\d+)\s*Test\s*(\d+)",
    re.IGNORECASE,
)


def _paper_filename_label(title: str, rank: int) -> str:
    clean_title = str(title or "").strip()
    m = _CAMBRIDGE_TITLE_RE.search(clean_title)
    if m:
        return f"剑{m.group(1)} Test{m.group(2)}"
    safe = re.sub(r'[\\/:*?"<>|]+', " ", clean_title)
    safe = re.sub(r"\s+", " ", safe).strip(" .")
    return safe[:80] if safe else f"第{rank}套"


def _attempt_section_tag(attempt: Any) -> str:
    sections = attempt_sections(attempt)
    if set(sections) >= {"listening", "reading", "writing"}:
        return "全套"
    return "".join(_SECTION_TAG_ZH[s] for s in sections if s in _SECTION_TAG_ZH)


def _write_highlights_file(
    conn,
    attempt_id: int,
    rank: int,
    fallback_dir: str | None = None,
    export_format: str | None = None,
) -> dict[str, Any]:
    attempt = attempt_row(conn, attempt_id)
    body = export_highlights(conn, attempt_id, export_format=export_format)
    paper_title = json.loads(
        conn.execute(
            "SELECT pv.manifest_json AS m FROM paper_versions pv WHERE pv.id=?",
            (attempt["paper_version_id"],),
        ).fetchone()["m"]
    ).get("title", "")
    prefix = _paper_filename_label(paper_title, rank)
    tag = _attempt_section_tag(attempt)
    filename = f"{prefix}-{tag}.md" if tag else f"{prefix}.md"
    try:
        folder = _highlights_desktop_dir()
        path = folder / filename
        path.write_text(body, encoding="utf-8")
    except OSError as exc:
        raise ApiError(f"无法写入桌面目录：{exc}", 500) from None
    return {
        "filename": filename,
        "path": str(path),
        "paperTitle": paper_title,
        "count": len(_annotations(conn, attempt_id)),
    }


def export_highlights_to_desktop(
    conn,
    attempt_id: int,
    fallback_dir: str | None = None,
    export_format: str | None = None,
) -> dict[str, Any]:
    attempt = attempt_row(conn, attempt_id)
    if attempt["status"] != STATUS_COMPLETED:
        raise ApiError("完成考试后才能导出高亮", 409)
    rank = _completed_paper_rank(conn).get(_paper_id_for_attempt(conn, attempt_id), attempt_id)
    return _write_highlights_file(conn, attempt_id, int(rank), fallback_dir, export_format=export_format)


def export_all_highlights_to_desktop(
    conn,
    fallback_dir: str | None = None,
    export_format: str | None = None,
) -> dict[str, Any]:
    rank_map = _completed_paper_rank(conn)
    rows = conn.execute(
        "SELECT a.*, pv.paper_id AS paper_id, "
        "(SELECT COUNT(*) FROM annotations an WHERE an.attempt_id = a.id) AS annotation_count "
        "FROM attempts a JOIN paper_versions pv ON pv.id = a.paper_version_id "
        "WHERE a.status='completed' ORDER BY a.finished_at, a.id"
    ).fetchall()
    # Group by (paper_id, section_tag) so Listening and Reading highlights
    # export to separate files without overwriting each other.
    latest_any_by_slot: dict[tuple[str, str], int] = {}
    latest_with_notes_by_slot: dict[tuple[str, str], int] = {}
    papers_with_notes: set[str] = set()
    latest_any_by_paper: dict[str, int] = {}
    for row in rows:
        paper_id = row["paper_id"]
        slot = (paper_id, _attempt_section_tag(row))
        latest_any_by_slot[slot] = row["id"]
        latest_any_by_paper[paper_id] = row["id"]
        if row["annotation_count"] > 0:
            latest_with_notes_by_slot[slot] = row["id"]
            papers_with_notes.add(paper_id)

    chosen_attempts: list[tuple[str, int]] = []
    for slot, attempt_id in latest_any_by_slot.items():
        paper_id, _tag = slot
        if paper_id in papers_with_notes:
            if slot in latest_with_notes_by_slot:
                chosen_attempts.append((paper_id, latest_with_notes_by_slot[slot]))
        elif latest_any_by_paper.get(paper_id) == attempt_id:
            chosen_attempts.append((paper_id, attempt_id))

    files = []
    for paper_id, attempt_id in chosen_attempts:
        rank = rank_map.get(paper_id)
        if rank:
            files.append(_write_highlights_file(conn, attempt_id, int(rank), fallback_dir, export_format=export_format))
    folder = Path(files[0]["path"]).parent if files else _highlights_desktop_dir()
    return {"folder": str(folder), "files": files, "count": len(files)}


def _report_transcript(paper: dict[str, Any], attempt: Any) -> list[dict[str, Any]]:
    transcript = paper.get("transcript", [])
    selection = attempt_selection(attempt)
    if attempt["mode"] == "practice" and selection.get("partIds"):
        allowed = {segment["id"] for segment in effective_timeline(paper, attempt)}
        return [block for block in transcript if block.get("segmentId") in allowed]
    return transcript


def _correct_answer(item: dict[str, Any], key: dict[str, Any]) -> Any:
    kind = key.get("kind")
    if kind == "text":
        return {"kind": "text", "accepted": key.get("accepted", [])}
    if kind == "single":
        allowed = key.get("allowedOptionIds")
        if allowed:
            ids = [str(x) for x in allowed]
            return {
                "kind": "single",
                "optionId": " / ".join(ids),
                "text": "；".join(f"{oid}. {_option_text(item, oid)}" for oid in ids) + "（两空顺序可互换）",
                "allowedOptionIds": ids,
                "paired": True,
            }
        return {
            "kind": "single",
            "optionId": key.get("correctOptionId"),
            "text": _option_text(item, key.get("correctOptionId")),
        }
    if kind == "unordered":
        ids = key.get("correctOptionIds", [])
        return {"kind": "multi", "optionIds": ids, "texts": [_option_text(item, x) for x in ids]}
    return None


def _option_text(item: dict[str, Any], option_id: str | None) -> str:
    for option in item.get("options", []):
        if option.get("id") == option_id:
            return option.get("text", "")
    return option_id or ""


def _user_display(item: dict[str, Any], value: Any) -> str:
    if not value:
        return "未作答"
    if value.get("kind") == "text":
        return value.get("value") or "未作答"
    if value.get("kind") == "single":
        if not value.get("optionId"):
            return "未作答"
        option_text = _option_text(item, value["optionId"])
        return option_text if value["optionId"] == option_text else f"{value['optionId']}. {option_text}"
    if value.get("kind") == "multi":
        ids = value.get("optionIds", [])
        if not ids:
            return "未作答"
        return "; ".join(f"{x}. {_option_text(item, x)}" for x in ids)
    return str(value)


# ---------------------------------------------------------------- history/stats


def _paper_cached(cache: dict[int, dict[str, Any]], conn, version_id: int) -> dict[str, Any]:
    if version_id not in cache:
        _row, paper = get_paper_version(conn, version_id)
        cache[version_id] = paper or {}
    return cache[version_id]


def _attempt_scores(conn, attempt_id: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in conn.execute("SELECT section,raw_score,max_score,details_json FROM results WHERE attempt_id=?", (attempt_id,)):
        out[row["section"]] = {
            "rawScore": row["raw_score"],
            "maxScore": row["max_score"],
            "ungraded": bool(loads(row["details_json"], {}).get("ungraded")),
        }
    return out


def history(
    conn,
    limit: int = 20,
    offset: int = 0,
    mode: str | None = None,
    status: str | None = None,
    section: str | None = None,
    include_stats: bool = True,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    where = []
    params: list[Any] = []
    if mode:
        where.append("a.mode=?")
        params.append(mode)
    if status == "unfinished":
        where.append("a.status IN ('pending','running','paused','interrupted')")
    elif status:
        where.append("a.status=?")
        params.append(status)
    if section:
        where.append("a.sections_json LIKE ?")
        params.append(f'%"{section}"%')
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) AS c FROM attempts a {clause}", params).fetchone()["c"]
    rows = conn.execute(
        f"SELECT a.*, pv.version, pv.manifest_json, p.title AS paper_title, p.id AS paper_id, "
        f"sr.duration_ms AS run_duration_ms, sr.elapsed_ms AS run_elapsed_ms, sr.checkpoint_at AS run_checkpoint_at, "
        f"(SELECT MAX(updated_at) FROM answers ans WHERE ans.attempt_id=a.id) AS last_answer_at, "
        f"(SELECT MAX(updated_at) FROM essays es WHERE es.attempt_id=a.id) AS last_essay_at "
        f"FROM attempts a "
        f"JOIN paper_versions pv ON pv.id=a.paper_version_id "
        f"JOIN papers p ON p.id=pv.paper_id "
        f"LEFT JOIN section_runs sr ON sr.attempt_id=a.id AND sr.section=a.current_section "
        f"{clause} ORDER BY a.id DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    ).fetchall()
    attempt_ids = [row["id"] for row in rows]
    scores_by_attempt: dict[int, dict[str, Any]] = {}
    if attempt_ids:
        placeholders = ",".join("?" for _ in attempt_ids)
        for res in conn.execute(
            f"SELECT attempt_id,section,raw_score,max_score,details_json FROM results WHERE attempt_id IN ({placeholders})",
            attempt_ids,
        ):
            scores_by_attempt.setdefault(res["attempt_id"], {})[res["section"]] = {
                "rawScore": res["raw_score"],
                "maxScore": res["max_score"],
                "ungraded": bool(loads(res["details_json"], {}).get("ungraded")),
            }
    title_cache: dict[int, str] = {}
    items = []
    for row in rows:
        version_id = row["paper_version_id"]
        if version_id not in title_cache:
            title_cache[version_id] = json.loads(row["manifest_json"]).get("title") or row["paper_title"]
        current = row["current_section"]
        last_saved = row["created_at"]
        if current:
            stamps = [row["last_answer_at"], row["last_essay_at"], row["run_checkpoint_at"]]
            last_saved = max([x for x in stamps if x] or [row["created_at"]])
        remaining = None
        if row["timed"] and current and row["run_duration_ms"] is not None:
            remaining = max(0, int(row["run_duration_ms"]) - int(row["run_elapsed_ms"] or 0))
        items.append(
            {
                "attemptId": row["id"],
                "paperId": row["paper_id"],
                "paperTitle": title_cache[version_id],
                "paperVersion": row["version"],
                "mode": row["mode"],
                "status": row["status"],
                "interrupted": bool(row["interrupted"]),
                "sections": loads(row["sections_json"], []),
                "selection": loads(row["selection_json"], {}),
                "timed": bool(row["timed"]),
                "remainingMs": remaining,
                "lastSavedAt": last_saved,
                "createdAt": row["created_at"],
                "finishedAt": row["finished_at"],
                "scores": scores_by_attempt.get(row["id"], {}),
            }
        )
    result: dict[str, Any] = {"items": items, "total": total, "limit": limit, "offset": offset}
    if include_stats:
        result["stats"] = _stats(conn)
    return result


def _section_full_spec(paper: dict[str, Any] | None, section: str) -> tuple[set[str], int]:
    if not isinstance(paper, dict) or not paper:
        return set(), 0
    keys = paper.get("keys") or {}
    expected_ids: set[str] = set()
    total_max = 0
    for _group, item in section_items(paper, section):
        rule = keys.get(item["id"])
        if not rule:
            continue
        ms = int(rule.get("maxScore", 1) or 0)
        if ms > 0:
            expected_ids.add(item["id"])
            total_max += ms
    return expected_ids, total_max


def _stats(conn) -> dict[str, Any]:
    completed_count = conn.execute(
        "SELECT COUNT(*) AS c FROM attempts WHERE status='completed'"
    ).fetchone()["c"]
    rows = conn.execute(
        "SELECT a.id AS attempt_id, a.paper_version_id, a.finished_at, a.created_at, p.title AS paper_title, "
        "r.section, r.raw_score, r.max_score, r.details_json "
        "FROM attempts a "
        "JOIN results r ON r.attempt_id=a.id "
        "JOIN paper_versions pv ON pv.id=a.paper_version_id "
        "JOIN papers p ON p.id=pv.paper_id "
        "WHERE a.status='completed' ORDER BY a.id DESC"
    ).fetchall()
    paper_cache: dict[int, dict[str, Any]] = {}
    type_map_cache: dict[int, dict[str, str]] = {}
    live_full_spec_cache: dict[tuple[int, str], tuple[set[str], int]] = {}
    snap_cache: dict[int, dict[str, Any] | None] = {}
    listening = []
    reading = []
    summary_rows: list[dict[str, Any]] = []
    writing_count = 0
    by_type: dict[str, dict[str, int]] = {}
    trend_map: dict[int, dict[str, Any]] = {}
    for row in rows:
        section = row["section"]
        scored = loads(row["details_json"], {})
        ungraded = bool(scored.get("ungraded"))
        if section not in ("listening", "reading"):
            if section == "writing":
                writing_count += 1
            continue
        attempt_id = int(row["attempt_id"])
        version_id = int(row["paper_version_id"])
        type_map = type_map_cache.get(version_id)
        paper = _paper_cached(paper_cache, conn, version_id)
        if type_map is None:
            type_map = {
                item["id"]: group.get("presentation", "plain")
                for group in paper.get("groups", [])
                for item in group.get("items", [])
            }
            type_map_cache[version_id] = type_map

        covers_full_section = False
        if not ungraded and int(row["max_score"]) == 40:
            if attempt_id not in snap_cache:
                snap_paper, _ = load_attempt_snapshot(conn, attempt_id)
                snap_cache[attempt_id] = snap_paper
            snap_paper = snap_cache[attempt_id]
            if snap_paper is not None:
                expected_ids, full_max = _section_full_spec(snap_paper, section)
            else:
                spec_key = (version_id, section)
                if spec_key not in live_full_spec_cache:
                    live_full_spec_cache[spec_key] = _section_full_spec(paper, section)
                expected_ids, full_max = live_full_spec_cache[spec_key]
            covered_ids = {d.get("itemId") for d in scored.get("items", []) if d.get("itemId")}
            covers_full_section = full_max == 40 and bool(expected_ids) and expected_ids.issubset(covered_ids)

        summary_rows.append(
            {
                "attempt_id": attempt_id,
                "section": section,
                "raw_score": row["raw_score"],
                "max_score": row["max_score"],
                "covers_full_section": covers_full_section,
                "finished_at": row["finished_at"],
                "created_at": row["created_at"],
                "ungraded": ungraded,
            }
        )
        if section == "listening" and not ungraded:
            listening.append({"rawScore": row["raw_score"], "maxScore": row["max_score"]})
        elif section == "reading" and not ungraded:
            reading.append({"rawScore": row["raw_score"], "maxScore": row["max_score"]})
        if not ungraded and row["max_score"] > 0:
            entry = trend_map.setdefault(
                attempt_id,
                {
                    "attemptId": attempt_id,
                    "finishedAt": row["finished_at"] or row["created_at"],
                    "paperTitle": paper.get("title") or row["paper_title"],
                    "listeningRaw": None,
                    "listeningMax": None,
                    "listeningPct": None,
                    "readingRaw": None,
                    "readingMax": None,
                    "readingPct": None,
                },
            )
            pct = round(row["raw_score"] / row["max_score"] * 100, 1)
            if section == "listening":
                entry["listeningRaw"] = row["raw_score"]
                entry["listeningMax"] = row["max_score"]
                entry["listeningPct"] = pct
            elif section == "reading":
                entry["readingRaw"] = row["raw_score"]
                entry["readingMax"] = row["max_score"]
                entry["readingPct"] = pct
        for detail in scored.get("items", []):
            key = f"{section}:{type_map.get(detail['itemId'], 'plain')}"
            bucket = by_type.setdefault(key, {"correct": 0, "total": 0})
            bucket["total"] += 1
            if detail.get("reason") == "correct":
                bucket["correct"] += 1

    def avg(values):
        if not values:
            return None
        return {
            "attempts": len(values),
            "avgRaw": round(sum(v["rawScore"] for v in values) / len(values), 1),
            "maxScore": max(v["maxScore"] for v in values),
            "partialAttempts": sum(1 for v in values if v["maxScore"] < 40),
        }

    trend = [trend_map[aid] for aid in sorted(trend_map.keys())][-20:]

    score_summary = build_score_summary(summary_rows)

    return {
        "completedAttempts": completed_count,
        "listening": avg(listening),
        "reading": avg(reading),
        "scoreSummary": score_summary,
        "writingAttempts": writing_count,
        "byType": [
            {"type": key, "correct": v["correct"], "total": v["total"], "accuracy": round(v["correct"] / v["total"] * 100, 1) if v["total"] else 0}
            for key, v in sorted(by_type.items())
        ],
        "trend": trend,
    }


def _index_paper_for_wrong_items(paper: dict[str, Any] | None) -> dict[str, Any]:
    paper = paper or {}
    return {
        "title": paper.get("title") or "",
        "items": all_items(paper),
        "type_map": {
            item["id"]: group.get("presentation", "plain")
            for group in paper.get("groups", [])
            for item in group.get("items", [])
        },
        "keys": paper.get("keys") or {},
        "review": paper.get("review") or {},
    }


def wrong_items(
    conn,
    limit: int = 50,
    offset: int = 0,
    section: str | None = None,
    dedup: bool = False,
    paper_id: str | None = None,
    qtype: str | None = None,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    live_ctx_cache: dict[int, dict[str, Any]] = {}
    current_snap_aid: int | None = None
    current_snap_ctx: dict[str, Any] | None = None
    candidates: list[dict[str, Any]] = []
    seen: dict[tuple[int, str, str, str], dict[str, Any]] = {}
    papers_seen: dict[str, str] = {}
    params: list[Any] = []
    section_clause = ""
    if section:
        section_clause = " AND r.section=?"
        params.append(section)
    rows = conn.execute(
        f"SELECT a.id AS attempt_id, a.paper_version_id, a.finished_at, pv.paper_id AS paper_id, p.title AS paper_title, "
        f"r.section, r.details_json "
        f"FROM attempts a "
        f"JOIN results r ON r.attempt_id=a.id "
        f"JOIN paper_versions pv ON pv.id=a.paper_version_id "
        f"JOIN papers p ON p.id=pv.paper_id "
        f"WHERE a.status='completed'{section_clause} ORDER BY a.id DESC",
        params,
    ).fetchall()
    for row in rows:
        scored = loads(row["details_json"], {})
        wrong_details = [d for d in scored.get("items", []) if d.get("reason") != "correct"]
        if not wrong_details:
            continue
        aid = int(row["attempt_id"])
        version_id = int(row["paper_version_id"])
        live_ctx = live_ctx_cache.get(version_id)
        if live_ctx is None:
            _prow, live_paper = get_paper_version(conn, version_id)
            live_ctx = _index_paper_for_wrong_items(live_paper)
            live_ctx_cache[version_id] = live_ctx

        if aid != current_snap_aid:
            snap_paper, _ = load_attempt_snapshot(conn, aid)
            current_snap_aid = aid
            current_snap_ctx = _index_paper_for_wrong_items(snap_paper) if snap_paper is not None else None

        src_ctx = current_snap_ctx if current_snap_ctx is not None else live_ctx
        has_snapshot = current_snap_ctx is not None
        items = src_ctx["items"]
        type_map = src_ctx["type_map"]
        keys = src_ctx["keys"]
        review_map = src_ctx["review"]
        paper_title = src_ctx["title"] or row["paper_title"]
        row_paper_id = row["paper_id"]

        for detail in wrong_details:
            item_id = detail["itemId"]
            question_type = type_map.get(item_id, "plain")
            papers_seen.setdefault(row_paper_id, paper_title)
            if paper_id and row_paper_id != paper_id:
                continue
            if qtype and question_type != qtype:
                continue
            item = items.get(item_id, {})
            key = keys.get(item_id, {})
            if dedup:
                dedup_key = (version_id, row["section"], item_id, item_dedup_signature(item, key))
                if dedup_key in seen:
                    seen[dedup_key]["wrongCount"] += 1
                    continue
            record = {
                "attemptId": aid,
                "paperId": row_paper_id,
                "paperVersionId": version_id,
                "paperTitle": paper_title,
                "finishedAt": row["finished_at"],
                "section": row["section"],
                "itemId": item_id,
                "questionType": question_type,
                "wrongCount": 1,
                "numbers": detail.get("numbers", []),
                "prompt": item.get("prompt", ""),
                "reason": detail.get("reason"),
                "_item": item,
                "_key": key,
                "_snapReview": review_map.get(item_id),
                "_liveCtx": live_ctx if has_snapshot else None,
                "_detail": detail,
            }
            if dedup:
                seen[dedup_key] = record
            candidates.append(record)

    total = len(candidates)
    sliced: list[dict[str, Any]] = []
    for record in candidates[offset : offset + limit]:
        item = record["_item"]
        key = record["_key"]
        detail = record["_detail"]
        item_id = record["itemId"]
        live_ref = record["_liveCtx"]
        if live_ref is not None:
            review_entry = resolve_compatible_review_entry(
                item,
                key,
                record["_snapReview"],
                live_ref["items"].get(item_id),
                live_ref["keys"].get(item_id),
                live_ref["review"].get(item_id),
            )
        else:
            review_entry = record["_snapReview"] if isinstance(record["_snapReview"], dict) else {}
        sliced.append(
            {
                "attemptId": record["attemptId"],
                "paperId": record["paperId"],
                "paperVersionId": record["paperVersionId"],
                "paperTitle": record["paperTitle"],
                "finishedAt": record["finishedAt"],
                "section": record["section"],
                "itemId": item_id,
                "questionType": record["questionType"],
                "wrongCount": record["wrongCount"],
                "numbers": record["numbers"],
                "prompt": record["prompt"],
                "reason": record["reason"],
                "userDisplay": _user_display(item, detail.get("userAnswer")),
                "correctAnswer": _correct_answer(item, key),
                "explanation": _format_review_explanation(review_entry, item, key, detail),
            }
        )
    papers_list = [{"paperId": pid, "paperTitle": title} for pid, title in papers_seen.items()]
    return {
        "items": sliced,
        "total": total,
        "limit": limit,
        "offset": offset,
        "papers": papers_list,
    }


def retry_items(
    conn,
    attempt_id: int | None,
    item_ids: list[str],
    timed: bool = True,
    version_id: int | None = None,
) -> int:
    if attempt_id is not None:
        original = attempt_row(conn, attempt_id)
        vid = original["paper_version_id"]
        _row, paper = get_paper_version(conn, vid)
        if not paper:
            _, paper = paper_for_attempt(conn, original)
        parent_id: int | None = attempt_id
    elif version_id is not None:
        row, paper = get_paper_version(conn, version_id)
        if not row or not paper:
            raise ApiError("试卷版本不存在", 404)
        vid = version_id
        parent_id = None
    else:
        raise ApiError("缺少 attemptId 或 versionId")

    items = all_items(paper)
    chosen = list(dict.fromkeys(x for x in item_ids if x in items))
    if not chosen:
        raise ApiError("请至少选择一个完整题目")
    sections = []
    for item_id in chosen:
        section = item_section(paper, item_id)
        if section and section not in sections:
            sections.append(section)
    if not sections:
        raise ApiError("题目不属于听力或阅读")
    chosen_set = set(chosen)
    part_ids: list[str] = []
    for part in paper.get("listening", {}).get("parts", []):
        for group in paper.get("groups", []):
            if group.get("id") in part.get("groupIds", []) and any(item["id"] in chosen_set for item in group.get("items", [])):
                part_ids.append(part["id"])
                break
    passage_ids: list[str] = []
    for passage in paper.get("reading", {}).get("passages", []):
        for group in paper.get("groups", []):
            if group.get("id") in passage.get("groupIds", []) and any(item["id"] in chosen_set for item in group.get("items", [])):
                passage_ids.append(passage["id"])
                break
    ordered = [s for s in SECTIONS if s in sections]
    return create_attempt(
        conn,
        vid,
        "practice",
        ordered,
        timed=timed,
        selection={"itemIds": chosen, "partIds": part_ids, "passageIds": passage_ids},
        parent_attempt_id=parent_id,
    )


def all_highlights(
    conn,
    *,
    search: str | None = None,
    color: str | None = None,
    paper_id: str | None = None,
    only_notes: bool = False,
    limit: int = 80,
    offset: int = 0,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), 5000))
    offset = max(0, int(offset))
    if color:
        color = normalize_annotation_color(color)

    repair_truncated_annotations(conn)

    paper_rows = conn.execute(
        "SELECT DISTINCT pv.paper_id AS paper_id, p.title AS paper_title "
        "FROM annotations an "
        "JOIN attempts a ON a.id=an.attempt_id "
        "JOIN paper_versions pv ON pv.id=a.paper_version_id "
        "JOIN papers p ON p.id=pv.paper_id "
        "ORDER BY p.title COLLATE NOCASE, pv.paper_id"
    ).fetchall()
    papers_list = [{"paperId": r["paper_id"], "paperTitle": r["paper_title"]} for r in paper_rows]

    where = []
    params: list[Any] = []
    if color:
        aliases = ANNOTATION_COLOR_GROUPS[color]
        where.append(f"an.color IN ({','.join('?' for _ in aliases)})")
        params.extend(aliases)
    if paper_id:
        where.append("pv.paper_id=?")
        params.append(paper_id)
    if only_notes:
        where.append("TRIM(an.note) != ''")
    term = (search or "").strip()
    if term:
        escaped = term.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        like = f"%{escaped}%"
        where.append("(an.quote LIKE ? ESCAPE '!' OR an.note LIKE ? ESCAPE '!' OR p.title LIKE ? ESCAPE '!')")
        params.extend((like, like, like))

    clause = ("WHERE " + " AND ".join(where)) if where else ""
    base_from = (
        "FROM annotations an "
        "JOIN attempts a ON a.id=an.attempt_id "
        "JOIN paper_versions pv ON pv.id=a.paper_version_id "
        "JOIN papers p ON p.id=pv.paper_id "
    )
    total = conn.execute(f"SELECT COUNT(*) AS c {base_from}{clause}", params).fetchone()["c"]
    rows = conn.execute(
        f"SELECT an.id, an.attempt_id, an.block_id, an.quote, an.note, an.color, "
        f"a.status AS attempt_status, COALESCE(a.finished_at, a.created_at) AS attempt_at, "
        f"pv.paper_id AS paper_id, pv.id AS paper_version_id, p.title AS paper_title "
        f"{base_from}{clause} ORDER BY an.id DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    ).fetchall()
    items = [
        {
            "id": r["id"],
            "attemptId": r["attempt_id"],
            "attemptStatus": r["attempt_status"],
            "paperId": r["paper_id"],
            "paperVersionId": r["paper_version_id"],
            "paperTitle": r["paper_title"],
            "blockId": r["block_id"],
            "quote": r["quote"],
            "note": r["note"],
            "color": ANNOTATION_COLOR_ALIASES.get(r["color"], "yellow"),
            "attemptAt": r["attempt_at"],
        }
        for r in rows
    ]
    return {"items": items, "total": total, "limit": limit, "offset": offset, "papers": papers_list}


def export_highlights_csv(
    conn,
    *,
    search: str | None = None,
    color: str | None = None,
    paper_id: str | None = None,
    only_notes: bool = False,
) -> str:
    data = all_highlights(
        conn,
        search=search,
        color=color,
        paper_id=paper_id,
        only_notes=only_notes,
        limit=5000,
        offset=0,
    )
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf)
    writer.writerow(["Front", "Back", "Paper", "Color"])
    for item in data["items"]:
        writer.writerow([item["quote"], item["note"], item["paperTitle"], item["color"]])
    return buf.getvalue()


_SYN_ARROW_RE = re.compile(r"\s*(?:⇄|↔|→|->|=>)\s*")


def _extract_synonym_pairs(explanation: str) -> list[tuple[str, str]]:
    """Extract (question_term, passage_paraphrase) pairs from `【同义替换】` lines."""
    if not explanation or "【同义替换】" not in explanation:
        return []
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for raw_line in explanation.splitlines():
        if "【同义替换】" not in raw_line:
            continue
        body = raw_line.split("【同义替换】", 1)[1].strip()
        for seg in re.split(r"[；;]+", body):
            seg = seg.strip().rstrip("。.;；")
            if not seg or not _SYN_ARROW_RE.search(seg):
                continue
            left, right = _SYN_ARROW_RE.split(seg, maxsplit=1)
            left = left.strip()
            right = right.strip().rstrip("。.;；")
            if not left or not right:
                continue
            key = (left.casefold(), right.casefold())
            if key in seen:
                continue
            seen.add(key)
            pairs.append((left, right))
    return pairs


def _wrong_item_counts(conn) -> dict[tuple[str, str], int]:
    rows = conn.execute(
        "SELECT pv.paper_id AS paper_id, r.details_json AS details_json "
        "FROM results r "
        "JOIN attempts a ON a.id = r.attempt_id "
        "JOIN paper_versions pv ON pv.id = a.paper_version_id "
        "WHERE a.status=? AND r.section IN ('listening','reading')",
        (STATUS_COMPLETED,),
    ).fetchall()
    counts: dict[tuple[str, str], int] = {}
    for row in rows:
        details = loads(row["details_json"], {})
        pid = str(row["paper_id"])
        for detail in details.get("items") or []:
            iid = detail.get("itemId")
            if iid and detail.get("reason") != "correct":
                k = (pid, str(iid))
                counts[k] = counts.get(k, 0) + 1
    return counts


def synonym_cards(
    conn,
    *,
    search: str | None = None,
    section: str | None = None,
    paper_id: str | None = None,
    only_wrong: bool = False,
    limit: int = 80,
    offset: int = 0,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), 5000))
    offset = max(0, int(offset))
    if section and section not in ("listening", "reading"):
        raise ApiError("模块参数必须是 listening 或 reading")

    paper_rows = conn.execute(
        "SELECT pv.id AS version_id, pv.paper_id AS paper_id, p.title AS paper_title "
        "FROM paper_versions pv "
        "JOIN papers p ON p.id = pv.paper_id "
        "WHERE p.archived_at IS NULL "
        "AND pv.id = (SELECT MAX(pv2.id) FROM paper_versions pv2 WHERE pv2.paper_id = pv.paper_id) "
        "ORDER BY p.title COLLATE NOCASE, pv.paper_id"
    ).fetchall()

    wrong_counts = _wrong_item_counts(conn)
    term = (search or "").strip().casefold()
    all_cards: list[dict[str, Any]] = []
    papers_list: list[dict[str, str]] = []
    listening_total = 0
    reading_total = 0
    wrong_total = 0

    for row in paper_rows:
        pid = str(row["paper_id"])
        title = str(row["paper_title"])
        _, paper = get_paper_version(conn, int(row["version_id"]))
        if not paper:
            continue
        review_map = paper.get("review", {})
        paper_has_cards = False
        for sec in ("listening", "reading"):
            for _group, item in section_items(paper, sec):
                iid = item.get("id")
                if not iid:
                    continue
                rev = review_map.get(iid) or {}
                pairs = _extract_synonym_pairs(str(rev.get("explanation") or ""))
                if not pairs:
                    continue
                paper_has_cards = True
                nums = [int(n) for n in (item.get("numbers") or [])]
                w_count = wrong_counts.get((pid, str(iid)), 0)
                for pair_idx, (left, right) in enumerate(pairs):
                    if sec == "listening":
                        listening_total += 1
                    else:
                        reading_total += 1
                    if w_count > 0:
                        wrong_total += 1
                    if section and sec != section:
                        continue
                    if paper_id and pid != paper_id:
                        continue
                    if only_wrong and w_count <= 0:
                        continue
                    if term:
                        q_label = " ".join(f"q{n}" for n in nums)
                        hay = f"{left}\n{right}\n{title}\n{q_label}".casefold()
                        if term not in hay:
                            continue
                    all_cards.append({
                        "id": f"{pid}:{iid}:{pair_idx}",
                        "paperId": pid,
                        "paperTitle": title,
                        "section": sec,
                        "itemId": iid,
                        "numbers": nums,
                        "questionTerm": left,
                        "passageTerm": right,
                        "wrongCount": w_count,
                    })
        if paper_has_cards:
            papers_list.append({"paperId": pid, "paperTitle": title})

    total = len(all_cards)
    return {
        "items": all_cards[offset : offset + limit],
        "total": total,
        "limit": limit,
        "offset": offset,
        "papers": papers_list,
        "stats": {
            "listeningTotal": listening_total,
            "readingTotal": reading_total,
            "wrongTotal": wrong_total,
        },
    }


def export_synonyms_csv(
    conn,
    *,
    search: str | None = None,
    section: str | None = None,
    paper_id: str | None = None,
    only_wrong: bool = False,
) -> str:
    data = synonym_cards(
        conn,
        search=search,
        section=section,
        paper_id=paper_id,
        only_wrong=only_wrong,
        limit=5000,
        offset=0,
    )
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf)
    writer.writerow(["Question Term", "Paraphrase", "Section", "Paper", "Question"])
    for item in data["items"]:
        nums = item.get("numbers") or []
        q_str = f"Q{nums[0]}" if len(nums) == 1 else (f"Q{nums[0]}-{nums[-1]}" if nums else item["itemId"])
        writer.writerow([item["questionTerm"], item["passageTerm"], item["section"], item["paperTitle"], q_str])
    return buf.getvalue()


def get_review_position(conn, attempt_id: int, section: str | None = None) -> dict[str, Any]:
    attempt_row(conn, attempt_id)
    positions = _review_positions(conn, attempt_id)
    if section:
        if section not in ("listening", "reading"):
            raise ApiError("复盘模块必须是 listening 或 reading")
        return {"position": positions.get(section)}
    return {"positions": positions}


def put_review_position(conn, attempt_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    attempt = attempt_row(conn, attempt_id)
    if attempt["status"] != STATUS_COMPLETED:
        raise ApiError("完成考试后才能保存复盘进度", 409)
    section = str(payload.get("section") or "").strip()
    if section not in ("listening", "reading"):
        raise ApiError("复盘模块必须是 listening 或 reading")
    part_index = max(0, _as_int(payload.get("partIndex", 0), "partIndex"))
    anchor_type = str(payload.get("anchorType") or "part")[:40]
    anchor_id = str(payload.get("anchorId") or "")[:120]
    raw_q = payload.get("qNum")
    q_num = _as_int(raw_q, "qNum") if raw_q is not None and raw_q != "" else None
    label = str(payload.get("label") or "")[:200]
    scroll_y = max(0.0, _as_float(payload.get("scrollY", 0), "scrollY"))
    updated_at = iso()
    with write_tx(conn):
        conn.execute(
            "INSERT INTO review_positions(attempt_id, section, part_index, anchor_type, anchor_id, q_num, label, scroll_y, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(attempt_id, section) DO UPDATE SET "
            "part_index=excluded.part_index, anchor_type=excluded.anchor_type, anchor_id=excluded.anchor_id, "
            "q_num=excluded.q_num, label=excluded.label, scroll_y=excluded.scroll_y, updated_at=excluded.updated_at",
            (attempt_id, section, part_index, anchor_type, anchor_id, q_num, label, scroll_y, updated_at),
        )
    return {"position": _review_positions(conn, attempt_id).get(section)}


def delete_review_position(conn, attempt_id: int, section: str | None = None) -> dict[str, Any]:
    attempt_row(conn, attempt_id)
    with write_tx(conn):
        if section:
            if section not in ("listening", "reading"):
                raise ApiError("复盘模块必须是 listening 或 reading")
            conn.execute(
                "DELETE FROM review_positions WHERE attempt_id=? AND section=?",
                (attempt_id, section),
            )
        else:
            conn.execute("DELETE FROM review_positions WHERE attempt_id=?", (attempt_id,))
    return {"cleared": True}


def latest_review_position(conn, attempt_id: int | None = None) -> dict[str, Any] | None:
    params: list[Any] = [STATUS_COMPLETED]
    extra = ""
    if attempt_id is not None:
        extra = " AND rp.attempt_id=?"
        params.append(int(attempt_id))
    row = conn.execute(
        "SELECT rp.*, pv.paper_id AS paper_id, p.title AS paper_title "
        "FROM review_positions rp "
        "JOIN attempts a ON a.id = rp.attempt_id "
        "JOIN paper_versions pv ON pv.id = a.paper_version_id "
        "JOIN papers p ON p.id = pv.paper_id "
        f"WHERE a.status=?{extra} "
        "ORDER BY rp.updated_at DESC, rp.id DESC LIMIT 1",
        params,
    ).fetchone()
    if not row:
        return None
    return {
        "attemptId": row["attempt_id"],
        "paperId": row["paper_id"],
        "paperTitle": row["paper_title"],
        "section": row["section"],
        "partIndex": int(row["part_index"] or 0),
        "anchorType": row["anchor_type"] or "part",
        "anchorId": row["anchor_id"] or "",
        "qNum": row["q_num"],
        "label": row["label"] or "",
        "scrollY": float(row["scroll_y"] or 0),
        "updatedAt": row["updated_at"],
    }


# ---------------------------------------------------------------- annotations/settings


def _runs_text(runs: list[dict[str, Any]] | None) -> str:
    return "".join(run.get("text", "") for run in (runs or []) if isinstance(run, dict))


def _block_text(block: dict[str, Any]) -> str:
    """Return the textContent produced by renderBlock for annotatable blocks."""
    kind = block.get("type")
    if kind == "table":
        return "".join(
            _runs_text(cell.get("runs", []))
            for row in block.get("rows", [])
            for cell in row
            if isinstance(cell, dict)
        )
    if kind == "flow":
        nodes = block.get("nodes", [])
        return "↓".join(
            str(node.get("label") or node.get("id") or "") + _runs_text(node.get("runs", []))
            for node in nodes
            if isinstance(node, dict)
        )
    if kind == "image":
        return str(block.get("alt") or "")
    if kind == "diagram":
        return ""
    return _runs_text(block.get("runs", []))


def _block_texts(paper: dict[str, Any]) -> dict[str, str]:
    out = {}
    for passage in paper.get("reading", {}).get("passages", []):
        for block in passage.get("blocks", []):
            out[block["id"]] = _block_text(block)
    for task in paper.get("writing", {}).get("tasks", []):
        for block in task.get("blocks", []):
            out[block["id"]] = _block_text(block)
    for block in paper.get("transcript", []):
        out[block["id"]] = _block_text(block)
    for group in paper.get("groups", []):
        out[f"group:{group['id']}"] = str(group.get("instruction") or "")
        for block in group.get("blocks", []):
            out[block["id"]] = _block_text(block)
        for item in group.get("items", []):
            out[f"question:{item['id']}"] = str(item.get("prompt") or "")
            for option in item.get("options", []):
                option_id = str(option.get("id") or "")
                if option_id:
                    out[f"question-option:{item['id']}:{option_id}"] = str(option.get("text") or "")
        # Matching groups show one shared option bank above their questions.
        for option in (group.get("items") or [{}])[0].get("options", []):
            option_id = str(option.get("id") or "")
            if option_id:
                out[f"question-bank:{group['id']}:{option_id}"] = str(option.get("text") or "")
    return out


def put_annotations(conn, attempt_id: int, operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    attempt = attempt_row(conn, attempt_id)
    _, paper = paper_for_attempt(conn, attempt)
    texts = _block_texts(paper)
    with write_tx(conn):
        for op in operations:
            action = op.get("op")
            if action == "add":
                block_id = op.get("blockId")
                if block_id not in texts:
                    raise ApiError(f"段落不存在：{block_id}")
                start = _as_int(op.get("startOffset", 0), "startOffset")
                end = _as_int(op.get("endOffset", 0), "endOffset")
                text = texts[block_id]
                if start < 0 or end <= start or end > _utf16_offset(text, len(text)):
                    raise ApiError("高亮范围非法")
                start_index = _utf16_index(text, start)
                end_index = _utf16_index(text, end)
                start_index, end_index = expand_to_word_bounds(text, start_index, end_index)
                start = _utf16_offset(text, start_index)
                end = _utf16_offset(text, end_index)
                if op.get("quote") and op["quote"] != text[start_index:end_index]:
                    snapped = text[start_index:end_index]
                    if op["quote"] not in snapped and snapped not in str(op.get("quote") or ""):
                        raise ApiError("高亮文本与原文不一致")
                color = normalize_annotation_color(op.get("color", "yellow"))
                conn.execute(
                    "INSERT INTO annotations(attempt_id,block_id,start_offset,end_offset,quote,note,color) VALUES(?,?,?,?,?,?,?)",
                    (attempt_id, block_id, start, end, text[start_index:end_index], str(op.get("note", ""))[:2000], color),
                )
            elif action == "update":
                annotation_id = _as_int(op.get("id", 0), "id")
                color = normalize_annotation_color(op.get("color", "yellow"))
                conn.execute(
                    "UPDATE annotations SET note=?, color=? WHERE id=? AND attempt_id=?",
                    (str(op.get("note", ""))[:2000], color, annotation_id, attempt_id),
                )
            elif action == "delete":
                annotation_id = _as_int(op.get("id", 0), "id")
                conn.execute("DELETE FROM annotations WHERE id=? AND attempt_id=?", (annotation_id, attempt_id))
            else:
                raise ApiError("未知标注操作")
    return _annotations(conn, attempt_id)


def put_view(conn, attempt_id: int, payload: dict[str, Any]) -> None:
    attempt = attempt_row(conn, attempt_id)
    if attempt["status"] == STATUS_COMPLETED:
        raise ApiError("考试已完成", 409)
    part_id = str(payload.get("partId") or "")
    if not part_id:
        raise ApiError("partId 不能为空")
    with write_tx(conn):
        conn.execute(
            "INSERT INTO view_positions(attempt_id,part_id,left_scroll,right_scroll,focused_item) VALUES(?,?,?,?,?) "
            "ON CONFLICT(attempt_id,part_id) DO UPDATE SET left_scroll=excluded.left_scroll, right_scroll=excluded.right_scroll, focused_item=excluded.focused_item",
            (attempt_id, part_id, _as_float(payload.get("leftScroll", 0), "leftScroll"), _as_float(payload.get("rightScroll", 0), "rightScroll"), payload.get("focusedItem")),
        )


def essay_revisions(conn, attempt_id: int) -> list[dict[str, Any]]:
    return [
        {"id": r["id"], "taskId": r["task_id"], "text": r["text"], "note": r["note"], "createdAt": r["created_at"]}
        for r in conn.execute("SELECT * FROM essay_revisions WHERE attempt_id=? ORDER BY id", (attempt_id,))
    ]


def add_essay_revision(conn, attempt_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    attempt = attempt_row(conn, attempt_id)
    if attempt["status"] != STATUS_COMPLETED:
        raise ApiError("完成考试后才能新建修改稿", 409)
    _, paper = paper_for_attempt(conn, attempt)
    task_id = payload.get("taskId")
    task = next((t for t in paper.get("writing", {}).get("tasks", []) if t.get("id") == task_id), None)
    if not task:
        raise ApiError("写作任务不存在")
    text = payload.get("text", "")
    if not isinstance(text, str) or len(text) > 50000:
        raise ApiError("修改稿内容非法")
    note = str(payload.get("note", ""))[:2000]
    created_at = iso()
    with write_tx(conn):
        cur = conn.execute(
            "INSERT INTO essay_revisions(attempt_id,task_id,text,note,created_at) VALUES(?,?,?,?,?)",
            (attempt_id, task_id, text, note, created_at),
        )
        revision_id = int(cur.lastrowid)
    return {"id": revision_id, "taskId": task_id, "text": text, "note": note, "createdAt": created_at}


def update_essay_revision(conn, attempt_id: int, revision_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    attempt = attempt_row(conn, attempt_id)
    if attempt["status"] != STATUS_COMPLETED:
        raise ApiError("完成考试后才能编辑修改稿", 409)
    text = payload.get("text", "")
    if not isinstance(text, str) or len(text) > 50000:
        raise ApiError("修改稿内容非法")
    note = str(payload.get("note", ""))[:2000]
    with write_tx(conn):
        cur = conn.execute(
            "UPDATE essay_revisions SET text=?, note=? WHERE id=? AND attempt_id=?",
            (text, note, revision_id, attempt_id),
        )
        if cur.rowcount != 1:
            raise ApiError("修改稿不存在", 404)
        row = conn.execute("SELECT * FROM essay_revisions WHERE id=? AND attempt_id=?", (revision_id, attempt_id)).fetchone()
    return {"id": row["id"], "taskId": row["task_id"], "text": row["text"], "note": row["note"], "createdAt": row["created_at"]}


def delete_essay_revision(conn, attempt_id: int, revision_id: int) -> dict[str, Any]:
    attempt = attempt_row(conn, attempt_id)
    if attempt["status"] != STATUS_COMPLETED:
        raise ApiError("完成考试后才能删除修改稿", 409)
    with write_tx(conn):
        cur = conn.execute("DELETE FROM essay_revisions WHERE id=? AND attempt_id=?", (revision_id, attempt_id))
        if cur.rowcount != 1:
            raise ApiError("修改稿不存在", 404)
    return {"deleted": True, "id": revision_id}


def export_writing_markdown(conn, attempt_id: int, task_id: str | None = None) -> str:
    rep = report(conn, attempt_id)
    paper = rep["paper"]
    all_tasks = paper.get("writing", {}).get("tasks", [])
    selected_ids = set(rep["attempt"].get("selection", {}).get("taskIds") or [])
    tasks = [t for t in all_tasks if not selected_ids or t.get("id") in selected_ids]
    if task_id:
        tasks = [t for t in tasks if t.get("id") == task_id]
        if not tasks:
            raise ApiError("写作任务不存在", 404)
    if not tasks:
        raise ApiError("本场考试不包含写作任务", 404)

    lines = [
        f"# {paper.get('title') or 'IELTS Writing'} · Writing 作文记录",
        "",
        f"- 完成时间：{rep['attempt'].get('finishedAt') or '—'}",
        "- 说明：本软件不对雅思写作自动打分；以下保留考场原稿与人工修改稿。",
        "",
    ]
    revisions = rep.get("essayRevisions", [])
    essays = rep.get("essays", {})
    for task in tasks:
        idx = all_tasks.index(task) + 1
        tid = task.get("id")
        min_words = task.get("minWords") or 150
        lines.extend([f"## Task {idx}（建议至少 {min_words} 词）", ""])
        for block in task.get("blocks", []):
            if block.get("type") == "image":
                alt = str(block.get("alt") or "chart")
                lines.append(f"![{alt}](image:{block.get('assetId', '')})")
            else:
                text = _block_text(block).strip()
                if text:
                    lines.append(f"> {text}")
        lines.append("")
        essay = essays.get(tid) or {}
        orig_text = essay.get("text") or ""
        orig_words = essay.get("wordCount") if essay.get("wordCount") is not None else word_count(orig_text)
        lines.extend([f"### 考场原稿（{orig_words} 词）", "", orig_text if orig_text.strip() else "（未作答）", ""])
        task_revs = [r for r in revisions if r.get("taskId") == tid]
        if task_revs:
            lines.extend(["### 修改稿", ""])
            for rev_i, rev in enumerate(task_revs, 1):
                rev_text = rev.get("text") or ""
                lines.append(f"#### 修改稿 #{rev_i}（{word_count(rev_text)} 词 · {rev.get('createdAt') or '—'}）")
                if rev.get("note"):
                    lines.append(f"- 备注：{rev['note']}")
                lines.extend(["", rev_text if rev_text.strip() else "（空）", ""])
    return "\n".join(lines).rstrip() + "\n"


def archive_paper(conn, paper_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT id, title FROM papers WHERE id=?", (paper_id,)).fetchone()
    if not row:
        raise ApiError("试卷不存在", 404)
    running = conn.execute(
        "SELECT 1 FROM attempts a JOIN paper_versions pv ON pv.id=a.paper_version_id "
        "WHERE pv.paper_id=? AND a.status='running' LIMIT 1",
        (paper_id,),
    ).fetchone()
    if running:
        raise ApiError("该试卷有正在进行的考试，请先完成或中断后再归档", 409)
    ts = iso()
    with write_tx(conn):
        conn.execute("UPDATE papers SET archived_at=? WHERE id=?", (ts, paper_id))
    return {"paperId": paper_id, "archived": True, "archivedAt": ts}


def restore_paper(conn, paper_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT id FROM papers WHERE id=?", (paper_id,)).fetchone()
    if not row:
        raise ApiError("试卷不存在", 404)
    with write_tx(conn):
        conn.execute("UPDATE papers SET archived_at=NULL WHERE id=?", (paper_id,))
    return {"paperId": paper_id, "archived": False}


DEFAULT_SETTINGS = {"fontSize": 17, "volume": 0.8, "theme": "light", "readingFont": "sans"}
VALID_THEMES = {"light", "paper", "dark", "contrast"}
VALID_READING_FONTS = {"sans", "serif"}


def get_settings(conn) -> dict[str, Any]:
    from db import get_setting

    out = dict(DEFAULT_SETTINGS)
    for key in DEFAULT_SETTINGS:
        value = get_setting(conn, key, None)
        if value is not None:
            out[key] = value
    return out


def put_settings(conn, payload: dict[str, Any]) -> dict[str, Any]:
    out = get_settings(conn)
    if "fontSize" in payload:
        try:
            size = int(payload["fontSize"])
        except (TypeError, ValueError):
            raise ApiError("fontSize 非法")
        if size < 14 or size > 22:
            raise ApiError("fontSize 必须在 14-22 之间")
        out["fontSize"] = size
    if "volume" in payload:
        try:
            volume = float(payload["volume"])
        except (TypeError, ValueError):
            raise ApiError("volume 非法")
        if not 0 <= volume <= 1:
            raise ApiError("volume 必须在 0-1 之间")
        out["volume"] = volume
    if "theme" in payload:
        theme = str(payload["theme"] or "").strip()
        if theme not in VALID_THEMES:
            raise ApiError("theme 必须是 light、paper、dark 或 contrast")
        out["theme"] = theme
    if "readingFont" in payload:
        reading_font = str(payload["readingFont"] or "").strip()
        if reading_font not in VALID_READING_FONTS:
            raise ApiError("readingFont 必须是 sans 或 serif")
        out["readingFont"] = reading_font
    with write_tx(conn):
        for key, value in out.items():
            conn.execute(
                "INSERT INTO settings(key,value_json) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                (key, dumps(value)),
            )
    return out
