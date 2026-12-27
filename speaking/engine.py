"""Deterministic state transitions for the strict Speaking mock."""
from __future__ import annotations

import time
import uuid
from typing import Any


class ExamStateError(ValueError):
    pass


P1_INTRO = "Welcome to the IELTS Speaking test. Can you tell me your full name?"
P2_INTRO = "Now, I'm going to give you a topic. You will have one minute to prepare."
P2_BEGIN = "Please begin speaking now."
P3_INTRO = "Now, I'd like to ask you some questions about this topic."
EXAM_END = "Thank you. That is the end of the speaking test."


def _new_id() -> str:
    return str(uuid.uuid4())


def _clock_now(state: dict[str, Any] | None, now: float | None) -> float:
    if now is not None:
        return now
    if state is not None and state.get("clockMode") != "epoch":
        return time.monotonic()
    return time.time()


def _entered(stage: str, action: str, now: float, **values: Any) -> dict[str, Any]:
    return {
        **values,
        "stateId": _new_id(),
        "stage": stage,
        "action": action,
        "enteredMono": now,
    }


def _p2_deadline(state: dict[str, Any], now: float) -> float:
    hard = state.get("partHardDeadlineMono")
    if isinstance(hard, (int, float)) and not isinstance(hard, bool):
        return float(hard)
    started = state.get("partStartedMono")
    if isinstance(started, (int, float)) and not isinstance(started, bool):
        return float(started) + 240
    # Legacy state fallback without restarting the 240s budget.
    for key in ("deadlineMono", "talkDeadlineMono", "prepDeadlineMono", "enteredMono"):
        val = state.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
    return now


def remaining_seconds(state: dict[str, Any], now: float | None = None) -> int | None:
    now = _clock_now(state, now)
    stage = state.get("stage", "")
    candidates: list[float] = []
    if stage.startswith("P1_") or stage.startswith("P3_"):
        if isinstance(state.get("partHardDeadlineMono"), (int, float)) and not isinstance(state.get("partHardDeadlineMono"), bool):
            candidates.append(float(state["partHardDeadlineMono"]))
    elif stage.startswith("P2_"):
        hard = state.get("partHardDeadlineMono")
        if isinstance(hard, (int, float)) and not isinstance(hard, bool):
            candidates.append(float(hard))
        if stage == "P2_PREP":
            prep = state.get("prepDeadlineMono")
            if isinstance(prep, (int, float)) and not isinstance(prep, bool):
                candidates.append(float(prep))
        elif stage == "P2_TALK":
            talk = state.get("talkDeadlineMono")
            if isinstance(talk, (int, float)) and not isinstance(talk, bool):
                candidates.append(float(talk))
    if candidates:
        deadline = min(candidates)
        return max(0, int(deadline - now + 0.999))
    return None


def start_exam(plan: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    clock_mode = "epoch" if now is None else "explicit"
    now = time.time() if now is None else now
    if len(plan.get("p1Questions", [])) < 1:
        raise ExamStateError("mock plan has no Part 1 questions")
    part_start = now
    return _entered(
        "P1_INTRO",
        "play_audio",
        now,
        clockMode=clock_mode,
        part=1,
        guideKey="p1Intro",
        guidePrompt=P1_INTRO,
        partStartedMono=part_start,
        partTargetDeadlineMono=part_start + 270,
        partHardDeadlineMono=part_start + 300,
        currentOrdinal=0,
        currentAnswerId=None,
        questionId=None,
    )


def _p1_ask(state: dict[str, Any], plan: dict[str, Any], ordinal: int, now: float) -> dict[str, Any]:
    questions = plan.get("p1Questions", [])
    if ordinal >= len(questions):
        return _p2_instructions(state, plan, now)
    question = questions[ordinal]
    return _entered(
        "P1_ASK",
        "play_audio",
        now,
        part=1,
        partStartedMono=state["partStartedMono"],
        partTargetDeadlineMono=state["partTargetDeadlineMono"],
        partHardDeadlineMono=state["partHardDeadlineMono"],
        currentOrdinal=ordinal,
        currentAnswerId=None,
        questionId=question.get("id"),
    )


def _p2_instructions(state: dict[str, Any], plan: dict[str, Any], now: float) -> dict[str, Any]:
    ordinal = len(plan.get("p1Questions", []))
    question = plan.get("p2Question") or {}
    return _entered(
        "P2_INSTRUCT",
        "play_audio",
        now,
        part=2,
        guideKey="p2Intro",
        guidePrompt=P2_INTRO,
        partStartedMono=now,
        partHardDeadlineMono=now + 240,
        currentOrdinal=ordinal,
        currentAnswerId=None,
        questionId=question.get("id"),
        part1DurationSeconds=max(0, round(now - state.get("partStartedMono", now))),
    )


def _p2_prep(state: dict[str, Any], plan: dict[str, Any], answers: list[dict[str, Any]], now: float) -> dict[str, Any]:
    hard = _p2_deadline(state, now)
    if now >= hard:
        return _p3_intro(state, plan, now)
    ordinal = len(plan.get("p1Questions", []))
    if ordinal >= len(answers):
        raise ExamStateError("Part 2 answer slot is missing")
    answer = answers[ordinal]
    return _entered(
        "P2_PREP",
        "prepare",
        now,
        part=2,
        partStartedMono=state.get("partStartedMono", now),
        partHardDeadlineMono=hard,
        prepStartedMono=now,
        prepDeadlineMono=min(now + 60, hard),
        currentOrdinal=ordinal,
        currentAnswerId=answer["id"],
        questionId=answer.get("questionId"),
    )


def _p2_begin(state: dict[str, Any], plan: dict[str, Any], now: float) -> dict[str, Any]:
    hard = _p2_deadline(state, now)
    if now >= hard:
        return _p3_intro(state, plan, now)
    return _entered(
        "P2_BEGIN",
        "play_audio",
        now,
        part=2,
        guideKey="p2Begin",
        guidePrompt=P2_BEGIN,
        partStartedMono=state.get("partStartedMono", now),
        partHardDeadlineMono=hard,
        currentOrdinal=state["currentOrdinal"],
        currentAnswerId=state["currentAnswerId"],
        questionId=state["questionId"],
    )


def _p2_talk(state: dict[str, Any], plan: dict[str, Any], now: float) -> dict[str, Any]:
    hard = _p2_deadline(state, now)
    if now >= hard:
        return _p3_intro(state, plan, now)
    return _entered(
        "P2_TALK",
        "start_recording",
        now,
        part=2,
        partStartedMono=state.get("partStartedMono", now),
        partHardDeadlineMono=hard,
        currentOrdinal=state["currentOrdinal"],
        currentAnswerId=state["currentAnswerId"],
        questionId=state["questionId"],
        talkStartedMono=now,
        talkDeadlineMono=min(now + 120, hard),
    )


def _p2_followup_ask(
    state: dict[str, Any], plan: dict[str, Any], answers: list[dict[str, Any]], ordinal: int, now: float
) -> dict[str, Any]:
    hard = _p2_deadline(state, now)
    first_ordinal = len(plan.get("p1Questions", [])) + 1
    after_followups = first_ordinal + len(plan.get("p2Followups", []))
    if ordinal >= after_followups or now >= hard:
        return _p3_intro(state, plan, now)
    answer = answers[ordinal]
    return _entered(
        "P2_CLOSE_ASK",
        "play_audio",
        now,
        part=2,
        partStartedMono=state.get("partStartedMono", now),
        partHardDeadlineMono=hard,
        currentOrdinal=ordinal,
        currentAnswerId=None,
        questionId=answer.get("questionId"),
    )


def _p3_intro(state: dict[str, Any], plan: dict[str, Any], now: float) -> dict[str, Any]:
    first_ordinal = len(plan.get("p1Questions", [])) + 1 + len(plan.get("p2Followups", []))
    return _entered(
        "P3_INTRO",
        "play_audio",
        now,
        part=3,
        guideKey="p3Intro",
        guidePrompt=P3_INTRO,
        partStartedMono=now,
        partTargetDeadlineMono=now + 240,
        partHardDeadlineMono=now + 300,
        currentOrdinal=first_ordinal,
        currentAnswerId=None,
        questionId=None,
    )


def _p3_ask(
    state: dict[str, Any], plan: dict[str, Any], answers: list[dict[str, Any]], local_ordinal: int, now: float
) -> dict[str, Any]:
    questions = plan.get("p3Questions", [])
    if (
        local_ordinal >= len(questions)
        or now >= state.get("partHardDeadlineMono", now)
    ):
        return _complete(state, now)
    first_ordinal = len(plan.get("p1Questions", [])) + 1 + len(plan.get("p2Followups", []))
    ordinal = first_ordinal + local_ordinal
    if ordinal >= len(answers):
        raise ExamStateError("current Part 3 answer slot is missing")
    question = questions[local_ordinal]
    return _entered(
        "P3_ASK",
        "play_audio",
        now,
        part=3,
        partStartedMono=state["partStartedMono"],
        partTargetDeadlineMono=state["partTargetDeadlineMono"],
        partHardDeadlineMono=state["partHardDeadlineMono"],
        currentOrdinal=ordinal,
        currentAnswerId=None,
        questionId=question.get("id"),
    )


def _complete(state: dict[str, Any], now: float) -> dict[str, Any]:
    return _entered(
        "COMPLETE",
        "finish",
        now,
        part=3,
        guideKey="examEnd",
        guidePrompt=EXAM_END,
        currentOrdinal=None,
        currentAnswerId=None,
        questionId=None,
        part3DurationSeconds=max(0, round(now - state.get("partStartedMono", now))),
    )


def transition(
    state: dict[str, Any],
    plan: dict[str, Any],
    answers: list[dict[str, Any]],
    event_type: str,
    expected_state_id: str,
    *,
    answer_id: str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    now = _clock_now(state, now)
    next_state = _transition_impl(state, plan, answers, event_type, expected_state_id, answer_id=answer_id, now=now)
    if "clockMode" in state and "clockMode" not in next_state:
        next_state["clockMode"] = state["clockMode"]
    return next_state


def _transition_impl(
    state: dict[str, Any],
    plan: dict[str, Any],
    answers: list[dict[str, Any]],
    event_type: str,
    expected_state_id: str,
    *,
    answer_id: str | None = None,
    now: float,
) -> dict[str, Any]:
    if expected_state_id != state.get("stateId"):
        raise ExamStateError("exam state changed; refresh the displayed instruction")
    stage = state.get("stage")
    if event_type == "audio_ended" and stage == "P1_INTRO":
        return _p1_ask(state, plan, 0, now)
    if event_type == "audio_ended" and stage == "P1_ASK":
        hard_deadline = state.get("partHardDeadlineMono", now)
        if now >= hard_deadline:
            return _p2_instructions(state, plan, now)
        ordinal = state.get("currentOrdinal")
        if isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 0 or ordinal >= len(answers):
            raise ExamStateError("current Part 1 answer slot is invalid")
        answer = answers[ordinal]
        return _entered(
            "P1_ANSWER",
            "start_recording",
            now,
            part=1,
            partStartedMono=state["partStartedMono"],
            partTargetDeadlineMono=state["partTargetDeadlineMono"],
            partHardDeadlineMono=hard_deadline,
            currentOrdinal=ordinal,
            currentAnswerId=answer["id"],
            questionId=answer.get("questionId"),
            deadlineMono=hard_deadline,
        )
    if event_type == "answer_saved" and stage == "P1_ANSWER":
        if not answer_id or answer_id != state.get("currentAnswerId"):
            raise ExamStateError("saved answer does not match the current examiner turn")
        ordinal = state["currentOrdinal"]
        if (
            now >= state["partTargetDeadlineMono"]
            or now >= state["partHardDeadlineMono"]
            or ordinal + 1 >= len(plan.get("p1Questions", []))
        ):
            return _p2_instructions(state, plan, now)
        return _p1_ask(state, plan, ordinal + 1, now)
    if event_type == "audio_ended" and stage == "P2_INSTRUCT":
        return _p2_prep(state, plan, answers, now)
    if event_type == "prep_ended" and stage == "P2_PREP":
        prep_limit = min(state.get("prepDeadlineMono", now), _p2_deadline(state, now))
        if now < prep_limit:
            raise ExamStateError("one-minute preparation time has not ended")
        return _p2_begin(state, plan, now)
    if event_type == "audio_ended" and stage == "P2_BEGIN":
        return _p2_talk(state, plan, now)
    if event_type == "answer_saved" and stage in {"P2_TALK", "P2_CLOSE_ANSWER"}:
        if not answer_id or answer_id != state.get("currentAnswerId"):
            raise ExamStateError("saved answer does not match the current examiner turn")
        if now >= _p2_deadline(state, now):
            return _p3_intro(state, plan, now)
        if stage == "P2_TALK":
            first_ordinal = len(plan.get("p1Questions", [])) + 1
            after_followups = first_ordinal + len(plan.get("p2Followups", []))
            if first_ordinal >= after_followups:
                return _p3_intro(state, plan, now)
            return _p2_followup_ask(state, plan, answers, first_ordinal, now)
        next_ordinal = state["currentOrdinal"] + 1
        first_ordinal = len(plan.get("p1Questions", [])) + 1
        after_followups = first_ordinal + len(plan.get("p2Followups", []))
        if next_ordinal >= after_followups:
            return _p3_intro(state, plan, now)
        return _p2_followup_ask(state, plan, answers, next_ordinal, now)
    if event_type == "audio_ended" and stage == "P2_CLOSE_ASK":
        hard = _p2_deadline(state, now)
        if now >= hard:
            return _p3_intro(state, plan, now)
        ordinal = state.get("currentOrdinal")
        first_ordinal = len(plan.get("p1Questions", [])) + 1
        followups = plan.get("p2Followups", [])
        if isinstance(ordinal, bool) or not isinstance(ordinal, int) or not first_ordinal <= ordinal < first_ordinal + len(followups):
            raise ExamStateError("current Part 2 follow-up slot is invalid")
        if ordinal >= len(answers):
            raise ExamStateError("current Part 2 follow-up answer is missing")
        answer = answers[ordinal]
        return _entered(
            "P2_CLOSE_ANSWER",
            "start_recording",
            now,
            part=2,
            partStartedMono=state.get("partStartedMono", now),
            partHardDeadlineMono=hard,
            deadlineMono=hard,
            currentOrdinal=ordinal,
            currentAnswerId=answer["id"],
            questionId=answer.get("questionId"),
        )
    if event_type == "audio_ended" and stage == "P3_INTRO":
        return _p3_ask(state, plan, answers, 0, now)
    if event_type == "audio_ended" and stage == "P3_ASK":
        if now >= state.get("partHardDeadlineMono", now):
            return _complete(state, now)
        ordinal = state.get("currentOrdinal")
        if isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 0 or ordinal >= len(answers):
            raise ExamStateError("current Part 3 answer slot is invalid")
        answer = answers[ordinal]
        return _entered(
            "P3_ANSWER",
            "start_recording",
            now,
            part=3,
            partStartedMono=state["partStartedMono"],
            partTargetDeadlineMono=state["partTargetDeadlineMono"],
            partHardDeadlineMono=state["partHardDeadlineMono"],
            currentOrdinal=ordinal,
            currentAnswerId=answer["id"],
            questionId=answer.get("questionId"),
            deadlineMono=state["partHardDeadlineMono"],
        )
    if event_type == "answer_saved" and stage == "P3_ANSWER":
        if not answer_id or answer_id != state.get("currentAnswerId"):
            raise ExamStateError("saved answer does not match the current examiner turn")
        first_ordinal = len(plan.get("p1Questions", [])) + 1 + len(plan.get("p2Followups", []))
        local_ordinal = state["currentOrdinal"] - first_ordinal
        if (
            now >= state["partTargetDeadlineMono"]
            or now >= state["partHardDeadlineMono"]
            or local_ordinal + 1 >= len(plan.get("p3Questions", []))
        ):
            return _complete(state, now)
        return _p3_ask(state, plan, answers, local_ordinal + 1, now)
    raise ExamStateError(f"event {event_type} is not valid during {stage}")
