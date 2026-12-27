"""Tests for A02a backup roundtrip and A02b rollback-safe restore."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import app as app_mod
import backup
import db
import exam
from papers import PaperError
from speaking import repository


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def request_ok(client, method: str, path: str, data=None):
    kwargs = {} if data is None else {"json": data}
    response = client.open(path, method=method, **kwargs)
    body = response.get_json(silent=True)
    assert 200 <= response.status_code < 300, (method, path, response.status_code, body)
    assert isinstance(body, dict) and body.get("ok") is True, (method, path, body)
    return body["data"]


def _collect_seven_tables(conn: sqlite3.Connection, attempt_id: int) -> dict[str, list]:
    return {
        "attempts": [
            (r["id"], r["paper_version_id"], r["mode"], r["status"], r["current_section"])
            for r in conn.execute(
                "SELECT id, paper_version_id, mode, status, current_section FROM attempts WHERE id=? ORDER BY id",
                (attempt_id,),
            )
        ],
        "answers": [
            (r["attempt_id"], r["item_id"], r["value_json"])
            for r in conn.execute(
                "SELECT attempt_id, item_id, value_json FROM answers WHERE attempt_id=? ORDER BY item_id",
                (attempt_id,),
            )
        ],
        "results": [
            (
                r["attempt_id"],
                r["section"],
                r["raw_score"],
                r["max_score"],
                bool(json.loads(r["details_json"]).get("ungraded")),
            )
            for r in conn.execute(
                "SELECT attempt_id, section, raw_score, max_score, details_json FROM results WHERE attempt_id=? ORDER BY section",
                (attempt_id,),
            )
        ],
        "annotations": [
            (r["attempt_id"], r["block_id"], r["start_offset"], r["end_offset"], r["quote"], r["note"])
            for r in conn.execute(
                "SELECT attempt_id, block_id, start_offset, end_offset, quote, note FROM annotations WHERE attempt_id=? ORDER BY id",
                (attempt_id,),
            )
        ],
        "essays": [
            (r["attempt_id"], r["task_id"], r["text"])
            for r in conn.execute(
                "SELECT attempt_id, task_id, text FROM essays WHERE attempt_id=? ORDER BY task_id",
                (attempt_id,),
            )
        ],
        "essay_revisions": [
            (r["attempt_id"], r["task_id"], r["text"], r["note"])
            for r in conn.execute(
                "SELECT attempt_id, task_id, text, note FROM essay_revisions WHERE attempt_id=? ORDER BY id",
                (attempt_id,),
            )
        ],
        "attempt_paper_snapshots": [
            (r["attempt_id"], r["scorer_version"], len(r["paper_json"]) > 100)
            for r in conn.execute(
                "SELECT attempt_id, scorer_version, paper_json FROM attempt_paper_snapshots WHERE attempt_id=? ORDER BY attempt_id",
                (attempt_id,),
            )
        ],
    }


def _seed_source_env(root: Path, *, seed_annotation: bool = True, writing_task_id: str = "wt1") -> dict:
    flask_app = app_mod.create_app(data_dir=root, seed_demo=True)
    db_path = flask_app.config["DB_PATH"]
    client = flask_app.test_client()

    papers_data = request_ok(client, "GET", "/api/papers")
    version_id = papers_data["items"][0]["versionId"]

    aid = request_ok(
        client,
        "POST",
        "/api/attempts",
        {"versionId": version_id, "mode": "full", "timed": True},
    )["attemptId"]
    base = f"/api/attempts/{aid}"
    assert request_ok(client, "POST", f"{base}/start", {"mediaReady": True})["currentSection"] == "listening"
    assert request_ok(
        client,
        "POST",
        f"{base}/submit",
        {"section": "listening", "finalDraft": {"answers": {"l1": {"kind": "text", "value": "Sarah Whitfield"}}}},
    )["nextSection"] == "reading"
    if seed_annotation:
        request_ok(
            client,
            "PUT",
            f"{base}/annotations",
            {
                "operations": [
                    {
                        "op": "add",
                        "blockId": "r1a",
                        "startOffset": 243,
                        "endOffset": 252,
                        "quote": "no pedals",
                        "note": "test note",
                    }
                ]
            },
        )
    assert request_ok(
        client,
        "POST",
        f"{base}/submit",
        {"section": "reading", "finalDraft": {"answers": {"r1": {"kind": "single", "optionId": "FALSE"}}}},
    )["nextSection"] == "writing"
    submit_w = request_ok(
        client,
        "POST",
        f"{base}/submit",
        {"section": "writing", "finalDraft": {"essays": {writing_task_id: "sample writing"}}},
    )
    assert submit_w["completed"] is True
    request_ok(
        client,
        "POST",
        f"{base}/essay-revisions",
        {"taskId": writing_task_id, "text": "revised sample", "note": "v1"},
    )

    conn = db.connect(db_path)
    try:
        conn.execute("INSERT INTO speaking_topics(id,title,source,source_id) VALUES('tA','Topic A','custom','tA')")
        q = repository.create_custom_question(conn, topic_id="tA", part=1, prompt="Source prompt A?")
        sp_sess = repository.create_practice_session(conn, q)
        ans_id = sp_sess["answers"][0]["id"]
        rec_rel = f"speaking/recordings/{ans_id}.webm"
        rec_path = root / rec_rel
        rec_path.parent.mkdir(parents=True, exist_ok=True)
        rec_bytes = b"AUDIO_SOURCE_BYTES_A"
        rec_path.write_bytes(rec_bytes)
        with db.write_tx(conn):
            conn.execute(
                "UPDATE speaking_answers SET input_type='audio', audio_path=?, duration_ms=1500, "
                "transcript_raw='raw A', transcript_corrected='corrected A', submitted_at=? WHERE id=?",
                (rec_rel, db.iso(), ans_id),
            )
            conn.execute(
                "INSERT INTO speaking_reports(id,session_id,input_snapshot_json,report_json,model,created_at) VALUES(?,?,?,?,?,?)",
                ("repA", sp_sess["id"], db.dumps({"a": 1}), db.dumps({"band": 7}), "fake", db.iso()),
            )
            conn.execute(
                "INSERT INTO speaking_messages(id,session_id,answer_id,report_id,role,text,created_at) VALUES(?,?,?,?,?,?,?)",
                ("msgA", sp_sess["id"], ans_id, "repA", "assistant", "Feedback A", db.iso()),
            )
        asset_rel = "speaking/assets/source-asset.mp3"
        asset_path = root / asset_rel
        asset_path.parent.mkdir(parents=True, exist_ok=True)
        asset_bytes = b"ASSET_A_BYTES"
        asset_path.write_bytes(asset_bytes)
        with db.write_tx(conn):
            conn.execute(
                "INSERT INTO speaking_assets(id,relative_path,mime,source_url,kind) VALUES(?,?,?,?,?)",
                ("assetA", asset_rel, "audio/mpeg", None, "question"),
            )
        tables = _collect_seven_tables(conn, aid)
        expected_counts = {
            "attempts": 1,
            "answers": 2,
            "results": 3,
            "annotations": 1,
            "essays": 1,
            "essay_revisions": 1,
            "attempt_paper_snapshots": 1,
        }
        actual_counts = {name: len(rows) for name, rows in tables.items()}
        assert actual_counts == expected_counts, (actual_counts, expected_counts)
    finally:
        conn.close()

    demo_audio = root / "papers" / "demo-academic-01" / "1" / "assets" / "listening-part1.mp3"
    return {
        "db_path": db_path,
        "version_id": version_id,
        "attempt_id": aid,
        "tables": tables,
        "rec_rel": rec_rel,
        "rec_sha": _sha256(rec_path),
        "asset_rel": asset_rel,
        "asset_bytes": asset_bytes,
        "asset_sha": _sha256(asset_path),
        "demo_audio_bytes": demo_audio.read_bytes(),
        "session_id": sp_sess["id"],
    }


def _seed_target_env(root: Path) -> dict:
    flask_app = app_mod.create_app(data_dir=root, seed_demo=True)
    db_path = flask_app.config["DB_PATH"]

    custom_paper_marker = root / "papers" / "target-only-paper" / "1" / "manifest.json"
    custom_paper_marker.parent.mkdir(parents=True, exist_ok=True)
    custom_paper_marker.write_text('{"marker":"target-only"}', encoding="utf-8")

    target_asset = root / "speaking" / "assets" / "target-only.mp3"
    target_asset.parent.mkdir(parents=True, exist_ok=True)
    target_asset.write_bytes(b"TARGET_ASSET_BYTES")

    target_rec = root / "speaking" / "recordings" / "target-rec.webm"
    target_rec.parent.mkdir(parents=True, exist_ok=True)
    target_rec.write_bytes(b"TARGET_RECORDING_BYTES")

    conn = db.connect(db_path)
    try:
        with db.write_tx(conn):
            conn.execute("INSERT INTO papers(id,title,exam_type) VALUES('target-sentinel','Target B','academic')")
            conn.execute("INSERT INTO speaking_topics(id,title,source,source_id) VALUES('tB','Topic B','custom','tB')")
            q = repository.create_custom_question(conn, topic_id="tB", part=1, prompt="Target B prompt?")
            sp_sess = repository.create_practice_session(conn, q)
            ans_id = sp_sess["answers"][0]["id"]
            conn.execute(
                "UPDATE speaking_answers SET input_type='audio', audio_path='speaking/recordings/target-rec.webm', duration_ms=900 WHERE id=?",
                (ans_id,),
            )
    finally:
        conn.close()

    return {
        "db_path": db_path,
        "paper_marker": custom_paper_marker,
        "target_asset": target_asset,
        "target_rec": target_rec,
        "target_rec_sha": _sha256(target_rec),
        "unrelated_log": root / "logs" / "keep-me.log",
    }


class BackupRoundtripAndRollbackTests(unittest.TestCase):
    def _strip_zip_entries(self, src_zip: Path, skip_names: set[str]) -> io.BytesIO:
        buf = io.BytesIO()
        with zipfile.ZipFile(src_zip, "r") as zin, zipfile.ZipFile(buf, "w") as zout:
            for item in zin.infolist():
                norm = item.filename.replace("\\", "/")
                if norm in skip_names:
                    continue
                zout.writestr(item, zin.read(item.filename))
        buf.seek(0)
        return buf

    def test_seed_negative_cases_fail_before_backup(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            with self.assertRaises(AssertionError):
                _seed_source_env(base / "bad_task", writing_task_id="w1")
            with self.assertRaises(AssertionError):
                _seed_source_env(base / "no_ann", seed_annotation=False)

    def test_full_and_user_roundtrip_integrity(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            dir_a = base / "env_a"
            dir_b_full = base / "env_b_full"
            dir_b_user = base / "env_b_user"

            info_a = _seed_source_env(dir_a)
            info_b1 = _seed_target_env(dir_b_full)
            info_b2 = _seed_target_env(dir_b_user)

            # 1. Full roundtrip A -> B_full
            full_zip = backup.create_backup(dir_a, info_a["db_path"], scope="full")
            with full_zip.open("rb") as fh:
                res_full = backup.restore_backup(dir_b_full, info_b1["db_path"], fh)
            self.assertTrue(res_full["restored"])
            self.assertEqual(res_full["scope"], "full")
            self.assertEqual(res_full["missingResources"], [])
            self.assertTrue((dir_b_full / "backups" / res_full["safetyBackup"]).is_file())

            conn = db.connect(info_b1["db_path"])
            try:
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(_collect_seven_tables(conn, info_a["attempt_id"]), info_a["tables"])
                self.assertEqual(conn.execute("SELECT report_id FROM speaking_messages WHERE id='msgA'").fetchone()[0], "repA")
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM papers WHERE id='target-sentinel'").fetchone()[0], 0)
            finally:
                conn.close()
            self.assertEqual(_sha256(dir_b_full / info_a["rec_rel"]), info_a["rec_sha"])
            self.assertEqual(_sha256(dir_b_full / info_a["asset_rel"]), info_a["asset_sha"])
            self.assertFalse(info_b1["paper_marker"].exists())
            self.assertFalse(info_b1["target_asset"].exists())

            reopened_full = app_mod.create_app(data_dir=dir_b_full, seed_demo=False)
            c_full = reopened_full.test_client()
            rep_full = request_ok(c_full, "GET", f"/api/attempts/{info_a['attempt_id']}/report")
            self.assertEqual(rep_full["highlightCount"], 1)
            self.assertTrue(rep_full["snapshotMeta"]["hasSnapshot"])
            rev_full = request_ok(c_full, "GET", f"/api/attempts/{info_a['attempt_id']}/essay-revisions")
            self.assertEqual(len(rev_full["items"]), 1)
            with c_full.get(f"/api/media/{info_a['version_id']}/audio-p1") as m_resp:
                self.assertEqual(m_resp.status_code, 200)
                self.assertEqual(m_resp.data, info_a["demo_audio_bytes"])
            with c_full.get("/api/speaking/media/assetA") as s_resp:
                self.assertEqual(s_resp.status_code, 200)
                self.assertEqual(s_resp.data, info_a["asset_bytes"])

            # 2. User roundtrip A -> B_user preserves B's papers and speaking/assets & restores 7 tables + report
            user_zip = backup.create_backup(dir_a, info_a["db_path"], scope="user")
            with user_zip.open("rb") as fh:
                res_user = backup.restore_backup(dir_b_user, info_b2["db_path"], fh)
            self.assertEqual(res_user["scope"], "user")
            self.assertEqual(res_user["missingResources"], [info_a["asset_rel"]])
            self.assertTrue(info_b2["paper_marker"].is_file())
            self.assertTrue(info_b2["target_asset"].is_file())
            self.assertEqual(_sha256(dir_b_user / info_a["rec_rel"]), info_a["rec_sha"])
            self.assertFalse((dir_b_user / "speaking" / "recordings" / "target-rec.webm").exists())

            conn_u = db.connect(info_b2["db_path"])
            try:
                self.assertEqual(conn_u.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(conn_u.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(_collect_seven_tables(conn_u, info_a["attempt_id"]), info_a["tables"])
            finally:
                conn_u.close()
            reopened_user = app_mod.create_app(data_dir=dir_b_user, seed_demo=False)
            c_user = reopened_user.test_client()
            rep_user = request_ok(c_user, "GET", f"/api/attempts/{info_a['attempt_id']}/report")
            self.assertEqual(rep_user["highlightCount"], 1)
            self.assertTrue(rep_user["snapshotMeta"]["hasSnapshot"])

    def test_guards_missing_recordings_corrupt_zip_and_missing_resources_matrix(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            dir_a = base / "env_a"
            dir_b = base / "env_b"
            info_a = _seed_source_env(dir_a)
            info_b = _seed_target_env(dir_b)

            # Corrupt ZIP rejected
            with self.assertRaises(PaperError):
                backup.restore_backup(dir_b, info_b["db_path"], io.BytesIO(b"not-a-zip"))

            full_zip = backup.create_backup(dir_a, info_a["db_path"], scope="full")
            user_zip = backup.create_backup(dir_a, info_a["db_path"], scope="user")

            # Missing referenced recording inside archive fails BEFORE changing B
            no_rec = self._strip_zip_entries(user_zip, {info_a["rec_rel"]})
            with self.assertRaises(PaperError) as ctx:
                backup.restore_backup(dir_b, info_b["db_path"], no_rec)
            self.assertIn("录音", str(ctx.exception))
            self.assertEqual(_sha256(info_b["target_rec"]), info_b["target_rec_sha"])

            # Full backup missing listening MP3 blocks BEFORE swap
            no_demo_mp3 = self._strip_zip_entries(full_zip, {"papers/demo-academic-01/1/assets/listening-part1.mp3"})
            with self.assertRaises(PaperError) as ctx_mp3:
                backup.restore_backup(dir_b, info_b["db_path"], no_demo_mp3)
            self.assertIn("listening-part1.mp3", str(ctx_mp3.exception))
            self.assertEqual(_sha256(info_b["target_rec"]), info_b["target_rec_sha"])

            # Full backup missing speaking asset blocks BEFORE swap
            no_sp_asset = self._strip_zip_entries(full_zip, {info_a["asset_rel"]})
            with self.assertRaises(PaperError) as ctx_sp:
                backup.restore_backup(dir_b, info_b["db_path"], no_sp_asset)
            self.assertIn(info_a["asset_rel"], str(ctx_sp.exception))
            self.assertEqual(_sha256(info_b["target_rec"]), info_b["target_rec_sha"])

            # User backup into empty target dir (directory absent) lists missingResources
            dir_b_empty = base / "env_b_empty"
            empty_app = app_mod.create_app(data_dir=dir_b_empty, seed_demo=False)
            with user_zip.open("rb") as fh:
                res_miss_dir = backup.restore_backup(dir_b_empty, empty_app.config["DB_PATH"], fh)
            self.assertIn("papers/demo-academic-01/1", res_miss_dir["missingResources"])
            self.assertIn(info_a["asset_rel"], res_miss_dir["missingResources"])

            # User backup into dir WITH paper dir present, but 1 MP3 deleted -> detects single missing file
            dir_b_partial = base / "env_b_partial"
            partial_app = app_mod.create_app(data_dir=dir_b_partial, seed_demo=True)
            (dir_b_partial / "papers" / "demo-academic-01" / "1" / "assets" / "listening-part1.mp3").unlink()
            with user_zip.open("rb") as fh:
                res_miss_file = backup.restore_backup(dir_b_partial, partial_app.config["DB_PATH"], fh)
            self.assertIn("papers/demo-academic-01/1/assets/listening-part1.mp3", res_miss_file["missingResources"])

            # Running mock speaking session blocks restore
            conn_b = db.connect(info_b["db_path"])
            try:
                with db.write_tx(conn_b):
                    conn_b.execute(
                        "INSERT INTO speaking_sessions(id,mode,status,plan_json,state_json,created_at) "
                        "VALUES('mock-run','mock','running','{}','{}',?)",
                        (db.iso(),),
                    )
            finally:
                conn_b.close()
            with user_zip.open("rb") as fh:
                with self.assertRaises(PaperError) as m_ctx:
                    backup.restore_backup(dir_b, info_b["db_path"], fh)
            self.assertIn("未完成", str(m_ctx.exception))

    def test_rollback_on_mid_swap_post_verify_and_double_failure(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            dir_a = base / "env_a"
            dir_b = base / "env_b"
            info_a = _seed_source_env(dir_a)
            info_b = _seed_target_env(dir_b)
            info_b["unrelated_log"].parent.mkdir(parents=True, exist_ok=True)
            info_b["unrelated_log"].write_text("do not delete", encoding="utf-8")

            full_zip = backup.create_backup(dir_a, info_a["db_path"], scope="full")

            # Case 1: fail mid-swap after DB has already been replaced
            real_move = backup.shutil.move

            def fail_on_recordings_move(src, dst, *args, **kwargs):
                if str(dst).endswith("recordings") and "prev" not in str(src) and "prev" not in str(dst):
                    raise OSError("Simulated disk error copying recordings")
                return real_move(src, dst, *args, **kwargs)

            with patch.object(backup.shutil, "move", side_effect=fail_on_recordings_move):
                with full_zip.open("rb") as fh:
                    with self.assertRaises(PaperError) as err:
                        backup.restore_backup(dir_b, info_b["db_path"], fh)
            self.assertIn("已自动回滚", str(err.exception))

            # Target B must retain original DB records, paper marker, audio SHA-256, unrelated logs, and safety backup
            conn_b = db.connect(info_b["db_path"])
            try:
                self.assertEqual(conn_b.execute("SELECT COUNT(*) FROM papers WHERE id='target-sentinel'").fetchone()[0], 1)
                self.assertEqual(conn_b.execute("SELECT COUNT(*) FROM speaking_reports WHERE id='repA'").fetchone()[0], 0)
            finally:
                conn_b.close()
            self.assertEqual(_sha256(info_b["target_rec"]), info_b["target_rec_sha"])
            self.assertTrue(info_b["paper_marker"].is_file())
            self.assertTrue(info_b["unrelated_log"].is_file())
            self.assertTrue(any((dir_b / "backups").glob("ielts-backup-*.zip")))

            # Case 2: fail in post-swap verification -> also rolls back cleanly and app opens B
            with patch.object(backup, "_verify_restored_target", side_effect=RuntimeError("Simulated verify crash")):
                with full_zip.open("rb") as fh:
                    with self.assertRaises(PaperError) as err2:
                        backup.restore_backup(dir_b, info_b["db_path"], fh)
            self.assertIn("已自动回滚", str(err2.exception))
            reopened = app_mod.create_app(data_dir=dir_b, seed_demo=False)
            self.assertTrue(reopened.test_client().get("/api/health").get_json()["ok"])
            self.assertEqual(_sha256(info_b["target_rec"]), info_b["target_rec_sha"])

            # Case 3 (R01 double failure): verify crashes AND moving prev DB back fails
            def fail_db_rollback_move(src, dst, *args, **kwargs):
                if "slot-1-app.sqlite3" in str(src) and str(dst).endswith("app.sqlite3"):
                    raise OSError("Simulated rollback move error")
                return real_move(src, dst, *args, **kwargs)

            with (
                patch.object(backup, "_verify_restored_target", side_effect=RuntimeError("Simulated verify crash 2")),
                patch.object(backup.shutil, "move", side_effect=fail_db_rollback_move),
            ):
                with full_zip.open("rb") as fh:
                    with self.assertRaises(PaperError) as err3:
                        backup.restore_backup(dir_b, info_b["db_path"], fh)

            msg3 = str(err3.exception)
            self.assertIn("自动回滚未完成", msg3)
            self.assertNotIn("已自动回滚", msg3)
            self.assertTrue(db.restore_incomplete_marker(info_b["db_path"]).is_file())
            # Preserved prev DB still exists in staging/restore-*/prev/slot-1-app.sqlite3
            preserved_dbs = list((dir_b / "staging").glob("restore-*/prev/slot-1-app.sqlite3"))
            self.assertEqual(len(preserved_dbs), 1)
            ro_prev = sqlite3.connect(f"{preserved_dbs[0].resolve().as_uri()}?mode=ro", uri=True)
            try:
                self.assertEqual(ro_prev.execute("SELECT COUNT(*) FROM papers WHERE id='target-sentinel'").fetchone()[0], 1)
                self.assertEqual(ro_prev.execute("SELECT COUNT(*) FROM speaking_reports WHERE id='repA'").fetchone()[0], 0)
            finally:
                ro_prev.close()

            # Reopening B must block instead of creating an empty DB
            with self.assertRaises(RuntimeError) as reopen_err:
                app_mod.create_app(data_dir=dir_b, seed_demo=False)
            self.assertIn("恢复未完成", str(reopen_err.exception))
            self.assertFalse(info_b["db_path"].exists())

            # Safety backup recovers original B cleanly into blank dir C
            safety_zips = sorted((dir_b / "backups").glob("ielts-backup-*.zip"), key=lambda p: p.stat().st_mtime)
            self.assertTrue(safety_zips)
            safety_name = json.loads(db.restore_incomplete_marker(info_b["db_path"]).read_text(encoding="utf-8"))["safetyBackup"]
            safety_path = dir_b / "backups" / safety_name
            self.assertTrue(safety_path.is_file())

            dir_c = base / "env_c"
            app_c = app_mod.create_app(data_dir=dir_c, seed_demo=False)
            with safety_path.open("rb") as sfh:
                res_c = backup.restore_backup(dir_c, app_c.config["DB_PATH"], sfh)
            self.assertTrue(res_c["restored"])
            conn_c = db.connect(app_c.config["DB_PATH"])
            try:
                self.assertEqual(conn_c.execute("SELECT COUNT(*) FROM papers WHERE id='target-sentinel'").fetchone()[0], 1)
                self.assertEqual(conn_c.execute("SELECT COUNT(*) FROM speaking_reports WHERE id='repA'").fetchone()[0], 0)
            finally:
                conn_c.close()
            self.assertEqual(_sha256(dir_c / "speaking" / "recordings" / "target-rec.webm"), info_b["target_rec_sha"])


if __name__ == "__main__":
    unittest.main()
