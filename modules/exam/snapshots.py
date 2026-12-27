"""Freeze and resolve per-attempt paper and scoring snapshots."""
from __future__ import annotations

import copy
import json
from typing import Any

from db import dumps, loads
from scoring import all_items, section_items


def sanitize_paper_for_snapshot(paper: dict[str, Any]) -> dict[str, Any]:
    """Deep-copy a resolved paper and strip transient internal metadata before storing."""
    clean = json.loads(json.dumps(paper, ensure_ascii=False))
    for key in [k for k in clean if str(k).startswith("_")]:
        clean.pop(key, None)
    return clean


def has_snapshot_table(conn) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='attempt_paper_snapshots'"
    ).fetchone()
    return row is not None


def save_attempt_snapshot(
    conn,
    attempt_id: int,
    paper: dict[str, Any],
    scorer_version: str,
    created_at: str,
) -> None:
    if not has_snapshot_table(conn):
        return
    clean = sanitize_paper_for_snapshot(paper)
    conn.execute(
        "INSERT INTO attempt_paper_snapshots(attempt_id, paper_json, scorer_version, created_at) "
        "VALUES(?,?,?,?) ON CONFLICT(attempt_id) DO NOTHING",
        (int(attempt_id), dumps(clean), str(scorer_version), str(created_at)),
    )


def load_attempt_snapshot(conn, attempt_id: int) -> tuple[dict[str, Any] | None, str | None]:
    if not has_snapshot_table(conn):
        return None, None
    row = conn.execute(
        "SELECT paper_json, scorer_version FROM attempt_paper_snapshots WHERE attempt_id=?",
        (int(attempt_id),),
    ).fetchone()
    if not row:
        return None, None
    return loads(row["paper_json"], None), row["scorer_version"]


def _item_display_signature(item: dict[str, Any] | None) -> tuple[Any, Any]:
    if not item:
        return None, None
    return item.get("prompt"), item.get("options")


def item_dedup_signature(item: dict[str, Any] | None, key: dict[str, Any] | None) -> str:
    """Build a canonical JSON signature across question prompt, options, and grading rule."""
    payload = {
        "prompt": (item or {}).get("prompt"),
        "options": (item or {}).get("options"),
        "key": key or {},
    }
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def resolve_compatible_review_entry(
    snap_item: dict[str, Any] | None,
    snap_key: dict[str, Any] | None,
    snap_review_entry: dict[str, Any] | None,
    live_item: dict[str, Any] | None,
    live_key: dict[str, Any] | None,
    live_review_entry: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return live review explanation only when question surface and key match the snapshot."""
    if (
        isinstance(live_review_entry, dict)
        and live_review_entry
        and (snap_key or {}) == (live_key or {})
        and _item_display_signature(snap_item) == _item_display_signature(live_item)
    ):
        return live_review_entry
    return snap_review_entry if isinstance(snap_review_entry, dict) else {}


def merge_compatible_review(
    snapshot_paper: dict[str, Any],
    live_paper: dict[str, Any] | None,
) -> dict[str, Any]:
    """Overlay curated review explanations from live_paper only where question & answer key match."""
    out = copy.deepcopy(snapshot_paper)
    if not isinstance(live_paper, dict):
        return out

    snap_items = all_items(out)
    live_items = all_items(live_paper)
    snap_keys = out.get("keys") or {}
    live_keys = live_paper.get("keys") or {}

    live_review = live_paper.get("review") or {}
    if isinstance(live_review, dict) and live_review:
        merged_review = dict(out.get("review") or {})
        for item_id, rev_entry in live_review.items():
            if snap_keys.get(item_id) != live_keys.get(item_id):
                continue
            if _item_display_signature(snap_items.get(item_id)) != _item_display_signature(live_items.get(item_id)):
                continue
            merged_review[item_id] = copy.deepcopy(rev_entry)
        out["review"] = merged_review

    live_transcript = live_paper.get("transcript")
    if isinstance(live_transcript, list) and live_transcript:
        snap_listen_ids = [item["id"] for _, item in section_items(out, "listening")]
        live_listen_ids = [item["id"] for _, item in section_items(live_paper, "listening")]
        if (
            snap_listen_ids == live_listen_ids
            and all(snap_keys.get(iid) == live_keys.get(iid) for iid in snap_listen_ids)
        ):
            out["transcript"] = copy.deepcopy(live_transcript)

    return out
