"""Import small, user-authored JSON Speaking question packs."""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

import db

PACK_FORMAT = "ielts-speaking-question-pack"
PACK_VERSION = 1


def _text(value: Any, field: str, maximum: int, *, required: bool = True) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{field} is required")
    if len(value) > maximum:
        raise ValueError(f"{field} must be {maximum} characters or fewer")
    return value


def _array(value: Any, field: str, maximum: int) -> list:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} must be a non-empty array")
    if len(value) > maximum:
        raise ValueError(f"{field} may contain at most {maximum} items")
    if any(not isinstance(item, dict) for item in value):
        raise ValueError(f"each {field} item must be an object")
    return value


def _normalize_pack(payload: Any) -> tuple[str, str, list[dict[str, str]], list[dict[str, Any]]]:
    if not isinstance(payload, dict):
        raise ValueError("question pack must be a JSON object")
    if payload.get("format") != PACK_FORMAT:
        raise ValueError(f"format must be '{PACK_FORMAT}'")
    if payload.get("version") != PACK_VERSION:
        raise ValueError(f"version must be {PACK_VERSION}")
    title = _text(payload.get("title"), "title", 100)
    pack_id = payload.get("packId")
    if pack_id is not None:
        pack_id = _text(pack_id, "packId", 100)

    raw_topics = _array(payload.get("topics"), "topics", 100)
    topics: list[dict[str, str]] = []
    topic_keys: set[str] = set()
    for topic in raw_topics:
        key = _text(topic.get("id"), "topic.id", 100)
        if key in topic_keys:
            raise ValueError(f"duplicate topic id: {key}")
        topic_keys.add(key)
        topics.append({"key": key, "title": _text(topic.get("title"), "topic.title", 120)})

    raw_questions = _array(payload.get("questions"), "questions", 1000)
    questions: list[dict[str, Any]] = []
    question_keys: set[str] = set()
    for question in raw_questions:
        key = _text(question.get("id"), "question.id", 100)
        if key in question_keys:
            raise ValueError(f"duplicate question id: {key}")
        question_keys.add(key)
        topic_key = _text(question.get("topicId"), "question.topicId", 100)
        if topic_key not in topic_keys:
            raise ValueError(f"question '{key}' references unknown topic '{topic_key}'")
        part = question.get("part")
        if isinstance(part, bool) or not isinstance(part, int) or part not in (1, 2, 3):
            raise ValueError(f"question '{key}' part must be 1, 2 or 3")
        prompt = _text(question.get("prompt"), f"question '{key}' prompt", 5000)
        cue = question.get("cue", [])
        if not isinstance(cue, list) or any(not isinstance(point, str) for point in cue):
            raise ValueError(f"question '{key}' cue must be a list of text")
        cue = [_text(point, f"question '{key}' cue point", 200) for point in cue if point.strip()]
        if len(cue) > 8:
            raise ValueError(f"question '{key}' may have at most eight cue points")
        if part != 2 and cue:
            raise ValueError(f"question '{key}' cue points are only supported for Part 2")
        questions.append({
            "key": key,
            "topic_key": topic_key,
            "part": part,
            "prompt": prompt,
            "cue": cue,
        })

    if pack_id is None:
        identity_data = {
            "title": title,
            "topics": sorted(topic_keys),
            "questions": sorted(question_keys),
        }
        identity_json = json.dumps(identity_data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        pack_id = hashlib.sha256(identity_json.encode("utf-8")).hexdigest()[:32]
    return pack_id, title, topics, questions


def _stable_id(pack_id: str, kind: str, key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"ielts-speaking-pack:{pack_id}:{kind}:{key}"))


def import_question_pack(conn, payload: Any) -> dict[str, Any]:
    """Validate a complete pack, then atomically insert or update its rows.

    A stable ``packId`` plus per-topic/per-question IDs makes re-imports update
    the same rows. If ``packId`` is omitted, a stable ID is derived from the
    pack title and its topic/question keys. User preference fields survive.
    """
    pack_id, title, topics, questions = _normalize_pack(payload)
    topic_ids = {item["key"]: _stable_id(pack_id, "topic", item["key"]) for item in topics}
    question_ids = {item["key"]: _stable_id(pack_id, "question", item["key"]) for item in questions}
    topics_created = topics_updated = questions_created = questions_updated = 0

    with db.write_tx(conn):
        for topic in topics:
            topic_id = topic_ids[topic["key"]]
            existing = conn.execute(
                "SELECT source, source_id FROM speaking_topics WHERE id=?", (topic_id,)
            ).fetchone()
            if existing and (existing["source"] != "custom-pack" or existing["source_id"] != f"{pack_id}:{topic['key']}"):
                raise ValueError("question pack topic ID conflicts with an existing topic")
            topics_updated += int(existing is not None)
            topics_created += int(existing is None)
            conn.execute(
                """INSERT INTO speaking_topics (id, title, source, source_id, metadata_json)
                   VALUES (?, ?, 'custom-pack', ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     title=excluded.title, metadata_json=excluded.metadata_json""",
                (
                    topic_id,
                    topic["title"],
                    f"{pack_id}:{topic['key']}",
                    db.dumps({"packId": pack_id, "packTitle": title}),
                ),
            )

        for question in questions:
            question_id = question_ids[question["key"]]
            existing = conn.execute(
                "SELECT is_custom FROM speaking_questions WHERE id=?", (question_id,)
            ).fetchone()
            if existing and not existing["is_custom"]:
                raise ValueError("question pack question ID conflicts with a source question")
            questions_updated += int(existing is not None)
            questions_created += int(existing is None)
            values = (
                topic_ids[question["topic_key"]],
                question["part"],
                question["prompt"],
                db.dumps(question["cue"]),
                question_id,
            )
            if existing:
                conn.execute(
                    """UPDATE speaking_questions
                       SET topic_id=?, part=?, prompt=?, cue_json=?, reference_json='{}',
                           prompt_asset_id=NULL, source_url=NULL, source_date=NULL
                       WHERE id=? AND is_custom=1""",
                    values,
                )
            else:
                conn.execute(
                    """INSERT INTO speaking_questions
                       (id, topic_id, part, prompt, cue_json, reference_json, is_custom)
                       VALUES (?, ?, ?, ?, ?, '{}', 1)""",
                    (question_id, *values[:4]),
                )

    return {
        "packId": pack_id,
        "title": title,
        "topicsCreated": topics_created,
        "topicsUpdated": topics_updated,
        "questionsCreated": questions_created,
        "questionsUpdated": questions_updated,
    }
