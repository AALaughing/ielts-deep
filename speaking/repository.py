"""SQLite persistence for Speaking practice sessions and answers."""
from __future__ import annotations

import uuid
import random
from typing import Any

import db
from .media import resolve_data_asset


def _id() -> str:
    return str(uuid.uuid4())


def create_session(
    conn,
    mode: str,
    *,
    status: str = "draft",
    parent_id: str | None = None,
    plan: dict[str, Any] | None = None,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if mode not in {"practice", "mock"}:
        raise ValueError("mode must be 'practice' or 'mock'")
    if status not in {"draft", "running", "completed", "aborted"}:
        raise ValueError("invalid Speaking session status")
    session_id = _id()
    created_at = db.iso()
    with db.write_tx(conn):
        conn.execute(
            """INSERT INTO speaking_sessions
               (id, mode, status, parent_id, plan_json, state_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                session_id, mode, status, parent_id,
                db.dumps(plan or {}), db.dumps(state or {}), created_at,
            ),
        )
    return get_session(conn, session_id)


def get_session(conn, session_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM speaking_sessions WHERE id=?", (session_id,)
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["plan"] = db.loads(result.pop("plan_json"), {})
    result["state"] = db.loads(result.pop("state_json"), {})
    return result


def create_answer(
    conn,
    session_id: str,
    *,
    ordinal: int,
    question_snapshot: dict[str, Any],
    input_type: str = "text",
    question_id: str | None = None,
) -> dict[str, Any]:
    if input_type not in {"text", "audio"}:
        raise ValueError("input_type must be 'text' or 'audio'")
    if ordinal < 0:
        raise ValueError("ordinal must be non-negative")
    answer_id = _id()
    with db.write_tx(conn):
        conn.execute(
            """INSERT INTO speaking_answers
               (id, session_id, question_id, ordinal, question_snapshot_json, input_type)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                answer_id, session_id, question_id, ordinal,
                db.dumps(question_snapshot), input_type,
            ),
        )
    return get_answer(conn, answer_id)


def create_practice_session(conn, question: dict[str, Any]) -> dict[str, Any]:
    """Create the one-question practice session and its text answer draft."""
    with db.write_tx(conn):
        session = create_session(
            conn,
            "practice",
            status="running",
            plan={"questionId": question["id"]},
            state={},
        )
        answer = create_answer(
            conn,
            session["id"],
            ordinal=0,
            question_id=question["id"],
            question_snapshot={
                "id": question["id"],
                "part": question["part"],
                "topicTitle": question["topicTitle"],
                "prompt": question["prompt"],
                "cue": question["cue"],
            },
            input_type="text",
        )
        conn.execute(
            "UPDATE speaking_sessions SET state_json=?, started_at=? WHERE id=?",
            (db.dumps({"currentAnswerId": answer["id"]}), db.iso(), session["id"]),
        )
    return get_session_detail(conn, session["id"])


def create_retry_session(conn, parent_session_id: str, answer_id: str) -> dict[str, Any]:
    """Start a new one-question practice attempt while preserving its source attempt."""
    parent = get_session(conn, parent_session_id)
    if parent is None:
        raise LookupError("Speaking session not found")
    if parent["mode"] != "practice":
        raise ValueError("only a single-question practice can be retried")
    row = conn.execute(
        """SELECT id,session_id,question_id,question_snapshot_json,submitted_at
           FROM speaking_answers WHERE id=? AND session_id=?""",
        (answer_id, parent_session_id),
    ).fetchone()
    if row is None:
        raise LookupError("Speaking answer not found")
    if not row["submitted_at"]:
        raise ValueError("submit the answer before starting a retry")
    snapshot = db.loads(row["question_snapshot_json"], {})
    if not isinstance(snapshot, dict) or not snapshot.get("prompt"):
        raise ValueError("the original question snapshot is unavailable")

    session_id = _id()
    retry_answer_id = _id()
    created_at = db.iso()
    question_id = row["question_id"]
    with db.write_tx(conn):
        conn.execute(
            """INSERT INTO speaking_sessions
               (id,mode,status,parent_id,plan_json,state_json,created_at,started_at)
               VALUES(?, 'practice', 'running', ?, ?, ?, ?, ?)""",
            (
                session_id, parent_session_id,
                db.dumps({"questionId": question_id}),
                db.dumps({"currentAnswerId": retry_answer_id, "retryOfAnswerId": answer_id}),
                created_at, created_at,
            ),
        )
        conn.execute(
            """INSERT INTO speaking_answers
               (id,session_id,question_id,ordinal,question_snapshot_json,input_type)
               VALUES(?,?,?,?,?, 'text')""",
            (retry_answer_id, session_id, question_id, 0, db.dumps(snapshot)),
        )
    return get_session_detail(conn, session_id)


def get_session_detail(conn, session_id: str) -> dict[str, Any] | None:
    session = get_session(conn, session_id)
    if session is None:
        return None
    rows = conn.execute(
        "SELECT * FROM speaking_answers WHERE session_id=? ORDER BY ordinal, id",
        (session_id,),
    ).fetchall()
    answers = []
    for row in rows:
        answers.append({
            "id": row["id"],
            "questionId": row["question_id"],
            "ordinal": row["ordinal"],
            "questionSnapshot": db.loads(row["question_snapshot_json"], {}),
            "inputType": row["input_type"],
            "draftText": row["draft_text"],
            "submittedText": row["submitted_text"],
            "submittedAt": row["submitted_at"],
            "audioUrl": f"/api/speaking/answers/{row['id']}/audio" if row["audio_path"] else None,
            "durationMs": row["duration_ms"],
            "prepNotes": row["prep_notes"],
            "transcriptRaw": row["transcript_raw"],
            "transcriptCorrected": row["transcript_corrected"],
            "asrSegments": db.loads(row["asr_segments_json"], []),
            "asrMetadata": db.loads(row["asr_metadata_json"], {}),
        })
    session["answers"] = answers
    session["report"] = get_latest_feedback_report(conn, session_id)
    session["messages"] = (
        get_feedback_messages(conn, session_id, session["report"]["id"])
        if session["report"] else []
    )
    retry_of_answer_id = session["state"].get("retryOfAnswerId")
    session["retryComparison"] = (
        get_retry_comparison(conn, session, retry_of_answer_id)
        if isinstance(retry_of_answer_id, str) else None
    )
    return session


def list_sessions(
    conn,
    *,
    mode: str | None = None,
    status: str | None = None,
    limit: int = 25,
    offset: int = 0,
) -> dict[str, Any]:
    """List local Speaking history with counts, newest activity first."""
    clauses = []
    params: list[Any] = []
    if mode is not None:
        clauses.append("s.mode=?")
        params.append(mode)
    if status is not None:
        clauses.append("s.status=?")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = conn.execute(
        f"SELECT COUNT(*) AS n FROM speaking_sessions s {where}", params
    ).fetchone()["n"]
    rows = conn.execute(
        f"""SELECT s.id,s.mode,s.status,s.parent_id,s.plan_json,s.created_at,s.started_at,s.finished_at,
                   (SELECT COUNT(*) FROM speaking_answers a WHERE a.session_id=s.id) AS answer_count,
                   (SELECT COUNT(*) FROM speaking_answers a WHERE a.session_id=s.id AND a.submitted_at IS NOT NULL) AS submitted_count,
                   EXISTS(SELECT 1 FROM speaking_reports r WHERE r.session_id=s.id) AS has_report,
                   EXISTS(SELECT 1 FROM speaking_answers a WHERE a.session_id=s.id AND a.transcript_raw IS NOT NULL AND TRIM(a.transcript_raw) != '') AS has_transcript,
                   (SELECT a.question_snapshot_json FROM speaking_answers a WHERE a.session_id=s.id ORDER BY a.ordinal, a.id LIMIT 1) AS first_snapshot_json
            FROM speaking_sessions s {where}
            ORDER BY COALESCE(s.finished_at,s.started_at,s.created_at) DESC,s.created_at DESC,s.id
            LIMIT ? OFFSET ?""",
        [*params, limit, offset],
    ).fetchall()
    items = []
    for row in rows:
        plan = db.loads(row["plan_json"], {})
        first_snapshot = db.loads(row["first_snapshot_json"], {}) if row["first_snapshot_json"] else {}
        if not isinstance(first_snapshot, dict):
            first_snapshot = {}
        items.append({
            "id": row["id"],
            "mode": row["mode"],
            "status": row["status"],
            "parentId": row["parent_id"],
            "setTitle": plan.get("setTitle") or "",
            "createdAt": row["created_at"],
            "startedAt": row["started_at"],
            "finishedAt": row["finished_at"],
            "answerCount": row["answer_count"],
            "submittedCount": row["submitted_count"],
            "hasReport": bool(row["has_report"]),
            "hasTranscript": bool(row["has_transcript"]),
            "questionPrompt": str(first_snapshot.get("prompt") or ""),
            "questionPart": first_snapshot.get("part"),
            "topicTitle": str(first_snapshot.get("topicTitle") or ""),
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def delete_session(conn, session_id: str) -> dict[str, Any] | None:
    """Delete a speaking session and return its recording paths for post-commit cleanup."""
    session = get_session(conn, session_id)
    if session is None:
        return None
    if session["mode"] == "mock" and session["status"] == "running":
        raise ValueError("cannot delete a running mock session; abort it first")
    with db.write_tx(conn):
        rows = conn.execute(
            "SELECT audio_path FROM speaking_answers WHERE session_id=? AND audio_path IS NOT NULL",
            (session_id,),
        ).fetchall()
        audio_paths = [row["audio_path"] for row in rows if row["audio_path"]]
        conn.execute("DELETE FROM speaking_sessions WHERE id=?", (session_id,))
    return {"deleted": True, "id": session_id, "audioPaths": audio_paths}


def delete_mock_set(conn, set_id: str) -> bool:
    """Delete a saved mock set by id."""
    with db.write_tx(conn):
        cur = conn.execute("DELETE FROM speaking_sets WHERE id=?", (set_id,))
    return cur.rowcount == 1


def get_retry_comparison(conn, session: dict[str, Any], source_answer_id: str) -> dict[str, Any] | None:
    previous = get_answer(conn, source_answer_id)
    if previous is None or previous["session_id"] != session.get("parent_id"):
        return None

    def view(answer: dict[str, Any]) -> dict[str, Any]:
        preferred_text = (
            answer.get("submitted_text")
            or answer.get("transcript_corrected")
            or answer.get("transcript_raw")
            or ""
        )
        return {
            "id": answer["id"],
            "text": preferred_text,
            "submittedText": answer.get("submitted_text") or "",
            "transcriptRaw": answer.get("transcript_raw"),
            "transcriptCorrected": answer.get("transcript_corrected"),
            "questionSnapshot": answer["questionSnapshot"],
        }

    current = next((item for item in session.get("answers", []) if item["ordinal"] == 0), None)
    if current is None:
        return None
    return {
        "previousSessionId": session["parent_id"],
        "previousAnswer": view(previous),
        "previousReport": get_latest_feedback_report(conn, session["parent_id"]),
        "currentAnswer": {
            "id": current["id"],
            "text": current["submittedText"] or current["transcriptCorrected"] or current["transcriptRaw"] or current["draftText"] or "",
            "submittedText": current["submittedText"] or "",
            "transcriptRaw": current["transcriptRaw"],
            "transcriptCorrected": current["transcriptCorrected"],
        },
    }


def _plan_question(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "topicId": row["topic_id"],
        "topicTitle": row["topic_title"],
        "part": row["part"],
        "prompt": row["prompt"],
        "cue": db.loads(row["cue_json"], []),
    }


def _validate_mock_plan(plan: dict[str, Any]) -> None:
    p1 = plan.get("p1Questions")
    p2 = plan.get("p2Question")
    followups = plan.get("p2Followups", [])
    p3 = plan.get("p3Questions")
    if not isinstance(p1, list) or len(p1) < 4 or not isinstance(p2, dict):
        raise ValueError("mock plan must contain at least four Part 1 questions and one Part 2 card")
    if not isinstance(followups, list) or len(followups) > 2:
        raise ValueError("mock plan may contain up to two Part 2 follow-up questions")
    if not isinstance(p3, list) or len(p3) < 3:
        raise ValueError("mock plan must contain at least three Part 3 questions")
    if any(q.get("part") != 1 for q in p1):
        raise ValueError("Part 1 pool contains a question from another part")
    if p2.get("part") != 2:
        raise ValueError("Part 2 card must be a Part 2 source question")
    if any(q.get("part") != 3 for q in followups + p3):
        raise ValueError("Part 2 follow-ups and Part 3 pool must retain Part 3 source questions")
    topic_id = p2.get("topicId")
    if not topic_id or any(q.get("topicId") != topic_id for q in followups + p3):
        raise ValueError("Part 2 and its follow-ups/Part 3 questions must share a topic")
    if len({q.get("id") for q in p1 + [p2] + followups + p3}) != len(p1) + 1 + len(followups) + len(p3):
        raise ValueError("mock plan must not repeat a question")


def generate_mock_plan(conn, rng=None) -> dict[str, Any]:
    """Build a stable, topic-linked mock plan from the imported local corpus."""
    chooser = rng or random.SystemRandom()
    p1_topics = conn.execute(
        """SELECT t.id, t.title
           FROM speaking_topics t JOIN speaking_questions q ON q.topic_id=t.id
           WHERE q.part=1 GROUP BY t.id, t.title HAVING COUNT(*) >= 4
           ORDER BY t.id"""
    ).fetchall()
    if len(p1_topics) < 2:
        raise ValueError("题库中至少需要两个各含四道题的 Part 1 话题")
    chosen_p1_topics = chooser.sample(p1_topics, 2)
    p1_questions = []
    for topic in chosen_p1_topics:
        rows = conn.execute(
            """SELECT q.id, q.topic_id, t.title AS topic_title, q.part, q.prompt, q.cue_json
               FROM speaking_questions q JOIN speaking_topics t ON t.id=q.topic_id
               WHERE q.topic_id=? AND q.part=1 ORDER BY q.id""",
            (topic["id"],),
        ).fetchall()
        p1_questions.extend(_plan_question(row) for row in chooser.sample(rows, 4))

    p2_topics = conn.execute(
        """SELECT t.id, t.title
           FROM speaking_topics t JOIN speaking_questions q ON q.topic_id=t.id
           GROUP BY t.id, t.title
           HAVING SUM(q.part=2) >= 1 AND SUM(q.part=3) >= 6
           ORDER BY t.id"""
    ).fetchall()
    if not p2_topics:
        raise ValueError("题库中没有含P2题及至少六道同话题P3题的话题")
    p2_topic = chooser.choice(p2_topics)
    p2_rows = conn.execute(
        """SELECT q.id, q.topic_id, t.title AS topic_title, q.part, q.prompt, q.cue_json
           FROM speaking_questions q JOIN speaking_topics t ON t.id=q.topic_id
           WHERE q.topic_id=? AND q.part=2 ORDER BY q.id""",
        (p2_topic["id"],),
    ).fetchall()
    p2_question = _plan_question(chooser.choice(p2_rows))
    p3_rows = conn.execute(
        """SELECT q.id, q.topic_id, t.title AS topic_title, q.part, q.prompt, q.cue_json
           FROM speaking_questions q JOIN speaking_topics t ON t.id=q.topic_id
           WHERE q.topic_id=? AND q.part=3 ORDER BY q.id""",
        (p2_topic["id"],),
    ).fetchall()
    shuffled_p3 = chooser.sample(p3_rows, len(p3_rows))
    # Same-topic source P3 questions are explicitly labeled as reused follow-ups;
    # they are not misrepresented as P2 questions from the source corpus.
    p2_followups = [
        {**_plan_question(row), "sourcePart": 3, "sourceLabel": "同话题题库问题，用作P2后的追问"}
        for row in shuffled_p3[:2]
    ]
    p3_questions = [_plan_question(row) for row in shuffled_p3[2:6]]
    plan = {
        "schemaVersion": 1,
        "generatedAt": db.iso(),
        "p1Questions": p1_questions,
        "p2Question": p2_question,
        "p2Followups": p2_followups,
        "p3Questions": p3_questions,
    }
    _validate_mock_plan(plan)
    return plan


def save_mock_set(conn, title: str, plan: dict[str, Any]) -> dict[str, Any]:
    title = title.strip() if isinstance(title, str) else ""
    if not title or len(title) > 100:
        raise ValueError("套题名称不能为空且不能超过100个字符")
    if not isinstance(plan, dict):
        raise ValueError("plan must be an object")
    _validate_mock_plan(plan)
    set_id = _id()
    created_at = db.iso()
    with db.write_tx(conn):
        conn.execute(
            "INSERT INTO speaking_sets (id, title, plan_json, created_at) VALUES (?, ?, ?, ?)",
            (set_id, title, db.dumps(plan), created_at),
        )
    return get_mock_set(conn, set_id)


def get_mock_set(conn, set_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM speaking_sets WHERE id=?", (set_id,)).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "title": row["title"],
        "plan": db.loads(row["plan_json"], {}),
        "createdAt": row["created_at"],
    }


def list_mock_sets(conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, title, plan_json, created_at FROM speaking_sets ORDER BY created_at DESC, id"
    ).fetchall()
    return [{
        "id": row["id"],
        "title": row["title"],
        "plan": db.loads(row["plan_json"], {}),
        "createdAt": row["created_at"],
    } for row in rows]


def create_mock_session_from_set(conn, set_id: str) -> dict[str, Any] | None:
    saved_set = get_mock_set(conn, set_id)
    if saved_set is None:
        return None
    plan = saved_set["plan"]
    _validate_mock_plan(plan)
    session_plan = {**plan, "setId": set_id, "setTitle": saved_set["title"]}
    planned_answers = [
        (question, "P1_ASK") for question in plan["p1Questions"]
    ] + [
        (plan["p2Question"], "P2_TALK")
    ] + [
        (question, "P2_CLOSE_ASK") for question in plan.get("p2Followups", [])
    ] + [
        (question, "P3_ASK") for question in plan["p3Questions"]
    ]
    with db.write_tx(conn):
        session = create_session(
            conn,
            "mock",
            status="draft",
            plan=session_plan,
            state={"stage": "PREFLIGHT", "stateId": _id()},
        )
        for ordinal, (question, stage) in enumerate(planned_answers):
            display_part = 2 if stage == "P2_CLOSE_ASK" else question["part"]
            snapshot = {
                **question,
                "part": display_part,
                "sourcePart": question.get("sourcePart", question["part"]),
                "stage": stage,
            }
            create_answer(
                conn,
                session["id"],
                ordinal=ordinal,
                question_id=question["id"],
                question_snapshot=snapshot,
                input_type="audio",
            )
    return get_session_detail(conn, session["id"])


def get_mock_preflight(conn, session_id: str, data_dir: str) -> dict[str, Any] | None:
    """Return local prompt-audio readiness for a saved mock plan without revealing answers."""
    session = get_session_detail(conn, session_id)
    if session is None:
        return None
    if session["mode"] != "mock":
        raise ValueError("preflight is only available for a mock session")
    prepared = []
    for answer in session["answers"]:
        snapshot = answer["questionSnapshot"]
        question_id = answer["questionId"]
        question = get_question(conn, question_id) if question_id else None
        reference = question.get("reference", {}) if question else {}
        audio_url = reference.get("questionAudioUrl")
        audio_ready = False
        if audio_url:
            asset_id = audio_url.rsplit("/", 1)[-1]
            row = conn.execute(
                "SELECT relative_path FROM speaking_assets WHERE id=?", (asset_id,)
            ).fetchone()
            if row:
                audio_ready = resolve_data_asset(data_dir, row["relative_path"]) is not None
        prepared.append({
            "answerId": answer["id"],
            "questionId": question_id,
            "stage": snapshot.get("stage"),
            "part": snapshot.get("part"),
            "questionAudioUrl": audio_url if audio_ready else None,
            "questionAudioReady": audio_ready,
            "sourceAudioRequired": bool(reference.get("questionAudioAssetId")),
        })
    return {
        "sessionId": session_id,
        "status": session["status"],
        "stage": session["state"].get("stage", "PREFLIGHT"),
        "setTitle": session["plan"].get("setTitle", "已保存套题"),
        "preparedQuestions": prepared,
        "questionCount": len(prepared),
        "missingQuestionAudio": sum(1 for item in prepared if item["sourceAudioRequired"] and not item["questionAudioReady"]),
        "guidePrompts": [
            "Welcome to the IELTS Speaking test. Can you tell me your full name?",
            "Now, let's talk about a topic. I will ask you a few questions.",
            "Now, I'm going to give you a topic. You will have one minute to prepare.",
            "Please begin speaking now.",
            "Now, I'd like to ask you some questions about this topic.",
            "Thank you. That is the end of the speaking test.",
        ],
        "preflightReady": bool(session["state"].get("preflight", {}).get("ready")),
    }


def mark_mock_preflight_ready(conn, session_id: str, checks: dict[str, Any]) -> dict[str, Any] | None:
    with db.write_tx(conn):
        session = get_session(conn, session_id)
        if session is None:
            return None
        if session["mode"] != "mock":
            raise ValueError("preflight is only available for a mock session")
        if session["status"] != "draft":
            raise ValueError("mock session has already started or finished")
        prepared_ids = checks.get("preparedAnswerIds")
        answer_ids = [answer["id"] for answer in get_session_detail(conn, session_id)["answers"]]
        if not isinstance(prepared_ids, list) or prepared_ids != answer_ids:
            raise ValueError("all saved question audio must be prepared in session order")
        required_checks = ("soundCheckPlayed", "soundConfirmed", "micRecorded", "micPlaybackConfirmed", "localEnglishVoice")
        if any(checks.get(key) is not True for key in required_checks):
            raise ValueError("sound, local English voice and microphone playback checks must all pass")
        preflight = {
            "ready": True,
            "soundConfirmed": True,
            "micRecorded": True,
            "micPlaybackConfirmed": True,
            "localEnglishVoice": True,
            "preparedAnswerIds": answer_ids,
            "checkedAt": db.iso(),
        }
        state = {**session["state"], "stage": "PREFLIGHT_READY", "preflight": preflight}
        conn.execute(
            "UPDATE speaking_sessions SET state_json=? WHERE id=? AND status='draft'",
            (db.dumps(state), session_id),
        )
    return get_session_detail(conn, session_id)


def update_answer_draft(conn, answer_id: str, text: str) -> dict[str, Any] | None:
    with db.write_tx(conn):
        row = conn.execute(
            "SELECT submitted_at, audio_path, input_type FROM speaking_answers WHERE id=?",
            (answer_id,),
        ).fetchone()
        if row is None:
            return None
        if row["submitted_at"]:
            raise ValueError("submitted answers are locked; start a new practice session to retry")
        next_input_type = "text" if (text.strip() or not row["audio_path"]) else row["input_type"]
        conn.execute(
            "UPDATE speaking_answers SET draft_text=?, input_type=? WHERE id=? AND submitted_at IS NULL",
            (text, next_input_type, answer_id),
        )
    return get_answer(conn, answer_id)


def save_answer_audio(
    conn, answer_id: str, relative_path: str, duration_ms: int
) -> dict[str, Any] | None:
    if duration_ms < 0:
        raise ValueError("duration_ms must be non-negative")
    with db.write_tx(conn):
        row = conn.execute(
            "SELECT submitted_at, audio_path FROM speaking_answers WHERE id=?",
            (answer_id,),
        ).fetchone()
        if row is None:
            return None
        if row["submitted_at"]:
            raise ValueError("submitted answers are locked; start a new practice session to retry")
        previous_path = row["audio_path"]
        conn.execute(
            """UPDATE speaking_answers
               SET audio_path=?, duration_ms=?, input_type='audio',
                   transcript_raw=NULL, transcript_corrected=NULL,
                   asr_segments_json='[]', asr_metadata_json='{}'
               WHERE id=? AND submitted_at IS NULL""",
            (relative_path, duration_ms, answer_id),
        )
    result = get_answer(conn, answer_id)
    result["previous_audio_path"] = previous_path
    return result


def can_transcribe_submitted_practice_audio(row: Any, session_mode: str | None) -> bool:
    """Allow one-time local ASR on submitted audio-only practice answers lacking any transcript or submitted text."""
    if session_mode != "practice":
        return False
    if not row["submitted_at"] or not row["audio_path"]:
        return False
    if (row["submitted_text"] or "").strip():
        return False
    if (row["transcript_raw"] or "").strip():
        return False
    if (row["transcript_corrected"] or "").strip():
        return False
    return True


def save_answer_transcription(
    conn,
    answer_id: str,
    raw_text: str,
    segments: list[dict[str, Any]],
    metadata: dict[str, Any] | None = None,
    *,
    allow_submitted: bool = False,
    allow_submitted_audio_first_transcribe: bool = False,
    expected_audio_path: str | None = None,
) -> dict[str, Any] | None:
    with db.write_tx(conn):
        row = conn.execute(
            "SELECT session_id, submitted_at, submitted_text, audio_path, transcript_raw, transcript_corrected "
            "FROM speaking_answers WHERE id=?",
            (answer_id,),
        ).fetchone()
        if row is None:
            return None
        if not row["audio_path"]:
            raise ValueError("save a local audio recording before transcription")
        if expected_audio_path is not None and row["audio_path"] != expected_audio_path:
            raise ValueError("录音已更换，本次识别结果已取消，请重新识别")
        if row["submitted_at"]:
            if allow_submitted:
                pass
            elif allow_submitted_audio_first_transcribe:
                sess = get_session(conn, row["session_id"])
                if not can_transcribe_submitted_practice_audio(row, sess["mode"] if sess else None):
                    raise ValueError("submitted answers are locked; start a new practice session to retry")
            else:
                raise ValueError("submitted answers are locked; start a new practice session to retry")

        where_parts = ["id=?"]
        where_params: list[Any] = [answer_id]
        if expected_audio_path is not None:
            where_parts.append("audio_path=?")
            where_params.append(expected_audio_path)
        if not allow_submitted and not (row["submitted_at"] and allow_submitted_audio_first_transcribe):
            where_parts.append("submitted_at IS NULL")

        if row["submitted_at"] and allow_submitted_audio_first_transcribe and not allow_submitted:
            cur = conn.execute(
                f"""UPDATE speaking_answers
                    SET transcript_raw=?, asr_segments_json=?, asr_metadata_json=?
                    WHERE {' AND '.join(where_parts)}""",
                (raw_text, db.dumps(segments), db.dumps(metadata or {}), *where_params),
            )
        else:
            cur = conn.execute(
                f"""UPDATE speaking_answers
                    SET transcript_raw=?, transcript_corrected=NULL,
                        asr_segments_json=?, asr_metadata_json=?
                    WHERE {' AND '.join(where_parts)}""",
                (raw_text, db.dumps(segments), db.dumps(metadata or {}), *where_params),
            )
        if cur.rowcount != 1:
            raise ValueError("录音已更换或回答已锁定，请刷新后重试")
    return get_answer(conn, answer_id)


def save_transcript_correction(
    conn, answer_id: str, corrected_text: str
) -> dict[str, Any] | None:
    with db.write_tx(conn):
        row = conn.execute(
            "SELECT transcript_raw FROM speaking_answers WHERE id=?", (answer_id,)
        ).fetchone()
        if row is None:
            return None
        if row["transcript_raw"] is None:
            raise ValueError("run local transcription before saving a correction")
        saved_text = corrected_text if corrected_text.strip() else None
        conn.execute(
            "UPDATE speaking_answers SET transcript_corrected=? WHERE id=?",
            (saved_text, answer_id),
        )
    return get_answer(conn, answer_id)


def select_answer_text_for_feedback(conn, answer_id: str, source: str) -> dict[str, str]:
    source_columns = {
        "submittedText": ("submitted_text", "提交原稿"),
        "transcriptRaw": ("transcript_raw", "ASR原始转写"),
        "transcriptCorrected": ("transcript_corrected", "ASR人工校对稿"),
    }
    if source not in source_columns:
        raise ValueError("answerTextSource must be submittedText, transcriptRaw or transcriptCorrected")
    column, label = source_columns[source]
    row = conn.execute(
        f"SELECT {column} AS selected_text FROM speaking_answers WHERE id=?",
        (answer_id,),
    ).fetchone()
    if row is None:
        raise LookupError("Speaking answer not found")
    selected = row["selected_text"]
    if not isinstance(selected, str) or not selected.strip():
        raise ValueError(f"selected answer source is empty: {source}")
    return {"source": source, "sourceLabel": label, "text": selected}


def save_feedback_report(
    conn,
    session_id: str,
    answer_id: str,
    input_snapshot: dict[str, Any],
    report: dict[str, Any],
    model: str,
) -> dict[str, Any]:
    answer = conn.execute(
        "SELECT 1 FROM speaking_answers WHERE id=? AND session_id=?",
        (answer_id, session_id),
    ).fetchone()
    if answer is None:
        raise ValueError("answer does not belong to the Speaking session")
    if get_session(conn, session_id) is None:
        raise LookupError("Speaking session not found")
    report_id = _id()
    created_at = db.iso()
    with db.write_tx(conn):
        # The product keeps one current report per single-question session.
        # Replacing it also removes the old report's isolated chat transcript.
        previous = conn.execute(
            "SELECT id FROM speaking_reports WHERE session_id=?", (session_id,)
        ).fetchone()
        if previous:
            conn.execute("DELETE FROM speaking_messages WHERE report_id=?", (previous["id"],))
            conn.execute("DELETE FROM speaking_reports WHERE id=?", (previous["id"],))
        conn.execute(
            """INSERT INTO speaking_reports
               (id,session_id,input_snapshot_json,report_json,model,created_at)
               VALUES(?,?,?,?,?,?)""",
            (report_id, session_id, db.dumps(input_snapshot), db.dumps(report), model, created_at),
        )
    return {
        "id": report_id,
        "sessionId": session_id,
        "answerId": answer_id,
        "inputSnapshot": input_snapshot,
        "report": report,
        "model": model,
        "createdAt": created_at,
    }


def get_latest_feedback_report(conn, session_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """SELECT * FROM speaking_reports WHERE session_id=?
           ORDER BY created_at DESC, rowid DESC LIMIT 1""",
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    snapshot = db.loads(row["input_snapshot_json"], {})
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    report = db.loads(row["report_json"], {})
    report = report if isinstance(report, dict) else {}
    return {
        "id": row["id"],
        "sessionId": row["session_id"],
        "answerId": snapshot.get("answerId"),
        "inputSnapshot": snapshot,
        "report": report,
        "model": row["model"],
        "createdAt": row["created_at"],
    }


def get_feedback_messages(conn, session_id: str, report_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT id,answer_id,role,text,created_at FROM speaking_messages
           WHERE session_id=? AND report_id=? ORDER BY created_at,rowid""",
        (session_id, report_id),
    ).fetchall()
    return [
        {
            "id": row["id"],
            "answerId": row["answer_id"],
            "role": row["role"],
            "text": row["text"],
            "createdAt": row["created_at"],
        }
        for row in rows
    ]


def save_chat_exchange(
    conn,
    session_id: str,
    answer_id: str,
    report_id: str,
    user_text: str,
    assistant_text: str,
) -> list[dict[str, Any]]:
    report = conn.execute(
        "SELECT input_snapshot_json FROM speaking_reports WHERE id=? AND session_id=?",
        (report_id, session_id),
    ).fetchone()
    if report is None:
        raise ValueError("feedback report does not belong to this session")
    report_snapshot = db.loads(report["input_snapshot_json"], {})
    if not isinstance(report_snapshot, dict) or report_snapshot.get("answerId") != answer_id:
        raise ValueError("answer does not match the selected feedback report")
    answer = conn.execute(
        "SELECT 1 FROM speaking_answers WHERE id=? AND session_id=?",
        (answer_id, session_id),
    ).fetchone()
    if answer is None:
        raise ValueError("answer does not belong to this Speaking session")
    now = db.iso()
    with db.write_tx(conn):
        conn.executemany(
            """INSERT INTO speaking_messages
               (id,session_id,answer_id,report_id,role,text,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (
                (_id(), session_id, answer_id, report_id, "user", user_text, now),
                (_id(), session_id, answer_id, report_id, "assistant", assistant_text, now),
            ),
        )
    return get_feedback_messages(conn, session_id, report_id)


def submit_answer(conn, answer_id: str, text: str) -> dict[str, Any] | None:
    if not text.strip():
        raise ValueError("answer must contain at least one non-whitespace character")
    with db.write_tx(conn):
        row = conn.execute(
            "SELECT submitted_at FROM speaking_answers WHERE id=?", (answer_id,)
        ).fetchone()
        if row is None:
            return None
        if row["submitted_at"]:
            raise ValueError("answer has already been submitted")
        conn.execute(
            """UPDATE speaking_answers
               SET draft_text=?, submitted_text=?, submitted_at=?
               WHERE id=? AND submitted_at IS NULL""",
            (text, text, db.iso(), answer_id),
        )
    return get_answer(conn, answer_id)


def set_session_status(conn, session_id: str, status: str) -> dict[str, Any] | None:
    if status not in {"draft", "running", "completed", "aborted"}:
        raise ValueError("invalid Speaking session status")
    with db.write_tx(conn):
        existing = get_session(conn, session_id)
        if existing is None:
            return None
        finished_at = db.iso() if status in {"completed", "aborted"} else None
        conn.execute(
            "UPDATE speaking_sessions SET status=?, finished_at=? WHERE id=?",
            (status, finished_at, session_id),
        )
    return get_session(conn, session_id)


def update_session_runtime_state(
    conn,
    session_id: str,
    state: dict[str, Any],
    *,
    status: str | None = None,
    started_at: str | None = None,
) -> dict[str, Any] | None:
    with db.write_tx(conn):
        if get_session(conn, session_id) is None:
            return None
        assignments = ["state_json=?"]
        values: list[Any] = [db.dumps(state)]
        if status is not None:
            if status not in {"draft", "running", "completed", "aborted"}:
                raise ValueError("invalid Speaking session status")
            assignments.append("status=?")
            values.append(status)
            if status in {"completed", "aborted"}:
                assignments.append("finished_at=?")
                values.append(db.iso())
        if started_at is not None:
            assignments.append("started_at=?")
            values.append(started_at)
        values.append(session_id)
        conn.execute(
            f"UPDATE speaking_sessions SET {', '.join(assignments)} WHERE id=?",
            values,
        )
    return get_session(conn, session_id)


def mark_audio_answer_submitted(conn, answer_id: str) -> dict[str, Any] | None:
    with db.write_tx(conn):
        row = conn.execute(
            "SELECT audio_path,duration_ms,submitted_at FROM speaking_answers WHERE id=?",
            (answer_id,),
        ).fetchone()
        if row is None:
            return None
        if row["submitted_at"]:
            raise ValueError("answer has already been submitted")
        if not row["audio_path"] or not row["duration_ms"]:
            raise ValueError("save a non-empty recording before ending this answer")
        conn.execute(
            "UPDATE speaking_answers SET submitted_at=? WHERE id=? AND submitted_at IS NULL",
            (db.iso(), answer_id),
        )
    return get_answer(conn, answer_id)


def save_mock_prep_notes(conn, session_id: str, answer_id: str, text: str) -> dict[str, Any] | None:
    if not isinstance(text, str) or len(text) > 2000:
        raise ValueError("prep notes must be 2,000 characters or fewer")
    with db.write_tx(conn):
        session = get_session(conn, session_id)
        if session is None:
            return None
        if session["mode"] != "mock" or session["status"] != "running":
            raise ValueError("prep notes are only available during a running mock")
        if session["state"].get("stage") != "P2_PREP" or session["state"].get("currentAnswerId") != answer_id:
            raise ValueError("prep notes can only be edited during the matching Part 2 preparation")
        cursor = conn.execute(
            "UPDATE speaking_answers SET prep_notes=? WHERE id=? AND session_id=?",
            (text, answer_id, session_id),
        )
        if cursor.rowcount != 1:
            return None
    return get_answer(conn, answer_id)


def get_answer(conn, answer_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM speaking_answers WHERE id=?", (answer_id,)
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["questionSnapshot"] = db.loads(result.pop("question_snapshot_json"), {})
    result["asrSegments"] = db.loads(result.pop("asr_segments_json"), [])
    result["asrMetadata"] = db.loads(result.pop("asr_metadata_json"), {})
    return result


def get_question(conn, question_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """SELECT q.*, t.title AS topic_title
           FROM speaking_questions q
           JOIN speaking_topics t ON t.id=q.topic_id
           WHERE q.id=?""",
        (question_id,),
    ).fetchone()
    if row is None:
        return None

    def media_url(asset_id: str | None) -> str | None:
        if not asset_id:
            return None
        found = conn.execute(
            "SELECT 1 FROM speaking_assets WHERE id=?", (asset_id,)
        ).fetchone()
        return f"/api/speaking/media/{asset_id}" if found else None

    reference = db.loads(row["reference_json"], {})
    reference["questionAudioUrl"] = media_url(reference.get("questionAudioAssetId"))
    for idea in reference.get("ideas") or []:
        for band_key in ("band6", "band7"):
            band = idea.get(band_key) or {}
            band["audioUrl"] = media_url(band.get("audioAssetId"))
            idea[band_key] = band

    return {
        "id": row["id"],
        "topicId": row["topic_id"],
        "topicTitle": row["topic_title"],
        "part": row["part"],
        "prompt": row["prompt"],
        "cue": db.loads(row["cue_json"], []),
        "isCustom": bool(row["is_custom"]),
        "reference": reference,
        "hasReference": bool(reference.get("ideas")),
        "starred": bool(row["starred"]),
        "reviewPending": bool(row["review_pending"]),
        "personalNote": row["personal_note"],
    }


def create_custom_question(
    conn,
    *,
    topic_id: str,
    part: int,
    prompt: str,
    cue: list[str] | None = None,
) -> dict[str, Any]:
    """Create a locally authored question without attaching source material."""
    topic = conn.execute("SELECT 1 FROM speaking_topics WHERE id=?", (topic_id,)).fetchone()
    if topic is None:
        raise ValueError("topic not found")
    if isinstance(part, bool) or not isinstance(part, int) or part not in (1, 2, 3):
        raise ValueError("part must be 1, 2 or 3")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt.strip()) > 5000:
        raise ValueError("prompt must contain 1 to 5,000 characters")
    cue = cue or []
    if not isinstance(cue, list) or any(not isinstance(item, str) for item in cue):
        raise ValueError("cue must be a list of text")
    normalized_cue = [item.strip() for item in cue if item.strip()]
    if part != 2 and normalized_cue:
        raise ValueError("cue points are only supported for Part 2")
    question_id = _id()
    with db.write_tx(conn):
        conn.execute(
            """INSERT INTO speaking_questions
               (id, topic_id, part, prompt, cue_json, reference_json, is_custom)
               VALUES (?, ?, ?, ?, ?, '{}', 1)""",
            (question_id, topic_id, part, prompt.strip(), db.dumps(normalized_cue)),
        )
    return get_question(conn, question_id)


def update_custom_question(
    conn,
    question_id: str,
    *,
    topic_id: str,
    part: int,
    prompt: str,
    cue: list[str] | None = None,
) -> dict[str, Any] | None:
    """Replace editable content only for user-authored questions."""
    existing = conn.execute(
        "SELECT is_custom FROM speaking_questions WHERE id=?", (question_id,)
    ).fetchone()
    if existing is None:
        return None
    if not existing["is_custom"]:
        raise ValueError("source questions are read-only")
    topic = conn.execute("SELECT 1 FROM speaking_topics WHERE id=?", (topic_id,)).fetchone()
    if topic is None:
        raise ValueError("topic not found")
    if isinstance(part, bool) or not isinstance(part, int) or part not in (1, 2, 3):
        raise ValueError("part must be 1, 2 or 3")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt.strip()) > 5000:
        raise ValueError("prompt must contain 1 to 5,000 characters")
    cue = cue or []
    if not isinstance(cue, list) or any(not isinstance(item, str) for item in cue):
        raise ValueError("cue must be a list of text")
    normalized_cue = [item.strip() for item in cue if item.strip()]
    if part != 2 and normalized_cue:
        raise ValueError("cue points are only supported for Part 2")
    with db.write_tx(conn):
        conn.execute(
            """UPDATE speaking_questions SET topic_id=?, part=?, prompt=?, cue_json=?
               WHERE id=? AND is_custom=1""",
            (topic_id, part, prompt.strip(), db.dumps(normalized_cue), question_id),
        )
    return get_question(conn, question_id)


def delete_custom_question(conn, question_id: str) -> bool | None:
    """Delete a user-authored speaking question without affecting past answer snapshots."""
    existing = conn.execute(
        "SELECT is_custom FROM speaking_questions WHERE id=?", (question_id,)
    ).fetchone()
    if existing is None:
        return None
    if not existing["is_custom"]:
        raise ValueError("source questions cannot be deleted")
    with db.write_tx(conn):
        cur = conn.execute(
            "DELETE FROM speaking_questions WHERE id=? AND is_custom=1",
            (question_id,),
        )
    return cur.rowcount == 1


def _question_filter_sql(
    *,
    part: int | None = None,
    topic_id: str | None = None,
    search: str = "",
    starred: bool = False,
    review_pending: bool = False,
) -> tuple[str, list[Any]]:
    clauses = []
    params: list[Any] = []
    if part is not None:
        clauses.append("q.part=?")
        params.append(part)
    if topic_id:
        clauses.append("q.topic_id=?")
        params.append(topic_id)
    if starred:
        clauses.append("q.starred=1")
    if review_pending:
        clauses.append("q.review_pending=1")
    term = search.strip()
    if term:
        escaped = term.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        clauses.append("(q.prompt LIKE ? ESCAPE '!' OR t.title LIKE ? ESCAPE '!')")
        params.extend((f"%{escaped}%", f"%{escaped}%"))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    return where, params


def update_question_preferences(
    conn,
    question_id: str,
    *,
    starred: bool | None = None,
    review_pending: bool | None = None,
    personal_note: str | None = None,
) -> dict[str, Any] | None:
    """Update only the supplied personal fields, keeping the two flags independent."""
    existing = conn.execute(
        "SELECT id FROM speaking_questions WHERE id=?", (question_id,)
    ).fetchone()
    if existing is None:
        return None
    assignments = []
    values: list[Any] = []
    for column, value in (
        ("starred", starred),
        ("review_pending", review_pending),
        ("personal_note", personal_note),
    ):
        if value is not None:
            assignments.append(f"{column}=?")
            values.append(int(value) if column in {"starred", "review_pending"} else value)
    if assignments:
        with db.write_tx(conn):
            conn.execute(
                f"UPDATE speaking_questions SET {', '.join(assignments)} WHERE id=?",
                [*values, question_id],
            )
    row = conn.execute(
        "SELECT id, starred, review_pending, personal_note FROM speaking_questions WHERE id=?",
        (question_id,),
    ).fetchone()
    return {
        "id": row["id"],
        "starred": bool(row["starred"]),
        "reviewPending": bool(row["review_pending"]),
        "personalNote": row["personal_note"],
    }


def list_topics(conn) -> list[dict[str, str]]:
    rows = conn.execute(
        "SELECT id, title FROM speaking_topics ORDER BY title COLLATE NOCASE, id"
    ).fetchall()
    return [{"id": row["id"], "title": row["title"]} for row in rows]


def list_questions(
    conn,
    *,
    part: int | None = None,
    topic_id: str | None = None,
    search: str = "",
    starred: bool = False,
    review_pending: bool = False,
    limit: int = 24,
    offset: int = 0,
) -> dict[str, Any]:
    """List matching questions with a stable order and database pagination."""
    where, params = _question_filter_sql(
        part=part,
        topic_id=topic_id,
        search=search,
        starred=starred,
        review_pending=review_pending,
    )
    total = conn.execute(
        "SELECT COUNT(*) AS c FROM speaking_questions q "
        "JOIN speaking_topics t ON t.id=q.topic_id" + where,
        params,
    ).fetchone()["c"]
    rows = conn.execute(
           """SELECT q.id, q.topic_id, t.title AS topic_title, q.part, q.prompt,
                  q.cue_json, q.reference_json, q.is_custom, q.starred, q.review_pending,
                  q.personal_note
           FROM speaking_questions q
           JOIN speaking_topics t ON t.id=q.topic_id""" + where +
        " ORDER BY t.title COLLATE NOCASE, q.part, q.id LIMIT ? OFFSET ?",
        [*params, limit, offset],
    ).fetchall()
    items = []
    for row in rows:
        reference = db.loads(row["reference_json"], {})
        items.append({
            "id": row["id"],
            "topicId": row["topic_id"],
            "topicTitle": row["topic_title"],
            "part": row["part"],
            "prompt": row["prompt"],
            "cue": db.loads(row["cue_json"], []),
            "isCustom": bool(row["is_custom"]),
            "hasReference": bool(reference.get("ideas")),
            "starred": bool(row["starred"]),
            "reviewPending": bool(row["review_pending"]),
            "personalNote": row["personal_note"],
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def pick_random_question(
    conn,
    *,
    part: int | None = None,
    topic_id: str | None = None,
    search: str = "",
    starred: bool = False,
    review_pending: bool = False,
) -> dict[str, Any] | None:
    """Return one random speaking question matching the current filters."""
    where, params = _question_filter_sql(
        part=part,
        topic_id=topic_id,
        search=search,
        starred=starred,
        review_pending=review_pending,
    )
    row = conn.execute(
        "SELECT q.id FROM speaking_questions q "
        "JOIN speaking_topics t ON t.id=q.topic_id"
        + where
        + " ORDER BY RANDOM() LIMIT 1",
        params,
    ).fetchone()
    if row is None:
        return None
    return get_question(conn, row["id"])


def import_corpus(
    conn,
    topics: list[dict[str, Any]],
    questions: list[dict[str, Any]],
    assets: list[dict[str, Any]],
) -> dict[str, int]:
    """Idempotently import source records while preserving personal fields.

    Topics and asset metadata commit separately; each question commits in its
    own short transaction. If a later row fails, rerunning safely upserts all
    records without duplicating them.
    """
    with db.write_tx(conn):
        for topic in topics:
            conn.execute(
                """INSERT INTO speaking_topics (id, title, source, source_id, metadata_json)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     title=excluded.title, source=excluded.source,
                     source_id=excluded.source_id, metadata_json=excluded.metadata_json""",
                (
                    topic["id"], topic["title"], topic["source"], topic["source_id"],
                    db.dumps(topic.get("metadata") or {}),
                ),
            )
    with db.write_tx(conn):
        for asset in assets:
            conn.execute(
                """INSERT INTO speaking_assets (id, relative_path, mime, source_url, kind)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     relative_path=excluded.relative_path, mime=excluded.mime,
                     source_url=excluded.source_url, kind=excluded.kind""",
                (
                    asset["id"], asset["relative_path"], asset["mime"],
                    asset.get("source_url"), asset["kind"],
                ),
            )
    with db.write_tx(conn):
        for question in questions:
            try:
                conn.execute(
                    """INSERT INTO speaking_questions
                       (id, topic_id, part, prompt, cue_json, reference_json,
                        prompt_asset_id, source_url, source_date)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                         topic_id=excluded.topic_id, part=excluded.part,
                         prompt=excluded.prompt, cue_json=excluded.cue_json,
                         reference_json=excluded.reference_json,
                         prompt_asset_id=excluded.prompt_asset_id,
                         source_url=excluded.source_url, source_date=excluded.source_date""",
                    (
                        question["id"], question["topic_id"], question["part"],
                        question["prompt"], db.dumps(question.get("cue") or []),
                        db.dumps(question.get("reference") or {}),
                        question.get("prompt_asset_id"), question.get("source_url"),
                        question.get("source_date"),
                    ),
                )
            except Exception as exc:
                raise RuntimeError(
                    f"Speaking question import failed for {question['id']}: {exc}"
                ) from exc

    return {
        "topics": len(topics),
        "questions": len(questions),
        "assets": len(assets),
    }
