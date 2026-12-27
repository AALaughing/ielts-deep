"""Tests for A04 separated full vs partial score statistics."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import app as app_mod
import db
import exam
import papers
from modules.history.statistics import build_score_summary


class ScoreStatisticsTests(unittest.TestCase):
    def test_pure_build_score_summary_separates_full_partial_and_zero(self):
        # Empty input
        empty = build_score_summary([])
        self.assertEqual(empty["reading"]["full"]["attempts"], 0)
        self.assertIsNone(empty["reading"]["full"]["avgRaw"])
        self.assertIsNone(empty["reading"]["partial"]["accuracyPct"])
        self.assertIsNone(empty["reading"]["all"]["accuracyPct"])

        # Prompt benchmark example: 12/13, 13/13, 34/40
        sample = build_score_summary(
            [
                {"section": "reading", "raw_score": 12, "max_score": 13, "finished_at": "2026-01-01T10:00:00Z", "attempt_id": 1},
                {"section": "reading", "raw_score": 13, "max_score": 13, "finished_at": "2026-01-02T10:00:00Z", "attempt_id": 2},
                {"section": "reading", "raw_score": 34, "max_score": 40, "finished_at": "2026-01-03T10:00:00Z", "attempt_id": 3},
            ]
        )
        r = sample["reading"]
        self.assertEqual(r["full"]["attempts"], 1)
        self.assertEqual(r["full"]["avgRaw"], 34.0)
        self.assertEqual(r["full"]["maxScore"], 40)
        self.assertEqual(r["full"]["bestRaw"], 34)
        self.assertEqual(r["full"]["recent5Avg"], 34.0)
        self.assertEqual(r["partial"], {"attempts": 2, "earned": 25, "possible": 26, "accuracyPct": 96.2})
        self.assertEqual(r["all"], {"attempts": 3, "earned": 59, "possible": 66, "accuracyPct": 89.4})

        # Partial-only + zero score + ungraded writing ignored + 6 full attempts for recent5Avg
        rows = [
            {"section": "listening", "raw_score": 5, "max_score": 10, "finished_at": "2026-01-01T00:00:00Z", "attempt_id": 1},
            {"section": "reading", "raw_score": 0, "max_score": 40, "finished_at": "2026-01-01T00:00:00Z", "attempt_id": 2},
            {"section": "reading", "raw_score": 20, "max_score": 40, "finished_at": "2026-01-02T00:00:00Z", "attempt_id": 3},
            {"section": "reading", "raw_score": 30, "max_score": 40, "finished_at": "2026-01-03T00:00:00Z", "attempt_id": 4},
            {"section": "reading", "raw_score": 32, "max_score": 40, "finished_at": "2026-01-04T00:00:00Z", "attempt_id": 5},
            {"section": "reading", "raw_score": 36, "max_score": 40, "finished_at": "2026-01-05T00:00:00Z", "attempt_id": 6},
            {"section": "reading", "raw_score": 40, "max_score": 40, "finished_at": "2026-01-05T00:00:00Z", "attempt_id": 7},
            {"section": "reading", "raw_score": 10, "max_score": 40, "finished_at": "2026-01-06T00:00:00Z", "attempt_id": 8, "ungraded": True},
            {"section": "writing", "raw_score": 0, "max_score": 0, "finished_at": "2026-01-06T00:00:00Z", "attempt_id": 9, "ungraded": True},
        ]
        multi = build_score_summary(rows)
        self.assertEqual(multi["listening"]["full"]["attempts"], 0)
        self.assertIsNone(multi["listening"]["full"]["avgRaw"])
        self.assertEqual(multi["listening"]["partial"]["accuracyPct"], 50.0)
        self.assertEqual(multi["reading"]["full"]["attempts"], 6)
        self.assertEqual(multi["reading"]["full"]["avgRaw"], round((0 + 20 + 30 + 32 + 36 + 40) / 6, 1))
        # Latest 5 full (tie-broken by attempt_id desc): 40, 36, 32, 30, 20 -> avg 31.6 (excludes oldest 0)
        self.assertEqual(multi["reading"]["full"]["recent5Avg"], 31.6)
        self.assertEqual(multi["reading"]["full"]["bestRaw"], 40)

    def test_api_history_global_summary_ignores_pagination(self):
        with tempfile.TemporaryDirectory() as td:
            flask_app = app_mod.create_app(data_dir=td, seed_demo=True)
            client = flask_app.test_client()
            vid = client.get("/api/papers").get_json()["data"]["items"][0]["versionId"]

            # Create 1 partial reading practice + 1 full listening+reading run directly scored
            a1 = client.post(
                "/api/attempts",
                json={"versionId": vid, "mode": "practice", "sections": ["reading"], "selection": {"passageIds": ["rp1"]}},
            ).get_json()["data"]["attemptId"]
            client.post(f"/api/attempts/{a1}/start", json={"mediaReady": True})
            client.post(f"/api/attempts/{a1}/submit", json={"finalDraft": {}})

            a2 = client.post("/api/attempts", json={"versionId": vid, "mode": "full", "timed": True}).get_json()["data"]["attemptId"]
            client.post(f"/api/attempts/{a2}/start", json={"mediaReady": True})
            for _ in range(3):
                client.post(f"/api/attempts/{a2}/submit", json={"finalDraft": {}})

            h_all = client.get("/api/history?limit=40&offset=0").get_json()["data"]
            h_paged = client.get("/api/history?limit=1&offset=1").get_json()["data"]
            self.assertEqual(h_all["stats"]["scoreSummary"], h_paged["stats"]["scoreSummary"])
            rd = h_all["stats"]["scoreSummary"]["reading"]
            self.assertEqual(rd["full"]["attempts"], 1)
            self.assertEqual(rd["partial"]["attempts"], 1)
            self.assertEqual(rd["all"]["attempts"], 2)

    def test_full_section_requires_covering_all_40_section_items_not_just_max_score_40(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            flask_app = app_mod.create_app(data_dir=root, seed_demo=False)

            # Build a 41-question reading paper (41 points total)
            disk_41 = root / "papers" / "read-41" / "1"
            disk_41.mkdir(parents=True, exist_ok=True)
            items_41 = [
                {
                    "id": f"r{i}",
                    "numbers": [i],
                    "input": "single",
                    "prompt": f"Q{i}",
                    "options": [{"id": "A", "text": "Opt A"}],
                }
                for i in range(1, 42)
            ]
            keys_41 = {f"r{i}": {"kind": "single", "correctOptionId": "A", "maxScore": 1} for i in range(1, 42)}
            paper_41 = {
                "schemaVersion": 1,
                "paperId": "read-41",
                "version": "1",
                "title": "Reading 41Q Paper",
                "examType": "academic",
                "assets": [],
                "listening": {"parts": [], "timeline": []},
                "reading": {
                    "durationMs": 3600000,
                    "passages": [
                        {
                            "id": "rp1",
                            "title": "Passage 1",
                            "groupIds": ["rg1"],
                            "blocks": [{"id": "b1", "type": "paragraph", "text": "Body."}],
                        }
                    ],
                },
                "writing": {"durationMs": 3600000, "tasks": []},
                "groups": [{"id": "rg1", "presentation": "plain", "instruction": "Pick A.", "items": items_41}],
                "keys": keys_41,
                "review": {},
                "transcript": [],
            }
            (disk_41 / "manifest.json").write_text(json.dumps(paper_41), encoding="utf-8")
            (disk_41 / "content.json").write_text(
                json.dumps({"listening": paper_41["listening"], "reading": paper_41["reading"], "writing": paper_41["writing"], "groups": paper_41["groups"]}),
                encoding="utf-8",
            )
            (disk_41 / "keys.json").write_text(json.dumps(keys_41), encoding="utf-8")
            (disk_41 / "review.json").write_text(json.dumps({"items": {}}), encoding="utf-8")

            # Build a standard 40-question reading paper
            disk_40 = root / "papers" / "read-40" / "1"
            disk_40.mkdir(parents=True, exist_ok=True)
            paper_40 = json.loads(json.dumps(paper_41))
            paper_40["paperId"] = "read-40"
            paper_40["title"] = "Reading 40Q Paper"
            paper_40["groups"][0]["items"] = items_41[:40]
            paper_40["keys"] = {f"r{i}": keys_41[f"r{i}"] for i in range(1, 41)}
            (disk_40 / "manifest.json").write_text(json.dumps(paper_40), encoding="utf-8")
            (disk_40 / "content.json").write_text(
                json.dumps({"listening": paper_40["listening"], "reading": paper_40["reading"], "writing": paper_40["writing"], "groups": paper_40["groups"]}),
                encoding="utf-8",
            )
            (disk_40 / "keys.json").write_text(json.dumps(paper_40["keys"]), encoding="utf-8")
            (disk_40 / "review.json").write_text(json.dumps({"items": {}}), encoding="utf-8")

            conn = db.connect(flask_app.config["DB_PATH"])
            try:
                vid_41 = papers.register_paper(conn, paper_41, "papers/read-41/1")
                vid_40 = papers.register_paper(conn, paper_40, "papers/read-40/1")
            finally:
                conn.close()

            client = flask_app.test_client()

            # 1. Select 40 of 41 items in read-41 -> maxScore == 40, YET must count as partial!
            a_40_of_41 = client.post(
                "/api/attempts",
                json={
                    "versionId": vid_41,
                    "mode": "practice",
                    "sections": ["reading"],
                    "selection": {"itemIds": [f"r{i}" for i in range(1, 41)]},
                },
            ).get_json()["data"]["attemptId"]
            client.post(f"/api/attempts/{a_40_of_41}/start", json={"mediaReady": True})
            client.post(
                f"/api/attempts/{a_40_of_41}/submit",
                json={"finalDraft": {"answers": {"r1": {"kind": "single", "optionId": "A"}}}},
            )

            stats1 = client.get("/api/history").get_json()["data"]["stats"]["scoreSummary"]["reading"]
            self.assertEqual(stats1["full"]["attempts"], 0)
            self.assertEqual(stats1["partial"]["attempts"], 1)
            self.assertEqual(stats1["partial"]["possible"], 40)

            # 2. Complete all 41 items in read-41 -> maxScore == 41 -> also partial
            a_all_41 = client.post(
                "/api/attempts",
                json={"versionId": vid_41, "mode": "practice", "sections": ["reading"]},
            ).get_json()["data"]["attemptId"]
            client.post(f"/api/attempts/{a_all_41}/start", json={"mediaReady": True})
            client.post(f"/api/attempts/{a_all_41}/submit", json={"finalDraft": {}})

            stats2 = client.get("/api/history").get_json()["data"]["stats"]["scoreSummary"]["reading"]
            self.assertEqual(stats2["full"]["attempts"], 0)
            self.assertEqual(stats2["partial"]["attempts"], 2)

            # 3. Complete standard 40-question read-40 with 0 score -> full.attempts == 1 and avgRaw == 0.0
            a_std_zero = client.post(
                "/api/attempts",
                json={"versionId": vid_40, "mode": "practice", "sections": ["reading"]},
            ).get_json()["data"]["attemptId"]
            client.post(f"/api/attempts/{a_std_zero}/start", json={"mediaReady": True})
            client.post(f"/api/attempts/{a_std_zero}/submit", json={"finalDraft": {}})

            # Mutate live disk read-40 after submission -> historical snapshot keeps full.attempts == 1
            extra_content = json.loads((disk_40 / "content.json").read_text(encoding="utf-8"))
            extra_content["groups"][0]["items"].append(items_41[40])
            (disk_40 / "content.json").write_text(json.dumps(extra_content), encoding="utf-8")
            extra_keys = json.loads((disk_40 / "keys.json").read_text(encoding="utf-8"))
            extra_keys["r41"] = keys_41["r41"]
            (disk_40 / "keys.json").write_text(json.dumps(extra_keys), encoding="utf-8")

            stats3 = client.get("/api/history").get_json()["data"]["stats"]["scoreSummary"]["reading"]
            self.assertEqual(stats3["full"]["attempts"], 1)
            self.assertEqual(stats3["full"]["avgRaw"], 0.0)
            self.assertEqual(stats3["partial"]["attempts"], 2)


if __name__ == "__main__":
    unittest.main()
