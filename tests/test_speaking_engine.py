"""Deterministic Part 1 examiner state transition tests."""
from __future__ import annotations

from unittest import TestCase

from speaking.engine import ExamStateError, remaining_seconds, start_exam, transition


class SpeakingExamEngineTests(TestCase):
    def setUp(self):
        self.plan = {
            "p1Questions": [{"id": f"p1-{index}"} for index in range(8)],
            "p2Question": {"id": "p2"},
            "p2Followups": [{"id": "close-1"}, {"id": "close-2"}],
        }
        self.answers = [
            {"id": f"answer-{index}", "questionId": f"p1-{index}"} for index in range(8)
        ] + [
            {"id": "answer-p2", "questionId": "p2"},
            {"id": "answer-close-1", "questionId": "close-1"},
            {"id": "answer-close-2", "questionId": "close-2"},
            {"id": "answer-p3-0", "questionId": "p3-0"},
            {"id": "answer-p3-1", "questionId": "p3-1"},
            {"id": "answer-p3-2", "questionId": "p3-2"},
            {"id": "answer-p3-3", "questionId": "p3-3"},
        ]
        self.plan["p3Questions"] = [{"id": f"p3-{index}"} for index in range(4)]

    def _answer_turn(self, state, ordinal, start, saved):
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=start)
        self.assertEqual(state["stage"], "P1_ANSWER")
        self.assertEqual(state["currentAnswerId"], f"answer-{ordinal}")
        return transition(
            state, self.plan, self.answers, "answer_saved", state["stateId"],
            answer_id=f"answer-{ordinal}", now=saved,
        )

    def test_part_one_asks_each_saved_question_once_and_then_moves_to_part_two(self):
        state = start_exam(self.plan, now=100.0)
        self.assertEqual(state["stage"], "P1_INTRO")
        self.assertEqual(state["action"], "play_audio")
        self.assertEqual(remaining_seconds(state, now=100.0), 300)
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=101.0)
        self.assertEqual(state["stage"], "P1_ASK")
        for ordinal in range(8):
            start = 102.0 + ordinal * 25
            state = self._answer_turn(state, ordinal, start, start + 10)
            if ordinal < 7:
                self.assertEqual(state["stage"], "P1_ASK")
                self.assertEqual(state["questionId"], f"p1-{ordinal + 1}")
        self.assertEqual(state["stage"], "P2_INSTRUCT")
        self.assertGreater(state["part1DurationSeconds"], 0)

    def test_part_one_uses_target_and_hard_cutoff_without_interval_counting(self):
        state = start_exam(self.plan, now=100.0)
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=101.0)
        state = self._answer_turn(state, 0, 102.0, 371.0)
        self.assertEqual(state["stage"], "P2_INSTRUCT")

        hard = start_exam(self.plan, now=0.0)
        hard = transition(hard, self.plan, self.answers, "audio_ended", hard["stateId"], now=1.0)
        hard = transition(hard, self.plan, self.answers, "audio_ended", hard["stateId"], now=300.0)
        self.assertEqual(hard["stage"], "P2_INSTRUCT")

    def test_stale_state_id_and_wrong_answer_cannot_advance_the_exam(self):
        state = start_exam(self.plan, now=0.0)
        with self.assertRaisesRegex(ExamStateError, "state changed"):
            transition(state, self.plan, self.answers, "audio_ended", "stale", now=1.0)
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=1.0)
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=2.0)
        with self.assertRaisesRegex(ExamStateError, "does not match"):
            transition(state, self.plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-7", now=3.0)

    def test_part_two_has_one_minute_prep_two_minute_talk_and_two_short_followups(self):
        state = start_exam(self.plan, now=0.0)
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=1.0)
        for ordinal in range(8):
            state = self._answer_turn(state, ordinal, 2.0 + ordinal * 15, 7.0 + ordinal * 15)
        self.assertEqual(state["stage"], "P2_INSTRUCT")

        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=130.0)
        self.assertEqual(state["stage"], "P2_PREP")
        self.assertEqual(remaining_seconds(state, now=130.0), 60)
        with self.assertRaisesRegex(ExamStateError, "preparation time"):
            transition(state, self.plan, self.answers, "prep_ended", state["stateId"], now=189.0)

        state = transition(state, self.plan, self.answers, "prep_ended", state["stateId"], now=190.0)
        self.assertEqual(state["stage"], "P2_BEGIN")
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=191.0)
        self.assertEqual(state["stage"], "P2_TALK")
        self.assertEqual(state["currentAnswerId"], "answer-p2")
        self.assertEqual(remaining_seconds(state, now=191.0), 120)

        state = transition(state, self.plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-p2", now=300.0)
        self.assertEqual(state["stage"], "P2_CLOSE_ASK")
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=301.0)
        self.assertEqual(state["stage"], "P2_CLOSE_ANSWER")
        self.assertEqual(state["currentAnswerId"], "answer-close-1")
        state = transition(state, self.plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-close-1", now=310.0)
        self.assertEqual(state["stage"], "P2_CLOSE_ASK")
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=311.0)
        self.assertEqual(state["currentAnswerId"], "answer-close-2")
        state = transition(state, self.plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-close-2", now=320.0)
        self.assertEqual(state["stage"], "P3_INTRO")
        self.assertEqual(state["action"], "play_audio")

    def test_part_three_asks_only_its_saved_topic_questions_and_completes_without_scoring(self):
        state = start_exam(self.plan, now=0.0)
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=1.0)
        for ordinal in range(8):
            state = self._answer_turn(state, ordinal, 2.0 + ordinal * 10, 6.0 + ordinal * 10)
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=90.0)
        state = transition(state, self.plan, self.answers, "prep_ended", state["stateId"], now=150.0)
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=151.0)
        state = transition(state, self.plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-p2", now=260.0)
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=261.0)
        state = transition(state, self.plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-close-1", now=270.0)
        state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=271.0)
        state = transition(state, self.plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-close-2", now=280.0)
        self.assertEqual(state["stage"], "P3_INTRO")
        first = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=281.0)
        self.assertEqual(first["stage"], "P3_ASK")
        self.assertEqual(first["questionId"], "p3-0")
        self.assertEqual(remaining_seconds(first, now=281.0), 299)

        state = first
        for ordinal in range(4):
            state = transition(state, self.plan, self.answers, "audio_ended", state["stateId"], now=282.0 + ordinal * 10)
            self.assertEqual(state["stage"], "P3_ANSWER")
            self.assertEqual(state["currentAnswerId"], f"answer-p3-{ordinal}")
            state = transition(
                state,
                self.plan,
                self.answers,
                "answer_saved",
                state["stateId"],
                answer_id=f"answer-p3-{ordinal}",
                now=286.0 + ordinal * 10,
            )
        self.assertEqual(state["stage"], "COMPLETE")
        self.assertEqual(state["action"], "finish")
        self.assertNotIn("score", state)

    def test_part_three_target_cutoff_ends_after_a_saved_answer(self):
        plan = {**self.plan, "p3Questions": self.plan["p3Questions"][:3]}
        state = start_exam(plan, now=0.0)
        state = transition(state, plan, self.answers, "audio_ended", state["stateId"], now=1.0)
        for ordinal in range(8):
            state = self._answer_turn(state, ordinal, 2.0 + ordinal * 10, 6.0 + ordinal * 10)
        state = transition(state, plan, self.answers, "audio_ended", state["stateId"], now=90.0)
        state = transition(state, plan, self.answers, "prep_ended", state["stateId"], now=150.0)
        state = transition(state, plan, self.answers, "audio_ended", state["stateId"], now=151.0)
        state = transition(state, plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-p2", now=260.0)
        state = transition(state, plan, self.answers, "audio_ended", state["stateId"], now=261.0)
        state = transition(state, plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-close-1", now=270.0)
        state = transition(state, plan, self.answers, "audio_ended", state["stateId"], now=271.0)
        state = transition(state, plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-close-2", now=280.0)
        state = transition(state, plan, self.answers, "audio_ended", state["stateId"], now=281.0)
        state = transition(state, plan, self.answers, "audio_ended", state["stateId"], now=282.0)
        self.assertEqual(state["stage"], "P3_ANSWER")
        state = transition(state, plan, self.answers, "answer_saved", state["stateId"], answer_id="answer-p3-0", now=521.0)
        self.assertEqual(state["stage"], "COMPLETE")

    def test_part_three_hard_deadline_ends_without_starting_another_answer(self):
        state = {
            "stateId": "p3-hard-deadline",
            "stage": "P3_ASK",
            "currentOrdinal": 11,
            "partStartedMono": 100.0,
            "partTargetDeadlineMono": 340.0,
            "partHardDeadlineMono": 400.0,
        }
        completed = transition(
            state,
            self.plan,
            self.answers,
            "audio_ended",
            state["stateId"],
            now=400.0,
        )
        self.assertEqual(completed["stage"], "COMPLETE")

    def test_part_two_shares_single_240s_deadline_across_prep_talk_and_closing_qa(self):
        # Enter P2_INSTRUCT at t0=100.0 -> shared partHardDeadlineMono = 340.0
        p1_done = {
            "stateId": "p1-last-ans",
            "stage": "P1_ANSWER",
            "part": 1,
            "partStartedMono": 0.0,
            "partTargetDeadlineMono": 270.0,
            "partHardDeadlineMono": 300.0,
            "currentOrdinal": 7,
            "currentAnswerId": "answer-7",
            "clockMode": "explicit",
        }
        s = transition(p1_done, self.plan, self.answers, "answer_saved", p1_done["stateId"], answer_id="answer-7", now=100.0)
        self.assertEqual(s["stage"], "P2_INSTRUCT")
        self.assertEqual(s["partStartedMono"], 100.0)
        self.assertEqual(s["partHardDeadlineMono"], 340.0)
        self.assertEqual(remaining_seconds(s, now=100.0), 240)

        # Instructions end at 105.0 -> prep deadline min(165, 340) = 165
        s = transition(s, self.plan, self.answers, "audio_ended", s["stateId"], now=105.0)
        self.assertEqual(s["stage"], "P2_PREP")
        self.assertEqual(s["prepDeadlineMono"], 165.0)
        self.assertEqual(s["partHardDeadlineMono"], 340.0)

        # Prep ends -> P2_BEGIN at 165.0, then audio ends at 166.0 -> talk deadline min(286, 340) = 286
        s = transition(s, self.plan, self.answers, "prep_ended", s["stateId"], now=165.0)
        self.assertEqual(s["stage"], "P2_BEGIN")
        s = transition(s, self.plan, self.answers, "audio_ended", s["stateId"], now=166.0)
        self.assertEqual(s["stage"], "P2_TALK")
        self.assertEqual(s["talkDeadlineMono"], 286.0)
        self.assertEqual(s["partHardDeadlineMono"], 340.0)

        # Talk ends early -> P2_CLOSE_ASK #1 -> P2_CLOSE_ANSWER at 339.0 -> 1s left under 340.0
        s = transition(s, self.plan, self.answers, "answer_saved", s["stateId"], answer_id="answer-p2", now=285.0)
        self.assertEqual(s["stage"], "P2_CLOSE_ASK")
        self.assertEqual(s["partHardDeadlineMono"], 340.0)
        s_ans = transition(s, self.plan, self.answers, "audio_ended", s["stateId"], now=339.0)
        self.assertEqual(s_ans["stage"], "P2_CLOSE_ANSWER")
        self.assertEqual(remaining_seconds(s_ans, now=339.0), 1)
        self.assertEqual(remaining_seconds(s_ans, now=340.0), 0)

        # At 340.0 saving closing answer moves straight to P3_INTRO (does NOT ask close-2), and starts Part 3 budget
        p3_from_ans = transition(s_ans, self.plan, self.answers, "answer_saved", s_ans["stateId"], answer_id="answer-close-1", now=340.0)
        self.assertEqual(p3_from_ans["stage"], "P3_INTRO")
        self.assertEqual(p3_from_ans["part"], 3)
        self.assertEqual(p3_from_ans["partHardDeadlineMono"], 640.0)
        # Replaying old stateId cannot advance again
        with self.assertRaisesRegex(ExamStateError, "state changed"):
            transition(p3_from_ans, self.plan, self.answers, "answer_saved", s_ans["stateId"], answer_id="answer-close-1", now=340.1)

        # Reaching 340.0 while examiner is still playing P2_CLOSE_ASK jumps straight to P3_INTRO without starting recording
        p3_from_ask = transition(s, self.plan, self.answers, "audio_ended", s["stateId"], now=340.0)
        self.assertEqual(p3_from_ask["stage"], "P3_INTRO")
        self.assertEqual(p3_from_ask["part"], 3)
