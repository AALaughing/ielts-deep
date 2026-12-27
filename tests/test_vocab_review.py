"""Tests for 《雅思词汇真经》 reading vocabulary matching, card lookup, and review-only API gating."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app import create_app
from modules.vocab.matcher import ZHENJING_PATH, get_matcher


class VocabReviewTest(unittest.TestCase):
    def test_zhenjing_dataset_complete_and_normalized(self):
        self.assertTrue(ZHENJING_PATH.is_file())
        data = json.loads(ZHENJING_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data["totalEntries"], 3673)
        self.assertEqual(data["uniqueHeadwords"], 3631)
        by_key = {e["key"]: e for e in data["entries"]}
        self.assertIn("atmosphere", by_key)
        self.assertIn("carbon dioxide", by_key)
        self.assertIn("shade-tolerant", by_key)
        self.assertIn("incidentally", by_key)
        # Ensure Kangxi radicals were normalized to standard Chinese chars
        self.assertIn("大气层", by_key["atmosphere"]["meaning"])

    def test_matcher_forms_and_false_positive_guards(self):
        m = get_matcher()
        text = (
            "Carbon dioxide emissions and coastal erosion have severely eroded fragile habitats. "
            "Scientists emphasize that deterioration is unprecedented, while resting near virtual corners "
            "or reading information about phenomena."
        )
        hits = m.match_text(text)
        by_surface = {h["surfaceKey"]: h for h in hits}

        # Multi-word phrase
        self.assertIn("carbon dioxide", by_surface)
        self.assertEqual(by_surface["carbon dioxide"]["formType"], "exact")

        # Inflections & irregulars
        self.assertEqual(by_surface["emissions"]["lemmaKey"], "emission")
        self.assertEqual(by_surface["emissions"]["formType"], "inflection")
        self.assertEqual(by_surface["eroded"]["lemmaKey"], "erode")
        self.assertEqual(by_surface["eroded"]["formType"], "inflection")
        self.assertEqual(by_surface["phenomena"]["lemmaKey"], "phenomenon")
        self.assertEqual(by_surface["phenomena"]["formType"], "inflection")

        # UK/US spelling
        self.assertEqual(by_surface["emphasize"]["lemmaKey"], "emphasise")
        self.assertEqual(by_surface["emphasize"]["formType"], "spelling")

        # Derivations
        self.assertEqual(by_surface["coastal"]["lemmaKey"], "coast")
        self.assertEqual(by_surface["coastal"]["formType"], "derivation")
        self.assertEqual(by_surface["erosion"]["lemmaKey"], "erode")
        self.assertEqual(by_surface["erosion"]["formType"], "derivation")
        self.assertEqual(by_surface["deterioration"]["lemmaKey"], "deteriorate")
        self.assertEqual(by_surface["deterioration"]["formType"], "derivation")
        self.assertEqual(by_surface["unprecedented"]["lemmaKey"], "precedent")
        self.assertEqual(by_surface["unprecedented"]["formType"], "derivation")

        # Anti-false-positive checks
        self.assertNotIn("resting", by_surface)
        self.assertNotIn("virtual", by_surface)
        self.assertNotIn("corners", by_surface)
        self.assertNotIn("information", by_surface)

    def test_review_only_gating_card_lookup_and_mastered_toggle(self):
        with tempfile.TemporaryDirectory() as td:
            app = create_app(data_dir=Path(td), seed_demo=True)
            client = app.test_client()

            papers_resp = client.get("/api/papers").get_json()
            self.assertTrue(papers_resp["ok"])
            vid = papers_resp["data"]["items"][0]["versionId"]

            # Create a reading practice attempt (status=pending)
            created = client.post(
                "/api/attempts",
                json={"versionId": vid, "mode": "practice", "sections": ["reading"], "timed": False},
            ).get_json()
            self.assertTrue(created["ok"])
            aid = created["data"]["attemptId"]

            # Pending attempt MUST be blocked from review-vocab (403)
            blocked_pending = client.get(f"/api/attempts/{aid}/review-vocab")
            self.assertEqual(blocked_pending.status_code, 403)

            # Start attempt (status=running) -> STILL blocked (403)
            client.post(f"/api/attempts/{aid}/start", json={"mediaReady": True})
            blocked_running = client.get(f"/api/attempts/{aid}/review-vocab")
            self.assertEqual(blocked_running.status_code, 403)

            # Submit reading section -> attempt completed -> review-vocab unlocked (200)
            submitted = client.post(f"/api/attempts/{aid}/submit", json={"section": "reading"}).get_json()
            self.assertTrue(submitted["ok"])

            rv = client.get(f"/api/attempts/{aid}/review-vocab")
            self.assertEqual(rv.status_code, 200)
            rv_data = rv.get_json()["data"]
            self.assertGreater(rv_data["summary"]["totalHits"], 10)
            self.assertGreater(len(rv_data["hitsByBlock"]), 0)

            # Card lookup (using prebuilt local cache, offline=1)
            card_resp = client.get("/api/vocab/card?surface=eroded&offline=1").get_json()
            self.assertTrue(card_resp["ok"])
            detail = card_resp["data"]
            self.assertEqual(detail["lemma"], "erode")
            self.assertTrue(detail["isVariant"])
            self.assertIn(76, detail["zhenjingIds"])
            self.assertTrue(detail["card"]["concise"])
            self.assertIsNotNone(detail["card"]["aiDefinition"])
            self.assertFalse(detail["mastered"])

            # Toggle mastered on and off
            m1 = client.put("/api/vocab/mastered", json={"lemmaKey": "erode", "mastered": True}).get_json()
            self.assertTrue(m1["ok"])
            self.assertTrue(m1["data"]["mastered"])

            rv2 = client.get(f"/api/attempts/{aid}/review-vocab").get_json()["data"]
            self.assertIn("erode", rv2["mastered"])

            m2 = client.put("/api/vocab/mastered", json={"lemmaKey": "erode", "mastered": False}).get_json()
            self.assertTrue(m2["ok"])
            self.assertFalse(m2["data"]["mastered"])


if __name__ == "__main__":
    unittest.main()
