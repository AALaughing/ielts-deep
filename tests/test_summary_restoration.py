"""Regression coverage for restored summary questions and disk corrections."""
import copy
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import papers
from scoring import score_section
from tools import convert_aitingxie as converter


class SummaryRestorationTests(TestCase):
    def test_converter_keeps_summary_matching_context_and_single_answer_kind(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            public = root / "public"
            (public / "external/aitingxie").mkdir(parents=True)
            options = [{"id": "A", "text": "first"}, {"id": "B", "text": "second"}]
            question = lambda n, answer: {
                "id": n, "part": 1, "section": 1, "type": "summary_matching",
                "options": options, "answer": {"raw": answer},
            }
            fixtures = {
                "listening": {"questions": [question(1, "A")], "sections": [], "nativeGroups": [
                    {"question_ids": [1], "part": 1, "type": "summary_matching",
                     "context": "Listen $900$ carefully.", "instructions": "Choose A or B."}
                ]},
                "reading": {"questions": [question(10, "A"), question(11, "B")],
                            "parts": [{"id": 1, "paragraphs": [{"text": "A source passage."}]}],
                            "nativeGroups": [
                    {"question_ids": [10, 11], "part": 1, "type": "summary_matching",
                     "context": "A $944$ comes first.\nThen $945$.", "instructions": "Choose A or B."}
                ]},
                "writing": {"tasks": []},
            }
            records = []
            for module, payload in fixtures.items():
                name = module + ".json"
                (public / name).write_text(json.dumps(payload), encoding="utf-8")
                records.append({"id": module + ":1304", "title": "剑雅13 Test 4",
                                "module": module, "path": "/" + name})
            (public / "external/aitingxie/catalog.json").write_text(
                json.dumps({"records": records}), encoding="utf-8")
            with patch.object(converter, "require_counts"), patch.object(converter, "verify_scoring"), patch.object(
                converter, "build_listening_review_items", return_value={}
            ):
                converter.convert_test(root, root / "out", 13, 4, verbose=False)
            output = root / "out/cambridge-academic-13-4-aitingxie-2026-11-04"
            paper = papers.load_paper_dir(output)
            for group, expected in zip(paper["groups"], [["l1"], ["r10", "r11"]]):
                self.assertEqual(group["presentation"], "matching")
                gaps = [r["itemId"] for b in group["blocks"] for r in b["runs"]
                        if r["type"] == "gap"]
                self.assertEqual(gaps, expected)
                self.assertTrue(all(i["input"] == "single" for i in group["items"]))
            self.assertEqual(paper["keys"]["r11"]["correctOptionId"], "B")
            scored = score_section(paper, "reading", {
                "r10": {"kind": "single", "optionId": "A"},
                "r11": {"kind": "single", "optionId": "B"},
            })
            self.assertEqual(scored["rawScore"], 2)

    def test_content_reload_preserves_keys_and_rejects_identity_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            disk = root / "papers/example/1"
            disk.mkdir(parents=True)
            content = {
                "listening": {"parts": [], "timeline": []},
                "reading": {"passages": [{"id": "rp1", "groupIds": ["rg1"],
                    "blocks": [{"id": "rp1-b0", "type": "paragraph",
                                "runs": [{"type": "text", "text": "Published in 1755."}]}]}]},
                "writing": {"tasks": []},
                "groups": [{"id": "rg1", "instruction": "Original instruction",
                    "presentation": "matching", "blocks": [],
                    "items": [{"id": "r1", "numbers": [1], "input": "single", "prompt": "",
                               "options": [{"id": "A", "text": "one"}]}]}],
            }
            paper = {"schemaVersion": 1, "paperId": "example", "version": "1",
                     "title": "Example", "examType": "academic", "assets": [],
                     **content, "keys": {"r1": {"kind": "single", "correctOptionId": "A",
                                               "maxScore": 1}}, "review": {}, "transcript": []}
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            self.addCleanup(conn.close)
            conn.executescript(
                "CREATE TABLE papers(id TEXT PRIMARY KEY,title TEXT);"
                "CREATE TABLE paper_versions(id INTEGER,paper_id TEXT,manifest_json TEXT,asset_root TEXT);")
            snapshot = json.dumps(paper)
            conn.execute("INSERT INTO papers VALUES(?,?)", ("example", "Example"))
            conn.execute("INSERT INTO paper_versions VALUES(?,?,?,?)",
                         (1, "example", snapshot, "papers/example/1"))
            review = {"items": {"r1": {"explanation": "Curated explanation"}}}
            (disk / "review.json").write_text(json.dumps(review), encoding="utf-8")
            corrected = copy.deepcopy(content)
            corrected["groups"][0]["instruction"] = "Corrected instruction"
            corrected["groups"][0]["blocks"] = [{"id": "summary", "type": "paragraph",
                "runs": [{"type": "text", "text": "Choose "}, {"type": "gap", "itemId": "r1"}]}]
            path = disk / "content.json"
            path.write_text(json.dumps(corrected), encoding="utf-8")
            _, loaded = papers.get_paper_version(conn, 1, root)
            self.assertEqual(loaded["groups"][0]["instruction"], "Corrected instruction")
            self.assertEqual(loaded["keys"], paper["keys"])
            self.assertEqual(loaded["review"]["r1"]["explanation"], "Curated explanation")
            self.assertEqual(conn.execute("SELECT manifest_json FROM paper_versions").fetchone()[0], snapshot)
            corrected["groups"][0]["items"][0]["numbers"] = [2]
            path.write_text(json.dumps(corrected), encoding="utf-8")
            _, loaded = papers.get_paper_version(conn, 1, root)
            self.assertEqual(loaded["groups"][0]["instruction"], "Original instruction")
            self.assertEqual(loaded["review"]["r1"]["explanation"], "Curated explanation")
            path.write_text("{incomplete", encoding="utf-8")
            _, loaded = papers.get_paper_version(conn, 1, root)
            self.assertEqual(loaded["groups"][0]["items"][0]["numbers"], [1])
            self.assertIn("r1", loaded["review"])

    def test_unordered_single_pair_scoring_and_hot_keys_override(self):
        import exam
        import scoring

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            disk = root / "papers" / "pair-demo" / "1"
            disk.mkdir(parents=True)
            opts = [{"id": oid, "text": txt} for oid, txt in [("A", "shifts"), ("B", "ice cores"), ("C", "tree rings")]]
            paper = {
                "schemaVersion": 1,
                "paperId": "pair-demo",
                "version": "1",
                "title": "Pair Demo",
                "examType": "academic",
                "assets": [],
                "listening": {"parts": [], "timeline": []},
                "reading": {
                    "passages": [
                        {"id": "rp1", "title": "P1", "blocks": [{"id": "b1", "type": "paragraph", "runs": [{"type": "text", "text": "tree rings and ice cores"}]}], "groupIds": ["g1"]}
                    ]
                },
                "writing": {"tasks": []},
                "groups": [
                    {
                        "id": "g1",
                        "presentation": "matching",
                        "instruction": "Complete",
                        "items": [
                            {"id": "r18", "numbers": [18], "input": "single", "options": opts},
                            {"id": "r19", "numbers": [19], "input": "single", "options": opts},
                        ],
                    }
                ],
                "keys": {
                    "r18": {"kind": "single", "correctOptionId": "B", "maxScore": 1},
                    "r19": {"kind": "single", "correctOptionId": "B", "maxScore": 1},
                },
                "review": {},
                "transcript": [],
            }
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            self.addCleanup(conn.close)
            conn.executescript(
                "CREATE TABLE papers(id TEXT PRIMARY KEY,title TEXT);"
                "CREATE TABLE paper_versions(id INTEGER,paper_id TEXT,manifest_json TEXT,asset_root TEXT);"
            )
            conn.execute("INSERT INTO papers VALUES(?,?)", ("pair-demo", "Pair Demo"))
            conn.execute("INSERT INTO paper_versions VALUES(?,?,?,?)", (1, "pair-demo", json.dumps(paper), "papers/pair-demo/1"))
            (disk / "review.json").write_text(json.dumps({"items": {"r18": {"explanation": "Exp 18", "commonTraps": {}}, "r19": {"explanation": "Exp 19", "commonTraps": {}}}}), encoding="utf-8")
            (disk / "keys.json").write_text(json.dumps({
                "r18": {"kind": "single", "correctOptionId": "B", "unorderedGroupId": "rg-pair", "allowedOptionIds": ["B", "C"], "maxScore": 1},
                "r19": {"kind": "single", "correctOptionId": "C", "unorderedGroupId": "rg-pair", "allowedOptionIds": ["B", "C"], "maxScore": 1},
            }), encoding="utf-8")

            _, loaded = papers.get_paper_version(conn, 1, root)
            self.assertEqual(loaded["keys"]["r19"]["correctOptionId"], "C")

            swapped = scoring.score_section(loaded, "reading", {"r18": {"kind": "single", "optionId": "C"}, "r19": {"kind": "single", "optionId": "B"}})
            self.assertEqual(swapped["rawScore"], 2)
            self.assertEqual([d["reason"] for d in swapped["items"]], ["correct", "correct"])

            repeated = scoring.score_section(loaded, "reading", {"r18": {"kind": "single", "optionId": "B"}, "r19": {"kind": "single", "optionId": "B"}})
            self.assertEqual(repeated["rawScore"], 1)
            self.assertEqual([d["reason"] for d in repeated["items"]], ["correct", "wrong"])

            diag = exam._format_review_explanation(loaded["review"]["r19"], loaded["groups"][0]["items"][1], loaded["keys"]["r19"], repeated["items"][1])
            self.assertIn("重复选择陷阱", diag)

            corr = exam._correct_answer(loaded["groups"][0]["items"][0], loaded["keys"]["r18"])
            self.assertTrue(corr["paired"])
            self.assertIn("顺序可互换", corr["text"])

    def test_review_positions_reading_pacing_and_synonym_bank(self):
        import app as app_mod
        import db as db_mod
        import exam

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paper_dir = root / "papers" / "pacing-demo" / "1"
            paper_dir.mkdir(parents=True)
            paper = {
                "schemaVersion": 1,
                "paperId": "pacing-demo",
                "version": "1",
                "title": "Pacing & Synonym Demo",
                "examType": "academic",
                "assets": [],
                "listening": {
                    "parts": [{"id": "lp1", "title": "Part 1", "groupIds": ["lg1"]}],
                    "timeline": [],
                },
                "reading": {
                    "durationMs": 3600000,
                    "passages": [
                        {
                            "id": "rp1",
                            "title": "Passage One",
                            "blocks": [{"id": "p1b1", "type": "paragraph", "runs": [{"type": "text", "text": "Alpha text."}]}],
                            "groupIds": ["rg1"],
                        },
                        {
                            "id": "rp2",
                            "title": "Passage Two",
                            "blocks": [{"id": "p2b1", "type": "paragraph", "runs": [{"type": "text", "text": "Beta text."}]}],
                            "groupIds": ["rg2"],
                        },
                        {
                            "id": "rp3",
                            "title": "Passage Three",
                            "blocks": [{"id": "p3b1", "type": "paragraph", "runs": [{"type": "text", "text": "Gamma text."}]}],
                            "groupIds": ["rg3"],
                        },
                    ],
                },
                "writing": {"tasks": []},
                "groups": [
                    {
                        "id": "lg1",
                        "presentation": "gap",
                        "instruction": "Listen",
                        "items": [{"id": "l1", "numbers": [1], "input": "text", "prompt": "city name"}],
                    },
                    {
                        "id": "rg1",
                        "presentation": "gap",
                        "instruction": "P1",
                        "items": [
                            {"id": "r1", "numbers": [1], "input": "text", "prompt": "rapid growth"},
                            {"id": "r2", "numbers": [2], "input": "text", "prompt": "urban area"},
                        ],
                    },
                    {
                        "id": "rg2",
                        "presentation": "gap",
                        "instruction": "P2",
                        "items": [{"id": "r3", "numbers": [3], "input": "text", "prompt": "ancient tool"}],
                    },
                    {
                        "id": "rg3",
                        "presentation": "gap",
                        "instruction": "P3",
                        "items": [{"id": "r4", "numbers": [4], "input": "text", "prompt": "climate shift"}],
                    },
                ],
                "keys": {
                    "l1": {"kind": "text", "accepted": ["Bristol"], "maxScore": 1},
                    "r1": {"kind": "text", "accepted": ["boom"], "maxScore": 1},
                    "r2": {"kind": "text", "accepted": ["city"], "maxScore": 1},
                    "r3": {"kind": "text", "accepted": ["hammer"], "maxScore": 1},
                    "r4": {"kind": "text", "accepted": ["warming"], "maxScore": 1},
                },
                "review": {
                    "items": {
                        "l1": {
                            "explanation": "【考点定位】Part 1。\n【同义替换】city name → town called; hometown ⇄ birthplace\n【答案解析】Bristol。",
                        },
                        "r1": {
                            "explanation": "【考点定位】第一段。\n【同义替换】rapid growth ⇄ unprecedented boom\n与原文矛盾无箭头描述。",
                        },
                        "r4": {
                            "explanation": "【同义替换】climate shift ⇄ global warming；severe impact ⇄ major effect。",
                        },
                    }
                },
                "review_map_placeholder": {},
                "transcript": [],
            }
            paper["review"] = paper.pop("review")["items"]
            (paper_dir / "review.json").write_text(
                json.dumps({"items": paper["review"], "transcript": []}, ensure_ascii=False),
                encoding="utf-8",
            )

            flask_app = app_mod.create_app(data_dir=root, seed_demo=False)
            conn = db_mod.connect(flask_app.config["DB_PATH"])
            try:
                version_id = papers.register_paper(conn, paper, "papers/pacing-demo/1")
            finally:
                conn.close()

            client = flask_app.test_client()

            # 1. Start practice reading attempt & send per-passage timings
            created = client.post(
                "/api/attempts",
                json={"versionId": version_id, "mode": "practice", "sections": ["reading"], "timed": True},
            ).get_json()["data"]
            attempt_id = created["attemptId"]
            client.post(f"/api/attempts/{attempt_id}/start", json={"mediaReady": True})
            client.post(
                f"/api/attempts/{attempt_id}/heartbeat",
                json={"section": "reading", "partTimings": {"0": 900.0, "1": 1200.0}},
            )
            # Smaller value should not overwrite larger tracked value (monotonic MAX)
            client.post(
                f"/api/attempts/{attempt_id}/heartbeat",
                json={"section": "reading", "partTimings": {"0": 500.0}},
            )
            submit_res = client.post(
                f"/api/attempts/{attempt_id}/submit",
                json={
                    "section": "reading",
                    "partTimings": {"2": 1500.0},
                    "finalDraft": {
                        "answers": {
                            "r1": {"kind": "text", "value": "boom"},
                            "r2": {"kind": "text", "value": "wrong"},
                            "r3": {"kind": "text", "value": "hammer"},
                            "r4": {"kind": "text", "value": "wrong"},
                        }
                    },
                },
            )
            self.assertEqual(submit_res.status_code, 200)

            rep = client.get(f"/api/attempts/{attempt_id}/report").get_json()["data"]
            pacing = rep["readingPacing"]
            self.assertIsNotNone(pacing)
            self.assertAlmostEqual(pacing["totalTrackedSeconds"], 3600.0)
            p_rows = pacing["passages"]
            self.assertEqual([p["status"] for p in p_rows], ["fast", "on_target", "slow"])
            self.assertEqual(p_rows[0]["elapsedSeconds"], 900.0)
            self.assertEqual(p_rows[0]["correctCount"], 1)
            self.assertEqual(p_rows[0]["maxScore"], 2)

            # 2. Persistent DB review position save / fetch / latest / report / clear
            put_resp = client.put(
                f"/api/attempts/{attempt_id}/review-position",
                json={
                    "section": "reading",
                    "partIndex": 1,
                    "anchorType": "question",
                    "anchorId": "r3",
                    "qNum": 3,
                    "label": "Passage 2 · Q3",
                    "scrollY": 320,
                },
            )
            self.assertEqual(put_resp.status_code, 200)
            latest = client.get("/api/review-positions/latest").get_json()["data"]["position"]
            self.assertEqual(latest["attemptId"], attempt_id)
            self.assertEqual(latest["partIndex"], 1)
            self.assertEqual(latest["qNum"], 3)
            rep2 = client.get(f"/api/attempts/{attempt_id}/report").get_json()["data"]
            self.assertEqual(rep2["reviewPositions"]["reading"]["scrollY"], 320.0)

            client.delete(f"/api/attempts/{attempt_id}/review-position?section=reading")
            self.assertIsNone(client.get("/api/review-positions/latest").get_json()["data"]["position"])

            # 2b. Old highlight colors collapse into the three study meanings
            ann_resp = client.put(
                f"/api/attempts/{attempt_id}/annotations",
                json={
                    "operations": [
                        {"op": "add", "blockId": "p1b1", "startOffset": 0, "endOffset": 5, "note": "orange note", "color": "orange"},
                        {"op": "add", "blockId": "p2b1", "startOffset": 0, "endOffset": 4, "note": "pink note", "color": "pink"},
                        {"op": "add", "blockId": "p3b1", "startOffset": 0, "endOffset": 5, "note": "cyan note", "color": "cyan"},
                        {"op": "add", "blockId": "p3b1", "startOffset": 0, "endOffset": 5, "note": "red note", "color": "red"},
                    ]
                },
            )
            self.assertEqual(ann_resp.status_code, 200)
            saved = {item["note"]: item["color"] for item in ann_resp.get_json()["data"]["items"]}
            self.assertEqual(saved["orange note"], "yellow")
            self.assertEqual(saved["pink note"], "pink")
            self.assertEqual(saved["cyan note"], "blue")
            self.assertEqual(saved["red note"], "yellow")
            pink_only = client.get("/api/highlights?color=pink").get_json()["data"]
            self.assertEqual(pink_only["total"], 1)
            self.assertEqual(pink_only["items"][0]["color"], "pink")
            self.assertEqual(pink_only["items"][0]["note"], "pink note")
            yellow_only = client.get("/api/highlights?color=yellow").get_json()["data"]
            self.assertGreaterEqual(yellow_only["total"], 2)
            self.assertTrue(all(item["color"] == "yellow" for item in yellow_only["items"]))

            # 2c. Desktop highlight export includes Cambridge/paper name + section label and never writes fallback user-data dir
            self.assertEqual(exam._paper_filename_label("Cambridge IELTS 20 Test 4", 2), "剑20 Test4")
            desktop_dir = root / "desktop-mock" / "雅思错题"
            desktop_dir.mkdir(parents=True)
            with patch("exam._highlights_desktop_dir", return_value=desktop_dir):
                exp_read = client.post(f"/api/attempts/{attempt_id}/highlights/export-to-desktop", json={}).get_json()["data"]
                self.assertEqual(exp_read["filename"], "Pacing & Synonym Demo-阅读.md")
                self.assertTrue((desktop_dir / "Pacing & Synonym Demo-阅读.md").is_file())

                # Also create & submit a listening attempt with a highlight on the same paper
                l_created = client.post(
                    "/api/attempts",
                    json={"versionId": version_id, "mode": "practice", "sections": ["listening"], "timed": False},
                ).get_json()["data"]
                l_aid = l_created["attemptId"]
                client.post(f"/api/attempts/{l_aid}/start", json={"mediaReady": True})
                client.post(f"/api/attempts/{l_aid}/submit", json={"section": "listening", "finalDraft": {"answers": {"l1": {"kind": "text", "value": "Bristol"}}}})
                client.put(
                    f"/api/attempts/{l_aid}/annotations",
                    json={"operations": [{"op": "add", "blockId": "question:l1", "startOffset": 0, "endOffset": 4, "note": "listen note", "color": "blue"}]},
                )
                exp_all = client.post("/api/highlights/export-all", json={}).get_json()["data"]
                exported_names = sorted(f["filename"] for f in exp_all["files"])
                self.assertEqual(exported_names, ["Pacing & Synonym Demo-听力.md", "Pacing & Synonym Demo-阅读.md"])
                self.assertFalse((root / "雅思错题").exists())

            with patch("exam._highlights_desktop_dir", side_effect=OSError("disk full")):
                fail_resp = client.post(f"/api/attempts/{attempt_id}/highlights/export-to-desktop", json={})
                self.assertEqual(fail_resp.status_code, 500)
                self.assertFalse((root / "雅思错题").exists())

            # 3. Synonym paraphrase flashcard extraction, wrong filter, search, and CSV export
            self.assertEqual(
                exam._extract_synonym_pairs("【同义替换】a → b；c ⇄ d。\n无箭头句子"),
                [("a", "b"), ("c", "d")],
            )
            syn_all = client.get("/api/synonyms").get_json()["data"]
            self.assertEqual(syn_all["total"], 5)
            self.assertEqual(syn_all["stats"]["listeningTotal"], 2)
            self.assertEqual(syn_all["stats"]["readingTotal"], 3)

            syn_wrong = client.get("/api/synonyms?onlyWrong=1").get_json()["data"]
            # Only r4 was answered wrong among items that have synonym cards
            self.assertEqual(syn_wrong["total"], 2)
            self.assertTrue(all(card["itemId"] == "r4" for card in syn_wrong["items"]))

            syn_search = client.get("/api/synonyms?search=birthplace").get_json()["data"]
            self.assertEqual(syn_search["total"], 1)
            self.assertEqual(syn_search["items"][0]["questionTerm"], "hometown")

            csv_resp = client.get("/api/synonyms/export.csv?section=reading")
            self.assertEqual(csv_resp.status_code, 200)
            csv_text = csv_resp.get_data(as_text=True)
            self.assertIn("unprecedented boom", csv_text)
            self.assertNotIn("town called", csv_text)
