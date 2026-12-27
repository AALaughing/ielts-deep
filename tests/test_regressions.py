"""Regression tests for bugs and optimizations fixed across core and Speaking modules."""
from __future__ import annotations

import io
import json
import shutil
import time
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import db
import exam
import papers
from app import create_app
from backup import BACKUP_MAX_TOTAL_BYTES, create_backup, restore_backup
from scoring import section_items
from speaking import engine, repository
from speaking.asr import transcribe_local
from speaking.coach import FeedbackFormatError, parse_mock_feedback_json
from speaking.export import session_markdown


class CoreRegressionTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "tests" / f"reg-core-{uuid.uuid4().hex[:10]}"
        self.app = create_app(self.root, seed_demo=True)
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _call(self, method: str, path: str, payload=None, expected=(200, 201)):
        resp = getattr(self.client, method)(path, json=payload) if payload is not None else getattr(self.client, method)(path)
        data = resp.get_json()
        self.assertIn(resp.status_code, expected, data)
        return data["data"]

    def test_cross_section_retry_items_succeeds_and_enforces_scope(self):
        vid = self._call("get", "/api/papers")["items"][0]["versionId"]
        snap = self._call("post", "/api/attempts", {"versionId": vid, "mode": "full", "timed": False})["snapshot"]
        aid = snap["attemptId"]
        self._call("post", f"/api/attempts/{aid}/start", {"mediaReady": True})
        self._call("post", f"/api/attempts/{aid}/submit", {"section": "listening", "finalDraft": {}})
        self._call("post", f"/api/attempts/{aid}/submit", {"section": "reading", "finalDraft": {}})
        self._call("post", f"/api/attempts/{aid}/submit", {"section": "writing", "finalDraft": {}})

        conn = db.connect(self.app.config["DB_PATH"])
        try:
            _, paper = exam.paper_for_attempt(conn, exam.attempt_row(conn, aid))
            l_item = section_items(paper, "listening")[0][1]["id"]
            r_item = section_items(paper, "reading")[0][1]["id"]
            other_l_item = section_items(paper, "listening")[-1][1]["id"]
        finally:
            conn.close()

        retry = self._call("post", "/api/retries", {"attemptId": aid, "itemIds": [l_item, r_item], "timed": False})
        retry_id = retry["attemptId"]
        retry_snap = self._call("get", f"/api/attempts/{retry_id}")
        self.assertEqual(retry_snap["sections"], ["listening", "reading"])
        self.assertEqual(set(retry_snap["selection"]["itemIds"]), {l_item, r_item})

        self._call("post", f"/api/attempts/{retry_id}/start", {"mediaReady": True})
        # Out-of-scope item must be rejected by _merge_draft.
        rejected = self.client.post(
            f"/api/attempts/{retry_id}/draft",
            json={"answers": {other_l_item: {"kind": "text", "value": "out of scope"}}},
        )
        self.assertEqual(rejected.status_code, 400)

    def test_history_include_stats_toggle_and_annotation_color_validation(self):
        no_stats = self._call("get", "/api/history?includeStats=0")
        self.assertNotIn("stats", no_stats)
        with_stats = self._call("get", "/api/history")
        self.assertIn("stats", with_stats)

        vid = self._call("get", "/api/papers")["items"][0]["versionId"]
        snap = self._call("post", "/api/attempts", {
            "versionId": vid, "mode": "practice", "sections": ["reading"], "timed": False,
            "selection": {"passageIds": ["rp1"]},
        })["snapshot"]
        aid = snap["attemptId"]
        self._call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        bad_color = self.client.put(
            f"/api/attempts/{aid}/annotations",
            json={"operations": [{"op": "add", "blockId": "r1a", "startOffset": 0, "endOffset": 5, "color": "javascript:alert(1)"}]},
        )
        self.assertEqual(bad_color.status_code, 400)

    def test_export_highlights_supports_explicit_formats_and_preserves_notes_across_attempts(self):
        vid = self._call("get", "/api/papers")["items"][0]["versionId"]
        paper = self._call("get", f"/api/papers/{vid}/public")["paper"]
        block = paper["reading"]["passages"][0]["blocks"][0]
        text = "".join(run.get("text", "") for run in block["runs"])
        quote = text[:16]

        # Attempt 1: Reading with a highlight
        s1 = self._call("post", "/api/attempts", {
            "versionId": vid, "mode": "practice", "sections": ["reading"], "timed": False,
            "selection": {"passageIds": ["rp1"]},
        })["snapshot"]
        a1 = s1["attemptId"]
        self._call("post", f"/api/attempts/{a1}/start", {"mediaReady": False})
        self._call("put", f"/api/attempts/{a1}/annotations", {
            "operations": [{"op": "add", "blockId": block["id"], "startOffset": 0, "endOffset": len(quote), "quote": quote, "note": "keep this note"}]
        })
        self._call("post", f"/api/attempts/{a1}/submit", {"section": "reading", "finalDraft": {}})

        compact = self.client.get(f"/api/attempts/{a1}/highlights/export?format=compact").get_data(as_text=True)
        detailed = self.client.get(f"/api/attempts/{a1}/highlights/export?format=detailed").get_data(as_text=True)
        self.assertIn("注释：keep this note", compact)
        self.assertIn("笔记：keep this note", detailed)
        self.assertIn("## ", detailed)

        # Attempt 2: Later Listening practice on the same paper with 0 highlights
        s2 = self._call("post", "/api/attempts", {
            "versionId": vid, "mode": "practice", "sections": ["listening"], "timed": False,
            "selection": {"partIds": ["lp1"]},
        })["snapshot"]
        a2 = s2["attemptId"]
        self._call("post", f"/api/attempts/{a2}/start", {"mediaReady": True})
        self._call("post", f"/api/attempts/{a2}/submit", {"section": "listening", "finalDraft": {}})

        conn = db.connect(self.app.config["DB_PATH"])
        try:
            with patch("exam._highlights_desktop_dir", return_value=self.root / "desktop-out"):
                (self.root / "desktop-out").mkdir(exist_ok=True)
                exported = exam.export_all_highlights_to_desktop(conn, str(self.root))
            self.assertEqual(exported["count"], 1)
            self.assertEqual(exported["files"][0]["count"], 1)
            content = Path(exported["files"][0]["path"]).read_text(encoding="utf-8")
            self.assertIn("keep this note", content)
        finally:
            conn.close()

    def test_auto_review_entry_prefers_owning_passage_and_whole_word(self):
        paper = {
            "reading": {
                "passages": [
                    {"id": "p1", "groupIds": ["g1"], "blocks": [{"id": "b1", "runs": [{"type": "text", "text": "Public service is essential."}]}]},
                    {"id": "p2", "groupIds": ["g2"], "blocks": [{"id": "b2", "runs": [{"type": "text", "text": "Glacial ice melted slowly."}]}]},
                ]
            },
            "groups": [
                {"id": "g1", "items": [{"id": "q1", "numbers": [1], "input": "text"}]},
                {"id": "g2", "items": [{"id": "q2", "numbers": [2], "input": "text"}]},
            ],
        }
        entry = exam._auto_review_entry(
            paper,
            {"id": "q2", "numbers": [2], "input": "text"},
            {"kind": "text", "accepted": ["ice"]},
            "reading",
        )
        self.assertEqual(len(entry["evidence"]), 1)
        self.assertEqual(entry["evidence"][0]["blockId"], "b2")

    def test_listening_auto_evidence_scopes_part_and_aligns_choice_and_matching(self):
        paper = {
            "listening": {
                "timeline": [
                    {"id": "seg-lp1", "kind": "audio", "assetId": "a1", "durationMs": 5000},
                    {"id": "seg-lp2", "kind": "audio", "assetId": "a2", "durationMs": 15000},
                    {"id": "seg-lp3", "kind": "audio", "assetId": "a3", "durationMs": 5000},
                ],
                "parts": [
                    {"id": "lp1", "groupIds": ["lg1"]},
                    {"id": "lp2", "groupIds": ["lg2", "lg3"]},
                    {"id": "lp3", "groupIds": ["lg4"]},
                ],
            },
            "groups": [
                {"id": "lg1", "items": [{"id": "l1", "numbers": [1], "input": "text", "prompt": ""}]},
                {
                    "id": "lg2",
                    "presentation": "plain",
                    "items": [{
                        "id": "l11",
                        "numbers": [11, 12],
                        "input": "multi",
                        "prompt": "Which TWO benefits of writing did both students find surprising?",
                        "options": [
                            {"id": "A", "text": "improved fine motor skills"},
                            {"id": "C", "text": "improved concentration"},
                            {"id": "E", "text": "improved spatial awareness"},
                        ],
                    }],
                },
                {
                    "id": "lg3",
                    "presentation": "matching",
                    "items": [
                        {
                            "id": "l15",
                            "numbers": [15],
                            "input": "single",
                            "prompt": "1874",
                            "options": [{"id": "D", "text": "disciplinary penalties"}],
                        },
                    ],
                },
                {"id": "lg4", "items": [{"id": "l35", "numbers": [35], "input": "text", "prompt": "heavy"}]},
            ],
            "keys": {
                "l1": {"kind": "text", "accepted": ["Tuesday"]},
                "l11": {"kind": "unordered", "correctOptionIds": ["C", "E"]},
                "l15": {"kind": "single", "correctOptionId": "D"},
                "l35": {"kind": "text", "accepted": ["rain"]},
            },
            "transcript": [
                {"id": "t1", "segmentId": "seg-lp1", "startMs": 0, "endMs": 2000, "runs": [{"type": "text", "text": "Tuesday is best."}]},
                {"id": "t2", "segmentId": "seg-lp2", "startMs": 0, "endMs": 3000, "runs": [{"type": "text", "text": "What's less obvious is how it helps develop their concentration."}]},
                {"id": "t3", "segmentId": "seg-lp2", "startMs": 3000, "endMs": 6000, "runs": [{"type": "text", "text": "Remember to avoid rain today."}]},
                {"id": "t4", "segmentId": "seg-lp2", "startMs": 6000, "endMs": 9000, "runs": [{"type": "text", "text": "Good spatial awareness is essential for spacing words."}]},
                {"id": "t5", "segmentId": "seg-lp2", "startMs": 9000, "endMs": 12000, "runs": [{"type": "text", "text": "In 1874 referees were allowed to send players off."}]},
                {"id": "t6", "segmentId": "seg-lp3", "startMs": 0, "endMs": 3000, "runs": [{"type": "text", "text": "Heavy rain washes away soil."}]},
            ],
        }
        auto_map = exam._listening_auto_audio_map(paper)
        self.assertEqual([ev["blockId"] for ev in auto_map["l11"]], ["t2", "t4"])
        self.assertEqual([ev["blockId"] for ev in auto_map["l15"]], ["t5"])
        self.assertEqual([ev["blockId"] for ev in auto_map["l35"]], ["t6"])

        scoped = exam._auto_review_entry(paper, paper["groups"][3]["items"][0], paper["keys"]["l35"], "listening")
        self.assertEqual(scoped["audioEvidence"][0]["segmentId"], "seg-lp3")
        self.assertEqual(scoped["audioEvidence"][0]["blockId"], "t6")

    def test_disk_review_json_hot_reloads_and_triggers_common_traps(self):
        import json
        import tempfile
        import db
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "db" / "app.sqlite3"
            db.init_db(db_path)
            conn = db.connect(db_path)
            try:
                paper = {
                    "schemaVersion": 1,
                    "paperId": "hot-test",
                    "version": "1",
                    "title": "Hot Reload Test",
                    "examType": "academic",
                    "listening": {"parts": [{"id": "lp1", "groupIds": ["lg1"]}], "timeline": [{"id": "seg-lp1", "kind": "audio", "assetId": "a1", "durationMs": 5000}]},
                    "reading": {"passages": []},
                    "writing": {"tasks": []},
                    "groups": [{"id": "lg1", "instruction": "Q1", "presentation": "completion", "blocks": [], "items": [{"id": "l32", "numbers": [32], "input": "text", "prompt": ""}]}],
                    "keys": {"l32": {"kind": "text", "accepted": ["snakes"], "caseSensitive": False, "maxScore": 1}},
                    "review": {},
                    "transcript": [{"id": "tr1", "segmentId": "seg-lp1", "startMs": 1000, "endMs": 3000, "runs": [{"type": "text", "text": "Farmers bitten by snakes."}]}],
                }
                asset_rel = "papers/hot-test/1"
                disk_dir = root / asset_rel
                disk_dir.mkdir(parents=True)
                (disk_dir / "review.json").write_text(json.dumps({
                    "items": {
                        "l32": {
                            "explanation": "【判断逻辑】复数泛指蛇类。",
                            "commonTraps": {"snack": "长短元音混淆：snakes /sneɪks/ vs snack /snæk/，且漏掉复数 -s。"},
                            "audioEvidence": [{"segmentId": "seg-lp1", "blockId": "tr1", "startMs": 1000, "endMs": 3000}],
                        }
                    },
                    "transcript": paper["transcript"],
                }), encoding="utf-8")
                vid = papers.register_paper(conn, paper, asset_rel)
                _row, loaded = papers.get_paper_version(conn, vid)
                self.assertIn("l32", loaded["review"])

                item = paper["groups"][0]["items"][0]
                key = paper["keys"]["l32"]
                wrong_msg = exam._format_review_explanation(
                    loaded["review"]["l32"], item, key,
                    {"reason": "wrong", "userAnswer": {"kind": "text", "value": "snack"}},
                )
                self.assertIn("【你的作答诊断】", wrong_msg)
                self.assertIn("/sneɪks/", wrong_msg)
                ok_msg = exam._format_review_explanation(
                    loaded["review"]["l32"], item, key,
                    {"reason": "correct", "userAnswer": {"kind": "text", "value": "snakes"}},
                )
                self.assertNotIn("【你的作答诊断】", ok_msg)
            finally:
                conn.close()

    def test_paper_validation_rejects_path_traversal_in_id_or_version(self):
        bad_paper = {
            "schemaVersion": 1,
            "paperId": "../evil",
            "version": "1",
            "title": "Bad",
            "examType": "academic",
        }
        with self.assertRaises(papers.PaperError):
            papers.validate_paper(bad_paper)

    def test_user_scope_backup_and_streaming_prepare_download(self):
        self.assertGreaterEqual(BACKUP_MAX_TOTAL_BYTES, 8 * 1024 * 1024 * 1024)
        # Put a speaking asset and recording in source
        asset_path = self.root / "speaking" / "assets" / "sample.mp3"
        asset_path.parent.mkdir(parents=True, exist_ok=True)
        asset_path.write_bytes(b"mp3-bytes")
        rec_path = self.root / "speaking" / "recordings" / "rec.webm"
        rec_path.parent.mkdir(parents=True, exist_ok=True)
        rec_path.write_bytes(b"webm-bytes")

        # Full backup uses ZIP_STORED for compressed media and ZIP_DEFLATED for DB
        full_zip = create_backup(self.root, self.app.config["DB_PATH"], scope="full")
        with zipfile.ZipFile(full_zip) as zf:
            self.assertEqual(zf.getinfo("speaking/assets/sample.mp3").compress_type, zipfile.ZIP_STORED)
            self.assertEqual(zf.getinfo("speaking/recordings/rec.webm").compress_type, zipfile.ZIP_STORED)
            self.assertEqual(zf.getinfo("app.sqlite3").compress_type, zipfile.ZIP_DEFLATED)

        # Streaming prepare + download endpoint for user-only backup
        prepared = self._call("post", "/api/backups/prepare", {"scope": "user"})
        self.assertEqual(prepared["scope"], "user")
        resp = self.client.get(prepared["downloadUrl"])
        try:
            self.assertEqual(resp.status_code, 200)
            user_zip_bytes = resp.data
        finally:
            resp.close()

        with zipfile.ZipFile(io.BytesIO(user_zip_bytes)) as zf:
            names = set(zf.namelist())
            self.assertIn("app.sqlite3", names)
            self.assertIn("speaking/recordings/rec.webm", names)
            self.assertNotIn("speaking/assets/sample.mp3", names)
            self.assertFalse(any(n.startswith("papers/") for n in names))

        # Restoring a user-scope backup into another directory preserves its local papers & speaking assets
        target = Path(".testdata") / "tests" / f"reg-restore-{uuid.uuid4().hex[:10]}"
        try:
            target_app = create_app(target, seed_demo=False)
            keep_asset = target / "speaking" / "assets" / "existing.mp3"
            keep_asset.parent.mkdir(parents=True, exist_ok=True)
            keep_asset.write_bytes(b"keep-me")
            result = restore_backup(target, target_app.config["DB_PATH"], io.BytesIO(user_zip_bytes))
            self.assertEqual(result["scope"], "user")
            self.assertTrue(keep_asset.is_file())
            self.assertEqual((target / "speaking" / "recordings" / "rec.webm").read_bytes(), b"webm-bytes")
        finally:
            shutil.rmtree(target, ignore_errors=True)

    def test_theme_and_reading_font_settings_validation_and_persistence(self):
        saved = self._call("put", "/api/settings", {"theme": "paper", "readingFont": "serif"})
        self.assertEqual(saved["theme"], "paper")
        self.assertEqual(saved["readingFont"], "serif")

        reloaded = self._call("get", "/api/settings")
        self.assertEqual(reloaded["theme"], "paper")
        self.assertEqual(reloaded["readingFont"], "serif")

        self.assertEqual(self.client.put("/api/settings", json={"theme": "neon"}).status_code, 400)
        self.assertEqual(self.client.put("/api/settings", json={"readingFont": "comic"}).status_code, 400)

    def test_papers_best_scores_history_trend_and_wrong_items_dedup(self):
        vid = self._call("get", "/api/papers")["items"][0]["versionId"]
        for _ in range(2):
            snap = self._call("post", "/api/attempts", {"versionId": vid, "mode": "full", "timed": False})["snapshot"]
            aid = snap["attemptId"]
            self._call("post", f"/api/attempts/{aid}/start", {"mediaReady": True})
            self._call("post", f"/api/attempts/{aid}/submit", {"section": "listening", "finalDraft": {}})
            self._call("post", f"/api/attempts/{aid}/submit", {"section": "reading", "finalDraft": {}})
            self._call("post", f"/api/attempts/{aid}/submit", {"section": "writing", "finalDraft": {}})

        paper_item = self._call("get", "/api/papers")["items"][0]
        self.assertEqual(paper_item["completedCount"], 2)
        self.assertIsNotNone(paper_item["bestListening"])
        self.assertIsNotNone(paper_item["bestReading"])

        hist = self._call("get", "/api/history")
        trend = hist["stats"]["trend"]
        self.assertEqual(len(trend), 2)
        self.assertLess(trend[0]["attemptId"], trend[1]["attemptId"])

        raw_wrong = self._call("get", "/api/wrong-items?limit=100")
        dedup_wrong = self._call("get", "/api/wrong-items?limit=100&dedup=1")
        self.assertEqual(raw_wrong["total"], dedup_wrong["total"] * 2)
        self.assertTrue(all(item["wrongCount"] == 2 for item in dedup_wrong["items"]))
        self.assertEqual(len(dedup_wrong["papers"]), 1)

    def test_cross_attempt_retry_by_version_and_highlights_bank_csv(self):
        vid = self._call("get", "/api/papers")["items"][0]["versionId"]
        paper = self._call("get", f"/api/papers/{vid}/public")["paper"]
        p1 = paper["reading"]["passages"][0]
        p2 = paper["reading"]["passages"][1]
        block = p1["blocks"][0]
        quote = "".join(r.get("text", "") for r in block["runs"])[:12]

        s1 = self._call("post", "/api/attempts", {
            "versionId": vid, "mode": "practice", "sections": ["reading"], "timed": False,
            "selection": {"passageIds": [p1["id"]]},
        })["snapshot"]
        a1 = s1["attemptId"]
        self._call("post", f"/api/attempts/{a1}/start", {"mediaReady": False})
        self._call("put", f"/api/attempts/{a1}/annotations", {
            "operations": [{"op": "add", "blockId": block["id"], "startOffset": 0, "endOffset": len(quote), "quote": quote, "note": "vocab note", "color": "blue"}]
        })
        self._call("post", f"/api/attempts/{a1}/submit", {"section": "reading", "finalDraft": {}})

        s2 = self._call("post", "/api/attempts", {
            "versionId": vid, "mode": "practice", "sections": ["reading"], "timed": False,
            "selection": {"passageIds": [p2["id"]]},
        })["snapshot"]
        a2 = s2["attemptId"]
        self._call("post", f"/api/attempts/{a2}/start", {"mediaReady": False})
        self._call("post", f"/api/attempts/{a2}/submit", {"section": "reading", "finalDraft": {}})

        # Combine one wrong item from passage 1 and one from passage 2 via versionId retry
        item_p1 = next(g["items"][0]["id"] for g in paper["groups"] if g["id"] in p1["groupIds"])
        item_p2 = next(g["items"][0]["id"] for g in paper["groups"] if g["id"] in p2["groupIds"])
        retry = self._call("post", "/api/retries", {"versionId": vid, "itemIds": [item_p1, item_p2], "timed": False})
        retry_snap = self._call("get", f"/api/attempts/{retry['attemptId']}")
        self.assertEqual(set(retry_snap["selection"]["itemIds"]), {item_p1, item_p2})

        # Global highlights bank & Anki CSV export
        bank = self._call("get", "/api/highlights?color=blue&onlyNotes=1")
        self.assertEqual(bank["total"], 1)
        self.assertEqual(bank["items"][0]["note"], "vocab note")

        csv_resp = self.client.get("/api/highlights/export.csv?color=blue&onlyNotes=1")
        try:
            self.assertEqual(csv_resp.status_code, 200)
            csv_body = csv_resp.data.decode("utf-8-sig")
            self.assertIn("Front,Back,Paper,Color", csv_body)
            self.assertIn("vocab note", csv_body)
        finally:
            csv_resp.close()

    def test_paper_archive_restore_and_writing_revision_crud_export(self):
        paper_item = self._call("get", "/api/papers")["items"][0]
        pid = paper_item["paperId"]
        vid = paper_item["versionId"]

        archived = self._call("post", f"/api/papers/{pid}/archive")
        self.assertTrue(archived["archived"])
        self.assertEqual(self._call("get", "/api/papers")["items"], [])
        all_items = self._call("get", "/api/papers?includeArchived=1")["items"]
        self.assertEqual(len(all_items), 1)
        self.assertTrue(all_items[0]["archived"])

        restored = self._call("post", f"/api/papers/{pid}/restore")
        self.assertFalse(restored["archived"])
        self.assertEqual(len(self._call("get", "/api/papers")["items"]), 1)

        # Running attempt blocks archiving
        pub = self._call("get", f"/api/papers/{vid}/public")["paper"]
        t1 = pub["writing"]["tasks"][0]
        snap = self._call("post", "/api/attempts", {
            "versionId": vid, "mode": "practice", "sections": ["writing"], "timed": False,
            "selection": {"taskIds": [t1["id"]]},
        })["snapshot"]
        aid = snap["attemptId"]
        self._call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        self.assertEqual(self.client.post(f"/api/papers/{pid}/archive").status_code, 409)

        # Complete writing and test revision CRUD + Markdown export
        self._call("post", f"/api/attempts/{aid}/submit", {
            "section": "writing",
            "finalDraft": {"essays": {t1["id"]: {"text": "Initial original writing draft."}}},
        })
        rev = self._call("post", f"/api/attempts/{aid}/essay-revisions", {
            "taskId": t1["id"], "text": "First revision draft.", "note": "check grammar",
        })
        updated = self._call("put", f"/api/attempts/{aid}/essay-revisions/{rev['id']}", {
            "text": "Updated polished writing revision.", "note": "improved cohesion",
        })
        self.assertEqual(updated["text"], "Updated polished writing revision.")
        self.assertEqual(updated["note"], "improved cohesion")

        md_resp = self.client.get(f"/api/attempts/{aid}/writing/export.md?taskId={t1['id']}")
        try:
            self.assertEqual(md_resp.status_code, 200)
            md_text = md_resp.data.decode("utf-8")
            self.assertIn("Initial original writing draft.", md_text)
            self.assertIn("Updated polished writing revision.", md_text)
            self.assertIn("improved cohesion", md_text)
        finally:
            md_resp.close()

        deleted = self._call("delete", f"/api/attempts/{aid}/essay-revisions/{rev['id']}")
        self.assertTrue(deleted["deleted"])
        self.assertEqual(self.client.delete(f"/api/attempts/{aid}/essay-revisions/{rev['id']}").status_code, 404)

    def test_full_mode_listening_pause_and_resume_preserves_position_and_blocks_reading_pause(self):
        vid = self._call("get", "/api/papers")["items"][0]["versionId"]
        snap = self._call("post", "/api/attempts", {"versionId": vid, "mode": "full", "timed": True})["snapshot"]
        aid = snap["attemptId"]
        self._call("post", f"/api/attempts/{aid}/start", {"mediaReady": True})

        paused = self._call("post", f"/api/attempts/{aid}/pause", {"segmentId": "seg-lp1", "positionMs": 12345})
        self.assertEqual(paused["status"], "paused")
        self.assertEqual(paused["segmentId"], "seg-lp1")
        self.assertEqual(paused["mediaPositionMs"], 12345)
        before = paused["elapsedMs"]

        conn = db.connect(self.app.config["DB_PATH"])
        try:
            old = (db.utcnow() - timedelta(seconds=25)).isoformat().replace("+00:00", "Z")
            conn.execute("UPDATE section_runs SET checkpoint_at=? WHERE attempt_id=? AND section='listening'", (old, aid))
            conn.commit()
        finally:
            conn.close()

        resumed = self._call("post", f"/api/attempts/{aid}/resume")
        self.assertEqual(resumed["status"], "running")
        self.assertFalse(resumed["interrupted"])
        self.assertEqual(resumed["mediaPositionMs"], 12345)
        self.assertLess(resumed["elapsedMs"] - before, 1500)

        # Full-mode reading remains unpausable
        self._call("post", f"/api/attempts/{aid}/submit", {"section": "listening", "finalDraft": {}})
        resp = self.client.post(f"/api/attempts/{aid}/pause")
        self.assertEqual(resp.status_code, 400)


class SpeakingRegressionTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"reg-{uuid.uuid4().hex[:10]}"
        self.app = create_app(self.root, seed_demo=False)
        self.client = self.app.test_client()
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            with db.write_tx(conn):
                conn.execute(
                    "INSERT INTO speaking_topics(id, title, source, source_id) VALUES('t1', 'Music', 'fixture', 't1')"
                )
                conn.execute(
                    "INSERT INTO speaking_questions(id, topic_id, part, prompt) VALUES('q1', 't1', 1, 'Do you like music?')"
                )
        finally:
            conn.close()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_put_question_preferences_only_returns_200_and_persists(self):
        r1 = self.client.put("/api/speaking/questions/q1", json={"starred": True})
        self.assertEqual(r1.status_code, 200, r1.get_json())
        self.assertTrue(r1.get_json()["data"]["starred"])

        r2 = self.client.put("/api/speaking/questions/q1", json={"reviewPending": True, "personalNote": "use past tense"})
        self.assertEqual(r2.status_code, 200, r2.get_json())
        self.assertTrue(r2.get_json()["data"]["reviewPending"])
        self.assertEqual(r2.get_json()["data"]["personalNote"], "use past tense")

    def test_audio_practice_submit_and_empty_draft_preserves_audio_mode(self):
        created = self.client.post("/api/speaking/sessions", json={"mode": "practice", "questionId": "q1"})
        self.assertEqual(created.status_code, 201)
        session = created.get_json()["data"]
        answer_id = session["answers"][0]["id"]

        # Upload audio
        up = self.client.post(
            f"/api/speaking/answers/{answer_id}/audio",
            data={"file": (io.BytesIO(b"fake-webm-audio"), "ans.webm", "audio/webm"), "durationMs": "3500"},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 201, up.get_json())

        # Empty draft update must NOT flip input_type back to 'text'
        draft = self.client.put(f"/api/speaking/answers/{answer_id}/draft", json={"text": ""})
        self.assertEqual(draft.status_code, 200)
        detail = self.client.get(f"/api/speaking/sessions/{session['id']}").get_json()["data"]
        self.assertEqual(detail["answers"][0]["inputType"], "audio")

        # Direct voice submission completes the practice session
        sub = self.client.post(f"/api/speaking/answers/{answer_id}/submit", json={"useAudio": True})
        self.assertEqual(sub.status_code, 200, sub.get_json())
        after = self.client.get(f"/api/speaking/sessions/{session['id']}").get_json()["data"]
        self.assertEqual(after["status"], "completed")
        self.assertIsNotNone(after["answers"][0]["submittedAt"])

    def test_mock_markdown_export_preserves_first_answer_source_and_blockquote(self):
        mock_session = {
            "id": "s1",
            "mode": "mock",
            "status": "completed",
            "plan": {"setTitle": "Set 1"},
            "answers": [
                {"id": "a1", "ordinal": 0, "questionSnapshot": {"part": 1, "prompt": "Q1"}},
                {"id": "a2", "ordinal": 1, "questionSnapshot": {"part": 1, "prompt": "Q2"}},
            ],
            "report": {
                "inputSnapshot": {
                    "reportType": "mock",
                    "answerId": "a1",
                    "answerSources": [
                        {"answerId": "a1", "answerTextSource": "transcriptRaw", "answerTextSourceLabel": "ASR原始转写"},
                        {"answerId": "a2", "answerTextSource": "transcriptCorrected", "answerTextSourceLabel": "ASR人工校对稿"},
                    ],
                },
                "report": {
                    "summary": "Good",
                    "priorities": [
                        {"answerOrdinal": 0, "issue": "tense", "quote": "I go there", "explanation": "use went", "suggestion": "I went there"}
                    ],
                },
            },
        }
        md = session_markdown(mock_session)
        self.assertIn("**反馈采用：** ASR原始转写", md)
        self.assertIn("**反馈采用：** ASR人工校对稿", md)
        self.assertIn("原文：\n> I go there", md)
        self.assertNotIn("原文：>", md)

    def test_engine_default_clock_uses_persistent_epoch_seconds(self):
        plan = {
            "p1Questions": [{"id": "q1"}],
            "p2Question": {"id": "q2"},
            "p2Followups": [],
            "p3Questions": [{"id": "q3"}],
        }
        before = time.time()
        state = engine.start_exam(plan)
        after = time.time()
        self.assertEqual(state["clockMode"], "epoch")
        self.assertGreaterEqual(state["partStartedMono"], before - 1)
        self.assertLessEqual(state["partStartedMono"], after + 1)
        rem = engine.remaining_seconds(state)
        self.assertGreaterEqual(rem, 298)
        self.assertLessEqual(rem, 300)

    def test_asr_join_segments_prevents_word_concatenation(self):
        model_dir = self.root / "model"
        model_dir.mkdir(parents=True)
        for name in ("model.bin", "config.json", "tokenizer.json"):
            (model_dir / name).write_bytes(b"x")
        audio = self.root / "a.wav"
        audio.write_bytes(b"wav")

        class FakeModel:
            def transcribe(self, _path, **kwargs):
                self.kwargs = kwargs
                segs = [
                    SimpleNamespace(start=0.0, end=1.0, text="I like apples"),
                    SimpleNamespace(start=1.0, end=2.0, text="because they are fresh."),
                ]
                return iter(segs), SimpleNamespace(language="en", language_probability=0.99, duration=2.0)

        fake = FakeModel()
        res = transcribe_local(audio, model_dir, model_loader=lambda _p: fake)
        self.assertEqual(res["rawText"], "I like apples because they are fresh.")
        self.assertIn("initial_prompt", fake.kwargs)

    def test_coach_mock_quote_accepts_smart_quote_normalization_and_rejects_fake(self):
        answers = [{
            "answerOrdinal": 0,
            "part": 1,
            "selectedAnswer": "I don't really  enjoy crowded places.",
        }]
        report = {
            "summary": "Clear.",
            "strengths": ["Direct."],
            "parts": [{"part": 1, "summary": "Good."}],
            "priorities": [{
                "answerOrdinal": 0,
                "issue": "Expand.",
                "quote": "I don\u2019t really enjoy crowded places",
                "explanation": "Add a reason.",
                "suggestion": "I don't enjoy crowded places because they are noisy.",
            }],
            "practicePlan": ["Add reasons.", "Use examples."],
            "estimatedBand": None,
            "pronunciation": None,
        }
        parsed = parse_mock_feedback_json(json.dumps(report), answers)
        self.assertEqual(len(parsed["priorities"]), 1)

        report["priorities"][0]["quote"] = "completely invented phrase"
        with self.assertRaises(FeedbackFormatError):
            parse_mock_feedback_json(json.dumps(report), answers)

    def test_restore_rejects_running_speaking_mock(self):
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            repository.create_session(conn, "mock", status="running", plan={}, state={})
        finally:
            conn.close()
        archive = create_backup(self.root, self.app.config["DB_PATH"], scope="user")
        with archive.open("rb") as fh:
            with self.assertRaises(papers.PaperError):
                restore_backup(self.root, self.app.config["DB_PATH"], fh)

    def test_speaking_session_preview_and_delete_session_and_set(self):
        created = self.client.post("/api/speaking/sessions", json={"mode": "practice", "questionId": "q1"}).get_json()["data"]
        sid = created["id"]
        aid = created["answers"][0]["id"]
        up = self.client.post(
            f"/api/speaking/answers/{aid}/audio",
            data={"file": (io.BytesIO(b"webm-data"), "clip.webm", "audio/webm"), "durationMs": "1800"},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 201)
        rec_files = list((self.root / "speaking" / "recordings").glob("*"))
        self.assertEqual(len(rec_files), 1)

        listed = self.client.get("/api/speaking/sessions").get_json()["data"]
        item = next(x for x in listed["items"] if x["id"] == sid)
        self.assertEqual(item["questionPrompt"], "Do you like music?")
        self.assertEqual(item["questionPart"], 1)
        self.assertEqual(item["topicTitle"], "Music")
        self.assertFalse(item["hasTranscript"])

        # Running mock cannot be deleted
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            mock_sess = repository.create_session(conn, "mock", status="running", plan={}, state={})
            saved_set = repository.save_mock_set(conn, "Sample Set", {
                "p1Questions": [{"id": f"p1-{i}", "part": 1} for i in range(4)],
                "p2Question": {"id": "p2-1", "part": 2, "topicId": "t1"},
                "p2Followups": [],
                "p3Questions": [{"id": f"p3-{i}", "part": 3, "topicId": "t1"} for i in range(3)],
            })
        finally:
            conn.close()

        self.assertEqual(self.client.delete(f"/api/speaking/sessions/{mock_sess['id']}").status_code, 409)

        # Practice session delete removes DB row and recording file
        deleted = self.client.delete(f"/api/speaking/sessions/{sid}")
        self.assertEqual(deleted.status_code, 200, deleted.get_json())
        self.assertEqual(self.client.get(f"/api/speaking/sessions/{sid}").status_code, 404)
        self.assertEqual(list((self.root / "speaking" / "recordings").glob("*")), [])

        # Delete mock set
        del_set = self.client.delete(f"/api/speaking/sets/{saved_set['id']}")
        self.assertEqual(del_set.status_code, 200, del_set.get_json())
        self.assertEqual(self.client.delete(f"/api/speaking/sets/{saved_set['id']}").status_code, 404)

    def test_speaking_delete_custom_question_random_and_practice_export(self):
        # Source question cannot be deleted
        self.assertEqual(self.client.delete("/api/speaking/questions/q1").status_code, 409)

        created_q = self.client.post("/api/speaking/questions", json={
            "part": 2,
            "topicId": "t1",
            "prompt": "Describe a song you often listen to.",
            "cue": ["What the song is", "Why you like it"],
        })
        self.assertEqual(created_q.status_code, 201, created_q.get_json())
        qid = created_q.get_json()["data"]["id"]

        rand_q = self.client.get("/api/speaking/questions/random?part=2")
        self.assertEqual(rand_q.status_code, 200)
        self.assertEqual(rand_q.get_json()["data"]["id"], qid)

        sess = self.client.post("/api/speaking/sessions", json={"mode": "practice", "questionId": qid}).get_json()["data"]
        sid = sess["id"]
        aid = sess["answers"][0]["id"]
        sub = self.client.post(f"/api/speaking/answers/{aid}/submit", json={"text": "My favourite song is energetic."})
        self.assertEqual(sub.status_code, 200)

        conn = db.connect(self.app.config["DB_PATH"])
        try:
            rep = repository.save_feedback_report(
                conn,
                sid,
                aid,
                {"answerId": aid, "answerTextSource": "submittedText", "answerTextSourceLabel": "提交原稿", "answerText": "My favourite song is energetic.", "question": {"part": 2, "prompt": "Describe a song you often listen to."}},
                {"summary": "Nice focus.", "strengths": ["Clear"], "priorities": [], "simpleRewrite": "I love it.", "band7Upgrade": "I find it uplifting.", "retryTask": "Add examples."},
                "codex-test",
            )
            repository.save_chat_exchange(conn, sid, aid, rep["id"], "How can I expand?", "Mention when you first heard it.")
        finally:
            conn.close()

        # Delete custom question; past session + export still keep question snapshot & chat history
        del_q = self.client.delete(f"/api/speaking/questions/{qid}")
        self.assertEqual(del_q.status_code, 200)
        self.assertEqual(self.client.get(f"/api/speaking/questions/random?part=2").status_code, 404)

        md_resp = self.client.get(f"/api/speaking/sessions/{sid}/export.md")
        try:
            self.assertEqual(md_resp.status_code, 200)
            md_text = md_resp.data.decode("utf-8")
            self.assertIn("Describe a song you often listen to.", md_text)
            self.assertIn("My favourite song is energetic.", md_text)
            self.assertIn("教练追问对话", md_text)
            self.assertIn("Mention when you first heard it.", md_text)
        finally:
            md_resp.close()
