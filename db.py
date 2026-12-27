"""SQLite storage for the local IELTS simulator.

Connections are created per request/thread.  All writes go through a single
process-wide RLock and BEGIN IMMEDIATE; reads run in WAL mode.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DB_LOCK = threading.RLock()
APP_VERSION = "1.5.3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    exam_type TEXT NOT NULL,
    archived_at TEXT
);

CREATE TABLE IF NOT EXISTS paper_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id TEXT NOT NULL REFERENCES papers(id),
    version TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    asset_root TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (paper_id, version)
);
CREATE INDEX IF NOT EXISTS idx_paper_versions_paper ON paper_versions(paper_id);

CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_version_id INTEGER NOT NULL REFERENCES paper_versions(id),
    mode TEXT NOT NULL,
    sections_json TEXT NOT NULL,
    selection_json TEXT NOT NULL DEFAULT '{}',
    timed INTEGER NOT NULL DEFAULT 1,
    duration_override_ms INTEGER,
    status TEXT NOT NULL,
    current_section TEXT,
    revision INTEGER NOT NULL DEFAULT 0,
    interrupted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    parent_attempt_id INTEGER REFERENCES attempts(id)
);
CREATE INDEX IF NOT EXISTS idx_attempts_version ON attempts(paper_version_id);
CREATE INDEX IF NOT EXISTS idx_attempts_status ON attempts(status);

CREATE TABLE IF NOT EXISTS section_runs (
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    section TEXT NOT NULL,
    state TEXT NOT NULL,
    elapsed_ms INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER,
    segment_id TEXT,
    media_position_ms INTEGER NOT NULL DEFAULT 0,
    checkpoint_at TEXT,
    resume_state TEXT,
    submitted_at TEXT,
    PRIMARY KEY (attempt_id, section)
);

CREATE TABLE IF NOT EXISTS answers (
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    item_id TEXT NOT NULL,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (attempt_id, item_id)
);

CREATE TABLE IF NOT EXISTS essays (
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    task_id TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    word_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (attempt_id, task_id)
);

CREATE TABLE IF NOT EXISTS marks (
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    item_id TEXT NOT NULL,
    flagged INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (attempt_id, item_id)
);

CREATE TABLE IF NOT EXISTS annotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    block_id TEXT NOT NULL,
    start_offset INTEGER NOT NULL,
    end_offset INTEGER NOT NULL,
    quote TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT 'yellow'
);
CREATE INDEX IF NOT EXISTS idx_annotations_attempt ON annotations(attempt_id);

CREATE TABLE IF NOT EXISTS view_positions (
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    part_id TEXT NOT NULL,
    left_scroll REAL NOT NULL DEFAULT 0,
    right_scroll REAL NOT NULL DEFAULT 0,
    focused_item TEXT,
    PRIMARY KEY (attempt_id, part_id)
);

CREATE TABLE IF NOT EXISTS results (
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    section TEXT NOT NULL,
    raw_score INTEGER NOT NULL,
    max_score INTEGER NOT NULL,
    details_json TEXT NOT NULL,
    scorer_version TEXT NOT NULL,
    conversion_version TEXT,
    estimated_band REAL,
    PRIMARY KEY (attempt_id, section)
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id INTEGER REFERENCES attempts(id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_attempt ON events(attempt_id);

CREATE TABLE IF NOT EXISTS essay_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    task_id TEXT NOT NULL,
    text TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_essay_revisions_attempt ON essay_revisions(attempt_id);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    section TEXT NOT NULL,
    part_index INTEGER NOT NULL DEFAULT 0,
    anchor_type TEXT NOT NULL DEFAULT 'part',
    anchor_id TEXT NOT NULL DEFAULT '',
    q_num INTEGER,
    label TEXT NOT NULL DEFAULT '',
    scroll_y REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    UNIQUE(attempt_id, section)
);
CREATE INDEX IF NOT EXISTS idx_review_positions_updated ON review_positions(updated_at DESC);

CREATE TABLE IF NOT EXISTS part_timings (
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    section TEXT NOT NULL,
    part_index INTEGER NOT NULL,
    elapsed_seconds REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(attempt_id, section, part_index)
);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    dt = dt or utcnow()
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def loads(value: str | None, default: Any = None) -> Any:
    if not value:
        return default
    return json.loads(value)


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=FULL")
    return conn


def restore_incomplete_marker(db_path: str | Path) -> Path:
    return Path(db_path).parent / ".restore-incomplete.json"


def check_restore_state(db_path: str | Path) -> None:
    marker = restore_incomplete_marker(db_path)
    if not marker.is_file():
        return
    details = ""
    try:
        info = json.loads(marker.read_text(encoding="utf-8"))
        prev_rel = info.get("stagingPrev") or ""
        safety = info.get("safetyBackup") or ""
        parts = []
        if prev_rel:
            parts.append(f"原件暂存位置：{prev_rel}")
        if safety:
            parts.append(f"安全备份：{safety}")
        if parts:
            details = f"（{'；'.join(parts)}）"
    except (OSError, json.JSONDecodeError, TypeError):
        pass
    raise RuntimeError(
        f"检测到上次备份恢复未完成自动回滚，已阻止打开或新建空数据库{details}。"
        f"请先将安全备份恢复到空白目录确认原记录完整，勿继续写入。"
    )


def init_db(db_path: str | Path) -> None:
    from database.migrations import run_migrations

    path = Path(db_path)
    check_restore_state(path)
    preexisting_file = path.is_file() and path.stat().st_size > 0
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        run_migrations(conn, db_path=path, preexisting_file=preexisting_file)
    finally:
        conn.close()


@contextmanager
def write_tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    with DB_LOCK:
        if conn.in_transaction:
            yield conn
            return
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def get_setting(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
    return loads(row["value_json"], default) if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    with write_tx(conn):
        conn.execute(
            "INSERT INTO settings(key,value_json) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
            (key, dumps(value)),
        )


def log_event(conn: sqlite3.Connection, attempt_id: int | None, event_type: str, payload: Any = None) -> None:
    conn.execute(
        "INSERT INTO events(attempt_id,type,payload_json,at) VALUES(?,?,?,?)",
        (attempt_id, event_type, dumps(payload or {}), iso()),
    )
