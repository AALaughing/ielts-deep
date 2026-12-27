"""HTTP routes shared by Speaking pages."""
from __future__ import annotations

import json
import mimetypes
import uuid
from pathlib import Path

from flask import Blueprint, Response, abort, current_app, g, jsonify, request, send_file

import db
from .asr import ASRError, get_asr_status, resolve_model_path, transcribe_local
from . import engine as exam_engine
from .export import session_markdown
from .media import resolve_data_asset
from .codex_client import CodexAppServerError
from .codex_client import analyze as analyze_with_codex
from .codex_client import analyze_mock as analyze_mock_with_codex
from .codex_client import check_connection as check_codex_connection
from .codex_client import reply as reply_with_codex
from .question_pack import import_question_pack
from .settings import get_settings as read_speaking_settings
from .settings import update_settings as save_speaking_settings
from .repository import (
    create_custom_question,
    create_mock_session_from_set,
    create_practice_session,
    create_retry_session,
    generate_mock_plan,
    get_mock_set,
    get_mock_preflight,
    get_question as read_question,
    get_session_detail,
    get_feedback_messages,
    list_mock_sets,
    list_sessions,
    list_questions,
    list_topics,
    delete_mock_set,
    delete_custom_question,
    delete_session,
    pick_random_question,
    save_mock_set,
    save_feedback_report,
    save_chat_exchange,
    save_mock_prep_notes,
    mark_mock_preflight_ready,
    mark_audio_answer_submitted,
    set_session_status,
    select_answer_text_for_feedback,
    get_answer,
    save_answer_audio,
    save_answer_transcription,
    save_transcript_correction,
    can_transcribe_submitted_practice_audio,
    submit_answer,
    update_session_runtime_state,
    update_answer_draft,
    update_custom_question,
    update_question_preferences,
)


def create_blueprint() -> Blueprint:
    blueprint = Blueprint("speaking", __name__, url_prefix="/api/speaking")

    def custom_question_fields(payload):
        part = payload.get("part")
        if isinstance(part, bool) or not isinstance(part, int) or part not in (1, 2, 3):
            abort(400, description="part must be 1, 2 or 3")
        topic_id = payload.get("topicId")
        if not isinstance(topic_id, str) or not topic_id.strip() or len(topic_id) > 200:
            abort(400, description="topicId must identify an existing topic")
        prompt = payload.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            abort(400, description="prompt must contain text")
        if len(prompt.strip()) > 5000:
            abort(400, description="prompt must be 5,000 characters or fewer")
        cue = payload.get("cue", [])
        if not isinstance(cue, list) or any(not isinstance(item, str) for item in cue):
            abort(400, description="cue must be a list of text")
        cue = [item.strip() for item in cue if item.strip()]
        if len(cue) > 8 or any(len(item) > 200 for item in cue):
            abort(400, description="Part 2 may have up to eight cue points of 200 characters each")
        if part != 2 and cue:
            abort(400, description="cue points are only supported for Part 2")
        return {
            "part": part,
            "topic_id": topic_id.strip(),
            "prompt": prompt.strip(),
            "cue": cue,
        }

    @blueprint.get("/topics")
    def get_topics():
        return jsonify({"ok": True, "data": list_topics(g.db)})

    @blueprint.post("/connections/check")
    def post_check_connections():
        result = check_codex_connection(current_app.config["DATA_DIR"])
        return jsonify({"ok": True, "data": result})

    @blueprint.get("/settings")
    def get_speaking_settings():
        return jsonify({"ok": True, "data": read_speaking_settings(g.db)})

    @blueprint.put("/settings")
    def put_speaking_settings():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="request body must be a JSON object")
        try:
            result = save_speaking_settings(g.db, payload)
        except ValueError as exc:
            abort(400, description=str(exc))
        return jsonify({"ok": True, "data": result})

    @blueprint.get("/asr/status")
    def get_asr_readiness():
        settings = read_speaking_settings(g.db)
        return jsonify({
            "ok": True,
            "data": get_asr_status(
                settings.get("asrModelPath"),
                current_app.root_path,
                settings.get("asrModel", "small"),
            ),
        })

    @blueprint.get("/questions")
    def get_questions():
        try:
            part_raw = request.args.get("part", "").strip()
            part = int(part_raw) if part_raw else None
            if part not in (None, 1, 2, 3):
                raise ValueError
            limit = int(request.args.get("limit", "24"))
            offset = int(request.args.get("offset", "0"))
        except (TypeError, ValueError):
            abort(400, description="part, limit and offset must be integers; Part must be 1, 2 or 3")
        limit = min(100, max(1, limit))
        offset = max(0, offset)
        data = list_questions(
            g.db,
            part=part,
            topic_id=request.args.get("topic") or None,
            search=request.args.get("search", "")[:120],
            starred=request.args.get("starred", "") in {"1", "true"},
            review_pending=request.args.get("review", "") in {"1", "true"},
            limit=limit,
            offset=offset,
        )
        return jsonify({"ok": True, "data": data})

    @blueprint.post("/questions")
    def post_question():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="request body must be a JSON object")
        allowed = {"part", "topicId", "prompt", "cue"}
        if set(payload) - allowed or not {"part", "topicId", "prompt"}.issubset(payload):
            abort(400, description="provide part, topicId and prompt; cue is optional")
        fields = custom_question_fields(payload)
        try:
            question = create_custom_question(g.db, **fields)
        except ValueError as exc:
            if str(exc) == "topic not found":
                abort(404, description="Speaking topic not found")
            abort(400, description=str(exc))
        return jsonify({"ok": True, "data": question}), 201

    @blueprint.post("/import")
    def post_import_question_pack():
        if request.is_json:
            if request.content_length and request.content_length > 2 * 1024 * 1024:
                abort(413, description="question pack must be 2 MiB or smaller")
            raw = request.get_data(cache=False)
        else:
            upload = request.files.get("file")
            if upload is None or not upload.filename:
                abort(400, description="select or paste a JSON question pack")
            if not upload.filename.lower().endswith(".json"):
                upload.close()
                abort(415, description="only .json question packs are supported")
            try:
                raw = upload.stream.read(2 * 1024 * 1024 + 1)
            finally:
                upload.close()
        if len(raw) > 2 * 1024 * 1024:
            abort(413, description="question pack must be 2 MiB or smaller")
        try:
            payload = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError):
            abort(400, description="the selected file is not valid UTF-8 JSON")
        try:
            result = import_question_pack(g.db, payload)
        except ValueError as exc:
            abort(400, description=str(exc))
        return jsonify({"ok": True, "data": result}), 201

    @blueprint.put("/questions/<question_id>")
    def update_question(question_id: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="request body must be a JSON object")
        preference_fields = {"starred", "reviewPending", "personalNote"}
        question_fields = {"part", "topicId", "prompt", "cue"}
        allowed = preference_fields | question_fields
        if not payload or set(payload) - allowed:
            abort(400, description="provide custom question content or a personal preference")
        for name in ("starred", "reviewPending"):
            if name in payload and not isinstance(payload[name], bool):
                abort(400, description=f"{name} must be a boolean")
        if "personalNote" in payload and not isinstance(payload["personalNote"], str):
            abort(400, description="personalNote must be text")
        if len(payload.get("personalNote", "")) > 10000:
            abort(400, description="personalNote must be 10,000 characters or fewer")
        content_keys = set(payload) & question_fields
        preference_keys = set(payload) & preference_fields
        result = None
        preferences = None
        with db.write_tx(g.db):
            if content_keys:
                if not {"part", "topicId", "prompt"}.issubset(content_keys):
                    abort(400, description="editing question content requires part, topicId and prompt")
                existing = read_question(g.db, question_id)
                if existing is None:
                    abort(404, description="Speaking question not found")
                if not existing["isCustom"]:
                    abort(409, description="source questions are read-only; copy the question to edit it")
                fields = custom_question_fields(payload)
                try:
                    result = update_custom_question(g.db, question_id, **fields)
                except ValueError as exc:
                    if str(exc) == "topic not found":
                        abort(404, description="Speaking topic not found")
                    abort(400, description=str(exc))
            if preference_keys:
                preferences = update_question_preferences(
                    g.db,
                    question_id,
                    starred=payload.get("starred"),
                    review_pending=payload.get("reviewPending"),
                    personal_note=payload.get("personalNote"),
                )
                if preferences is None:
                    abort(404, description="Speaking question not found")
        if content_keys:
            result = read_question(g.db, question_id)
        elif preference_keys:
            result = preferences
        if result is None:
            abort(404, description="Speaking question not found")
        return jsonify({"ok": True, "data": result})

    @blueprint.get("/questions/random")
    def get_random_question():
        try:
            part_raw = request.args.get("part", "").strip()
            part = int(part_raw) if part_raw else None
            if part not in (None, 1, 2, 3):
                raise ValueError
        except (TypeError, ValueError):
            abort(400, description="part must be 1, 2 or 3")
        question = pick_random_question(
            g.db,
            part=part,
            topic_id=request.args.get("topic") or None,
            search=request.args.get("search", "")[:120],
            starred=request.args.get("starred", "") in {"1", "true"},
            review_pending=request.args.get("review", "") in {"1", "true"},
        )
        if question is None:
            abort(404, description="no matching speaking questions found")
        return jsonify({"ok": True, "data": question})

    @blueprint.get("/questions/<question_id>")
    def get_question(question_id: str):
        result = read_question(g.db, question_id)
        if result is None:
            abort(404, description="Speaking question not found")
        return jsonify({"ok": True, "data": result})

    @blueprint.delete("/questions/<question_id>")
    def delete_question_route(question_id: str):
        try:
            deleted = delete_custom_question(g.db, question_id)
        except ValueError as exc:
            abort(409, description=str(exc))
        if deleted is None:
            abort(404, description="Speaking question not found")
        return jsonify({"ok": True, "data": {"deleted": True, "id": question_id}})

    @blueprint.get("/sets")
    def get_sets():
        return jsonify({"ok": True, "data": list_mock_sets(g.db)})

    @blueprint.post("/sets/generate")
    def post_generate_set():
        try:
            plan = generate_mock_plan(g.db)
        except ValueError as exc:
            abort(409, description=str(exc))
        return jsonify({"ok": True, "data": {"plan": plan}})

    @blueprint.post("/sets")
    def post_set():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="request body must be a JSON object")
        try:
            saved_set = save_mock_set(g.db, payload.get("title"), payload.get("plan"))
        except ValueError as exc:
            abort(400, description=str(exc))
        return jsonify({"ok": True, "data": saved_set}), 201

    @blueprint.get("/sets/<set_id>")
    def get_set(set_id: str):
        saved_set = get_mock_set(g.db, set_id)
        if saved_set is None:
            abort(404, description="Speaking set not found")
        return jsonify({"ok": True, "data": saved_set})

    @blueprint.delete("/sets/<set_id>")
    def delete_set_route(set_id: str):
        if not delete_mock_set(g.db, set_id):
            abort(404, description="Speaking set not found")
        return jsonify({"ok": True, "data": {"deleted": True, "id": set_id}})

    @blueprint.get("/sessions")
    def get_sessions():
        mode = request.args.get("mode", "").strip() or None
        status = request.args.get("status", "").strip() or None
        if mode not in (None, "practice", "mock"):
            abort(400, description="mode must be practice or mock")
        if status not in (None, "draft", "running", "completed", "aborted"):
            abort(400, description="status must be draft, running, completed or aborted")
        try:
            limit = int(request.args.get("limit", "25"))
            offset = int(request.args.get("offset", "0"))
        except (TypeError, ValueError):
            abort(400, description="limit and offset must be integers")
        return jsonify({
            "ok": True,
            "data": list_sessions(
                g.db,
                mode=mode,
                status=status,
                limit=min(100, max(1, limit)),
                offset=max(0, offset),
            ),
        })

    @blueprint.post("/sessions")
    def post_session():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="request body must be a JSON object")
        mode = payload.get("mode", "practice")
        if mode == "mock":
            set_id = payload.get("setId")
            if not isinstance(set_id, str) or not set_id:
                abort(400, description="setId is required for mock sessions")
            session = create_mock_session_from_set(g.db, set_id)
            if session is None:
                abort(404, description="Speaking set not found")
            return jsonify({"ok": True, "data": session}), 201
        if mode != "practice":
            abort(400, description="mode must be 'practice' or 'mock'")
        question_id = payload.get("questionId")
        if not isinstance(question_id, str) or not question_id:
            abort(400, description="questionId is required for practice")
        question = read_question(g.db, question_id)
        if question is None:
            abort(404, description="Speaking question not found")
        session = create_practice_session(g.db, question)
        return jsonify({"ok": True, "data": session}), 201

    @blueprint.get("/sessions/<session_id>")
    def get_session(session_id: str):
        session = get_session_detail(g.db, session_id)
        if session is None:
            abort(404, description="Speaking session not found")
        return jsonify({"ok": True, "data": session})

    @blueprint.delete("/sessions/<session_id>")
    def delete_session_route(session_id: str):
        try:
            deleted = delete_session(g.db, session_id)
        except ValueError as exc:
            abort(409, description=str(exc))
        if deleted is None:
            abort(404, description="Speaking session not found")
        data_dir = Path(current_app.config["DATA_DIR"]).resolve()
        recording_dir = (data_dir / "speaking" / "recordings").resolve()
        for rel_path in deleted.pop("audioPaths", []):
            file_path = resolve_data_asset(data_dir, rel_path)
            if file_path is not None and file_path.resolve().parent == recording_dir:
                try:
                    file_path.unlink(missing_ok=True)
                except OSError:
                    current_app.logger.debug("Could not remove deleted session recording: %s", file_path)
        return jsonify({"ok": True, "data": deleted})

    @blueprint.post("/sessions/<session_id>/retry")
    def post_session_retry(session_id: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or set(payload) != {"answerId"} or not isinstance(payload.get("answerId"), str):
            abort(400, description="answerId is required")
        try:
            session = create_retry_session(g.db, session_id, payload["answerId"])
        except LookupError as exc:
            abort(404, description=str(exc))
        except ValueError as exc:
            abort(409, description=str(exc))
        return jsonify({"ok": True, "data": session}), 201

    @blueprint.get("/sessions/<session_id>/preflight")
    def get_session_preflight(session_id: str):
        try:
            preflight = get_mock_preflight(g.db, session_id, str(current_app.config["DATA_DIR"]))
        except ValueError as exc:
            abort(409, description=str(exc))
        if preflight is None:
            abort(404, description="Speaking session not found")
        return jsonify({"ok": True, "data": preflight})

    @blueprint.post("/sessions/<session_id>/preflight")
    def post_session_preflight(session_id: str):
        payload = request.get_json(silent=True)
        allowed = {
            "soundCheckPlayed", "soundConfirmed", "micRecorded",
            "micPlaybackConfirmed", "localEnglishVoice", "preparedAnswerIds",
        }
        if not isinstance(payload, dict) or set(payload) != allowed:
            abort(400, description="provide the complete sound, microphone and prompt preparation checks")
        try:
            preflight = get_mock_preflight(g.db, session_id, str(current_app.config["DATA_DIR"]))
        except ValueError as exc:
            abort(409, description=str(exc))
        if preflight is None:
            abort(404, description="Speaking session not found")
        if preflight["missingQuestionAudio"]:
            abort(409, description="one or more saved question audio files are unavailable")
        try:
            saved = mark_mock_preflight_ready(g.db, session_id, payload)
        except ValueError as exc:
            abort(409, description=str(exc))
        return jsonify({"ok": True, "data": saved}), 200

    @blueprint.post("/sessions/<session_id>/start")
    def post_session_start(session_id: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or payload:
            abort(400, description="start request does not accept additional fields")
        with db.write_tx(g.db):
            session = get_session_detail(g.db, session_id)
            if session is None:
                abort(404, description="Speaking session not found")
            if session["mode"] != "mock":
                abort(409, description="only a mock session can start an examiner flow")
            if session["status"] != "draft":
                abort(409, description="this mock has already started; strict mocks cannot resume")
            if not session["state"].get("preflight", {}).get("ready"):
                abort(409, description="complete sound and microphone preflight before starting")
            try:
                state = exam_engine.start_exam(session["plan"])
            except exam_engine.ExamStateError as exc:
                abort(409, description=str(exc))
            token = uuid.uuid4().hex
            state["examInstanceToken"] = token
            state["examClientAttached"] = False
            updated = update_session_runtime_state(
                g.db, session_id, state, status="running", started_at=db.iso()
            )
        return jsonify({
            "ok": True,
            "data": {
                "sessionId": session_id,
                "instanceToken": token,
                "state": updated["state"],
                "remainingSeconds": exam_engine.remaining_seconds(state),
            },
        }), 200

    @blueprint.get("/sessions/<session_id>/exam")
    def get_session_exam(session_id: str):
        token = request.args.get("instance", "")
        aborted_on_reload = False
        with db.write_tx(g.db):
            session = get_session_detail(g.db, session_id)
            if session is None:
                abort(404, description="Speaking session not found")
            if session["mode"] != "mock":
                abort(409, description="only a mock session can open the examiner flow")
            if session["status"] != "running":
                abort(409, description="mock exam is not running")
            state = session["state"]
            if not token or token != state.get("examInstanceToken"):
                abort(409, description="mock exam launch token is missing or invalid")
            if state.get("examClientAttached"):
                state.update({"stage": "ABORTED", "action": "finish", "abortReason": "exam page was reloaded"})
                update_session_runtime_state(g.db, session_id, state, status="aborted")
                aborted_on_reload = True
            else:
                state["examClientAttached"] = True
                update_session_runtime_state(g.db, session_id, state)
        if aborted_on_reload:
            abort(409, description="strict mock was marked aborted after the exam page was reloaded")
        session = get_session_detail(g.db, session_id)
        preflight = get_mock_preflight(g.db, session_id, str(current_app.config["DATA_DIR"]))
        return jsonify({
            "ok": True,
            "data": {
                "session": session,
                "state": session["state"],
                "remainingSeconds": exam_engine.remaining_seconds(session["state"]),
                "preflight": preflight,
            },
        })

    @blueprint.post("/sessions/<session_id>/event")
    def post_session_event(session_id: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="event payload must be an object")
        event_type = payload.get("type")
        expected_state_id = payload.get("expectedStateId")
        expected_keys = {"type", "expectedStateId", "answerId"} if event_type == "answer_saved" else {"type", "expectedStateId"}
        if set(payload) != expected_keys or event_type not in {"audio_ended", "answer_saved", "prep_ended"} or not isinstance(expected_state_id, str):
            abort(400, description="provide a valid audio_ended, prep_ended or answer_saved event and expectedStateId")
        if event_type == "answer_saved" and not isinstance(payload.get("answerId"), str):
            abort(400, description="answerId must be text for answer_saved events")
        answer_id = payload.get("answerId")
        with db.write_tx(g.db):
            session = get_session_detail(g.db, session_id)
            if session is None:
                abort(404, description="Speaking session not found")
            if session["mode"] != "mock" or session["status"] != "running":
                abort(409, description="mock session is not running")
            if event_type == "answer_saved":
                answer = get_answer(g.db, answer_id)
                if answer is None or answer["session_id"] != session_id:
                    abort(404, description="answer does not belong to this Speaking session")
                if not answer["audio_path"] or not answer["duration_ms"]:
                    abort(409, description="save the recorded audio before advancing")
                if resolve_data_asset(current_app.config["DATA_DIR"], answer["audio_path"]) is None:
                    abort(409, description="recorded audio file is unavailable")
                duration_limit_ms = {"P2_TALK": 121500, "P3_ANSWER": 301500}.get(session["state"].get("stage"))
                if duration_limit_ms and answer["duration_ms"] > duration_limit_ms:
                    abort(409, description="recording exceeded the speaking time limit for this exam stage")
            try:
                next_state = exam_engine.transition(
                    session["state"],
                    session["plan"],
                    session["answers"],
                    event_type,
                    expected_state_id,
                    answer_id=answer_id,
                )
                for persistent_key in ("examInstanceToken", "examClientAttached", "preflight", "clockMode"):
                    if persistent_key in session["state"] and persistent_key not in next_state:
                        next_state[persistent_key] = session["state"][persistent_key]
                if event_type == "answer_saved":
                    mark_audio_answer_submitted(g.db, answer_id)
            except exam_engine.ExamStateError as exc:
                abort(409, description=str(exc))
            except ValueError as exc:
                abort(409, description=str(exc))
            status = "completed" if next_state.get("stage") == "COMPLETE" else None
            updated = update_session_runtime_state(
                g.db,
                session_id,
                next_state,
                status=status,
            )
        return jsonify({
            "ok": True,
            "data": {
                "state": updated["state"],
                "remainingSeconds": exam_engine.remaining_seconds(updated["state"]),
            },
        })

    @blueprint.post("/sessions/<session_id>/abort")
    def post_session_abort(session_id: str):
        with db.write_tx(g.db):
            session = get_session_detail(g.db, session_id)
            if session is None:
                abort(404, description="Speaking session not found")
            if session["mode"] != "mock":
                abort(409, description="only a mock session can be aborted")
            if session["status"] == "running":
                state = {**session["state"], "stage": "ABORTED", "action": "finish", "abortReason": "left_exam"}
                update_session_runtime_state(g.db, session_id, state, status="aborted")
        return jsonify({"ok": True, "data": get_session_detail(g.db, session_id)})

    @blueprint.put("/sessions/<session_id>/prep-notes")
    def put_session_prep_notes(session_id: str):
        payload = request.get_json(silent=True)
        if (
            not isinstance(payload, dict)
            or set(payload) != {"answerId", "text"}
            or not isinstance(payload.get("answerId"), str)
            or not isinstance(payload.get("text"), str)
        ):
            abort(400, description="answerId and text are required")
        if len(payload["text"]) > 2000:
            abort(400, description="prep notes must be 2,000 characters or fewer")
        try:
            saved = save_mock_prep_notes(g.db, session_id, payload["answerId"], payload["text"])
        except ValueError as exc:
            abort(409, description=str(exc))
        if saved is None:
            abort(404, description="Speaking session or answer not found")
        return jsonify({"ok": True, "data": {"answerId": saved["id"], "text": saved["prep_notes"]}})

    @blueprint.post("/sessions/<session_id>/report")
    def post_session_feedback_report(session_id: str):
        payload = request.get_json(silent=True)
        if (
            not isinstance(payload, dict)
            or set(payload) != {"answerId", "answerTextSource"}
            or not isinstance(payload.get("answerId"), str)
            or not isinstance(payload.get("answerTextSource"), str)
        ):
            abort(400, description="answerId and answerTextSource are required")
        session = get_session_detail(g.db, session_id)
        if session is None:
            abort(404, description="Speaking session not found")
        if session["mode"] == "mock":
            abort(409, description="use the whole-mock report action for a mock session")
        answer = next(
            (item for item in session["answers"] if item["id"] == payload["answerId"]),
            None,
        )
        if answer is None:
            abort(404, description="answer does not belong to this Speaking session")
        if not answer["submittedAt"]:
            abort(409, description="submit the original answer before requesting feedback")
        try:
            selected = select_answer_text_for_feedback(
                g.db, answer["id"], payload["answerTextSource"]
            )
        except LookupError as exc:
            abort(404, description=str(exc))
        except ValueError as exc:
            abort(400, description=str(exc))

        settings = read_speaking_settings(g.db)
        question = answer["questionSnapshot"]
        coach_payload = {
            "question": question,
            "answer_text": selected["text"],
            "answer_text_source": selected["source"],
            "source_label": selected["sourceLabel"],
            "target_band": settings["targetBand"],
            "help_language": settings["helpLanguage"],
        }
        configured_model = settings.get("codexModel") or ""
        model_label = configured_model or "Codex App Server default"
        try:
            report = analyze_with_codex(
                coach_payload,
                Path(current_app.config["DATA_DIR"]) / "speaking" / "coach",
                model=configured_model or None,
            )
        except CodexAppServerError as exc:
            return jsonify({
                "ok": False,
                "error": {"code": "codex_unavailable", "message": str(exc)},
            }), 503

        snapshot = {
            "sessionId": session_id,
            "answerId": answer["id"],
            "question": question,
            "answerTextSource": selected["source"],
            "answerTextSourceLabel": selected["sourceLabel"],
            "answerText": selected["text"],
            "targetBand": settings["targetBand"],
            "helpLanguage": settings["helpLanguage"],
        }
        try:
            saved = save_feedback_report(
                g.db, session_id, answer["id"], snapshot, report, model_label
            )
        except ValueError as exc:
            abort(409, description=str(exc))
        return jsonify({"ok": True, "data": saved}), 201

    @blueprint.post("/sessions/<session_id>/mock-report")
    def post_mock_feedback_report(session_id: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or set(payload) != {"answerSources"}:
            abort(400, description="answerSources is required")
        source_rows = payload.get("answerSources")
        if not isinstance(source_rows, list) or any(
            not isinstance(item, dict)
            or set(item) != {"answerId", "source"}
            or not isinstance(item.get("answerId"), str)
            or not isinstance(item.get("source"), str)
            for item in source_rows
        ):
            abort(400, description="answerSources must contain answerId/source pairs")
        session = get_session_detail(g.db, session_id)
        if session is None:
            abort(404, description="Speaking session not found")
        if session["mode"] != "mock" or session["status"] not in {"completed", "aborted"}:
            abort(409, description="finish or abort the mock before generating its report")
        answered = [answer for answer in session["answers"] if answer.get("submittedAt")]
        if not answered:
            abort(409, description="this mock has no saved answers to review")
        expected_ids = [answer["id"] for answer in answered]
        submitted_ids = [item["answerId"] for item in source_rows]
        if submitted_ids != expected_ids:
            abort(400, description="choose one answer text source for every saved answer in session order")

        settings = read_speaking_settings(g.db)
        prompt_answers = []
        snapshot_answers = []
        for answer, source_choice in zip(answered, source_rows):
            if not answer.get("audioUrl"):
                abort(409, description=f"answer {answer['ordinal'] + 1} has no saved recording")
            try:
                selected = select_answer_text_for_feedback(
                    g.db, answer["id"], source_choice["source"]
                )
            except LookupError as exc:
                abort(404, description=str(exc))
            except ValueError as exc:
                abort(409, description=str(exc))
            question = answer["questionSnapshot"]
            prompt_answers.append({
                "answerOrdinal": answer["ordinal"],
                "part": question.get("part"),
                "topicTitle": question.get("topicTitle", ""),
                "question": question.get("prompt", ""),
                "cue": question.get("cue", []),
                "answerTextSource": selected["source"],
                "answerTextSourceLabel": selected["sourceLabel"],
                "selectedAnswer": selected["text"],
            })
            snapshot_answers.append({
                "answerId": answer["id"],
                "answerOrdinal": answer["ordinal"],
                "part": question.get("part"),
                "question": question.get("prompt", ""),
                "answerTextSource": selected["source"],
                "answerTextSourceLabel": selected["sourceLabel"],
                "answerText": selected["text"],
            })

        configured_model = settings.get("codexModel") or ""
        model_label = configured_model or "Codex App Server default"
        try:
            report = analyze_mock_with_codex(
                {
                    "answers": prompt_answers,
                    "target_band": settings["targetBand"],
                    "help_language": settings["helpLanguage"],
                },
                Path(current_app.config["DATA_DIR"]) / "speaking" / "coach",
                model=configured_model or None,
            )
        except CodexAppServerError as exc:
            return jsonify({
                "ok": False,
                "error": {"code": "codex_unavailable", "message": str(exc)},
            }), 503
        snapshot = {
            "sessionId": session_id,
            "reportType": "mock",
            "answerId": answered[0]["id"],
            "answerSources": snapshot_answers,
            "targetBand": settings["targetBand"],
            "helpLanguage": settings["helpLanguage"],
        }
        try:
            saved = save_feedback_report(
                g.db, session_id, answered[0]["id"], snapshot, report, model_label
            )
        except ValueError as exc:
            abort(409, description=str(exc))
        return jsonify({"ok": True, "data": saved}), 201

    @blueprint.post("/sessions/<session_id>/chat")
    def post_session_feedback_chat(session_id: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get("answerId"), str):
            abort(400, description="answerId is required")
        if set(payload) not in ({"answerId", "message"}, {"answerId", "action"}):
            abort(400, description="provide answerId and either message or action")

        action_prompts = {
            "explain": "请用更简单的中文解释这份反馈里最重要的一条建议，并给一个短英文例句。",
            "simpler": "请把反馈中的表达改得更简单自然，解释关键改动。",
            "followup": "请像雅思口语考官一样，围绕当前题目提出一个简短的英文追问。只问一个问题。",
        }
        if "action" in payload:
            if payload.get("action") not in action_prompts:
                abort(400, description="action must be explain, simpler or followup")
            user_message = action_prompts[payload["action"]]
        else:
            raw_message = payload.get("message")
            if not isinstance(raw_message, str) or not raw_message.strip():
                abort(400, description="message must contain text")
            if len(raw_message) > 2000:
                abort(400, description="message must be 2,000 characters or fewer")
            user_message = raw_message.strip()

        session = get_session_detail(g.db, session_id)
        if session is None:
            abort(404, description="Speaking session not found")
        saved_report = session.get("report")
        if not saved_report:
            abort(409, description="generate a feedback report before starting coach chat")
        snapshot = saved_report.get("inputSnapshot") or {}
        answer_id = payload["answerId"]
        if saved_report.get("answerId") != answer_id or snapshot.get("answerId") != answer_id:
            abort(409, description="answerId does not match the current feedback report")
        answer = next((item for item in session["answers"] if item["id"] == answer_id), None)
        if answer is None:
            abort(404, description="answer does not belong to this Speaking session")
        if not answer.get("submittedAt"):
            abort(409, description="submit the original answer before starting coach chat")
        source = snapshot.get("answerTextSource")
        source_label = snapshot.get("answerTextSourceLabel")
        answer_text = snapshot.get("answerText")
        question = snapshot.get("question")
        if not all(isinstance(value, str) and value.strip() for value in (source, source_label, answer_text)) or not isinstance(question, dict):
            abort(409, description="saved feedback report is missing its selected answer snapshot")

        settings = read_speaking_settings(g.db)
        history = get_feedback_messages(g.db, session_id, saved_report["id"])
        coach_payload = {
            "question": question,
            "answer_text": answer_text,
            "answer_text_source": source,
            "source_label": source_label,
            "feedback_report": saved_report.get("report") or {},
            "history": history[-12:],
            "user_message": user_message,
            "target_band": snapshot.get("targetBand", settings["targetBand"]),
            "help_language": snapshot.get("helpLanguage", settings["helpLanguage"]),
        }
        configured_model = settings.get("codexModel") or ""
        try:
            assistant_text = reply_with_codex(
                coach_payload,
                Path(current_app.config["DATA_DIR"]) / "speaking" / "coach",
                model=configured_model or None,
            )
        except CodexAppServerError as exc:
            return jsonify({
                "ok": False,
                "error": {"code": "codex_unavailable", "message": str(exc)},
            }), 503

        try:
            messages = save_chat_exchange(
                g.db, session_id, answer_id, saved_report["id"], user_message, assistant_text
            )
        except ValueError as exc:
            abort(409, description=str(exc))
        return jsonify({"ok": True, "data": {"messages": messages, "reply": assistant_text}}), 201

    @blueprint.put("/answers/<answer_id>/draft")
    def put_answer_draft(answer_id: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
            abort(400, description="text must be a string")
        try:
            answer = update_answer_draft(g.db, answer_id, payload["text"])
        except ValueError as exc:
            abort(409, description=str(exc))
        if answer is None:
            abort(404, description="Speaking answer not found")
        return jsonify({
            "ok": True,
            "data": {"id": answer["id"], "draftText": answer["draft_text"]},
        })

    @blueprint.post("/answers/<answer_id>/submit")
    def post_answer_submit(answer_id: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400, description="request body must be a JSON object")
        use_audio = payload.get("useAudio") is True and "text" not in payload
        if not use_audio and not isinstance(payload.get("text"), str):
            abort(400, description="text must be a string")
        with db.write_tx(g.db):
            try:
                answer = (
                    mark_audio_answer_submitted(g.db, answer_id)
                    if use_audio
                    else submit_answer(g.db, answer_id, payload["text"])
                )
            except ValueError as exc:
                status = 400 if "non-whitespace" in str(exc) else 409
                abort(status, description=str(exc))
            if answer is None:
                abort(404, description="Speaking answer not found")
            session = get_session_detail(g.db, answer["session_id"])
            if session and session["mode"] == "practice":
                set_session_status(g.db, session["id"], "completed")
        return jsonify({
            "ok": True,
            "data": {
                "id": answer["id"],
                "draftText": answer["draft_text"],
                "submittedText": answer["submitted_text"],
                "submittedAt": answer["submitted_at"],
            },
        })

    @blueprint.post("/answers/<answer_id>/audio")
    def post_answer_audio(answer_id: str):
        answer = get_answer(g.db, answer_id)
        if answer is None:
            abort(404, description="Speaking answer not found")
        if answer["submitted_at"]:
            abort(409, description="submitted answers are locked; start a new practice session to retry")
        upload = request.files.get("file")
        if upload is None:
            abort(400, description="audio file is required")
        try:
            mime = (upload.mimetype or "").split(";", 1)[0].strip().lower()
            extensions = {
                "audio/webm": ".webm",
                "video/webm": ".webm",
                "audio/ogg": ".ogg",
                "audio/mp4": ".m4a",
                "audio/wav": ".wav",
                "audio/x-wav": ".wav",
                "audio/mpeg": ".mp3",
                "audio/aac": ".aac",
                "audio/3gpp": ".3gp",
            }
            extension = extensions.get(mime)
            if extension is None:
                abort(415, description=f"unsupported audio type: {mime or 'unknown'}")
            upload.stream.seek(0, 2)
            byte_count = upload.stream.tell()
            upload.stream.seek(0)
            if byte_count <= 0:
                abort(400, description="audio file is empty")
            if byte_count > 50 * 1024 * 1024:
                abort(413, description="audio file must be 50 MiB or smaller")

            data_dir = Path(current_app.config["DATA_DIR"]).resolve()
            recording_dir = data_dir / "speaking" / "recordings"
            recording_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{uuid.uuid4().hex}{extension}"
            destination = recording_dir / filename
            relative_path = f"speaking/recordings/{filename}"
            try:
                duration_ms = int(request.form.get("durationMs", "0"))
            except (TypeError, ValueError):
                abort(400, description="durationMs must be a non-negative integer")
            if duration_ms < 0:
                abort(400, description="durationMs must be a non-negative integer")
            upload.save(destination)
        finally:
            upload.close()
        try:
            saved = save_answer_audio(
                g.db,
                answer_id,
                relative_path,
                duration_ms,
            )
        except ValueError as exc:
            destination.unlink(missing_ok=True)
            abort(409, description=str(exc))
        if saved is None:
            destination.unlink(missing_ok=True)
            abort(404, description="Speaking answer not found")
        previous = saved.get("previous_audio_path")
        if previous:
            old_file = resolve_data_asset(data_dir, previous)
            if old_file is not None and old_file.parent.resolve() == recording_dir.resolve():
                try:
                    old_file.unlink(missing_ok=True)
                except OSError:
                    # A browser may still have the previous audio response open
                    # (notably on Windows). Keep the new recording successful;
                    # an unreachable old file is harmless and can be cleaned up later.
                    current_app.logger.debug("Could not remove replaced speaking recording: %s", old_file)
        return jsonify({
            "ok": True,
            "data": {
                "id": saved["id"],
                "audioUrl": f"/api/speaking/answers/{answer_id}/audio",
                "durationMs": saved["duration_ms"],
                "inputType": "audio",
            },
        }), 201

    @blueprint.get("/answers/<answer_id>/audio")
    def get_answer_audio(answer_id: str):
        answer = get_answer(g.db, answer_id)
        if answer is None or not answer["audio_path"]:
            abort(404, description="recording not found")
        path = resolve_data_asset(current_app.config["DATA_DIR"], answer["audio_path"])
        if path is None:
            abort(404, description="recording not found")
        mime = {
            ".webm": "audio/webm",
            ".ogg": "audio/ogg",
            ".m4a": "audio/mp4",
            ".wav": "audio/wav",
            ".mp3": "audio/mpeg",
            ".aac": "audio/aac",
            ".3gp": "audio/3gpp",
        }.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return send_file(path, mimetype=mime, conditional=True, max_age=0)

    @blueprint.post("/answers/<answer_id>/transcribe")
    def post_answer_transcription(answer_id: str):
        answer = get_answer(g.db, answer_id)
        if answer is None:
            abort(404, description="Speaking answer not found")
        answer_session = get_session_detail(g.db, answer["session_id"])
        mock_after_exam = bool(
            answer_session
            and answer_session["mode"] == "mock"
            and answer_session["status"] in {"completed", "aborted"}
        )
        practice_audio_first = can_transcribe_submitted_practice_audio(
            answer, answer_session["mode"] if answer_session else None
        )
        if answer["submitted_at"] and not mock_after_exam and not practice_audio_first:
            abort(409, description="submitted answers are locked; start a new practice session to retry")
        if answer_session and answer_session["mode"] == "mock" and not mock_after_exam:
            abort(409, description="transcribe a mock only after it has completed or been aborted")
        if not answer["audio_path"]:
            abort(409, description="save a local audio recording before transcription")
        expected_audio_path = answer["audio_path"]
        audio_path = resolve_data_asset(current_app.config["DATA_DIR"], expected_audio_path)
        if audio_path is None:
            abort(404, description="recording not found")

        settings = read_speaking_settings(g.db)
        model_path = resolve_model_path(
            settings.get("asrModelPath"),
            current_app.root_path,
            settings.get("asrModel", "small"),
        )
        try:
            result = transcribe_local(audio_path, model_path)
            metadata = {
                key: result[key]
                for key in (
                    "model", "engine", "device", "computeType", "language",
                    "languageProbability", "durationSeconds", "elapsedSeconds",
                )
            }
            saved = save_answer_transcription(
                g.db,
                answer_id,
                result["rawText"],
                result["segments"],
                metadata,
                allow_submitted=mock_after_exam,
                allow_submitted_audio_first_transcribe=practice_audio_first,
                expected_audio_path=expected_audio_path,
            )
        except ValueError as exc:
            abort(409, description=str(exc))
        except ASRError as exc:
            return jsonify({
                "ok": False,
                "error": {"code": exc.code, "message": str(exc)},
            }), exc.status
        if saved is None:
            abort(404, description="Speaking answer not found")
        return jsonify({
            "ok": True,
            "data": {
                "id": saved["id"],
                "rawText": saved["transcript_raw"],
                "segments": saved["asrSegments"],
                "language": result["language"],
                "languageProbability": result["languageProbability"],
                "durationSeconds": result["durationSeconds"],
                "elapsedSeconds": result["elapsedSeconds"],
                "model": result["model"],
                "engine": result["engine"],
                "device": result["device"],
                "computeType": result["computeType"],
            },
        })

    @blueprint.put("/answers/<answer_id>/transcript")
    def put_answer_transcript_correction(answer_id: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or set(payload) != {"correctedText"}:
            abort(400, description="correctedText must be the only field")
        corrected_text = payload.get("correctedText")
        if not isinstance(corrected_text, str):
            abort(400, description="correctedText must be text")
        if len(corrected_text) > 20000:
            abort(400, description="correctedText must be 20,000 characters or fewer")
        try:
            answer = save_transcript_correction(g.db, answer_id, corrected_text)
        except ValueError as exc:
            abort(409, description=str(exc))
        if answer is None:
            abort(404, description="Speaking answer not found")
        return jsonify({
            "ok": True,
            "data": {
                "id": answer["id"],
                "rawText": answer["transcript_raw"],
                "correctedText": answer["transcript_corrected"],
                "asrSegments": answer["asrSegments"],
            },
        })

    @blueprint.get("/sessions/<session_id>/export.md")
    def get_session_markdown_export(session_id: str):
        session = get_session_detail(g.db, session_id)
        if session is None:
            abort(404, description="Speaking session not found")
        response = Response(session_markdown(session), mimetype="text/markdown; charset=utf-8")
        response.headers["Content-Disposition"] = f'attachment; filename="speaking-session-{session_id}.md"'
        return response

    @blueprint.get("/media/<asset_id>")
    def get_media(asset_id: str):
        row = g.db.execute(
            "SELECT relative_path, mime FROM speaking_assets WHERE id=?",
            (asset_id,),
        ).fetchone()
        if row is None:
            abort(404)
        path = resolve_data_asset(current_app.config["DATA_DIR"], row["relative_path"])
        if path is None:
            abort(404)
        return send_file(path, mimetype=row["mime"], conditional=True, max_age=0)

    return blueprint
