"""Service layer for Zhenjing reading vocabulary hits, Fig-2 card lookup, and mastery state."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

import db
from modules.vocab.dictionary import fetch_youdao_card
from modules.vocab.matcher import get_matcher

CACHE_SEED_PATH = Path(__file__).resolve().parent.parent.parent / "resources" / "vocab" / "vocab_cards_cache.json"

_SEED_LOCK = threading.RLock()
_SEED_CACHE: dict[str, dict[str, Any]] | None = None
_SEED_MTIME: float = 0.0


def _load_seed_cache() -> dict[str, dict[str, Any]]:
    global _SEED_CACHE, _SEED_MTIME
    with _SEED_LOCK:
        if not CACHE_SEED_PATH.is_file():
            _SEED_CACHE = {}
            _SEED_MTIME = 0.0
            return _SEED_CACHE
        mtime = CACHE_SEED_PATH.stat().st_mtime
        if _SEED_CACHE is None or mtime != _SEED_MTIME:
            try:
                data = json.loads(CACHE_SEED_PATH.read_text(encoding="utf-8"))
                _SEED_CACHE = data if isinstance(data, dict) else {}
            except Exception:
                _SEED_CACHE = {}
            _SEED_MTIME = mtime
        return _SEED_CACHE


def list_mastered(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT lemma_key FROM vocab_mastered ORDER BY lemma_key").fetchall()
    return [row["lemma_key"] for row in rows]


def is_mastered(conn: sqlite3.Connection, lemma_key: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM vocab_mastered WHERE lemma_key=?",
        (lemma_key.lower(),),
    ).fetchone()
    return bool(row)


def set_mastered(conn: sqlite3.Connection, lemma_key: str, mastered: bool) -> dict[str, Any]:
    key = str(lemma_key or "").strip().lower()
    if not key:
        raise ValueError("lemmaKey 不能为空")
    with db.write_tx(conn):
        if mastered:
            conn.execute(
                "INSERT INTO vocab_mastered(lemma_key, created_at) VALUES(?, ?) "
                "ON CONFLICT(lemma_key) DO UPDATE SET created_at=excluded.created_at",
                (key, db.iso()),
            )
        else:
            conn.execute("DELETE FROM vocab_mastered WHERE lemma_key=?", (key,))
    count = int(conn.execute("SELECT COUNT(*) AS c FROM vocab_mastered").fetchone()["c"])
    return {"lemmaKey": key, "mastered": bool(mastered), "masteredCount": count}


def _get_cached_dict_card(
    conn: sqlite3.Connection,
    word_key: str,
    *,
    allow_online: bool = True,
    force_refresh: bool = False,
) -> dict[str, Any] | None:
    key = str(word_key or "").strip().lower()
    if not key:
        return None

    if not force_refresh:
        row = conn.execute("SELECT card_json FROM vocab_cards WHERE word_key=?", (key,)).fetchone()
        if row and row["card_json"]:
            try:
                return json.loads(row["card_json"])
            except Exception:
                pass
        seed = _load_seed_cache()
        if key in seed:
            return seed[key]

    if not allow_online:
        return None

    fetched = fetch_youdao_card(key, timeout=8.0)
    if fetched:
        try:
            with db.write_tx(conn):
                conn.execute(
                    "INSERT INTO vocab_cards(word_key, card_json, updated_at) VALUES(?, ?, ?) "
                    "ON CONFLICT(word_key) DO UPDATE SET card_json=excluded.card_json, updated_at=excluded.updated_at",
                    (key, db.dumps(fetched), db.iso()),
                )
        except Exception:
            pass
    return fetched


def build_reading_vocab_payload(
    conn: sqlite3.Connection,
    paper: dict[str, Any],
    *,
    passage_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Scan all reading blocks in a paper and return compact hit coordinates + mastery state."""
    matcher = get_matcher()
    selected = set(passage_ids or [])
    hits_by_block: dict[str, list[dict[str, Any]]] = {}
    unique_surfaces: set[str] = set()
    unique_lemmas: set[str] = set()
    variant_surfaces: set[str] = set()
    total_hits = 0

    for passage in paper.get("reading", {}).get("passages", []):
        if selected and passage.get("id") not in selected:
            continue
        for block in passage.get("blocks", []):
            block_id = block.get("id")
            if not block_id:
                continue
            text = "".join(run.get("text", "") for run in block.get("runs", []))
            if not text:
                continue
            hits = matcher.match_text(text)
            if not hits:
                continue
            compact_hits = []
            for h in hits:
                total_hits += 1
                unique_surfaces.add(h["surfaceKey"])
                unique_lemmas.add(h["lemmaKey"])
                is_var = h["formType"] != "exact"
                if is_var:
                    variant_surfaces.add(h["surfaceKey"])
                compact_hits.append({
                    "s": h["startOffset"],
                    "e": h["endOffset"],
                    "w": h["surface"],
                    "k": h["surfaceKey"],
                    "l": h["lemma"],
                    "lk": h["lemmaKey"],
                    "ids": h["ids"],
                    "t": h["formType"],
                    "c": h["changeLabel"],
                })
            hits_by_block[block_id] = compact_hits

    mastered = list_mastered(conn)
    return {
        "hitsByBlock": hits_by_block,
        "mastered": mastered,
        "summary": {
            "totalHits": total_hits,
            "uniqueWords": len(unique_surfaces),
            "uniqueLemmas": len(unique_lemmas),
            "variantWords": len(variant_surfaces),
        },
    }


def get_vocab_card_detail(
    conn: sqlite3.Connection,
    surface: str,
    *,
    lemma_hint: str | None = None,
    form_type_hint: str | None = None,
    change_label_hint: str | None = None,
    allow_online: bool = True,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Return full Fig-2 style word card combining Zhenjing base lemma + online surface meaning."""
    matcher = get_matcher()
    raw_surface = str(surface or "").strip()
    surface_key = raw_surface.lower()

    resolved = matcher.resolve_token(raw_surface)
    lemma_key = (lemma_hint or "").strip().lower()
    if resolved and (not lemma_key or lemma_key not in matcher.entries):
        lemma_key = resolved["lemmaKey"]

    zhenjing_entry = matcher.entries.get(lemma_key) if lemma_key else None
    if not zhenjing_entry and resolved:
        zhenjing_entry = matcher.entries.get(resolved["lemmaKey"])
        lemma_key = resolved["lemmaKey"]

    lemma_word = zhenjing_entry["word"] if zhenjing_entry else (lemma_hint or raw_surface)
    zhenjing_ids = zhenjing_entry["ids"] if zhenjing_entry else []
    zhenjing_meaning = zhenjing_entry["meaning"] if zhenjing_entry else ""
    form_type = form_type_hint or (resolved["formType"] if resolved else "exact")
    change_label = change_label_hint or (resolved["changeLabel"] if resolved else "真经原型")
    is_variant = bool(form_type != "exact" or surface_key != lemma_key)

    surface_card = _get_cached_dict_card(
        conn,
        surface_key,
        allow_online=allow_online,
        force_refresh=force_refresh,
    )
    lemma_card = None
    if is_variant and lemma_key and lemma_key != surface_key:
        lemma_card = _get_cached_dict_card(
            conn,
            lemma_key,
            allow_online=allow_online,
            force_refresh=False,
        )

    return {
        "surface": raw_surface,
        "surfaceKey": surface_key,
        "lemma": lemma_word,
        "lemmaKey": lemma_key or surface_key,
        "zhenjingIds": zhenjing_ids,
        "zhenjingMeaning": zhenjing_meaning,
        "formType": form_type,
        "changeLabel": change_label,
        "isVariant": is_variant,
        "mastered": is_mastered(conn, lemma_key or surface_key),
        "card": surface_card,
        "lemmaCard": lemma_card,
    }
