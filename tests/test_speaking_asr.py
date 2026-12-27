"""Offline ASR service and endpoint acceptance tests using isolated data."""
from __future__ import annotations

import io
import shutil
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import db
from app import create_app
from speaking import repository
from speaking.asr import ASRError, default_model_path, get_asr_status, resolve_model_path, transcribe_local


class SpeakingASRServiceTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"asr-service-{uuid.uuid4().hex[:10]}"
        self.model_dir = self.root / "model"
        self.model_dir.mkdir(parents=True)
        for name in ("model.bin", "config.json", "tokenizer.json"):
            (self.model_dir / name).write_bytes(b"fixture")
        self.audio = self.root / "answer.wav"
        self.audio.write_bytes(b"local fixture audio")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_status_requires_installed_component_and_complete_local_model(self):
        with patch("speaking.asr.importlib.util.find_spec", return_value=None):
            status = get_asr_status(str(self.model_dir), self.root)
        self.assertFalse(status["ready"])
        self.assertEqual(status["code"], "dependency_missing")
        self.assertEqual(status["device"], "cpu")

    def test_model_size_selects_the_matching_local_directory(self):
        expected = self.root.resolve() / "models" / "faster-whisper-medium"
        self.assertEqual(default_model_path(self.root, "medium"), expected)
        self.assertEqual(resolve_model_path("", self.root, "medium"), expected)
        with self.assertRaises(ValueError):
            default_model_path(self.root, "large")

    def test_status_reports_installed_but_unloadable_native_runtime(self):
        with patch("speaking.asr.importlib.util.find_spec", return_value=object()), patch(
            "speaking.asr.importlib.import_module", side_effect=ImportError("native DLL missing")
        ):
            status = get_asr_status(str(self.model_dir), self.root)
        self.assertFalse(status["ready"])
        self.assertEqual(status["code"], "dependency_load_failed")
        self.assertFalse(status["runtimeReady"])

    def test_transcription_consumes_lazy_segments_and_keeps_raw_text(self):
        captured = {}

        class FakeModel:
            def transcribe(self, audio_path, **kwargs):
                captured["audio_path"] = audio_path
                captured["kwargs"] = kwargs

                def segments():
                    captured["iterated"] = True
                    yield SimpleNamespace(start=0.0, end=1.25, text=" I enjoy reading")
                    yield SimpleNamespace(start=1.25, end=2.5, text=" every day.")

                return segments(), SimpleNamespace(
                    language="en", language_probability=0.9876, duration=2.5
                )

        result = transcribe_local(
            self.audio, self.model_dir, model_loader=lambda _path: FakeModel()
        )
        self.assertTrue(captured["iterated"])
        self.assertEqual(captured["kwargs"]["language"], "en")
        self.assertEqual(captured["kwargs"]["task"], "transcribe")
        self.assertEqual(result["rawText"], "I enjoy reading every day.")
        self.assertEqual(result["segments"][0], {"start": 0.0, "end": 1.25, "text": " I enjoy reading"})
        self.assertEqual(result["model"], "model")
        self.assertEqual(result["computeType"], "int8")
        self.assertGreaterEqual(result["elapsedSeconds"], 0)

    def test_incomplete_model_is_rejected_before_loading(self):
        (self.model_dir / "tokenizer.json").unlink()
        loader_called = False

        def loader(_path):
            nonlocal loader_called
            loader_called = True
            raise AssertionError("model must not load")

        with self.assertRaisesRegex(ASRError, "模型文件不完整"):
            transcribe_local(self.audio, self.model_dir, model_loader=loader)
        self.assertFalse(loader_called)

    def test_whisper_is_constructed_from_local_path_in_offline_cpu_mode(self):
        from speaking.asr import _load_model

        captured = {}

        class FakeWhisperModel:
            def __init__(self, model_path, **kwargs):
                captured["model_path"] = model_path
                captured["kwargs"] = kwargs

        fake_package = SimpleNamespace(WhisperModel=FakeWhisperModel)
        with patch.dict("sys.modules", {"faster_whisper": fake_package}):
            _load_model(self.model_dir)
        self.assertEqual(captured["model_path"], str(self.model_dir))
        self.assertEqual(captured["kwargs"]["device"], "cpu")
        self.assertEqual(captured["kwargs"]["compute_type"], "int8")
        self.assertTrue(captured["kwargs"]["local_files_only"])

    def test_asr_metadata_column_migrates_existing_answer_table(self):
        legacy_db = self.root / "legacy.sqlite3"
        conn = db.connect(legacy_db)
        conn.execute(
            "CREATE TABLE speaking_answers (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, "
            "ordinal INTEGER NOT NULL, asr_segments_json TEXT NOT NULL DEFAULT '[]')"
        )
        conn.execute(
            "CREATE TABLE speaking_messages (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, "
            "answer_id TEXT, role TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL)"
        )
        conn.close()
        db.init_db(legacy_db)
        migrated = db.connect(legacy_db)
        try:
            columns = {
                row["name"] for row in migrated.execute("PRAGMA table_info(speaking_answers)")
            }
            self.assertIn("asr_metadata_json", columns)
            message_columns = {
                row["name"] for row in migrated.execute("PRAGMA table_info(speaking_messages)")
            }
            self.assertIn("report_id", message_columns)
        finally:
            migrated.close()


class SpeakingASRRouteTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"asr-route-{uuid.uuid4().hex[:10]}"
        self.app = create_app(self.root, seed_demo=False)
        self.client = self.app.test_client()
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            conn.execute(
                "INSERT INTO speaking_topics(id,title,source,source_id) VALUES(?,?,?,?)",
                ("asr-topic", "Practice", "fixture", "asr-topic"),
            )
            question = repository.create_custom_question(
                conn,
                topic_id="asr-topic",
                part=1,
                prompt="Do you enjoy speaking English?",
            )
            session = repository.create_practice_session(conn, question)
            self.answer_id = session["answers"][0]["id"]
            self.session_id = session["id"]
            self.audio_rel = f"speaking/recordings/{self.answer_id}.wav"
            audio_path = self.root / self.audio_rel
            audio_path.parent.mkdir(parents=True, exist_ok=True)
            audio_path.write_bytes(b"fixture recording")
            repository.save_answer_audio(conn, self.answer_id, self.audio_rel, 2500)
        finally:
            conn.close()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    @staticmethod
    def _result():
        return {
            "rawText": "I enjoy speaking English.",
            "segments": [{"start": 0.0, "end": 2.5, "text": "I enjoy speaking English."}],
            "language": "en",
            "languageProbability": 0.98,
            "durationSeconds": 2.5,
            "elapsedSeconds": 0.42,
            "model": "faster-whisper-small",
            "engine": "faster-whisper",
            "device": "cpu",
            "computeType": "int8",
        }

    def test_endpoint_persists_original_transcript_and_model_metadata_locally(self):
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            repository.update_answer_draft(conn, self.answer_id, "Draft must remain unchanged.")
        finally:
            conn.close()

        with patch("speaking.routes.transcribe_local", return_value=self._result()) as transcribe:
            response = self.client.post(
                f"/api/speaking/answers/{self.answer_id}/transcribe"
            )
        self.assertEqual(response.status_code, 200, response.get_json())
        data = response.get_json()["data"]
        self.assertEqual(data["rawText"], "I enjoy speaking English.")
        self.assertEqual(data["elapsedSeconds"], 0.42)
        self.assertEqual(data["device"], "cpu")
        transcribe.assert_called_once()

        reopened = db.connect(self.app.config["DB_PATH"])
        try:
            answer = repository.get_session_detail(reopened, self.session_id)["answers"][0]
            self.assertEqual(answer["transcriptRaw"], "I enjoy speaking English.")
            self.assertEqual(answer["draftText"], "Draft must remain unchanged.")
            self.assertEqual(answer["asrSegments"][0]["start"], 0.0)
            self.assertEqual(answer["asrMetadata"]["model"], "faster-whisper-small")
            self.assertEqual(answer["asrMetadata"]["elapsedSeconds"], 0.42)
        finally:
            reopened.close()

    def test_status_uses_the_selected_local_model_size(self):
        saved = self.client.put(
            "/api/speaking/settings", json={"asrModel": "medium"}
        )
        self.assertEqual(saved.status_code, 200, saved.get_json())
        response = self.client.get("/api/speaking/asr/status")
        self.assertEqual(response.status_code, 200, response.get_json())
        data = response.get_json()["data"]
        self.assertEqual(data["modelSize"], "medium")
        self.assertTrue(
            data["modelPath"].replace("\\", "/").endswith("models/faster-whisper-medium")
        )

    def test_endpoint_returns_clear_missing_runtime_error(self):
        with patch(
            "speaking.routes.transcribe_local",
            side_effect=ASRError("本地识别组件未安装。", code="dependency_missing"),
        ):
            response = self.client.post(
                f"/api/speaking/answers/{self.answer_id}/transcribe"
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()["error"]["code"], "dependency_missing")

    def test_endpoint_refuses_transcription_after_submission(self):
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            repository.submit_answer(conn, self.answer_id, "I enjoy speaking English.")
        finally:
            conn.close()
        with patch("speaking.routes.transcribe_local") as transcribe:
            response = self.client.post(
                f"/api/speaking/answers/{self.answer_id}/transcribe"
            )
        self.assertEqual(response.status_code, 409)
        transcribe.assert_not_called()

    def test_replacing_recording_clears_transcript_from_previous_audio(self):
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            repository.save_answer_transcription(
                conn,
                self.answer_id,
                "Transcript from the first recording.",
                [{"start": 0.0, "end": 1.0, "text": "Transcript"}],
                {"engine": "faster-whisper", "model": "small", "elapsedSeconds": 0.2},
            )
            second_rel = f"speaking/recordings/{self.answer_id}-second.wav"
            second = self.root / second_rel
            second.write_bytes(b"replacement recording")
            repository.save_answer_audio(conn, self.answer_id, second_rel, 3000)
            answer = repository.get_answer(conn, self.answer_id)
            self.assertIsNone(answer["transcript_raw"])
            self.assertEqual(answer["asrSegments"], [])
            self.assertEqual(answer["asrMetadata"], {})
        finally:
            conn.close()

    def test_correction_changes_only_corrected_version_and_keeps_audio(self):
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            repository.update_answer_draft(conn, self.answer_id, "The spoken answer draft.")
            repository.save_answer_transcription(
                conn,
                self.answer_id,
                "I like play football.",
                [{"start": 0.0, "end": 2.5, "text": "I like play football."}],
                {"engine": "faster-whisper", "model": "small", "device": "cpu"},
            )
        finally:
            conn.close()

        response = self.client.put(
            f"/api/speaking/answers/{self.answer_id}/transcript",
            json={"correctedText": "I like playing football."},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()["data"]["rawText"], "I like play football.")
        self.assertEqual(response.get_json()["data"]["correctedText"], "I like playing football.")

        reopened = db.connect(self.app.config["DB_PATH"])
        try:
            answer = repository.get_session_detail(reopened, self.session_id)["answers"][0]
            self.assertEqual(answer["transcriptRaw"], "I like play football.")
            self.assertEqual(answer["transcriptCorrected"], "I like playing football.")
            self.assertEqual(answer["draftText"], "The spoken answer draft.")
            self.assertEqual((self.root / self.audio_rel).read_bytes(), b"fixture recording")
        finally:
            reopened.close()

    def test_correction_requires_transcription_and_rejects_extra_fields(self):
        no_transcript = self.client.put(
            f"/api/speaking/answers/{self.answer_id}/transcript",
            json={"correctedText": "A corrected version."},
        )
        self.assertEqual(no_transcript.status_code, 409)
        bad_payload = self.client.put(
            f"/api/speaking/answers/{self.answer_id}/transcript",
            json={"correctedText": "A correction.", "transcriptRaw": "overwrite"},
        )
        self.assertEqual(bad_payload.status_code, 400)

    def test_explicit_feedback_source_never_falls_back_to_another_version(self):
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            repository.update_answer_draft(conn, self.answer_id, "The typed submitted draft.")
            repository.save_answer_transcription(
                conn, self.answer_id, "I like play football.", [], {"model": "small"}
            )
            repository.save_transcript_correction(
                conn, self.answer_id, "I like playing football."
            )
            self.assertEqual(
                repository.select_answer_text_for_feedback(conn, self.answer_id, "transcriptRaw")["text"],
                "I like play football.",
            )
            self.assertEqual(
                repository.select_answer_text_for_feedback(conn, self.answer_id, "transcriptCorrected")["text"],
                "I like playing football.",
            )
            repository.save_transcript_correction(conn, self.answer_id, "")
            with self.assertRaisesRegex(ValueError, "selected answer source is empty"):
                repository.select_answer_text_for_feedback(
                    conn, self.answer_id, "transcriptCorrected"
                )
            with self.assertRaisesRegex(ValueError, "answerTextSource"):
                repository.select_answer_text_for_feedback(conn, self.answer_id, "automatic")
        finally:
            conn.close()

    def test_feedback_route_passes_and_snapshots_the_explicit_corrected_version(self):
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            repository.save_answer_transcription(
                conn, self.answer_id, "I like play football.", [], {"model": "small"}
            )
            repository.save_transcript_correction(
                conn, self.answer_id, "I like playing football."
            )
            repository.submit_answer(conn, self.answer_id, "My submitted draft.")
        finally:
            conn.close()

        expected_report = {
            "summary": "You gave a clear personal response.",
            "strengths": ["You answered directly."],
            "priorities": [{
                "issue": "Use a gerund after like.",
                "quote": "I like play football.",
                "explanation": "After like, use playing here.",
                "suggestion": "I like playing football.",
            }],
            "simpleRewrite": "I like playing football.",
            "band7Upgrade": "I enjoy playing football because it helps me relax.",
            "retryTask": "Answer again and add one reason.",
            "estimatedBand": None,
            "pronunciation": None,
        }
        with patch("speaking.routes.analyze_with_codex", return_value=expected_report) as analyze:
            response = self.client.post(
                f"/api/speaking/sessions/{self.session_id}/report",
                json={"answerId": self.answer_id, "answerTextSource": "transcriptCorrected"},
            )
        self.assertEqual(response.status_code, 201, response.get_json())
        passed_payload = analyze.call_args.args[0]
        self.assertEqual(passed_payload["answer_text_source"], "transcriptCorrected")
        self.assertEqual(passed_payload["answer_text"], "I like playing football.")
        self.assertEqual(response.get_json()["data"]["inputSnapshot"]["answerTextSource"], "transcriptCorrected")
        self.assertEqual(response.get_json()["data"]["inputSnapshot"]["answerText"], "I like playing football.")

        reopened = db.connect(self.app.config["DB_PATH"])
        try:
            session = repository.get_session_detail(reopened, self.session_id)
            self.assertEqual(session["report"]["report"]["summary"], expected_report["summary"])
            self.assertEqual(session["report"]["inputSnapshot"]["answerTextSource"], "transcriptCorrected")
            self.assertEqual(session["report"]["inputSnapshot"]["answerText"], "I like playing football.")
        finally:
            reopened.close()

    def test_feedback_route_rejects_empty_selected_version_without_codex_call(self):
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            repository.submit_answer(conn, self.answer_id, "I can speak English.")
        finally:
            conn.close()
        with patch("speaking.routes.analyze_with_codex") as analyze:
            response = self.client.post(
                f"/api/speaking/sessions/{self.session_id}/report",
                json={"answerId": self.answer_id, "answerTextSource": "transcriptCorrected"},
            )
        self.assertEqual(response.status_code, 400)
        analyze.assert_not_called()

    def _save_test_report(self):
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            repository.submit_answer(conn, self.answer_id, "I like playing football because it is fun.")
            snapshot = {
                "sessionId": self.session_id,
                "answerId": self.answer_id,
                "question": {"part": 1, "prompt": "Do you enjoy sports?", "cue": []},
                "answerTextSource": "submittedText",
                "answerTextSourceLabel": "提交原稿",
                "answerText": "I like playing football because it is fun.",
                "targetBand": 7.0,
                "helpLanguage": "zh",
            }
            report = {
                "summary": "You answered clearly.",
                "strengths": ["You gave a reason."],
                "priorities": [],
                "simpleRewrite": "I enjoy football because it is fun.",
                "band7Upgrade": "I enjoy football because it helps me relax.",
                "retryTask": "Add one example.",
                "estimatedBand": None,
                "pronunciation": None,
            }
            return repository.save_feedback_report(
                conn, self.session_id, self.answer_id, snapshot, report, "fixture"
            )
        finally:
            conn.close()

    def test_coach_chat_uses_report_source_scopes_history_and_persists_exchange(self):
        saved = self._save_test_report()
        with patch("speaking.routes.reply_with_codex", return_value="Because the answer needs a reason.") as reply:
            first = self.client.post(
                f"/api/speaking/sessions/{self.session_id}/chat",
                json={"answerId": self.answer_id, "action": "explain"},
            )
        self.assertEqual(first.status_code, 201, first.get_json())
        first_payload = reply.call_args.args[0]
        self.assertEqual(first_payload["answer_text_source"], "submittedText")
        self.assertEqual(first_payload["answer_text"], "I like playing football because it is fun.")
        self.assertEqual(first_payload["history"], [])
        self.assertIn("简单的中文解释", first_payload["user_message"])
        self.assertEqual(len(first.get_json()["data"]["messages"]), 2)

        with patch("speaking.routes.reply_with_codex", return_value="Try adding a personal example.") as reply:
            second = self.client.post(
                f"/api/speaking/sessions/{self.session_id}/chat",
                json={"answerId": self.answer_id, "message": "Can you give me one more practice tip?"},
            )
        self.assertEqual(second.status_code, 201, second.get_json())
        self.assertEqual(len(reply.call_args.args[0]["history"]), 2)
        self.assertEqual(reply.call_args.args[0]["history"][0]["role"], "user")
        self.assertEqual(len(second.get_json()["data"]["messages"]), 4)

        reopened = db.connect(self.app.config["DB_PATH"])
        try:
            session = repository.get_session_detail(reopened, self.session_id)
            self.assertEqual(session["report"]["id"], saved["id"])
            self.assertEqual(len(session["messages"]), 4)
            self.assertEqual(session["messages"][-1]["text"], "Try adding a personal example.")
        finally:
            reopened.close()

    def test_coach_chat_requires_matching_saved_report_and_valid_input(self):
        no_report = self.client.post(
            f"/api/speaking/sessions/{self.session_id}/chat",
            json={"answerId": self.answer_id, "message": "Explain"},
        )
        self.assertEqual(no_report.status_code, 409)
        self._save_test_report()
        bad_action = self.client.post(
            f"/api/speaking/sessions/{self.session_id}/chat",
            json={"answerId": self.answer_id, "action": "grade"},
        )
        self.assertEqual(bad_action.status_code, 400)
        long_message = self.client.post(
            f"/api/speaking/sessions/{self.session_id}/chat",
            json={"answerId": self.answer_id, "message": "x" * 2001},
        )
        self.assertEqual(long_message.status_code, 400)
        with patch("speaking.routes.reply_with_codex", return_value="unused") as reply:
            mismatch = self.client.post(
                f"/api/speaking/sessions/{self.session_id}/chat",
                json={"answerId": "another-answer", "message": "Explain"},
            )
        self.assertEqual(mismatch.status_code, 409)
        reply.assert_not_called()

    def test_failed_codex_chat_does_not_save_half_exchange(self):
        from speaking.codex_client import CodexAppServerError

        self._save_test_report()
        with patch(
            "speaking.routes.reply_with_codex",
            side_effect=CodexAppServerError("Codex is unavailable"),
        ):
            response = self.client.post(
                f"/api/speaking/sessions/{self.session_id}/chat",
                json={"answerId": self.answer_id, "message": "Explain the suggestion."},
            )
        self.assertEqual(response.status_code, 503)
        reopened = db.connect(self.app.config["DB_PATH"])
        try:
            session = repository.get_session_detail(reopened, self.session_id)
            self.assertEqual(session["messages"], [])
        finally:
            reopened.close()

    def test_replacing_feedback_report_clears_only_its_chat_messages(self):
        first = self._save_test_report()
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            repository.save_chat_exchange(
                conn, self.session_id, self.answer_id, first["id"], "Explain", "A reply."
            )
            snapshot = {**first["inputSnapshot"], "answerTextSource": "transcriptRaw", "answerText": "I enjoy football."}
            second = repository.save_feedback_report(
                conn, self.session_id, self.answer_id, snapshot, first["report"], "fixture"
            )
            self.assertNotEqual(first["id"], second["id"])
            self.assertEqual(repository.get_feedback_messages(conn, self.session_id, second["id"]), [])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM speaking_messages").fetchone()[0], 0)
        finally:
            conn.close()

    def test_retry_creates_child_attempt_and_displays_original_vs_new_answer(self):
        original_report = self._save_test_report()
        retry = self.client.post(
            f"/api/speaking/sessions/{self.session_id}/retry",
            json={"answerId": self.answer_id},
        )
        self.assertEqual(retry.status_code, 201, retry.get_json())
        child = retry.get_json()["data"]
        self.assertNotEqual(child["id"], self.session_id)
        self.assertEqual(child["parent_id"], self.session_id)
        self.assertEqual(child["retryComparison"]["previousAnswer"]["text"], "I like playing football because it is fun.")
        self.assertEqual(child["answers"][0]["questionSnapshot"]["prompt"], "Do you enjoy speaking English?")
        self.assertIsNone(child["answers"][0]["submittedAt"])

        submitted = self.client.post(
            f"/api/speaking/answers/{child['answers'][0]['id']}/submit",
            json={"text": "I like football because it helps me relax."},
        )
        self.assertEqual(submitted.status_code, 200, submitted.get_json())
        reopened = self.client.get(f"/api/speaking/sessions/{child['id']}")
        comparison = reopened.get_json()["data"]["retryComparison"]
        self.assertEqual(comparison["previousAnswer"]["text"], "I like playing football because it is fun.")
        self.assertEqual(comparison["currentAnswer"]["text"], "I like football because it helps me relax.")
        self.assertEqual(comparison["previousReport"]["id"], original_report["id"])
        self.assertEqual(comparison["previousReport"]["report"]["summary"], "You answered clearly.")

        conn = db.connect(self.app.config["DB_PATH"])
        try:
            untouched = repository.get_session_detail(conn, self.session_id)
            self.assertEqual(untouched["answers"][0]["submittedText"], "I like playing football because it is fun.")
            self.assertEqual(untouched["report"]["id"], original_report["id"])
        finally:
            conn.close()

    def test_retry_rejects_unsubmitted_or_wrong_session_answer(self):
        not_submitted = self.client.post(
            f"/api/speaking/sessions/{self.session_id}/retry",
            json={"answerId": self.answer_id},
        )
        self.assertEqual(not_submitted.status_code, 409)
        wrong_answer = self.client.post(
            f"/api/speaking/sessions/{self.session_id}/retry",
            json={"answerId": "other-answer"},
        )
        self.assertEqual(wrong_answer.status_code, 404)

    def test_stale_transcription_after_recording_replacement_returns_409_and_preserves_new_audio_and_transcript(self):
        # 1. Start transcribing recording A; mid-flight upload recording B -> stale A must return 409 and NOT overwrite B
        def upload_b_mid_asr(*_args, **_kwargs):
            resp = self.client.post(
                f"/api/speaking/answers/{self.answer_id}/audio",
                data={"file": (io.BytesIO(b"recording-B-bytes"), "b.webm"), "durationMs": "3100"},
                content_type="multipart/form-data",
            )
            self.assertEqual(resp.status_code, 201, resp.get_json())
            return {**self._result(), "rawText": "STALE A TEXT"}

        with patch("speaking.routes.transcribe_local", side_effect=upload_b_mid_asr):
            stale_res = self.client.post(f"/api/speaking/answers/{self.answer_id}/transcribe")
        self.assertEqual(stale_res.status_code, 409)

        with self.client.get(f"/api/speaking/answers/{self.answer_id}/audio") as audio_resp:
            self.assertEqual(audio_resp.status_code, 200)
            self.assertEqual(audio_resp.data, b"recording-B-bytes")
        ans = self.client.get(f"/api/speaking/sessions/{self.session_id}").get_json()["data"]["answers"][0]
        self.assertIsNone(ans["transcriptRaw"])

        # 2. If B is already uploaded + transcribed + corrected before stale A returns, stale A still cannot overwrite B
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            row_b = repository.get_answer(conn, self.answer_id)
            rel_b = row_b["audio_path"]
        finally:
            conn.close()

        def overwrite_b_before_returning(*_args, **_kwargs):
            resp_c = self.client.post(
                f"/api/speaking/answers/{self.answer_id}/audio",
                data={"file": (io.BytesIO(b"recording-C-bytes"), "c.webm"), "durationMs": "2800"},
                content_type="multipart/form-data",
            )
            self.assertEqual(resp_c.status_code, 201)
            conn_i = db.connect(self.app.config["DB_PATH"])
            try:
                repository.save_answer_transcription(
                    conn_i, self.answer_id, "C valid transcript", [{"start": 0.0, "end": 1.0, "text": "C valid transcript"}],
                    {"engine": "faster-whisper", "model": "small", "elapsedSeconds": 0.1},
                )
                repository.save_transcript_correction(conn_i, self.answer_id, "C corrected text")
            finally:
                conn_i.close()
            return {**self._result(), "rawText": "LATE B OVERWRITE"}

        with patch("speaking.routes.transcribe_local", side_effect=overwrite_b_before_returning):
            stale_b = self.client.post(f"/api/speaking/answers/{self.answer_id}/transcribe")
        self.assertEqual(stale_b.status_code, 409)
        ans_c = self.client.get(f"/api/speaking/sessions/{self.session_id}").get_json()["data"]["answers"][0]
        self.assertEqual(ans_c["transcriptRaw"], "C valid transcript")
        self.assertEqual(ans_c["transcriptCorrected"], "C corrected text")
        self.assertNotEqual(rel_b, "placeholder")

        # 3. Transcribing current recording C succeeds normally (200)
        with patch("speaking.routes.transcribe_local", return_value={**self._result(), "rawText": "Final C text"}):
            ok_c = self.client.post(f"/api/speaking/answers/{self.answer_id}/transcribe")
        self.assertEqual(ok_c.status_code, 200)
        self.assertEqual(ok_c.get_json()["data"]["rawText"], "Final C text")

    def test_submitted_audio_only_practice_allows_first_transcription_then_locks_and_feeds_coach(self):
        # Type an unsubmitted text draft beforehand, then submit audio-only (useAudio=True)
        self.client.put(f"/api/speaking/answers/{self.answer_id}/draft", json={"text": "unused draft"})
        sub = self.client.post(f"/api/speaking/answers/{self.answer_id}/submit", json={"useAudio": True})
        self.assertEqual(sub.status_code, 200, sub.get_json())
        self.assertEqual(sub.get_json()["data"]["submittedText"], "")

        # Replacing submitted audio still refused (409)
        replace_res = self.client.post(
            f"/api/speaking/answers/{self.answer_id}/audio",
            data={"file": (io.BytesIO(b"new-audio"), "new.webm"), "durationMs": "1200"},
            content_type="multipart/form-data",
        )
        self.assertEqual(replace_res.status_code, 409)

        # Empty-result first transcribe leaves retry available (does not lock out empty rawText)
        with patch("speaking.routes.transcribe_local", return_value={**self._result(), "rawText": ""}):
            empty_res = self.client.post(f"/api/speaking/answers/{self.answer_id}/transcribe")
        self.assertEqual(empty_res.status_code, 200)

        # Successful first-time transcribe on submitted voice answer succeeds
        with patch("speaking.routes.transcribe_local", return_value={**self._result(), "rawText": "Submitted audio raw text"}) as tr_mock:
            first_tr = self.client.post(f"/api/speaking/answers/{self.answer_id}/transcribe")
        self.assertEqual(first_tr.status_code, 200, first_tr.get_json())
        self.assertEqual(first_tr.get_json()["data"]["rawText"], "Submitted audio raw text")
        tr_mock.assert_called_once()

        # Second transcribe attempt on submitted voice answer with non-empty rawText is blocked (409)
        with patch("speaking.routes.transcribe_local") as second_tr_mock:
            second_tr = self.client.post(f"/api/speaking/answers/{self.answer_id}/transcribe")
        self.assertEqual(second_tr.status_code, 409)
        second_tr_mock.assert_not_called()

        # Save manual correction and generate coach report from corrected text via mock Codex
        corr = self.client.put(
            f"/api/speaking/answers/{self.answer_id}/transcript",
            json={"correctedText": "Submitted audio corrected text."},
        )
        self.assertEqual(corr.status_code, 200)
        fake_report = {
            "summary": "Clear.", "strengths": [], "priorities": [],
            "simpleRewrite": "I enjoy speaking English.", "band7Upgrade": "I really enjoy speaking English.",
            "retryTask": "Try adding examples.", "estimatedBand": None, "pronunciation": None,
        }
        with patch("speaking.routes.analyze_with_codex", return_value=fake_report) as coach_mock:
            rep = self.client.post(
                f"/api/speaking/sessions/{self.session_id}/report",
                json={"answerId": self.answer_id, "answerTextSource": "transcriptCorrected"},
            )
        self.assertEqual(rep.status_code, 201, rep.get_json())
        self.assertEqual(coach_mock.call_count, 1)
        self.assertEqual(coach_mock.call_args.args[0]["answer_text"], "Submitted audio corrected text.")

