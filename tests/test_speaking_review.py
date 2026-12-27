"""Local history, mock transcription, report, and export acceptance tests."""
from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import db
from app import create_app
from speaking import repository


class SpeakingReviewTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"review-{uuid.uuid4().hex[:10]}"
        self.app = create_app(self.root, seed_demo=False)
        self.client = self.app.test_client()
        self.conn = db.connect(self.app.config["DB_PATH"])
        self.session = repository.create_session(
            self.conn,
            "mock",
            status="running",
            plan={"setTitle": "Technology mock"},
            state={},
        )
        self.answer_ids = []
        self.texts = [
            "My answer uses technology in daily life.",
            "I use a tablet for study and work.",
            "Technology can help people communicate quickly.",
        ]
        for ordinal, (part, text) in enumerate(zip((1, 2, 3), self.texts)):
            answer = repository.create_answer(
                self.conn,
                self.session["id"],
                ordinal=ordinal,
                input_type="audio",
                question_snapshot={
                    "part": part,
                    "topicId": "technology",
                    "topicTitle": "Technology",
                    "prompt": f"Fixture question for Part {part}",
                    "cue": [],
                },
            )
            answer_id = answer["id"]
            self.answer_ids.append(answer_id)
            relative_path = f"speaking/recordings/{answer_id}.wav"
            path = self.root / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"isolated saved audio")
            repository.save_answer_audio(self.conn, answer_id, relative_path, 4200 + ordinal)
            repository.save_answer_transcription(
                self.conn,
                answer_id,
                text,
                [{"start": 0.0, "end": 1.2, "text": text}],
                {"model": "fixture", "engine": "faster-whisper", "device": "cpu", "computeType": "int8"},
            )
            repository.mark_audio_answer_submitted(self.conn, answer_id)
        state = {"stage": "COMPLETE"}
        repository.update_session_runtime_state(
            self.conn,
            self.session["id"],
            state,
            status="completed",
            started_at=db.iso(),
        )

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.root, ignore_errors=True)

    @staticmethod
    def valid_report():
        return {
            "summary": "Your answers address the questions and include useful details.",
            "strengths": ["You give a clear example."],
            "parts": [
                {"part": 1, "summary": "Give one short reason after your direct answer."},
                {"part": 2, "summary": "Keep the story in a clear beginning-middle-end order."},
                {"part": 3, "summary": "State your view and explain the cause."},
            ],
            "priorities": [{
                "answerOrdinal": 0,
                "issue": "Add a reason to develop the answer.",
                "quote": "uses technology in daily life",
                "explanation": "The sentence answers the question but does not explain why.",
                "suggestion": "My answer uses technology every day because it saves time.",
            }],
            "practicePlan": ["Add one reason to each Part 1 answer.", "Practice a two-minute story with three clear steps."],
            "estimatedBand": None,
            "pronunciation": None,
        }

    def test_history_list_and_mock_report_keep_each_selected_answer_source(self):
        response = self.client.get("/api/speaking/sessions?mode=mock&status=completed")
        self.assertEqual(response.status_code, 200, response.get_json())
        data = response.get_json()["data"]
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["submittedCount"], 3)
        self.assertTrue(data["items"][0]["hasReport"] is False)

        sources = [
            {"answerId": answer_id, "source": "transcriptRaw"}
            for answer_id in self.answer_ids
        ]
        with patch("speaking.routes.analyze_mock_with_codex", return_value=self.valid_report()) as analyze:
            generated = self.client.post(
                f"/api/speaking/sessions/{self.session['id']}/mock-report",
                json={"answerSources": sources},
            )
        self.assertEqual(generated.status_code, 201, generated.get_json())
        report = generated.get_json()["data"]
        self.assertEqual(report["report"]["priorities"][0]["answerOrdinal"], 0)
        self.assertEqual(report["inputSnapshot"]["answerSources"][1]["answerText"], self.texts[1])
        self.assertEqual(analyze.call_args.args[0]["answers"][0]["selectedAnswer"], self.texts[0])

        reopened = self.client.get(f"/api/speaking/sessions/{self.session['id']}").get_json()["data"]
        self.assertEqual(reopened["report"]["report"]["summary"], self.valid_report()["summary"])
        self.assertEqual(reopened["report"]["inputSnapshot"]["answerSources"][2]["answerTextSource"], "transcriptRaw")

    def test_mock_report_requires_exact_order_and_real_transcript_source_without_codex_fallback(self):
        wrong_order = [{"answerId": self.answer_ids[1], "source": "transcriptRaw"}]
        with patch("speaking.routes.analyze_mock_with_codex") as analyze:
            response = self.client.post(
                f"/api/speaking/sessions/{self.session['id']}/mock-report",
                json={"answerSources": wrong_order},
            )
        self.assertEqual(response.status_code, 400)
        analyze.assert_not_called()

        answer_id = self.answer_ids[1]
        with self.app.app_context():
            self.conn.execute("UPDATE speaking_answers SET transcript_raw=NULL WHERE id=?", (answer_id,))
        sources = [{"answerId": item, "source": "transcriptRaw"} for item in self.answer_ids]
        with patch("speaking.routes.analyze_mock_with_codex") as analyze:
            response = self.client.post(
                f"/api/speaking/sessions/{self.session['id']}/mock-report",
                json={"answerSources": sources},
            )
        self.assertEqual(response.status_code, 409)
        analyze.assert_not_called()

    def test_submitted_mock_recording_can_be_transcribed_after_the_exam(self):
        fixture = {
            "rawText": "A newly transcribed local answer.",
            "segments": [{"start": 0.0, "end": 1.0, "text": "A newly transcribed local answer."}],
            "language": "en",
            "languageProbability": 0.99,
            "durationSeconds": 1.2,
            "elapsedSeconds": 0.3,
            "model": "fixture-local",
            "engine": "faster-whisper",
            "device": "cpu",
            "computeType": "int8",
        }
        with patch("speaking.routes.resolve_model_path", return_value=Path("fixture-model")), patch(
            "speaking.routes.transcribe_local", return_value=fixture
        ):
            response = self.client.post(f"/api/speaking/answers/{self.answer_ids[0]}/transcribe", json={})
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()["data"]["rawText"], fixture["rawText"])
        self.assertEqual(
            repository.get_session_detail(self.conn, self.session["id"])["answers"][0]["transcriptRaw"],
            fixture["rawText"],
        )

    def test_history_audio_link_reopens_the_saved_local_recording(self):
        response = self.client.get(f"/api/speaking/answers/{self.answer_ids[0]}/audio")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "audio/wav")
        self.assertEqual(response.data, b"isolated saved audio")
        response.close()

    def test_markdown_export_contains_answers_feedback_and_no_app_secrets(self):
        sources = [{"answerId": item, "source": "transcriptRaw"} for item in self.answer_ids]
        with patch("speaking.routes.analyze_mock_with_codex", return_value=self.valid_report()):
            self.client.post(
                f"/api/speaking/sessions/{self.session['id']}/mock-report",
                json={"answerSources": sources},
            )
        db.set_setting(self.conn, "codexApiKey", "sk-test-secret-not-for-export")

        response = self.client.get(f"/api/speaking/sessions/{self.session['id']}/export.md")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/markdown", response.content_type)
        self.assertIn(self.texts[0], response.get_data(as_text=True))
        self.assertIn("uses technology in daily life", response.get_data(as_text=True))
        self.assertIn("回答序号：0", response.get_data(as_text=True))
        self.assertNotIn("sk-test-secret-not-for-export", response.get_data(as_text=True))
        self.assertNotIn("codexApiKey", response.get_data(as_text=True))
        self.assertIn("attachment; filename=\"speaking-session-", response.headers["Content-Disposition"])
