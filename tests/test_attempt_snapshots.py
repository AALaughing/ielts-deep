"""Tests for A05 attempt paper snapshots and historical scoring traceability."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app as app_mod
import backup
import db
import exam
import papers


def _make_disk_paper(disk_dir: Path) -> dict:
    disk_dir.mkdir(parents=True, exist_ok=True)
    paper = {
        "schemaVersion": 1,
        "paperId": "snap-paper",
        "version": "1",
        "title": "Snapshot Test Paper",
        "examType": "academic",
        "assets": [],
        "listening": {"parts": [], "timeline": []},
        "reading": {
            "durationMs": 3600000,
            "passages": [
                {
                    "id": "rp1",
                    "title": "Passage 1",
                    "groupIds": ["rg1", "rg2"],
                    "blocks": [{"id": "b1", "type": "paragraph", "text": "Evidence paragraph."}],
                }
            ],
        },
        "writing": {"durationMs": 3600000, "tasks": []},
        "groups": [
            {
                "id": "rg1",
                "presentation": "plain",
                "instruction": "Choose the correct letter.",
                "items": [
                    {
                        "id": "r1",
                        "numbers": [1],
                        "input": "single",
                        "prompt": "Original Prompt Q1",
                        "options": [{"id": "A", "text": "Opt A"}, {"id": "B", "text": "Opt B"}],
                    },
                    {
                        "id": "r2",
                        "numbers": [2],
                        "input": "single",
                        "prompt": "Unchanged Key Prompt Q2",
                        "options": [{"id": "A", "text": "Opt A"}, {"id": "B", "text": "Opt B"}],
                    },
                ],
            },
            {
                "id": "rg2",
                "presentation": "plain",
                "instruction": "Choose TWO letters.",
                "items": [
                    {
                        "id": "r3",
                        "numbers": [3],
                        "input": "single",
                        "prompt": "Pair 1",
                        "options": [{"id": "A", "text": "Alpha"}, {"id": "B", "text": "Beta"}, {"id": "C", "text": "Gamma"}],
                    },
                    {
                        "id": "r4",
                        "numbers": [4],
                        "input": "single",
                        "prompt": "Pair 2",
                        "options": [{"id": "A", "text": "Alpha"}, {"id": "B", "text": "Beta"}, {"id": "C", "text": "Gamma"}],
                    },
                ],
            },
        ],
        "keys": {
            "r1": {"kind": "single", "correctOptionId": "A", "maxScore": 1},
            "r2": {"kind": "single", "correctOptionId": "B", "maxScore": 1},
            "r3": {"kind": "single", "correctOptionId": "B", "unorderedGroupId": "pair-x", "allowedOptionIds": ["B", "C"], "maxScore": 1},
            "r4": {"kind": "single", "correctOptionId": "C", "unorderedGroupId": "pair-x", "allowedOptionIds": ["B", "C"], "maxScore": 1},
        },
        "review": {
            "r1": {"explanation": "Original r1 exp", "commonTraps": {}},
            "r2": {"explanation": "Original r2 exp", "commonTraps": {}},
        },
        "transcript": [],
    }
    (disk_dir / "manifest.json").write_text(json.dumps(paper, ensure_ascii=False), encoding="utf-8")
    (disk_dir / "review.json").write_text(json.dumps({"items": paper["review"]}, ensure_ascii=False), encoding="utf-8")
    (disk_dir / "keys.json").write_text(json.dumps(paper["keys"], ensure_ascii=False), encoding="utf-8")
    (disk_dir / "content.json").write_text(
        json.dumps(
            {
                "listening": paper["listening"],
                "reading": paper["reading"],
                "writing": paper["writing"],
                "groups": paper["groups"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return paper


class AttemptSnapshotTests(unittest.TestCase):
    def test_snapshot_isolation_across_hot_edits_retries_deletes_and_backups(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "data"
            flask_app = app_mod.create_app(data_dir=root, seed_demo=False)
            disk_dir = root / "papers" / "snap-paper" / "1"
            base_paper = _make_disk_paper(disk_dir)
            papers.validate_paper(base_paper)

            conn = db.connect(flask_app.config["DB_PATH"])
            try:
                vid = papers.register_paper(conn, base_paper, "papers/snap-paper/1")
            finally:
                conn.close()

            client = flask_app.test_client()

            # Start Attempt 1 while r1 key == "A" (answers A -> correct), and Attempt 1w (answers B -> wrong)
            a1 = client.post(
                "/api/attempts",
                json={"versionId": vid, "mode": "practice", "sections": ["reading"], "timed": True},
            ).get_json()["data"]["attemptId"]
            a1w = client.post(
                "/api/attempts",
                json={"versionId": vid, "mode": "practice", "sections": ["reading"], "timed": True},
            ).get_json()["data"]["attemptId"]
            start1 = client.post(f"/api/attempts/{a1}/start", json={"mediaReady": True}).get_json()
            self.assertTrue(start1["ok"])
            start_str = json.dumps(start1, ensure_ascii=False)
            for forbidden in ('"keys"', '"review"', '"transcript"', '"_has_snapshot"', '"_asset_root"'):
                self.assertNotIn(forbidden, start_str)
            client.post(f"/api/attempts/{a1w}/start", json={"mediaReady": True})
            client.post(
                f"/api/attempts/{a1w}/draft",
                json={"answers": {"r1": {"kind": "single", "optionId": "B"}}},
            )
            client.post(f"/api/attempts/{a1w}/submit", json={"finalDraft": {}})

            # Hot-modify keys.json: r1 changes A -> B while r2 stays B
            new_keys = json.loads((disk_dir / "keys.json").read_text(encoding="utf-8"))
            new_keys["r1"]["correctOptionId"] = "B"
            (disk_dir / "keys.json").write_text(json.dumps(new_keys), encoding="utf-8")

            # Verify live hot-reload sees B
            conn = db.connect(flask_app.config["DB_PATH"])
            try:
                _, hot = papers.get_paper_version(conn, vid)
                self.assertEqual(hot["keys"]["r1"]["correctOptionId"], "B")
            finally:
                conn.close()

            # Attempt 1 answers r1=A (frozen correct), r2=A (wrong to test wrong_items), r3=C & r4=B (swapped unordered pair OK)
            client.post(
                f"/api/attempts/{a1}/draft",
                json={
                    "answers": {
                        "r1": {"kind": "single", "optionId": "A"},
                        "r2": {"kind": "single", "optionId": "A"},
                        "r3": {"kind": "single", "optionId": "C"},
                        "r4": {"kind": "single", "optionId": "B"},
                    }
                },
            )
            sub1 = client.post(f"/api/attempts/{a1}/submit", json={"finalDraft": {}}).get_json()
            self.assertEqual(sub1["data"]["result"]["rawScore"], 3)

            # Now mutate content.json prompt for r1 AND review.json explanations for BOTH r1 and r2
            new_content = json.loads((disk_dir / "content.json").read_text(encoding="utf-8"))
            new_content["groups"][0]["items"][0]["prompt"] = "MUTATED Prompt Q1"
            (disk_dir / "content.json").write_text(json.dumps(new_content), encoding="utf-8")
            (disk_dir / "review.json").write_text(
                json.dumps(
                    {
                        "items": {
                            "r1": {"explanation": "New r1 exp for B", "commonTraps": {}},
                            "r2": {"explanation": "Updated r2 compatible exp", "commonTraps": {}},
                        }
                    }
                ),
                encoding="utf-8",
            )

            # Report for Attempt 1 MUST show original Q1 prompt, correct A, original r1 explanation,
            # AND compatible updated r2 explanation!
            rep1 = client.get(f"/api/attempts/{a1}/report").get_json()["data"]
            self.assertTrue(rep1["snapshotMeta"]["hasSnapshot"])
            self.assertIsNone(rep1["snapshotMeta"]["notice"])
            self.assertEqual(rep1["reviewItems"]["r1"]["prompt"], "Original Prompt Q1")
            self.assertEqual(rep1["reviewItems"]["r1"]["correctAnswer"]["optionId"], "A")
            self.assertEqual(rep1["reviewItems"]["r1"]["correctAnswer"]["text"], "Opt A")
            self.assertEqual(rep1["reviewItems"]["r1"]["reason"], "correct")
            self.assertIn("Original r1 exp", rep1["reviewItems"]["r1"]["explanation"])
            self.assertIn("Updated r2 compatible exp", rep1["reviewItems"]["r2"]["explanation"])

            # Attempt 2 starts under updated keys (r1==B, prompt=="MUTATED Prompt Q1"), answers r1=A (now wrong) and r3=B, r4=B (repeated!)
            a2 = client.post(
                "/api/attempts",
                json={"versionId": vid, "mode": "practice", "sections": ["reading"], "timed": True},
            ).get_json()["data"]["attemptId"]
            client.post(f"/api/attempts/{a2}/start", json={"mediaReady": True})
            client.post(
                f"/api/attempts/{a2}/draft",
                json={
                    "answers": {
                        "r1": {"kind": "single", "optionId": "A"},
                        "r2": {"kind": "single", "optionId": "B"},
                        "r3": {"kind": "single", "optionId": "B"},
                        "r4": {"kind": "single", "optionId": "B"},
                    }
                },
            )
            sub2 = client.post(f"/api/attempts/{a2}/submit", json={"finalDraft": {}}).get_json()
            self.assertEqual(sub2["data"]["result"]["rawScore"], 2)  # r2 + first B in pair

            # Both Attempt 1w (frozen key A) and Attempt 2 (frozen key B) share the same versionId,
            # yet wrong_items shows each attempt's own frozen prompt and correctAnswer!
            wi_all = client.get("/api/wrong-items").get_json()["data"]["items"]
            r1_a1w = [x for x in wi_all if x["attemptId"] == a1w and x["itemId"] == "r1"][0]
            r1_a2 = [x for x in wi_all if x["attemptId"] == a2 and x["itemId"] == "r1"][0]
            self.assertEqual(r1_a1w["prompt"], "Original Prompt Q1")
            self.assertEqual(r1_a1w["correctAnswer"]["optionId"], "A")
            self.assertEqual(r1_a1w["correctAnswer"]["text"], "Opt A")
            self.assertEqual(r1_a2["prompt"], "MUTATED Prompt Q1")
            self.assertEqual(r1_a2["correctAnswer"]["optionId"], "B")
            self.assertEqual(r1_a2["correctAnswer"]["text"], "Opt B")
            wi_dedup = client.get("/api/wrong-items?dedup=1").get_json()["data"]["items"]
            r1_dedup = [x for x in wi_dedup if x["itemId"] == "r1"]
            self.assertEqual(len(r1_dedup), 2)

            # Retry from Attempt 1 on r1 -> creates Attempt 3 with CURRENT live key B, leaving Attempt 1 snapshot A untouched
            retry_res = client.post("/api/retries", json={"attemptId": a1, "itemIds": ["r1"]}).get_json()
            a3 = retry_res["data"]["attemptId"]
            client.post(f"/api/attempts/{a3}/start", json={"mediaReady": True})
            client.post(f"/api/attempts/{a3}/draft", json={"answers": {"r1": {"kind": "single", "optionId": "B"}}})
            sub3 = client.post(f"/api/attempts/{a3}/submit", json={"finalDraft": {}}).get_json()
            self.assertEqual(sub3["data"]["result"]["rawScore"], 1)
            rep1_again = client.get(f"/api/attempts/{a1}/report").get_json()["data"]
            self.assertEqual(rep1_again["reviewItems"]["r1"]["correctAnswer"]["optionId"], "A")
            self.assertEqual(rep1_again["reviewItems"]["r1"]["correctAnswer"]["text"], "Opt A")

            # Legacy attempt without snapshot row shows notice & does NOT fabricate snapshot on GET
            conn = db.connect(flask_app.config["DB_PATH"])
            try:
                with db.write_tx(conn):
                    conn.execute("DELETE FROM attempt_paper_snapshots WHERE attempt_id=?", (a3,))
                legacy_rep = client.get(f"/api/attempts/{a3}/report").get_json()["data"]
                self.assertFalse(legacy_rep["snapshotMeta"]["hasSnapshot"])
                self.assertIn("仅供参考", legacy_rep["snapshotMeta"]["notice"])
                self.assertIsNone(
                    conn.execute("SELECT attempt_id FROM attempt_paper_snapshots WHERE attempt_id=?", (a3,)).fetchone()
                )
            finally:
                conn.close()

            # Backup & restore preserves attempt_paper_snapshots; deleting Attempt 1 cascades/removes snapshot row
            zip_path = backup.create_backup(root, flask_app.config["DB_PATH"], scope="full")
            target_dir = Path(td) / "restored"
            app2 = app_mod.create_app(data_dir=target_dir, seed_demo=False)
            with zip_path.open("rb") as fh:
                backup.restore_backup(target_dir, app2.config["DB_PATH"], fh)
            conn2 = db.connect(app2.config["DB_PATH"])
            try:
                self.assertEqual(conn2.execute("SELECT COUNT(*) FROM attempt_paper_snapshots WHERE attempt_id=?", (a1,)).fetchone()[0], 1)
            finally:
                conn2.close()

            del_res = client.delete(f"/api/attempts/{a1}").get_json()
            self.assertTrue(del_res["ok"])
            conn = db.connect(flask_app.config["DB_PATH"])
            try:
                self.assertIsNone(
                    conn.execute("SELECT attempt_id FROM attempt_paper_snapshots WHERE attempt_id=?", (a1,)).fetchone()
                )
            finally:
                conn.close()

    def test_wrong_items_dedup_distinguishes_historical_surface_changes_and_loads_live_once(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "data"
            flask_app = app_mod.create_app(data_dir=root, seed_demo=False)
            disk_dir = root / "papers" / "snap-paper" / "1"
            base_paper = _make_disk_paper(disk_dir)
            papers.validate_paper(base_paper)

            conn = db.connect(flask_app.config["DB_PATH"])
            try:
                vid = papers.register_paper(conn, base_paper, "papers/snap-paper/1")
            finally:
                conn.close()

            client = flask_app.test_client()

            def run_wrong_r1(option_id="B"):
                aid = client.post(
                    "/api/attempts",
                    json={"versionId": vid, "mode": "practice", "sections": ["reading"], "timed": False, "selection": {"itemIds": ["r1"]}},
                ).get_json()["data"]["attemptId"]
                client.post(f"/api/attempts/{aid}/start", json={"mediaReady": True})
                client.post(f"/api/attempts/{aid}/submit", json={"finalDraft": {"answers": {"r1": {"kind": "single", "optionId": option_id}}}})
                return aid

            def update_disk(*, prompt=None, options=None, key=None, review_exp=None):
                content = json.loads((disk_dir / "content.json").read_text(encoding="utf-8"))
                item0 = content["groups"][0]["items"][0]
                if prompt is not None:
                    item0["prompt"] = prompt
                if options is not None:
                    item0["options"] = options
                (disk_dir / "content.json").write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
                if key is not None:
                    keys = json.loads((disk_dir / "keys.json").read_text(encoding="utf-8"))
                    keys["r1"] = key
                    (disk_dir / "keys.json").write_text(json.dumps(keys, ensure_ascii=False), encoding="utf-8")
                if review_exp is not None:
                    rev = json.loads((disk_dir / "review.json").read_text(encoding="utf-8"))
                    rev["items"]["r1"]["explanation"] = review_exp
                    (disk_dir / "review.json").write_text(json.dumps(rev, ensure_ascii=False), encoding="utf-8")

            # 1 & 2: identical prompt/options/key, then ONLY review explanation changes -> still 1 merged entry (wrongCount=2) using new explanation
            run_wrong_r1("B")
            update_disk(review_exp="Updated compatible exp v2")
            run_wrong_r1("B")

            # 3: prompt changes while key stays A -> 2 entries vs previous (now total 2 distinct r1 entries)
            update_disk(prompt="Changed Prompt v2")
            run_wrong_r1("B")

            # 4: option text changes via live content.json hot-reload while prompt & key stay same -> +1 distinct entry (total 3)
            update_disk(options=[{"id": "A", "text": "Opt A v2"}, {"id": "B", "text": "Opt B v2"}])
            run_wrong_r1("B")

            # 5: key changes (A -> B), answer A wrong -> +1 distinct entry (total 4)
            update_disk(key={"kind": "single", "correctOptionId": "B", "maxScore": 1})
            run_wrong_r1("A")

            # Also verify option ordering sensitivity directly on item_dedup_signature
            from modules.exam.snapshots import item_dedup_signature
            self.assertNotEqual(
                item_dedup_signature({"prompt": "P", "options": [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}]}, {"kind": "single", "correctOptionId": "A"}),
                item_dedup_signature({"prompt": "P", "options": [{"id": "B", "text": "2"}, {"id": "A", "text": "1"}]}, {"kind": "single", "correctOptionId": "A"}),
            )

            # Verify dedup=0 keeps all 5 attempts, dedup=1 merges only the first 2 -> 4 entries
            res_raw = client.get("/api/wrong-items?dedup=0").get_json()["data"]
            self.assertEqual(res_raw["total"], 5)

            res_dedup = client.get("/api/wrong-items?dedup=1&limit=20&offset=0").get_json()["data"]
            self.assertEqual(res_dedup["total"], 4)
            by_prompt = {}
            for entry in res_dedup["items"]:
                by_prompt.setdefault(entry["prompt"], []).append(entry)
            self.assertEqual(len(by_prompt["Original Prompt Q1"]), 1)
            self.assertEqual(by_prompt["Original Prompt Q1"][0]["wrongCount"], 2)
            self.assertIn("Updated compatible exp v2", by_prompt["Original Prompt Q1"][0]["explanation"])
            self.assertEqual(len(by_prompt["Changed Prompt v2"]), 3)  # options v1 + options v2(key A) + options v2(key B)

            # Pagination limit=1 across all 4 deduped items drops nothing and preserves total=4
            paged_collected = []
            for off in range(4):
                page = client.get(f"/api/wrong-items?dedup=1&limit=1&offset={off}").get_json()["data"]
                self.assertEqual(page["total"], 4)
                paged_collected.extend(page["items"])
            self.assertEqual(len(paged_collected), 4)

            # R08b: live get_paper_version called at most ONCE per version_id during wrong_items()
            conn = db.connect(flask_app.config["DB_PATH"])
            try:
                call_count = 0
                real_get_pv = exam.get_paper_version

                def counting_get_pv(c, vid_arg):
                    nonlocal call_count
                    call_count += 1
                    return real_get_pv(c, vid_arg)

                with patch.object(exam, "get_paper_version", side_effect=counting_get_pv):
                    direct = exam.wrong_items(conn, limit=60, dedup=True)
                self.assertEqual(call_count, 1)
                self.assertEqual(direct["total"], 4)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
