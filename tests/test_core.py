"""Core tests for the local IELTS simulator.

Run:
    .venv\\Scripts\\python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import io
import json
import shutil
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest import TestCase

import db
from app import create_app
from scoring import normalize_text, score_item, score_section, word_count


def item(item_id="x1", kind="text", numbers=None, options=None, **extra):
    value = {"id": item_id, "numbers": numbers or [1], "prompt": "Question", "input": kind}
    if options:
        value["options"] = [{"id": key, "text": text} for key, text in options]
    value.update(extra)
    return value


class ScoringTests(TestCase):
    def test_word_count_rules(self):
        self.assertEqual(word_count(""), 0)
        self.assertEqual(word_count("one two three"), 3)
        self.assertEqual(word_count("well-known don't 2024"), 3)
        self.assertEqual(word_count("hello , world ."), 2)

    def test_text_accepts_variants_and_case(self):
        rule = {"kind": "text", "accepted": ["colour", "color"], "caseSensitive": False, "maxScore": 1}
        detail = score_item(item(), rule, {"kind": "text", "value": "COLOR"})
        self.assertEqual(detail["score"], 1)
        self.assertEqual(detail["reason"], "correct")

    def test_text_does_not_auto_correct_plural(self):
        rule = {"kind": "text", "accepted": ["student"], "caseSensitive": False, "maxScore": 1}
        self.assertEqual(score_item(item(), rule, {"kind": "text", "value": "students"})["score"], 0)

    def test_word_limit_zero(self):
        it = item(wordRule={"maxWords": 1, "numberAllowance": 0})
        rule = {"kind": "text", "accepted": ["red car"], "caseSensitive": False, "maxScore": 1}
        detail = score_item(it, rule, {"kind": "text", "value": "red car"})
        self.assertEqual(detail["score"], 0)
        self.assertEqual(detail["reason"], "word_limit")

    def test_single_and_blank(self):
        it = item(kind="single", options=[("A", "One"), ("B", "Two")])
        rule = {"kind": "single", "correctOptionId": "B", "maxScore": 1}
        self.assertEqual(score_item(it, rule, {"kind": "single", "optionId": "B"})["score"], 1)
        self.assertEqual(score_item(it, rule, {"kind": "single", "optionId": "A"})["score"], 0)
        self.assertEqual(score_item(it, rule, {"kind": "single", "optionId": None})["reason"], "blank")

    def test_unordered_partial_and_duplicate(self):
        it = item(kind="multi", numbers=[15, 16], maxSelections=2, options=[("A", "A"), ("B", "B"), ("C", "C")])
        rule = {"kind": "unordered", "correctOptionIds": ["A", "C"], "maxScore": 2}
        self.assertEqual(score_item(it, rule, {"kind": "multi", "optionIds": ["C", "A"]})["score"], 2)
        self.assertEqual(score_item(it, rule, {"kind": "multi", "optionIds": ["A", "B"]})["score"], 1)
        self.assertEqual(score_item(it, rule, {"kind": "multi", "optionIds": ["A", "A"]})["score"], 1)
        self.assertEqual(score_item(it, rule, {"kind": "multi", "optionIds": ["A", "B", "C"]})["score"], 0)

    def test_normalization(self):
        self.assertEqual(normalize_text("  New   York  "), "new york")
        self.assertEqual(normalize_text("New York", True), "New York")


class AppTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(".testdata") / "tests" / uuid.uuid4().hex[:10]
        cls.app = create_app(cls.root)
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def call(self, method, path, payload=None, status=200):
        if payload is None:
            response = getattr(self.client, method)(path)
        else:
            response = getattr(self.client, method)(path, json=payload)
        data = response.get_json()
        self.assertIn(response.status_code, (status, 201), data)
        self.assertTrue(data["ok"], data)
        return data["data"]

    def version_id(self):
        return self.call("get", "/api/papers")["items"][0]["versionId"]

    def test_health_and_public_paper(self):
        health = self.call("get", "/api/health")
        self.assertEqual(health["status"], "ok")
        public = self.call("get", f"/api/papers/{self.version_id()}/public")
        self.assertNotIn("keys", public["paper"])
        self.assertNotIn("_asset_root", public["paper"])
        self.assertNotIn("review", public["paper"])
        self.assertNotIn("transcript", public["paper"])
        self.assertEqual(len(public["paper"]["reading"]["passages"]), 3)
        self.assertEqual(public["summary"]["counts"]["listening"]["questions"], 40)

    def test_full_flow_and_report(self):
        snapshot = self.call("post", "/api/attempts", {"versionId": self.version_id(), "mode": "full", "timed": True})["snapshot"]
        aid = snapshot["attemptId"]
        self.assertEqual(snapshot["currentSection"], "listening")
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": True})
        saved = self.call("post", f"/api/attempts/{aid}/draft", {
            "answers": {
                "l1": {"kind": "text", "value": "Sarah Whitfield"},
                "l7": {"kind": "single", "optionId": "A"},
                "l15": {"kind": "multi", "optionIds": ["B", "A"]},
            }
        })
        self.assertEqual(saved["revision"], 1)
        listening = self.call("post", f"/api/attempts/{aid}/submit", {})
        self.assertEqual(listening["result"]["maxScore"], 40)
        self.assertEqual(listening["nextSection"], "reading")
        reading = self.call("post", f"/api/attempts/{aid}/submit", {"finalDraft": {"answers": {"r1": {"kind": "single", "optionId": "FALSE"}}}})
        self.assertEqual(reading["nextSection"], "writing")
        writing = self.call("post", f"/api/attempts/{aid}/submit", {"finalDraft": {"essays": {"wt1": {"text": "word " * 160}}}})
        self.assertTrue(writing["completed"])
        report = self.call("get", f"/api/attempts/{aid}/report")
        self.assertIn("listening", report["results"])
        self.assertEqual(report["results"]["writing"]["ungraded"], True)
        self.assertGreaterEqual(len(report["reviewItems"]), 79)
        history = self.call("get", "/api/history")
        self.assertGreaterEqual(history["total"], 1)

    def test_practice_passage_selection_scores_only_that_passage(self):
        snapshot = self.call("post", "/api/attempts", {
            "versionId": self.version_id(),
            "mode": "practice",
            "sections": ["reading"],
            "timed": True,
            "selection": {"passageIds": ["rp1"]},
            "durationMsOverride": 600000,
        })["snapshot"]
        self.assertEqual(len(snapshot["selection"]["itemIds"]), 13)
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        result = self.call("post", f"/api/attempts/{aid}/submit", {"finalDraft": {"answers": {"r1": {"kind": "single", "optionId": "FALSE"}}}})
        self.assertEqual(result["result"]["maxScore"], 13)
        self.assertTrue(result["completed"])

    def test_listening_part_practice_timeline(self):
        snapshot = self.call("post", "/api/attempts", {
            "versionId": self.version_id(),
            "mode": "practice",
            "sections": ["listening"],
            "timed": True,
            "selection": {"partIds": ["lp2"]},
        })["snapshot"]
        self.assertEqual([s["id"] for s in snapshot["activeTimeline"]], ["seg-lp2", "seg-check"])
        self.assertEqual(len(snapshot["selection"]["itemIds"]), 9)
        self.assertEqual(snapshot["durationMs"], 132589 + 120000)

    def test_interrupt_and_resume(self):
        snapshot = self.call("post", "/api/attempts", {"versionId": self.version_id(), "mode": "practice", "sections": ["reading"], "timed": True})["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        self.call("post", f"/api/attempts/{aid}/draft", {"answers": {"r1": {"kind": "single", "optionId": "FALSE"}}})
        self.call("post", f"/api/attempts/{aid}/interrupt", {})
        interrupted = self.call("get", f"/api/attempts/{aid}")
        self.assertEqual(interrupted["status"], "interrupted")
        resumed = self.call("post", f"/api/attempts/{aid}/resume")
        self.assertEqual(resumed["status"], "running")
        self.assertEqual(resumed["answers"]["r1"]["optionId"], "FALSE")

    def test_writing_task_scope_and_report_filter(self):
        snapshot = self.call("post", "/api/attempts", {
            "versionId": self.version_id(),
            "mode": "practice",
            "sections": ["writing"],
            "timed": True,
            "selection": {"taskIds": ["wt1"]},
        })["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        rejected = self.client.post(f"/api/attempts/{aid}/submit", json={
            "finalDraft": {"essays": {"wt2": {"text": "word " * 260}}}
        })
        self.assertEqual(rejected.status_code, 400)
        result = self.call("post", f"/api/attempts/{aid}/submit", {
            "finalDraft": {"essays": {"wt1": {"text": "word " * 160}}}
        })
        self.assertTrue(result["completed"])
        report = self.call("get", f"/api/attempts/{aid}/report")
        self.assertEqual(set(report["essays"].keys()), {"wt1"})
        self.assertEqual(report["attempt"]["selection"]["taskIds"], ["wt1"])

    def test_listening_part_report_transcript_filter(self):
        snapshot = self.call("post", "/api/attempts", {
            "versionId": self.version_id(),
            "mode": "practice",
            "sections": ["listening"],
            "timed": True,
            "selection": {"partIds": ["lp2"]},
        })["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": True})
        result = self.call("post", f"/api/attempts/{aid}/submit", {})
        self.assertTrue(result["completed"])
        self.assertEqual(result["result"]["maxScore"], 10)
        report = self.call("get", f"/api/attempts/{aid}/report")
        self.assertTrue(report["transcript"])
        self.assertEqual({block["segmentId"] for block in report["transcript"]}, {"seg-lp2"})

    def test_history_unfinished_clock_fields(self):
        snapshot = self.call("post", "/api/attempts", {
            "versionId": self.version_id(),
            "mode": "practice",
            "sections": ["reading"],
            "timed": True,
            "selection": {"passageIds": ["rp1"]},
        })["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        history = self.call("get", "/api/history?limit=100")
        item = next(row for row in history["items"] if row["attemptId"] == aid)
        self.assertGreater(item["remainingMs"], 0)
        self.assertTrue(item["lastSavedAt"])

    def test_practice_selection_validation(self):
        for payload, section in (
            ({"passageIds": ["missing"]}, "reading"),
            ({"partIds": ["missing"]}, "listening"),
            ({"taskIds": ["missing"]}, "writing"),
            ({"itemIds": ["l1"]}, "reading"),
        ):
            response = self.client.post("/api/attempts", json={
                "versionId": self.version_id(),
                "mode": "practice",
                "sections": [section],
                "selection": payload,
            })
            self.assertEqual(response.status_code, 400, response.get_json())

    def test_duplicate_submit_is_idempotent(self):
        snapshot = self.call("post", "/api/attempts", {"versionId": self.version_id(), "mode": "full", "timed": True})["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": True})
        first = self.call("post", f"/api/attempts/{aid}/submit", {"section": "listening", "finalDraft": {}})
        self.assertEqual(first["nextSection"], "reading")
        duplicate = self.call("post", f"/api/attempts/{aid}/submit", {"section": "listening", "finalDraft": {}})
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(duplicate["nextSection"], "reading")
        self.assertEqual(duplicate["result"]["maxScore"], 40)
        self.assertEqual(self.call("get", f"/api/attempts/{aid}")["currentSection"], "reading")

    def test_retry_item_scope_and_timeline(self):
        snapshot = self.call("post", "/api/attempts", {"versionId": self.version_id(), "mode": "full", "timed": True})["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": True})
        self.call("post", f"/api/attempts/{aid}/submit", {"section": "listening", "finalDraft": {}})
        retry = self.call("post", "/api/retries", {"attemptId": aid, "itemIds": ["l20"], "timed": True})
        new_id = retry["attemptId"]
        retry_snapshot = self.call("get", f"/api/attempts/{new_id}")
        self.assertEqual(retry_snapshot["selection"]["itemIds"], ["l20"])
        self.assertEqual(retry_snapshot["selection"]["partIds"], ["lp3"])
        self.assertEqual([s["id"] for s in retry_snapshot["activeTimeline"]], ["seg-lp3", "seg-check"])
        self.call("post", f"/api/attempts/{new_id}/start", {"mediaReady": True})
        result = self.call("post", f"/api/attempts/{new_id}/submit", {
            "section": "listening", "finalDraft": {"answers": {"l20": {"kind": "single", "optionId": "C"}}}
        })
        self.assertEqual(result["result"]["maxScore"], 1)

    def test_pause_does_not_advance_clock(self):
        snapshot = self.call("post", "/api/attempts", {
            "versionId": self.version_id(), "mode": "practice", "sections": ["reading"], "timed": True,
            "selection": {"passageIds": ["rp1"]},
        })["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        before = self.call("get", f"/api/attempts/{aid}")["elapsedMs"]
        self.call("post", f"/api/attempts/{aid}/pause")
        conn = db.connect(self.app.config["DB_PATH"])
        try:
            old = (db.utcnow() - timedelta(seconds=25)).isoformat().replace("+00:00", "Z")
            conn.execute("UPDATE section_runs SET checkpoint_at=? WHERE attempt_id=? AND section='reading'", (old, aid))
            conn.commit()
        finally:
            conn.close()
        resumed = self.call("post", f"/api/attempts/{aid}/resume")
        self.assertEqual(resumed["status"], "running")
        self.assertFalse(resumed["interrupted"])
        self.assertLess(resumed["elapsedMs"] - before, 1500)

    def test_corrupt_backup_is_rejected(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("backup.json", json.dumps({"marker": "IELTSLocalBackup"}))
            zf.writestr("app.sqlite3", b"not a sqlite database")
        buf.seek(0)
        response = self.client.post(
            "/api/restore",
            data={"file": (buf, "bad.zip")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400, response.get_json())
        self.assertEqual(self.client.get("/api/health").status_code, 200)

    def test_api_type_errors_are_400(self):
        self.assertEqual(self.client.get("/api/history?limit=abc").status_code, 400)
        self.assertEqual(self.client.get("/api/wrong-items?offset=x").status_code, 400)
        self.assertEqual(self.client.post("/api/attempts", json={"versionId": "abc", "mode": "full"}).status_code, 400)
        self.assertEqual(self.client.post("/api/attempts", json={
            "versionId": self.version_id(), "mode": "practice", "sections": ["reading"], "selection": ["x"],
        }).status_code, 400)

    def test_delete_completed_attempt(self):
        snapshot = self.call("post", "/api/attempts", {
            "versionId": self.version_id(), "mode": "practice", "sections": ["reading"], "timed": True,
            "selection": {"passageIds": ["rp1"]},
        })["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        self.call("post", f"/api/attempts/{aid}/submit", {"section": "reading", "finalDraft": {}})
        self.assertEqual(self.client.get(f"/api/attempts/{aid}/report").status_code, 200)
        response = self.client.delete(f"/api/attempts/{aid}")
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(self.client.get(f"/api/attempts/{aid}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/attempts/{aid}/report").status_code, 404)

    def test_delete_running_attempt_is_rejected(self):
        snapshot = self.call("post", "/api/attempts", {
            "versionId": self.version_id(), "mode": "practice", "sections": ["reading"], "timed": True,
            "selection": {"passageIds": ["rp1"]},
        })["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        response = self.client.delete(f"/api/attempts/{aid}")
        self.assertEqual(response.status_code, 409, response.get_json())
        self.assertEqual(self.client.get(f"/api/attempts/{aid}").status_code, 200)

    def test_annotations(self):
        snapshot = self.call("post", "/api/attempts", {
            "versionId": self.version_id(), "mode": "practice", "sections": ["reading"], "timed": True,
            "selection": {"passageIds": ["rp1"]},
        })["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        added = self.call("put", f"/api/attempts/{aid}/annotations", {
            "operations": [{"op": "add", "blockId": "r1a", "startOffset": 243, "endOffset": 252, "quote": "no pedals", "note": "n"}]
        })
        self.assertEqual(len(added["items"]), 1)
        annotation_id = added["items"][0]["id"]
        updated = self.call("put", f"/api/attempts/{aid}/annotations", {
            "operations": [{"op": "update", "id": annotation_id, "note": "changed", "color": "blue"}]
        })
        self.assertEqual(updated["items"][0]["note"], "changed")
        deleted = self.call("put", f"/api/attempts/{aid}/annotations", {
            "operations": [{"op": "delete", "id": annotation_id}]
        })
        self.assertEqual(deleted["items"], [])

    def test_export_highlights(self):
        paper = self.call("get", "/api/papers/1/public")["paper"]
        block = paper["reading"]["passages"][0]["blocks"][0]
        text = "".join(run.get("text", "") for run in block["runs"])
        quote = text[:20]
        snapshot = self.call("post", "/api/attempts", {
            "versionId": self.version_id(), "mode": "practice", "sections": ["reading"], "timed": True,
            "selection": {"passageIds": ["rp1"]},
        })["snapshot"]
        aid = snapshot["attemptId"]
        self.call("post", f"/api/attempts/{aid}/start", {"mediaReady": False})
        self.call("put", f"/api/attempts/{aid}/annotations", {
            "operations": [{"op": "add", "blockId": block["id"], "startOffset": 0, "endOffset": len(quote), "quote": quote, "note": "export note"}]
        })
        self.call("post", f"/api/attempts/{aid}/submit", {"section": "reading", "finalDraft": {}})
        report = self.call("get", f"/api/attempts/{aid}/report")
        self.assertEqual(report["highlightCount"], 1)
        response = self.client.get(f"/api/attempts/{aid}/highlights/export")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("# 高亮汇总", body)
        self.assertIn("1. **", body)
        self.assertIn("export note", body)

    def test_backup_and_restore(self):
        root = Path(".testdata") / "tests" / ("backup-" + uuid.uuid4().hex[:8])
        app = create_app(root)
        client = app.test_client()

        def local_call(method, path, payload=None):
            response = getattr(client, method)(path, json=payload)
            data = response.get_json()
            self.assertEqual(response.status_code, 200, data)
            return data["data"]

        local_call("put", "/api/settings", {"fontSize": 19, "volume": 0.5})
        backup = client.post("/api/backups")
        try:
            self.assertEqual(backup.status_code, 200)
            backup_bytes = backup.data
        finally:
            backup.close()
        self.assertTrue(backup_bytes.startswith(b"PK"))
        local_call("put", "/api/settings", {"fontSize": 14, "volume": 0.2})
        response = client.post(
            "/api/restore",
            data={"file": (io.BytesIO(backup_bytes), "backup.zip")},
            content_type="multipart/form-data",
        )
        data = response.get_json()
        self.assertEqual(response.status_code, 200, data)
        self.assertTrue(data["ok"])
        settings = local_call("get", "/api/settings")
        self.assertEqual(settings["fontSize"], 19)
        self.assertEqual(settings["volume"], 0.5)
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    import unittest

    unittest.main()
