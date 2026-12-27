"""Tests for A06 transactional SQLite schema migrations."""
from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import backup
import db
from database import migrations


class SchemaMigrationsTests(unittest.TestCase):
    def test_empty_db_migrates_and_reinit_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "app.sqlite3"
            db.init_db(db_path)
            conn = db.connect(db_path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.CURRENT_SCHEMA_VERSION)
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertIn("attempt_paper_snapshots", tables)
                self.assertIn("speaking_sessions", tables)
            finally:
                conn.close()

            # Repeated initialization leaves version and schema untouched
            db.init_db(db_path)
            conn = db.connect(db_path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.CURRENT_SCHEMA_VERSION)
            finally:
                conn.close()

    def test_legacy_db_without_speaking_tables_and_partial_columns_preserves_data(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            # Case A: legacy DB lacking speaking_* tables and user_version == 0
            legacy_a = base / "legacy_a.sqlite3"
            conn = db.connect(legacy_a)
            try:
                for stmt in migrations._split_sql_statements(db.SCHEMA):
                    conn.execute(stmt)
                with db.write_tx(conn):
                    conn.execute("INSERT INTO papers(id,title,exam_type) VALUES('p-legacy','Legacy Paper','academic')")
                    conn.execute(
                        "INSERT INTO paper_versions(id,paper_id,version,manifest_json,asset_root,created_at) VALUES(1,'p-legacy','1','{}','papers/p-legacy/1',?)",
                        (db.iso(),),
                    )
            finally:
                conn.close()

            db.init_db(legacy_a)
            conn = db.connect(legacy_a)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.CURRENT_SCHEMA_VERSION)
                self.assertEqual(conn.execute("SELECT title FROM papers WHERE id='p-legacy'").fetchone()[0], "Legacy Paper")
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            finally:
                conn.close()

            # Case B: legacy speaking_questions/answers/messages missing 4 columns
            legacy_b = base / "legacy_b.sqlite3"
            conn = db.connect(legacy_b)
            try:
                for stmt in migrations._split_sql_statements(db.SCHEMA):
                    conn.execute(stmt)
                conn.execute("CREATE TABLE speaking_topics (id TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'custom', source_id TEXT, metadata_json TEXT NOT NULL DEFAULT '{}')")
                conn.execute("CREATE TABLE speaking_assets (id TEXT PRIMARY KEY, relative_path TEXT NOT NULL UNIQUE, mime TEXT NOT NULL, source_url TEXT, kind TEXT NOT NULL)")
                conn.execute("CREATE TABLE speaking_questions (id TEXT PRIMARY KEY, topic_id TEXT NOT NULL REFERENCES speaking_topics(id), part INTEGER NOT NULL, prompt TEXT NOT NULL, cue_json TEXT NOT NULL DEFAULT '[]', reference_json TEXT NOT NULL DEFAULT '{}', prompt_asset_id TEXT, source_url TEXT, source_date TEXT, starred INTEGER NOT NULL DEFAULT 0, review_pending INTEGER NOT NULL DEFAULT 0, personal_note TEXT NOT NULL DEFAULT '')")
                conn.execute("CREATE TABLE speaking_sessions (id TEXT PRIMARY KEY, mode TEXT NOT NULL, status TEXT NOT NULL, parent_id TEXT, plan_json TEXT NOT NULL DEFAULT '{}', state_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT)")
                conn.execute("CREATE TABLE speaking_answers (id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES speaking_sessions(id), question_id TEXT, ordinal INTEGER NOT NULL, question_snapshot_json TEXT NOT NULL, input_type TEXT NOT NULL, draft_text TEXT NOT NULL DEFAULT '', submitted_text TEXT NOT NULL DEFAULT '', audio_path TEXT, duration_ms INTEGER, transcript_raw TEXT, transcript_corrected TEXT, asr_segments_json TEXT NOT NULL DEFAULT '[]', submitted_at TEXT)")
                conn.execute("CREATE TABLE speaking_reports (id TEXT PRIMARY KEY, session_id TEXT NOT NULL UNIQUE, input_snapshot_json TEXT NOT NULL, report_json TEXT NOT NULL, model TEXT, created_at TEXT NOT NULL)")
                conn.execute("CREATE TABLE speaking_messages (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, answer_id TEXT, role TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL)")
                with db.write_tx(conn):
                    conn.execute("INSERT INTO speaking_topics VALUES('t1','T1','custom','t1','{}')")
                    conn.execute("INSERT INTO speaking_questions(id,topic_id,part,prompt) VALUES('q1','t1',1,'Old Q?')")
            finally:
                conn.close()

            db.init_db(legacy_b)
            conn = db.connect(legacy_b)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.CURRENT_SCHEMA_VERSION)
                row = conn.execute("SELECT prompt, is_custom FROM speaking_questions WHERE id='q1'").fetchone()
                self.assertEqual(row["prompt"], "Old Q?")
                self.assertEqual(row["is_custom"], 0)
            finally:
                conn.close()

    def test_failed_migration_rolls_back_and_higher_version_stops(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_path = base / "fail.sqlite3"
            conn = db.connect(db_path)
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                migrations.run_migrations(conn, target_version=1)
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)
                with db.write_tx(conn):
                    conn.execute("INSERT INTO papers(id,title,exam_type) VALUES('keep','Keep Me','academic')")
            finally:
                conn.close()

            def broken_v2(c):
                c.execute("CREATE TABLE partial_should_rollback(id INTEGER PRIMARY KEY)")
                raise RuntimeError("Simulated v2 failure")

            with patch.object(migrations, "MIGRATIONS", [(1, migrations._migrate_to_v1), (2, broken_v2)]):
                with self.assertRaises(RuntimeError):
                    db.init_db(db_path)

            conn = db.connect(db_path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)
                self.assertEqual(conn.execute("SELECT title FROM papers WHERE id='keep'").fetchone()[0], "Keep Me")
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertNotIn("partial_should_rollback", tables)

                # Higher schema version refuses to open silently
                conn.execute("PRAGMA user_version = 99")
                with self.assertRaises(RuntimeError) as ctx:
                    migrations.run_migrations(conn)
                self.assertIn("99", str(ctx.exception))
            finally:
                conn.close()

    def test_restoring_v0_backup_migrates_to_v2_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src_db = base / "src.sqlite3"
            conn = db.connect(src_db)
            try:
                for stmt in migrations._split_sql_statements(db.SCHEMA):
                    conn.execute(stmt)
                with db.write_tx(conn):
                    conn.execute("INSERT INTO papers(id,title,exam_type) VALUES('v0-paper','V0 Title','academic')")
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
            finally:
                conn.close()

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("backup.json", json.dumps({"marker": backup.BACKUP_MARKER, "scope": "user", "appVersion": "1.5.3"}))
                zf.write(src_db, "app.sqlite3")
            buf.seek(0)

            target_dir = base / "target"
            target_db = target_dir / "db" / "app.sqlite3"
            db.init_db(target_db)
            res = backup.restore_backup(target_dir, target_db, buf)
            self.assertTrue(res["restored"])
            conn2 = db.connect(target_db)
            try:
                self.assertEqual(conn2.execute("PRAGMA user_version").fetchone()[0], migrations.CURRENT_SCHEMA_VERSION)
                self.assertEqual(conn2.execute("SELECT title FROM papers WHERE id='v0-paper'").fetchone()[0], "V0 Title")
            finally:
                conn2.close()

    def test_pre_migration_backup_created_verified_and_blocks_on_failure(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)

            # 1. Empty fresh dir -> no pre-migration backups created
            fresh_dir = base / "fresh"
            fresh_db = fresh_dir / "db" / "app.sqlite3"
            db.init_db(fresh_db)
            pre_dir_fresh = fresh_dir / "backups" / "pre-migration"
            self.assertFalse(pre_dir_fresh.exists() and any(pre_dir_fresh.iterdir()))

            # 2. Legacy v0 DB with data -> creates 1 verified pre-migration copy; reopen does not create another
            old_dir = base / "legacy_v0"
            old_db = old_dir / "db" / "app.sqlite3"
            old_db.parent.mkdir(parents=True, exist_ok=True)
            conn = db.connect(old_db)
            try:
                for stmt in migrations._split_sql_statements(db.SCHEMA):
                    conn.execute(stmt)
                with db.write_tx(conn):
                    conn.execute("INSERT INTO papers(id,title,exam_type) VALUES('p0','Legacy Title','academic')")
                    conn.execute("INSERT INTO settings(key,value_json) VALUES('sentinel','\"v0-ok\"')")
            finally:
                conn.close()

            db.init_db(old_db)
            pre_dir = old_dir / "backups" / "pre-migration"
            copies = sorted(pre_dir.glob("pre-migration-*.sqlite3"))
            self.assertEqual(len(copies), 1)

            # Inspect backup read-only: old user_version and sentinel preserved
            ro = sqlite3.connect(f"{copies[0].resolve().as_uri()}?mode=ro", uri=True)
            try:
                self.assertEqual(ro.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(ro.execute("PRAGMA user_version").fetchone()[0], 0)
                self.assertEqual(ro.execute("SELECT value_json FROM settings WHERE key='sentinel'").fetchone()[0], '"v0-ok"')
            finally:
                ro.close()

            # Reopening upgraded DB creates no extra pre-migration copy
            db.init_db(old_db)
            self.assertEqual(len(list(pre_dir.glob("pre-migration-*.sqlite3"))), 1)

            # 3. Current v2 DB missing an expected table -> creates 1 repair backup
            conn = db.connect(old_db)
            try:
                with db.write_tx(conn):
                    conn.execute("DROP TABLE attempt_paper_snapshots")
            finally:
                conn.close()
            db.init_db(old_db)
            self.assertEqual(len(list(pre_dir.glob("pre-migration-*.sqlite3"))), 2)

            # 4. Simulated backup failure stops before any schema write
            fail_dir = base / "backup_fail"
            fail_db = fail_dir / "db" / "app.sqlite3"
            fail_db.parent.mkdir(parents=True, exist_ok=True)
            conn = db.connect(fail_db)
            try:
                for stmt in migrations._split_sql_statements(db.SCHEMA):
                    conn.execute(stmt)
            finally:
                conn.close()
            with patch.object(migrations, "_backup_before_migration", side_effect=RuntimeError("disk full")):
                with self.assertRaises(RuntimeError):
                    db.init_db(fail_db)
            conn = db.connect(fail_db)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
