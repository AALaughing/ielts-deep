"""Ordered transactional SQLite schema migrations keyed by PRAGMA user_version."""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable

CURRENT_SCHEMA_VERSION = 4


def _split_sql_statements(sql_text: str) -> list[str]:
    """Split SQL text into individual statements without using executescript()."""
    statements: list[str] = []
    buf: list[str] = []
    for line in sql_text.splitlines(keepends=True):
        stripped = line.strip()
        if not buf and (not stripped or stripped.startswith("--")):
            continue
        buf.append(line)
        candidate = "".join(buf).strip()
        if candidate and sqlite3.complete_statement(candidate):
            statements.append(candidate.rstrip(";").strip())
            buf.clear()
    leftover = "".join(buf).strip().rstrip(";").strip()
    if leftover:
        statements.append(leftover)
    return [s for s in statements if s]


def _migrate_to_v1(conn: sqlite3.Connection) -> None:
    import db

    for stmt in _split_sql_statements(db.SCHEMA):
        conn.execute(stmt)
    speaking_schema = Path(__file__).resolve().parent.parent / "speaking" / "schema.sql"
    for stmt in _split_sql_statements(speaking_schema.read_text(encoding="utf-8")):
        conn.execute(stmt)

    question_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(speaking_questions)")
    }
    if "is_custom" not in question_columns:
        conn.execute(
            "ALTER TABLE speaking_questions ADD COLUMN "
            "is_custom INTEGER NOT NULL DEFAULT 0 CHECK (is_custom IN (0, 1))"
        )
    answer_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(speaking_answers)")
    }
    if "asr_metadata_json" not in answer_columns:
        conn.execute(
            "ALTER TABLE speaking_answers ADD COLUMN "
            "asr_metadata_json TEXT NOT NULL DEFAULT '{}'"
        )
    if "prep_notes" not in answer_columns:
        conn.execute(
            "ALTER TABLE speaking_answers ADD COLUMN "
            "prep_notes TEXT NOT NULL DEFAULT ''"
        )
    message_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(speaking_messages)")
    }
    if "report_id" not in message_columns:
        conn.execute(
            "ALTER TABLE speaking_messages ADD COLUMN "
            "report_id TEXT REFERENCES speaking_reports(id) ON DELETE CASCADE"
        )


def _migrate_to_v2(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attempt_paper_snapshots (
            attempt_id INTEGER PRIMARY KEY REFERENCES attempts(id) ON DELETE CASCADE,
            paper_json TEXT NOT NULL,
            scorer_version TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """.strip()
    )


def _migrate_to_v3(conn: sqlite3.Connection) -> None:
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "annotations" not in tables:
        return
    conn.execute("UPDATE annotations SET color='yellow' WHERE color IN ('orange', 'red')")
    conn.execute("UPDATE annotations SET color='blue' WHERE color IN ('green', 'cyan')")


def _migrate_to_v4(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS vocab_cards (
            word_key TEXT PRIMARY KEY,
            card_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """.strip()
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS vocab_mastered (
            lemma_key TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        )
        """.strip()
    )


MIGRATIONS: list[tuple[int, Callable[[sqlite3.Connection], None]]] = [
    (1, _migrate_to_v1),
    (2, _migrate_to_v2),
    (3, _migrate_to_v3),
    (4, _migrate_to_v4),
]


EXPECTED_TABLES = {
    "papers",
    "paper_versions",
    "attempts",
    "speaking_topics",
    "speaking_questions",
    "speaking_sessions",
    "speaking_answers",
    "speaking_reports",
    "speaking_messages",
    "attempt_paper_snapshots",
    "vocab_cards",
    "vocab_mastered",
}


def _backup_before_migration(
    conn: sqlite3.Connection,
    db_path: Path,
    from_version: int,
    to_version: int,
    expected_tables: set[str],
) -> Path:
    """Create and verify an online SQLite copy prior to mutating an existing database."""
    data_dir = db_path.parent.parent if db_path.parent.name == "db" else db_path.parent
    backup_dir = data_dir / "backups" / "pre-migration"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    final_path = backup_dir / (
        f"pre-migration-v{int(from_version)}-to-v{int(to_version)}-"
        f"{stamp}-{uuid.uuid4().hex[:6]}.sqlite3"
    )
    tmp_path = backup_dir / f".tmp-{uuid.uuid4().hex}.sqlite3"
    dest: sqlite3.Connection | None = None
    ro: sqlite3.Connection | None = None
    try:
        dest = sqlite3.connect(str(tmp_path), timeout=30)
        conn.backup(dest)
        dest.commit()
        dest.close()
        dest = None

        ro = sqlite3.connect(f"{tmp_path.resolve().as_uri()}?mode=ro", uri=True)
        check = ro.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise RuntimeError("pre-migration backup integrity_check failed")
        copied_ver = int(ro.execute("PRAGMA user_version").fetchone()[0])
        if copied_ver != int(from_version):
            raise RuntimeError(
                f"pre-migration backup user_version mismatch: {copied_ver} != {from_version}"
            )
        copied_tables = {
            row[0] for row in ro.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        missing = expected_tables - copied_tables
        if missing:
            raise RuntimeError(
                f"pre-migration backup missing tables: {', '.join(sorted(missing))}"
            )
        ro.close()
        ro = None

        tmp_path.replace(final_path)
        return final_path
    except Exception as exc:
        if dest is not None:
            try:
                dest.close()
            except Exception:
                pass
        if ro is not None:
            try:
                ro.close()
            except Exception:
                pass
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"数据库升级前备份失败，已停止迁移：{exc}") from exc


def run_migrations(
    conn: sqlite3.Connection,
    *,
    target_version: int = CURRENT_SCHEMA_VERSION,
    db_path: str | Path | None = None,
    preexisting_file: bool = False,
) -> int:
    """Apply pending schema migrations inside per-version transactions."""
    import db

    current = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if current > CURRENT_SCHEMA_VERSION:
        raise RuntimeError(
            f"数据库结构版本 ({current}) 高于当前程序支持版本 ({CURRENT_SCHEMA_VERSION})，请升级软件后再打开"
        )

    existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    needs_version_upgrade = current < target_version
    needs_table_repair = (
        target_version == CURRENT_SCHEMA_VERSION
        and current == CURRENT_SCHEMA_VERSION
        and not EXPECTED_TABLES.issubset(existing)
    )
    if (
        db_path is not None
        and preexisting_file
        and existing
        and (needs_version_upgrade or needs_table_repair)
    ):
        _backup_before_migration(conn, Path(db_path), current, target_version, existing)

    if current < target_version:
        for version, fn in MIGRATIONS:
            if version <= current or version > target_version:
                continue
            with db.write_tx(conn):
                fn(conn)
                conn.execute(f"PRAGMA user_version = {int(version)}")
            current = version

    if target_version == CURRENT_SCHEMA_VERSION and current == CURRENT_SCHEMA_VERSION:
        existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not EXPECTED_TABLES.issubset(existing):
            with db.write_tx(conn):
                _migrate_to_v1(conn)
                _migrate_to_v2(conn)
                _migrate_to_v3(conn)
                _migrate_to_v4(conn)
                conn.execute(f"PRAGMA user_version = {int(CURRENT_SCHEMA_VERSION)}")
    return current
