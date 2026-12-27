"""Mock preflight acceptance using isolated audio assets and database."""
from __future__ import annotations

import shutil
import time
import uuid
from pathlib import Path
from unittest import TestCase

import db
from app import create_app
from speaking import repository


class SpeakingPreflightTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"preflight-{uuid.uuid4().hex[:10]}"
        self.app = create_app(self.root, seed_demo=False)
        self.client = self.app.test_client()
        self.conn = db.connect(self.app.config["DB_PATH"])
        for topic_id, title in (("p1-a", "Home"), ("p1-b", "Music"), ("p2", "Technology")):
            self.conn.execute(
                "INSERT INTO speaking_topics(id,title,source,source_id) VALUES(?,?,?,?)",
                (topic_id, title, "fixture", topic_id),
            )
        self.answer_questions = []
        questions = [
            ("p1-1", "p1-a", "Home question one", 1),
            ("p1-2", "p1-a", "Home question two", 1),
            ("p1-3", "p1-b", "Music question one", 1),
            ("p1-4", "p1-b", "Music question two", 1),
            ("p2-main", "p2", "Describe a useful device", 2),
            ("p2-close", "p2", "How do people learn to use devices?", 3),
            ("p3-1", "p2", "Do people depend on technology?", 3),
            ("p3-2", "p2", "Should children use technology?", 3),
            ("p3-3", "p2", "How will technology change?", 3),
        ]
        for question_id, topic_id, prompt, part in questions:
            asset_id = f"audio-{question_id}"
            relative_path = f"speaking/assets/{asset_id}.wav"
            asset_path = self.root / relative_path
            asset_path.parent.mkdir(parents=True, exist_ok=True)
            asset_path.write_bytes(b"fixture local question audio")
            self.conn.execute(
                "INSERT INTO speaking_assets(id,relative_path,mime,kind) VALUES(?,?,?,?)",
                (asset_id, relative_path, "audio/wav", "question"),
            )
            self.conn.execute(
                """INSERT INTO speaking_questions
                   (id,topic_id,part,prompt,cue_json,reference_json,prompt_asset_id)
                   VALUES(?,?,?,?,?,?,?)""",
                (question_id, topic_id, part, prompt, "[]", db.dumps({"questionAudioAssetId": asset_id}), asset_id),
            )
        def q(question_id, topic_id, title, part):
            return {"id": question_id, "topicId": topic_id, "topicTitle": title, "prompt": next(row[2] for row in questions if row[0] == question_id), "part": part, "cue": []}
        plan = {
            "schemaVersion": 1,
            "generatedAt": db.iso(),
            "p1Questions": [q("p1-1", "p1-a", "Home", 1), q("p1-2", "p1-a", "Home", 1), q("p1-3", "p1-b", "Music", 1), q("p1-4", "p1-b", "Music", 1)],
            "p2Question": q("p2-main", "p2", "Technology", 2),
            "p2Followups": [{**q("p2-close", "p2", "Technology", 3), "sourcePart": 3, "sourceLabel": "same topic"}],
            "p3Questions": [q("p3-1", "p2", "Technology", 3), q("p3-2", "p2", "Technology", 3), q("p3-3", "p2", "Technology", 3)],
        }
        saved = repository.save_mock_set(self.conn, "Preflight fixture", plan)
        self.session = repository.create_mock_session_from_set(self.conn, saved["id"])
        self.answer_ids = [answer["id"] for answer in self.session["answers"]]

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_preflight_lists_local_question_audio_without_revealing_question_text(self):
        response = self.client.get(f"/api/speaking/sessions/{self.session['id']}/preflight")
        self.assertEqual(response.status_code, 200, response.get_json())
        data = response.get_json()["data"]
        self.assertEqual(data["questionCount"], 9)
        self.assertEqual(data["missingQuestionAudio"], 0)
        self.assertTrue(all(item["questionAudioReady"] for item in data["preparedQuestions"]))
        self.assertNotIn("prompt", data["preparedQuestions"][0])
        self.assertEqual(data["stage"], "PREFLIGHT")
        self.assertEqual(len(data["guidePrompts"]), 6)

    def test_preflight_requires_every_device_check_and_exact_question_order(self):
        payload = {
            "soundCheckPlayed": True,
            "soundConfirmed": True,
            "micRecorded": True,
            "micPlaybackConfirmed": True,
            "localEnglishVoice": True,
            "preparedAnswerIds": self.answer_ids,
        }
        missing_confirmation = {**payload, "micPlaybackConfirmed": False}
        response = self.client.post(
            f"/api/speaking/sessions/{self.session['id']}/preflight", json=missing_confirmation
        )
        self.assertEqual(response.status_code, 409)
        reordered = {**payload, "preparedAnswerIds": list(reversed(self.answer_ids))}
        response = self.client.post(
            f"/api/speaking/sessions/{self.session['id']}/preflight", json=reordered
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(repository.get_session_detail(self.conn, self.session["id"])["state"]["stage"], "PREFLIGHT")

    def test_successful_preflight_is_saved_but_exam_remains_unstarted(self):
        payload = {
            "soundCheckPlayed": True,
            "soundConfirmed": True,
            "micRecorded": True,
            "micPlaybackConfirmed": True,
            "localEnglishVoice": True,
            "preparedAnswerIds": self.answer_ids,
        }
        response = self.client.post(
            f"/api/speaking/sessions/{self.session['id']}/preflight", json=payload
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        reopened = db.connect(self.app.config["DB_PATH"])
        try:
            session = repository.get_session_detail(reopened, self.session["id"])
            self.assertEqual(session["status"], "draft")
            self.assertEqual(session["state"]["stage"], "PREFLIGHT_READY")
            self.assertTrue(session["state"]["preflight"]["ready"])
            self.assertTrue(repository.get_mock_preflight(reopened, self.session["id"], str(self.root))["preflightReady"])
        finally:
            reopened.close()

    def test_missing_required_question_audio_blocks_preflight(self):
        asset_id = "audio-p1-1"
        (self.root / "speaking/assets" / f"{asset_id}.wav").unlink()
        response = self.client.get(f"/api/speaking/sessions/{self.session['id']}/preflight")
        self.assertEqual(response.get_json()["data"]["missingQuestionAudio"], 1)
        payload = {
            "soundCheckPlayed": True,
            "soundConfirmed": True,
            "micRecorded": True,
            "micPlaybackConfirmed": True,
            "localEnglishVoice": True,
            "preparedAnswerIds": self.answer_ids,
        }
        blocked = self.client.post(
            f"/api/speaking/sessions/{self.session['id']}/preflight", json=payload
        )
        self.assertEqual(blocked.status_code, 409)

    def _mark_preflight_ready(self):
        return self.client.post(
            f"/api/speaking/sessions/{self.session['id']}/preflight",
            json={
                "soundCheckPlayed": True,
                "soundConfirmed": True,
                "micRecorded": True,
                "micPlaybackConfirmed": True,
                "localEnglishVoice": True,
                "preparedAnswerIds": self.answer_ids,
            },
        )

    def test_start_requires_preflight_and_first_exam_load_is_one_time(self):
        blocked = self.client.post(f"/api/speaking/sessions/{self.session['id']}/start", json={})
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(self._mark_preflight_ready().status_code, 200)
        started = self.client.post(f"/api/speaking/sessions/{self.session['id']}/start", json={})
        self.assertEqual(started.status_code, 200, started.get_json())
        start_data = started.get_json()["data"]
        self.assertEqual(start_data["state"]["stage"], "P1_INTRO")
        token = start_data["instanceToken"]

        opened = self.client.get(
            f"/api/speaking/sessions/{self.session['id']}/exam?instance={token}"
        )
        self.assertEqual(opened.status_code, 200, opened.get_json())
        self.assertTrue(opened.get_json()["data"]["state"]["examClientAttached"])
        reloaded = self.client.get(
            f"/api/speaking/sessions/{self.session['id']}/exam?instance={token}"
        )
        self.assertEqual(reloaded.status_code, 409)
        self.assertEqual(repository.get_session_detail(self.conn, self.session["id"])["status"], "aborted")

    def test_exam_reload_after_a_state_transition_still_aborts_the_strict_mock(self):
        self.assertEqual(self._mark_preflight_ready().status_code, 200)
        started = self.client.post(f"/api/speaking/sessions/{self.session['id']}/start", json={})
        token = started.get_json()["data"]["instanceToken"]
        self.assertEqual(
            self.client.get(f"/api/speaking/sessions/{self.session['id']}/exam?instance={token}").status_code,
            200,
        )
        response = self._post_event("audio_ended", started.get_json()["data"]["state"])
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertTrue(response.get_json()["data"]["state"]["examClientAttached"])

        reloaded = self.client.get(f"/api/speaking/sessions/{self.session['id']}/exam?instance={token}")
        self.assertEqual(reloaded.status_code, 409)
        self.assertEqual(
            repository.get_session_detail(self.conn, self.session["id"])["status"],
            "aborted",
        )

    def test_part_one_events_save_audio_before_advancing_and_reject_stale_state(self):
        self.assertEqual(self._mark_preflight_ready().status_code, 200)
        started = self.client.post(f"/api/speaking/sessions/{self.session['id']}/start", json={})
        token = started.get_json()["data"]["instanceToken"]
        self.assertEqual(self.client.get(f"/api/speaking/sessions/{self.session['id']}/exam?instance={token}").status_code, 200)
        state = started.get_json()["data"]["state"]

        intro = self.client.post(
            f"/api/speaking/sessions/{self.session['id']}/event",
            json={"type": "audio_ended", "expectedStateId": state["stateId"]},
        )
        self.assertEqual(intro.status_code, 200, intro.get_json())
        ask_state = intro.get_json()["data"]["state"]
        stale = self.client.post(
            f"/api/speaking/sessions/{self.session['id']}/event",
            json={"type": "audio_ended", "expectedStateId": state["stateId"]},
        )
        self.assertEqual(stale.status_code, 409)
        answer_event = self.client.post(
            f"/api/speaking/sessions/{self.session['id']}/event",
            json={"type": "audio_ended", "expectedStateId": ask_state["stateId"]},
        )
        self.assertEqual(answer_event.status_code, 200, answer_event.get_json())
        answer_id = answer_event.get_json()["data"]["state"]["currentAnswerId"]
        relative_path = f"speaking/recordings/{answer_id}.wav"
        audio_path = self.root / relative_path
        audio_path.parent.mkdir(parents=True, exist_ok=True)
        audio_path.write_bytes(b"isolated route audio fixture")
        repository.save_answer_audio(self.conn, answer_id, relative_path, 3200)

        saved = self.client.post(
            f"/api/speaking/sessions/{self.session['id']}/event",
            json={"type": "answer_saved", "expectedStateId": answer_event.get_json()["data"]["state"]["stateId"], "answerId": answer_id},
        )
        self.assertEqual(saved.status_code, 200, saved.get_json())
        self.assertEqual(saved.get_json()["data"]["state"]["stage"], "P1_ASK")
        self.assertEqual(saved.get_json()["data"]["state"]["questionId"], self.session["plan"]["p1Questions"][1]["id"])
        reopened = repository.get_session_detail(self.conn, self.session["id"])
        self.assertIsNotNone(reopened["answers"][0]["submittedAt"])
        self.assertEqual(reopened["answers"][0]["audioUrl"], f"/api/speaking/answers/{answer_id}/audio")
        aborted = self.client.post(f"/api/speaking/sessions/{self.session['id']}/abort", json={})
        self.assertEqual(aborted.status_code, 200, aborted.get_json())
        self.assertEqual(aborted.get_json()["data"]["status"], "aborted")
        after_abort = repository.get_session_detail(self.conn, self.session["id"])
        self.assertIsNotNone(after_abort["finished_at"])
        self.assertIsNotNone(after_abort["answers"][0]["submittedAt"])

    def _save_fixture_answer(self, answer_id):
        relative_path = f"speaking/recordings/{answer_id}.wav"
        audio_path = self.root / relative_path
        audio_path.parent.mkdir(parents=True, exist_ok=True)
        audio_path.write_bytes(b"isolated route audio fixture")
        repository.save_answer_audio(self.conn, answer_id, relative_path, 3200)

    def _post_event(self, event_type, state, answer_id=None):
        payload = {"type": event_type, "expectedStateId": state["stateId"]}
        if answer_id is not None:
            payload["answerId"] = answer_id
        return self.client.post(
            f"/api/speaking/sessions/{self.session['id']}/event", json=payload
        )

    def test_part_two_route_requires_full_prep_saves_talk_and_followup_before_part_three(self):
        self.assertEqual(self._mark_preflight_ready().status_code, 200)
        started = self.client.post(f"/api/speaking/sessions/{self.session['id']}/start", json={})
        token = started.get_json()["data"]["instanceToken"]
        self.assertEqual(
            self.client.get(f"/api/speaking/sessions/{self.session['id']}/exam?instance={token}").status_code,
            200,
        )
        state = started.get_json()["data"]["state"]
        response = self._post_event("audio_ended", state)
        self.assertEqual(response.status_code, 200, response.get_json())
        state = response.get_json()["data"]["state"]

        for ordinal in range(4):
            response = self._post_event("audio_ended", state)
            self.assertEqual(response.status_code, 200, response.get_json())
            state = response.get_json()["data"]["state"]
            self.assertEqual(state["stage"], "P1_ANSWER")
            answer_id = state["currentAnswerId"]
            self._save_fixture_answer(answer_id)
            response = self._post_event("answer_saved", state, answer_id)
            self.assertEqual(response.status_code, 200, response.get_json())
            state = response.get_json()["data"]["state"]

        self.assertEqual(state["stage"], "P2_INSTRUCT")
        response = self._post_event("audio_ended", state)
        self.assertEqual(response.status_code, 200, response.get_json())
        state = response.get_json()["data"]["state"]
        self.assertEqual(state["stage"], "P2_PREP")
        notes = self.client.put(
            f"/api/speaking/sessions/{self.session['id']}/prep-notes",
            json={"answerId": state["currentAnswerId"], "text": "past experience; what I learned; why it matters"},
        )
        self.assertEqual(notes.status_code, 200, notes.get_json())
        early = self._post_event("prep_ended", state)
        self.assertEqual(early.status_code, 409, early.get_json())

        session = repository.get_session_detail(self.conn, self.session["id"])
        state = {**session["state"], "prepDeadlineMono": time.time() - 1}
        repository.update_session_runtime_state(self.conn, self.session["id"], state)
        response = self._post_event("prep_ended", state)
        self.assertEqual(response.status_code, 200, response.get_json())
        state = response.get_json()["data"]["state"]
        self.assertEqual(state["stage"], "P2_BEGIN")
        late_notes = self.client.put(
            f"/api/speaking/sessions/{self.session['id']}/prep-notes",
            json={"answerId": self.answer_ids[4], "text": "too late"},
        )
        self.assertEqual(late_notes.status_code, 409, late_notes.get_json())
        response = self._post_event("audio_ended", state)
        self.assertEqual(response.status_code, 200, response.get_json())
        state = response.get_json()["data"]["state"]
        self.assertEqual(state["stage"], "P2_TALK")
        self.assertEqual(state["currentAnswerId"], self.answer_ids[4])

        self._save_fixture_answer(state["currentAnswerId"])
        response = self._post_event("answer_saved", state, state["currentAnswerId"])
        self.assertEqual(response.status_code, 200, response.get_json())
        state = response.get_json()["data"]["state"]
        self.assertEqual(state["stage"], "P2_CLOSE_ASK")
        response = self._post_event("audio_ended", state)
        self.assertEqual(response.status_code, 200, response.get_json())
        state = response.get_json()["data"]["state"]
        self.assertEqual(state["stage"], "P2_CLOSE_ANSWER")

        self._save_fixture_answer(state["currentAnswerId"])
        response = self._post_event("answer_saved", state, state["currentAnswerId"])
        self.assertEqual(response.status_code, 200, response.get_json())
        state = response.get_json()["data"]["state"]
        self.assertEqual(state["stage"], "P3_INTRO")
        saved = repository.get_session_detail(self.conn, self.session["id"])
        self.assertTrue(saved["answers"][4]["submittedAt"])
        self.assertTrue(saved["answers"][5]["submittedAt"])
        self.assertEqual(saved["answers"][4]["prepNotes"], "past experience; what I learned; why it matters")

        response = self._post_event("audio_ended", state)
        self.assertEqual(response.status_code, 200, response.get_json())
        state = response.get_json()["data"]["state"]
        self.assertEqual(state["stage"], "P3_ASK")
        for ordinal in range(3):
            response = self._post_event("audio_ended", state)
            self.assertEqual(response.status_code, 200, response.get_json())
            state = response.get_json()["data"]["state"]
            self.assertEqual(state["stage"], "P3_ANSWER")
            self.assertEqual(state["currentAnswerId"], self.answer_ids[6 + ordinal])
            self._save_fixture_answer(state["currentAnswerId"])
            response = self._post_event("answer_saved", state, state["currentAnswerId"])
            self.assertEqual(response.status_code, 200, response.get_json())
            state = response.get_json()["data"]["state"]
            if ordinal < 2:
                self.assertEqual(state["stage"], "P3_ASK")
        self.assertEqual(state["stage"], "COMPLETE")
        completed = repository.get_session_detail(self.conn, self.session["id"])
        self.assertEqual(completed["status"], "completed")
        self.assertIsNotNone(completed["finished_at"])
        self.assertTrue(all(answer["submittedAt"] for answer in completed["answers"]))
        self.assertIsNone(completed["report"])
        self.assertTrue(all(answer["questionSnapshot"]["topicId"] == "p2" for answer in completed["answers"][6:]))

    def test_part_two_talk_rejects_audio_beyond_the_two_minute_limit(self):
        self.assertEqual(self._mark_preflight_ready().status_code, 200)
        started = self.client.post(f"/api/speaking/sessions/{self.session['id']}/start", json={})
        self.assertEqual(started.status_code, 200, started.get_json())
        state = {
            **started.get_json()["data"]["state"],
            "stage": "P2_TALK",
            "stateId": "isolated-p2-talk-state",
            "currentAnswerId": self.answer_ids[4],
        }
        repository.update_session_runtime_state(self.conn, self.session["id"], state)
        relative_path = f"speaking/recordings/{self.answer_ids[4]}-too-long.wav"
        audio_path = self.root / relative_path
        audio_path.parent.mkdir(parents=True, exist_ok=True)
        audio_path.write_bytes(b"isolated overlong fixture")
        repository.save_answer_audio(self.conn, self.answer_ids[4], relative_path, 121501)

        response = self._post_event("answer_saved", state, self.answer_ids[4])
        self.assertEqual(response.status_code, 409, response.get_json())
        self.assertIn("time limit", response.get_json()["error"]["message"])
        saved = repository.get_session_detail(self.conn, self.session["id"])
        self.assertIsNone(saved["answers"][4]["submittedAt"])

