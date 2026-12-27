"""Pure scoring and word-count functions.

No HTTP, database or Flask imports belong here.  The same word-count rules are
used by the API and by the browser (shared fixtures live in tests/).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable

SCORER_VERSION = "1"

_WORD_RE = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*", re.UNICODE)
_TOKEN_RE = re.compile(r"\S+", re.UNICODE)
_NUMBER_RE = re.compile(r"[+-]?\d+(?:[.,]\d+)?", re.UNICODE)


def word_count(text: str | None) -> int:
    """IELTS-style word count used for essays.

    Whitespace-separated tokens; standalone punctuation is ignored; internal
    hyphens/apostrophes do not split; numbers count as words.
    """
    if not text:
        return 0
    return len(_WORD_RE.findall(text))


def normalize_text(text: str, case_sensitive: bool = False) -> str:
    text = unicodedata.normalize("NFC", text or "")
    text = re.sub(r"\s+", " ", text.strip())
    return text if case_sensitive else text.casefold()


def _word_limit_ok(text: str, rule: dict[str, Any]) -> bool:
    max_words = int(rule.get("maxWords", 0) or 0)
    number_allowance = int(rule.get("numberAllowance", 0) or 0)
    words = 0
    numbers = 0
    for raw in _TOKEN_RE.findall(text or ""):
        core = raw.strip(".,;:!?()[]{}<>\"'“”‘’")
        if not core:
            continue
        if _NUMBER_RE.fullmatch(core):
            numbers += 1
        else:
            words += 1
    return words <= max_words and numbers <= number_allowance


def section_groups(paper: dict[str, Any], section: str) -> Iterable[dict[str, Any]]:
    groups = {g["id"]: g for g in paper.get("groups", [])}
    if section == "listening":
        ids = [gid for part in paper.get("listening", {}).get("parts", []) for gid in part.get("groupIds", [])]
    elif section == "reading":
        ids = [gid for p in paper.get("reading", {}).get("passages", []) for gid in p.get("groupIds", [])]
    else:
        ids = []
    for gid in ids:
        group = groups.get(gid)
        if group:
            yield group


def section_items(paper: dict[str, Any], section: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    out: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for group in section_groups(paper, section):
        for item in group.get("items", []):
            out.append((group, item))
    return out


def all_items(paper: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["id"]: item for group in paper.get("groups", []) for item in group.get("items", [])}


def item_section(paper: dict[str, Any], item_id: str) -> str | None:
    for section in ("listening", "reading"):
        for _group, item in section_items(paper, section):
            if item["id"] == item_id:
                return section
    return None


def _answer_kind(item: dict[str, Any]) -> str:
    return item.get("input", "text")


def _blank_value(kind: str) -> Any:
    if kind == "text":
        return {"kind": "text", "value": ""}
    if kind == "single":
        return {"kind": "single", "optionId": None}
    if kind == "multi":
        return {"kind": "multi", "optionIds": []}
    return {"kind": kind}


def score_item(
    item: dict[str, Any],
    rule: dict[str, Any] | None,
    answer: dict[str, Any] | None,
) -> dict[str, Any]:
    kind = _answer_kind(item)
    numbers = list(item.get("numbers", []))
    max_score = int((rule or {}).get("maxScore", 1) or 0)
    if not rule or max_score <= 0:
        return {
            "itemId": item["id"],
            "numbers": numbers,
            "score": 0,
            "maxScore": 0,
            "userAnswer": answer or _blank_value(kind),
            "normalizedAnswer": None,
            "matchedVariant": None,
            "reason": "wrong",
        }

    answer = answer or _blank_value(kind)
    user_value = answer.get("value") if kind == "text" else answer.get("optionId") if kind == "single" else answer.get("optionIds")

    if kind == "text":
        text = str(user_value or "")
        if not text.strip():
            return _detail(item, 0, max_score, answer, "", None, "blank")
        word_rule = item.get("wordRule")
        if word_rule and not _word_limit_ok(text, word_rule):
            return _detail(item, 0, max_score, answer, normalize_text(text), None, "word_limit")
        norm = normalize_text(text, bool(rule.get("caseSensitive")))
        for accepted in rule.get("accepted", []):
            if normalize_text(str(accepted), bool(rule.get("caseSensitive"))) == norm:
                return _detail(item, max_score, max_score, answer, norm, accepted, "correct")
        return _detail(item, 0, max_score, answer, norm, None, "wrong")

    if kind == "single":
        chosen = user_value or None
        correct = rule.get("correctOptionId")
        allowed = [str(x) for x in (rule.get("allowedOptionIds") or [])]
        if chosen in (None, ""):
            expected = " / ".join(allowed) if allowed else correct
            return _detail(item, 0, max_score, answer, None, expected, "blank")
        if allowed:
            if chosen in allowed:
                return _detail(item, max_score, max_score, answer, chosen, chosen, "correct")
            return _detail(item, 0, max_score, answer, chosen, " / ".join(allowed), "wrong")
        if chosen == correct:
            return _detail(item, max_score, max_score, answer, chosen, correct, "correct")
        return _detail(item, 0, max_score, answer, chosen, correct, "wrong")

    if kind == "multi":
        raw = user_value or []
        if not isinstance(raw, list):
            raw = []
        chosen = list(dict.fromkeys(str(x) for x in raw))
        if not chosen:
            return _detail(item, 0, max_score, answer, [], rule.get("correctOptionIds", []), "blank")
        if len(chosen) > int(item.get("maxSelections", len(chosen))):
            return _detail(item, 0, max_score, answer, chosen, rule.get("correctOptionIds", []), "invalid")
        correct = {str(x) for x in rule.get("correctOptionIds", [])}
        matched = [x for x in chosen if x in correct]
        score = min(len(matched), max_score)
        reason = "correct" if score == max_score else "wrong"
        return _detail(item, score, max_score, answer, chosen, sorted(correct), reason)

    return _detail(item, 0, max_score, answer, None, None, "wrong")


def _detail(
    item: dict[str, Any],
    score: int,
    max_score: int,
    user_answer: Any,
    normalized: Any,
    matched: Any,
    reason: str,
) -> dict[str, Any]:
    return {
        "itemId": item["id"],
        "numbers": list(item.get("numbers", [])),
        "score": score,
        "maxScore": max_score,
        "userAnswer": user_answer,
        "normalizedAnswer": normalized,
        "matchedVariant": matched,
        "reason": reason,
    }


def score_section(
    paper: dict[str, Any],
    section: str,
    answers: dict[str, Any],
    selection: dict[str, Any] | None = None,
    scorer_version: str = SCORER_VERSION,
) -> dict[str, Any]:
    keys = paper.get("keys", {})
    selected_ids = set((selection or {}).get("itemIds") or [])
    details: list[dict[str, Any]] = []
    raw = 0
    maximum = 0
    pair_pools: dict[str, list[str]] = {}
    for _group, item in section_items(paper, section):
        if selected_ids and item["id"] not in selected_ids:
            continue
        rule = keys.get(item["id"])
        if not rule:
            continue
        ans = answers.get(item["id"])
        group_id = rule.get("unorderedGroupId")
        allowed = rule.get("allowedOptionIds")
        if rule.get("kind") == "single" and group_id and isinstance(allowed, list) and allowed:
            pool = pair_pools.setdefault(str(group_id), [str(x) for x in allowed])
            chosen = (ans or {}).get("optionId") or None
            max_score = int(rule.get("maxScore", 1) or 0)
            if chosen in (None, ""):
                detail = _detail(item, 0, max_score, ans or _blank_value("single"), None, " / ".join(str(x) for x in allowed), "blank")
            elif str(chosen) in pool:
                pool.remove(str(chosen))
                detail = _detail(item, max_score, max_score, ans, str(chosen), str(chosen), "correct")
            else:
                detail = _detail(item, 0, max_score, ans, str(chosen), " / ".join(str(x) for x in allowed), "wrong")
        else:
            detail = score_item(item, rule, ans)
        details.append(detail)
        raw += detail["score"]
        maximum += detail["maxScore"]
    return {
        "section": section,
        "rawScore": raw,
        "maxScore": maximum,
        "items": details,
        "scorerVersion": scorer_version,
    }
