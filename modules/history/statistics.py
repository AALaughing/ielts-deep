"""Pure section score summary calculations separating full 40-question runs from partial practice."""
from __future__ import annotations

from typing import Any, Iterable


def _summarize_section(rows: list[dict[str, Any]]) -> dict[str, Any]:
    sorted_rows = sorted(
        rows,
        key=lambda r: (str(r.get("finished_at") or r.get("created_at") or ""), int(r.get("attempt_id") or 0)),
        reverse=True,
    )
    full_rows = [
        r for r in sorted_rows
        if int(r["max_score"]) == 40 and bool(r.get("covers_full_section", True))
    ]
    partial_rows = [
        r for r in sorted_rows
        if not (int(r["max_score"]) == 40 and bool(r.get("covers_full_section", True)))
    ]

    full_attempts = len(full_rows)
    if full_attempts:
        full_avg = round(sum(int(r["raw_score"]) for r in full_rows) / full_attempts, 1)
        full_best = max(int(r["raw_score"]) for r in full_rows)
        recent5 = full_rows[:5]
        recent5_avg = round(sum(int(r["raw_score"]) for r in recent5) / len(recent5), 1)
    else:
        full_avg = None
        full_best = None
        recent5_avg = None

    partial_attempts = len(partial_rows)
    partial_earned = sum(int(r["raw_score"]) for r in partial_rows)
    partial_possible = sum(int(r["max_score"]) for r in partial_rows)
    partial_acc = round(100.0 * partial_earned / partial_possible, 1) if partial_possible > 0 else None

    all_attempts = len(sorted_rows)
    all_earned = sum(int(r["raw_score"]) for r in sorted_rows)
    all_possible = sum(int(r["max_score"]) for r in sorted_rows)
    all_acc = round(100.0 * all_earned / all_possible, 1) if all_possible > 0 else None

    return {
        "full": {
            "attempts": full_attempts,
            "avgRaw": full_avg,
            "maxScore": 40,
            "bestRaw": full_best,
            "recent5Avg": recent5_avg,
        },
        "partial": {
            "attempts": partial_attempts,
            "earned": partial_earned,
            "possible": partial_possible,
            "accuracyPct": partial_acc,
        },
        "all": {
            "attempts": all_attempts,
            "earned": all_earned,
            "possible": all_possible,
            "accuracyPct": all_acc,
        },
    }


def build_score_summary(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Aggregate listening and reading summaries cleanly from completed graded rows."""
    by_section: dict[str, list[dict[str, Any]]] = {"listening": [], "reading": []}
    for row in rows:
        section = row.get("section")
        if section not in by_section:
            continue
        if row.get("ungraded"):
            continue
        max_score = int(row.get("max_score") or 0)
        if max_score <= 0:
            continue
        raw_score = row.get("raw_score")
        if raw_score is None:
            continue
        by_section[section].append(
            {
                "attempt_id": int(row.get("attempt_id") or 0),
                "raw_score": int(raw_score),
                "max_score": max_score,
                "covers_full_section": bool(row.get("covers_full_section", True)),
                "finished_at": row.get("finished_at"),
                "created_at": row.get("created_at"),
            }
        )
    return {
        "listening": _summarize_section(by_section["listening"]),
        "reading": _summarize_section(by_section["reading"]),
    }
