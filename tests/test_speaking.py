"""Isolated SQLite tests for the Speaking schema and repository."""
from __future__ import annotations

import json
import shutil
import random
import uuid
import zipfile
from pathlib import Path
from unittest import TestCase

import db
from speaking.importer import convert_records, import_to_data_dir
from speaking.media import resolve_data_asset
from speaking import repository
from speaking.question_pack import import_question_pack
from speaking.settings import get_settings, update_settings
from backup import BACKUP_MARKER, create_backup, restore_backup


class SpeakingRepositoryTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"f03-{uuid.uuid4().hex[:10]}"
        self.db_path = self.root / "db" / "app.sqlite3"
        db.init_db(self.db_path)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_session_and_answer_survive_database_reopen(self):
        conn = db.connect(self.db_path)
        legacy_tables_before = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'speaking_%'"
            )
        }
        conn.execute(
            "INSERT INTO papers (id, title, exam_type) VALUES (?, ?, ?)",
            ("legacy-sentinel", "Existing paper", "academic"),
        )
        session = repository.create_session(
            conn, "practice", plan={"questionId": "sample"}
        )
        answer = repository.create_answer(
            conn,
            session["id"],
            ordinal=0,
            question_snapshot={"part": 1, "prompt": "Do you like music?"},
            input_type="text",
        )
        session_id, answer_id = session["id"], answer["id"]
        conn.close()

        db.init_db(self.db_path)
        reopened = db.connect(self.db_path)
        try:
            legacy_tables_after = {
                row[0]
                for row in reopened.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'speaking_%'"
                )
            }
            self.assertEqual(legacy_tables_after, legacy_tables_before)
            self.assertEqual(
                reopened.execute(
                    "SELECT title FROM papers WHERE id='legacy-sentinel'"
                ).fetchone()["title"],
                "Existing paper",
            )
            saved_session = repository.get_session(reopened, session_id)
            saved_answer = repository.get_answer(reopened, answer_id)
            self.assertEqual(saved_session["plan"], {"questionId": "sample"})
            self.assertEqual(saved_answer["questionSnapshot"]["prompt"], "Do you like music?")
        finally:
            reopened.close()

    def test_existing_speaking_questions_migrate_as_source_questions(self):
        legacy_path = self.root / "legacy.sqlite3"
        legacy_path.parent.mkdir(parents=True, exist_ok=True)
        conn = db.connect(legacy_path)
        try:
            conn.executescript("""
                CREATE TABLE speaking_topics (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'custom', source_id TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE speaking_questions (
                    id TEXT PRIMARY KEY, topic_id TEXT NOT NULL, part INTEGER NOT NULL,
                    prompt TEXT NOT NULL, cue_json TEXT NOT NULL DEFAULT '[]',
                    reference_json TEXT NOT NULL DEFAULT '{}', prompt_asset_id TEXT,
                    source_url TEXT, source_date TEXT, starred INTEGER NOT NULL DEFAULT 0,
                    review_pending INTEGER NOT NULL DEFAULT 0, personal_note TEXT NOT NULL DEFAULT ''
                );
                INSERT INTO speaking_topics(id, title) VALUES ('legacy-topic', 'Legacy topic');
                INSERT INTO speaking_questions(id, topic_id, part, prompt)
                VALUES ('legacy-question', 'legacy-topic', 1, 'Do you enjoy reading?');
            """)
        finally:
            conn.close()

        db.init_db(legacy_path)
        migrated = db.connect(legacy_path)
        try:
            row = migrated.execute(
                "SELECT is_custom FROM speaking_questions WHERE id='legacy-question'"
            ).fetchone()
            self.assertEqual(row["is_custom"], 0)
        finally:
            migrated.close()


class SpeakingImporterTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"importer-{uuid.uuid4().hex[:10]}"
        self.root.mkdir(parents=True, exist_ok=True)
        self.corpus_root = self.root / "corpus"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_joins_extensions_and_extracts_part_two_cues(self):
        records = [{
            "exam_id": 1017,
            "exam_name": "喜欢或不喜欢的高建筑",
            "questions": [
                {
                    "question_id": "source:p2",
                    "source_question_id": 5706,
                    "part": 2,
                    "question_stem": (
                        "Describe a tall building you like or dislike<br>"
                        "You should say:<br>What it is used for<br>Where it is<br>"
                        "And explain why you like it<br>"
                    ),
                    "source_url": "https://example.test/p2",
                },
                {
                    "question_id": "source:p3",
                    "source_question_id": "5707",
                    "part": 3,
                    "question_stem": "Are there many tall buildings in your country?",
                    "source_url": "https://example.test/p3",
                },
            ],
            "speaking_topics": [{
                "part": "Part 2",
                "title": "高建筑",
                "media": [],
                "questions": [
                    {
                        "topic_issues_id": "5706",
                        "answer_ideas": {
                            "question": "Describe a tall building you like or dislike.",
                            "ideas": [{
                                "title_en": "A landmark",
                                "title_zh": "地标建筑",
                                "points": [{"en": "It is well known.", "zh": "它很有名。"}],
                                "band_6_0": {"en": "It is very tall.", "zh": "它很高。"},
                                "band_7_0": {"en": "It stands out in the city skyline.", "zh": "它在城市天际线中很醒目。"},
                            }],
                        },
                    },
                    {
                        "topic_issues_id": 5707,
                        "answer_ideas": {"ideas": []},
                    },
                ],
            }],
        }]
        converted = convert_records(records, self.corpus_root)
        p2, p3 = converted["questions"]
        self.assertEqual(p2["reference"]["ideas"][0]["band7"]["en"], "It stands out in the city skyline.")
        self.assertIn("You should say:", p2["prompt"])
        self.assertEqual(p2["cue"], ["What it is used for", "Where it is", "And explain why you like it"])
        self.assertEqual(converted["stats"]["p2Samples"][0]["p3"], [p3["prompt"]])

    def test_local_import_copies_assets_and_preserves_personal_fields(self):
        media_dir = self.corpus_root / "media" / "audio"
        media_dir.mkdir(parents=True, exist_ok=True)
        urls = {
            "question": "https://example.test/question.mp3",
            "band6": "https://example.test/band6.mp3",
            "band7": "https://example.test/band7.mp3",
        }
        media = []
        for index, (kind, url) in enumerate(urls.items(), start=1):
            relative = f"media/audio/{index:064x}.mp3"
            (self.corpus_root / relative).write_bytes(b"test-asset-" + kind.encode())
            media.append({"source_url": url, "path": relative})
        records = [{
            "exam_id": 44,
            "exam_name": "本地导入测试",
            "questions": [{
                "question_id": "source:q1",
                "source_question_id": "q1",
                "part": 1,
                "question_stem": "Do you enjoy reading?",
                "source_url": "https://example.test/question",
            }],
            "speaking_topics": [{
                "title": "Reading",
                "media": media,
                "questions": [{
                    "topic_issues_id": "q1",
                    "answer_ideas": {
                        "question_audio_url": urls["question"],
                        "ideas": [{
                            "title_en": "Books",
                            "title_zh": "书籍",
                            "points": [],
                            "band_6_0": {"en": "I read daily.", "zh": "我每天阅读。", "audio_url": urls["band6"]},
                            "band_7_0": {"en": "Reading is part of my routine.", "zh": "阅读是我日常的一部分。", "audio_url": urls["band7"]},
                        }],
                    },
                }],
            }],
        }]
        converted = convert_records(records, self.corpus_root)
        data_dir = self.root / "app-data"
        first = import_to_data_dir(data_dir, converted)
        self.assertEqual(first["questions"], 1)
        self.assertEqual(first["assets"], 3)
        self.assertEqual(first["copiedAssets"], 3)

        db_path = data_dir / "db" / "app.sqlite3"
        conn = db.connect(db_path)
        try:
            conn.execute(
                "UPDATE speaking_questions SET starred=1, personal_note='keep me' WHERE id='source:q1'"
            )
            rows = conn.execute(
                "SELECT id, relative_path FROM speaking_assets ORDER BY id"
            ).fetchall()
        finally:
            conn.close()
        for row in rows:
            local_path = resolve_data_asset(data_dir, row["relative_path"])
            self.assertIsNotNone(local_path)
            self.assertGreater(local_path.stat().st_size, 0)

        second = import_to_data_dir(data_dir, converted)
        self.assertEqual(second["questions"], 1)
        self.assertEqual(second["copiedAssets"], 0)
        self.assertEqual(second["reusedAssets"], 3)
        conn = db.connect(db_path)
        try:
            saved = conn.execute(
                "SELECT starred, personal_note FROM speaking_questions WHERE id='source:q1'"
            ).fetchone()
            self.assertEqual(tuple(saved), (1, "keep me"))
            self.assertIsNone(resolve_data_asset(data_dir, "../../outside.mp3"))
        finally:
            conn.close()


class SpeakingQuestionListTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"library-{uuid.uuid4().hex[:10]}"
        self.db_path = self.root / "db" / "app.sqlite3"
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)
        topics = [
            {"id": "topic-music", "title": "Music", "source": "test", "source_id": "music"},
            {"id": "topic-home", "title": "Home", "source": "test", "source_id": "home"},
        ]
        questions = [
            self._question("q-1", "topic-music", 1, "Do you like music?"),
            self._question("q-2", "topic-music", 2, "Describe a song you enjoy."),
            self._question("q-3", "topic-home", 2, "Describe your home."),
            self._question("q-4", "topic-home", 3, "How have homes changed?"),
            self._question("q-5", "topic-music", 3, "Should children learn music?"),
        ]
        repository.import_corpus(self.conn, topics, questions, [])
        self.conn.execute("UPDATE speaking_questions SET starred=1 WHERE id='q-2'")
        self.conn.execute("UPDATE speaking_questions SET review_pending=1 WHERE id='q-3'")
        self.conn.execute("UPDATE speaking_questions SET starred=1, review_pending=1 WHERE id='q-5'")

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.root, ignore_errors=True)

    @staticmethod
    def _question(question_id, topic_id, part, prompt):
        return {
            "id": question_id,
            "topic_id": topic_id,
            "part": part,
            "prompt": prompt,
            "cue": [],
            "reference": {},
            "source_url": None,
            "source_date": None,
            "prompt_asset_id": None,
        }

    def test_filters_combine_without_linking_favorite_to_review(self):
        part_two = repository.list_questions(self.conn, part=2)
        self.assertEqual(part_two["total"], 2)
        self.assertEqual({q["id"] for q in part_two["items"]}, {"q-2", "q-3"})

        keyword = repository.list_questions(self.conn, search="MUSIC")
        self.assertEqual(keyword["total"], 3)
        self.assertTrue(all("music" in q["topicTitle"].lower() for q in keyword["items"]))

        combined = repository.list_questions(
            self.conn, part=3, topic_id="topic-music", starred=True, review_pending=True
        )
        self.assertEqual([q["id"] for q in combined["items"]], ["q-5"])
        self.assertEqual(repository.list_questions(self.conn, starred=True)["total"], 2)
        self.assertEqual(repository.list_questions(self.conn, review_pending=True)["total"], 2)
        self.assertEqual(repository.list_questions(self.conn, starred=True, review_pending=True)["total"], 1)
        self.assertEqual(repository.list_questions(self.conn)["total"], 5)

    def test_pagination_is_stable_and_has_no_duplicate_questions(self):
        first = repository.list_questions(self.conn, limit=2, offset=0)
        second = repository.list_questions(self.conn, limit=2, offset=2)
        third = repository.list_questions(self.conn, limit=2, offset=4)
        ids = [q["id"] for page in (first, second, third) for q in page["items"]]
        self.assertEqual(len(ids), 5)
        self.assertEqual(len(set(ids)), 5)
        self.assertEqual(first["total"], second["total"])
        self.assertEqual(second["total"], third["total"])

    def test_preferences_persist_independently_after_reopen(self):
        saved = repository.update_question_preferences(
            self.conn,
            "q-2",
            starred=True,
            personal_note="Use a concrete memory and explain why it mattered.",
        )
        self.assertEqual(saved["starred"], True)
        self.assertEqual(saved["reviewPending"], False)
        self.assertNotIn(
            "q-2",
            [q["id"] for q in repository.list_questions(self.conn, review_pending=True)["items"]],
        )
        self.conn.close()
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)
        row = self.conn.execute(
            "SELECT starred, review_pending, personal_note FROM speaking_questions WHERE id='q-2'"
        ).fetchone()
        self.assertEqual(tuple(row), (1, 0, "Use a concrete memory and explain why it mattered."))

    def test_question_detail_returns_bilingual_material_and_local_audio_urls(self):
        self.conn.execute(
            "INSERT INTO speaking_assets (id, relative_path, mime, source_url, kind) VALUES (?, ?, ?, ?, ?)",
            ("prompt-audio", "speaking/assets/prompt.mp3", "audio/mpeg", None, "question"),
        )
        reference = {
            "available": True,
            "sourceLabel": "来源参考示例",
            "questionAudioAssetId": "prompt-audio",
            "ideas": [{
                "titleEn": "A song from childhood",
                "titleZh": "童年时的一首歌",
                "points": [{"en": "I heard it at home.", "zh": "我在家里听到这首歌。"}],
                "band6": {"en": "It is a happy song.", "zh": "这是一首快乐的歌。", "audioAssetId": None},
                "band7": {"en": "It brings back vivid childhood memories.", "zh": "它让我想起鲜明的童年回忆。", "audioAssetId": None},
            }],
        }
        self.conn.execute(
            "UPDATE speaking_questions SET reference_json=? WHERE id='q-1'",
            (db.dumps(reference),),
        )
        detail = repository.get_question(self.conn, "q-1")
        self.assertTrue(detail["hasReference"])
        self.assertEqual(detail["reference"]["ideas"][0]["titleZh"], "童年时的一首歌")
        self.assertEqual(detail["reference"]["ideas"][0]["band7"]["en"], "It brings back vivid childhood memories.")
        self.assertEqual(detail["reference"]["questionAudioUrl"], "/api/speaking/media/prompt-audio")
        self.assertIsNone(detail["reference"]["ideas"][0]["band6"]["audioUrl"])
        self.assertNotIn("score", detail)

        empty = repository.get_question(self.conn, "q-4")
        self.assertFalse(empty["hasReference"])
        self.assertEqual(empty["reference"].get("ideas", []), [])

    def test_custom_question_can_be_created_edited_reopened_and_practiced(self):
        created = repository.create_custom_question(
            self.conn,
            topic_id="topic-music",
            part=2,
            prompt="Describe a song that is important to you.",
            cue=["When you first heard it", "Why it matters to you"],
        )
        self.assertTrue(created["isCustom"])
        self.assertEqual(created["cue"], ["When you first heard it", "Why it matters to you"])
        self.assertFalse(created["hasReference"])

        updated = repository.update_custom_question(
            self.conn,
            created["id"],
            topic_id="topic-home",
            part=1,
            prompt="Do you enjoy spending time at home?",
            cue=[],
        )
        self.assertEqual(updated["topicId"], "topic-home")
        self.assertEqual(updated["prompt"], "Do you enjoy spending time at home?")
        self.assertEqual(updated["cue"], [])

        with self.assertRaisesRegex(ValueError, "source questions are read-only"):
            repository.update_custom_question(
                self.conn,
                "q-1",
                topic_id="topic-music",
                part=1,
                prompt="Changed source question",
                cue=[],
            )

        self.conn.close()
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)
        saved = repository.get_question(self.conn, created["id"])
        self.assertTrue(saved["isCustom"])
        self.assertEqual(saved["prompt"], "Do you enjoy spending time at home?")
        listed = repository.list_questions(self.conn, search="spending time at home")
        self.assertEqual(listed["items"][0]["id"], created["id"])
        self.assertTrue(listed["items"][0]["isCustom"])

        session = repository.create_practice_session(self.conn, saved)
        self.assertEqual(
            session["answers"][0]["questionSnapshot"]["prompt"],
            "Do you enjoy spending time at home?",
        )

    def test_text_practice_draft_restores_and_submitted_original_is_locked(self):
        question = repository.get_question(self.conn, "q-2")
        session = repository.create_practice_session(self.conn, question)
        self.assertEqual(session["status"], "running")
        self.assertEqual(len(session["answers"]), 1)
        answer_id = session["answers"][0]["id"]
        draft = "I enjoy this song because it reminds me of my family."
        repository.update_answer_draft(self.conn, answer_id, draft)
        restored = repository.get_session_detail(self.conn, session["id"])
        self.assertEqual(restored["answers"][0]["draftText"], draft)

        repository.submit_answer(self.conn, answer_id, draft)
        repository.set_session_status(self.conn, session["id"], "completed")
        with self.assertRaisesRegex(ValueError, "locked"):
            repository.update_answer_draft(self.conn, answer_id, "A polished replacement.")
        with self.assertRaisesRegex(ValueError, "already been submitted"):
            repository.submit_answer(self.conn, answer_id, "A different answer.")
        with self.assertRaisesRegex(ValueError, "non-whitespace"):
            repository.submit_answer(self.conn, answer_id, "   \n  ")

        self.conn.close()
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)
        reopened = repository.get_session_detail(self.conn, session["id"])
        saved = reopened["answers"][0]
        self.assertEqual(reopened["status"], "completed")
        self.assertEqual(saved["draftText"], draft)
        self.assertEqual(saved["submittedText"], draft)
        self.assertEqual(saved["questionSnapshot"]["prompt"], "Describe a song you enjoy.")


class SpeakingMockSetTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"sets-{uuid.uuid4().hex[:10]}"
        self.db_path = self.root / "db" / "app.sqlite3"
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)
        topics = [
            {"id": "p1-a", "title": "Home", "source": "fixture", "source_id": "p1-a"},
            {"id": "p1-b", "title": "Music", "source": "fixture", "source_id": "p1-b"},
            {"id": "p2-topic", "title": "A useful skill", "source": "fixture", "source_id": "p2-topic"},
        ]
        questions = []
        for topic_id, title in (("p1-a", "Home"), ("p1-b", "Music")):
            for index in range(5):
                questions.append(self._question(f"{topic_id}-q{index}", topic_id, 1, f"P1 {title} question {index}"))
        questions.append(self._question("p2-main", "p2-topic", 2, "Describe a useful skill."))
        for index in range(7):
            questions.append(self._question(f"p3-q{index}", "p2-topic", 3, f"P3 related question {index}"))
        repository.import_corpus(self.conn, topics, questions, [])

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.root, ignore_errors=True)

    @staticmethod
    def _question(question_id, topic_id, part, prompt):
        return {
            "id": question_id,
            "topic_id": topic_id,
            "part": part,
            "prompt": prompt,
            "cue": [],
            "reference": {},
            "source_url": None,
            "source_date": None,
            "prompt_asset_id": None,
        }

    def test_generated_set_persists_and_recreates_same_mock_order(self):
        plan = repository.generate_mock_plan(self.conn, rng=random.Random(33))
        self.assertEqual(len(plan["p1Questions"]), 8)
        self.assertEqual(len({q["topicId"] for q in plan["p1Questions"]}), 2)
        self.assertEqual(plan["p2Question"]["part"], 2)
        self.assertEqual(len(plan["p2Followups"]), 2)
        self.assertTrue(all(q["sourcePart"] == 3 for q in plan["p2Followups"]))
        self.assertEqual(len(plan["p3Questions"]), 4)
        self.assertEqual({q["topicId"] for q in plan["p2Followups"] + plan["p3Questions"]}, {plan["p2Question"]["topicId"]})
        question_ids = [q["id"] for q in plan["p1Questions"] + [plan["p2Question"]] + plan["p2Followups"] + plan["p3Questions"]]
        self.assertEqual(len(question_ids), len(set(question_ids)))

        saved_set = repository.save_mock_set(self.conn, "My speaking mock", plan)
        set_id = saved_set["id"]
        self.conn.close()
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)
        reopened = repository.get_mock_set(self.conn, set_id)
        self.assertEqual(reopened["title"], "My speaking mock")
        self.assertEqual(reopened["plan"], plan)
        self.assertEqual(len(repository.list_mock_sets(self.conn)), 1)

        first = repository.create_mock_session_from_set(self.conn, set_id)
        second = repository.create_mock_session_from_set(self.conn, set_id)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["status"], "draft")
        self.assertEqual(first["mode"], "mock")
        self.assertEqual(first["plan"]["p1Questions"], plan["p1Questions"])
        self.assertEqual(len(first["answers"]), 15)
        self.assertEqual([a["ordinal"] for a in first["answers"]], list(range(15)))
        self.assertEqual(
            [a["questionSnapshot"]["id"] for a in first["answers"]],
            [a["questionSnapshot"]["id"] for a in second["answers"]],
        )
        self.assertEqual(first["answers"][9]["questionSnapshot"]["stage"], "P2_CLOSE_ASK")
        self.assertEqual(first["answers"][9]["questionSnapshot"]["part"], 2)
        self.assertEqual(first["answers"][9]["questionSnapshot"]["sourcePart"], 3)
        self.assertTrue(all("reference" not in a["questionSnapshot"] for a in first["answers"]))

    def test_set_rejects_unrelated_part_three_questions(self):
        plan = repository.generate_mock_plan(self.conn, rng=random.Random(2))
        plan["p3Questions"][0]["topicId"] = "p1-a"
        with self.assertRaisesRegex(ValueError, "share a topic"):
            repository.save_mock_set(self.conn, "Broken", plan)


class SpeakingQuestionPackTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"pack-{uuid.uuid4().hex[:10]}"
        self.db_path = self.root / "db" / "app.sqlite3"
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.root, ignore_errors=True)

    @staticmethod
    def _pack(prompt="Do you enjoy weekends?"):
        return {
            "format": "ielts-speaking-question-pack",
            "version": 1,
            "packId": "weekends-v1",
            "title": "Weekend questions",
            "topics": [{"id": "weekends", "title": "Weekends"}],
            "questions": [{
                "id": "weekends-p1-1",
                "topicId": "weekends",
                "part": 1,
                "prompt": prompt,
                "cue": [],
            }],
        }

    def test_pack_import_is_idempotent_preserves_preferences_and_updates_content(self):
        first = import_question_pack(self.conn, self._pack())
        self.assertEqual(first["topicsCreated"], 1)
        self.assertEqual(first["questionsCreated"], 1)
        self.assertEqual(first["questionsUpdated"], 0)
        question = repository.list_questions(self.conn, search="weekends")["items"][0]
        self.assertTrue(question["isCustom"])
        repository.update_question_preferences(
            self.conn,
            question["id"],
            starred=True,
            personal_note="Add a reason and a short example.",
        )

        second = import_question_pack(self.conn, self._pack("Do you usually make plans for weekends?"))
        self.assertEqual(second["topicsCreated"], 0)
        self.assertEqual(second["topicsUpdated"], 1)
        self.assertEqual(second["questionsCreated"], 0)
        self.assertEqual(second["questionsUpdated"], 1)
        saved = repository.get_question(self.conn, question["id"])
        self.assertEqual(saved["prompt"], "Do you usually make plans for weekends?")
        self.assertTrue(saved["starred"])
        self.assertEqual(saved["personalNote"], "Add a reason and a short example.")

        self.conn.close()
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)
        reopened = repository.get_question(self.conn, question["id"])
        self.assertEqual(reopened["prompt"], "Do you usually make plans for weekends?")
        self.assertTrue(reopened["isCustom"])

    def test_invalid_pack_does_not_partially_create_topics(self):
        pack = self._pack()
        pack["questions"][0]["topicId"] = "missing-topic"
        with self.assertRaisesRegex(ValueError, "unknown topic"):
            import_question_pack(self.conn, pack)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM speaking_topics").fetchone()[0],
            0,
        )
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM speaking_questions").fetchone()[0],
            0,
        )


class SpeakingSettingsTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"settings-{uuid.uuid4().hex[:10]}"
        self.db_path = self.root / "db" / "app.sqlite3"
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_defaults_save_and_reopen_without_credentials(self):
        self.assertEqual(
            get_settings(self.conn),
            {
                "targetBand": 7.0,
                "helpLanguage": "zh",
                "asrModel": "small",
                "asrModelPath": "",
                "codexModel": "",
                "fontSize": 16,
            },
        )
        saved = update_settings(self.conn, {
            "targetBand": 7.5,
            "helpLanguage": "en",
            "asrModel": "medium",
            "asrModelPath": " E:/models/faster-whisper-small ",
            "codexModel": " gpt-default ",
            "fontSize": 20,
        })
        self.assertEqual(saved["targetBand"], 7.5)
        self.assertEqual(saved["asrModel"], "medium")
        self.assertEqual(saved["asrModelPath"], "E:/models/faster-whisper-small")
        self.assertEqual(saved["codexModel"], "gpt-default")
        self.assertNotIn("apiKey", saved)

        self.conn.close()
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)
        reopened = get_settings(self.conn)
        self.assertEqual(reopened, saved)
        stored = db.get_setting(self.conn, "speaking")
        self.assertEqual(stored["target_band"], 7.5)
        self.assertEqual(stored["help_language"], "en")

    def test_invalid_preferences_are_rejected(self):
        for payload in (
            {"targetBand": 7.25},
            {"helpLanguage": []},
            {"asrModel": "large"},
            {"fontSize": 25},
            {"apiKey": "never store credentials here"},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                update_settings(self.conn, payload)


class SpeakingBackupTests(TestCase):
    def setUp(self):
        self.root = Path(".testdata") / "speaking" / f"backup-{uuid.uuid4().hex[:10]}"
        self.source_dir = self.root / "source"
        self.target_dir = self.root / "target"
        self.source_db = self.source_dir / "db" / "app.sqlite3"
        self.target_db = self.target_dir / "db" / "app.sqlite3"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_speaking_database_audio_reports_and_notes_restore_to_another_directory(self):
        db.init_db(self.source_db)
        source = db.connect(self.source_db)
        question = repository.create_custom_question(
            source,
            topic_id=self._add_topic(source),
            part=1,
            prompt="Do you enjoy walking?",
        )
        repository.update_question_preferences(
            source,
            question["id"],
            starred=True,
            review_pending=True,
            personal_note="Mention a route near home.",
        )
        session = repository.create_practice_session(source, question)
        answer_id = session["answers"][0]["id"]
        recording_rel = f"speaking/recordings/{answer_id}.webm"
        recording = self.source_dir / recording_rel
        recording.parent.mkdir(parents=True, exist_ok=True)
        recording_bytes = b"sample-local-speaking-recording"
        recording.write_bytes(recording_bytes)
        source.execute(
            "UPDATE speaking_answers SET input_type='audio', audio_path=?, duration_ms=? WHERE id=?",
            (recording_rel, 1800, answer_id),
        )
        source.execute(
            "INSERT INTO speaking_reports(id,session_id,input_snapshot_json,report_json,model,created_at) "
            "VALUES(?,?,?,?,?,?)",
            ("report-fixture", session["id"], db.dumps({"answer": "source"}), db.dumps({"summary": "clear answer"}), "fixture", db.iso()),
        )
        source.execute(
            "INSERT INTO speaking_messages(id,session_id,answer_id,role,text,created_at) "
            "VALUES(?,?,?,?,?,?)",
            ("message-fixture", session["id"], answer_id, "assistant", "Add one reason.", db.iso()),
        )
        asset_rel = "speaking/assets/sample-prompt.mp3"
        asset = self.source_dir / asset_rel
        asset.parent.mkdir(parents=True, exist_ok=True)
        asset_bytes = b"sample-local-question-audio"
        asset.write_bytes(asset_bytes)
        source.execute(
            "INSERT INTO speaking_assets(id,relative_path,mime,source_url,kind) VALUES(?,?,?,?,?)",
            ("asset-fixture", asset_rel, "audio/mpeg", None, "question"),
        )
        source.execute(
            "UPDATE speaking_questions SET prompt_asset_id=? WHERE id=?",
            ("asset-fixture", question["id"]),
        )
        source.close()

        archive = create_backup(self.source_dir, self.source_db)
        with zipfile.ZipFile(archive) as packed:
            names = set(packed.namelist())
        self.assertIn("speaking/assets/sample-prompt.mp3", names)
        self.assertIn(f"speaking/recordings/{answer_id}.webm", names)
        self.assertFalse(any(name.startswith("speaking/coach/") for name in names))

        db.init_db(self.target_db)
        target = db.connect(self.target_db)
        target.execute(
            "INSERT INTO speaking_topics(id,title,source,source_id) VALUES('stale-topic','Stale','fixture','stale')"
        )
        stale_media = self.target_dir / "speaking" / "assets" / "stale.mp3"
        stale_media.parent.mkdir(parents=True, exist_ok=True)
        stale_media.write_bytes(b"remove on restore")
        target.close()

        with archive.open("rb") as backup_stream:
            restored = restore_backup(self.target_dir, self.target_db, backup_stream)
        self.assertTrue(restored["restored"])
        self.assertTrue((self.target_dir / "backups" / restored["safetyBackup"]).is_file())
        self.assertFalse(stale_media.exists())

        db.init_db(self.target_db)
        target = db.connect(self.target_db)
        try:
            saved_question = repository.get_question(target, question["id"])
            self.assertTrue(saved_question["starred"])
            self.assertTrue(saved_question["reviewPending"])
            self.assertEqual(saved_question["personalNote"], "Mention a route near home.")
            self.assertEqual(target.execute("SELECT report_json FROM speaking_reports WHERE id='report-fixture'").fetchone()[0], '{"summary":"clear answer"}')
            self.assertEqual(target.execute("SELECT text FROM speaking_messages WHERE id='message-fixture'").fetchone()[0], "Add one reason.")
            restored_recording = repository.get_session_detail(target, session["id"])["answers"][0]
            self.assertEqual(restored_recording["audioUrl"], f"/api/speaking/answers/{answer_id}/audio")
            self.assertEqual((self.target_dir / recording_rel).read_bytes(), recording_bytes)
            self.assertEqual((self.target_dir / asset_rel).read_bytes(), asset_bytes)
        finally:
            target.close()

    def test_old_backup_without_speaking_data_restores_and_initializes_empty_tables(self):
        old_root = self.root / "old"
        old_db = old_root / "app.sqlite3"
        db.init_db(old_db)
        old_conn = db.connect(old_db)
        old_conn.execute("PRAGMA foreign_keys=OFF")
        for table in (
            "speaking_messages", "speaking_reports", "speaking_answers", "speaking_sessions",
            "speaking_sets", "speaking_questions", "speaking_assets", "speaking_topics",
        ):
            old_conn.execute(f"DROP TABLE {table}")
        old_conn.close()
        old_zip = old_root / "old-backup.zip"
        with zipfile.ZipFile(old_zip, "w", zipfile.ZIP_DEFLATED) as packed:
            packed.writestr("backup.json", json.dumps({"marker": BACKUP_MARKER, "createdAt": "2026-01-01T00:00:00", "appVersion": "1.0.0"}))
            packed.write(old_db, "app.sqlite3")

        db.init_db(self.target_db)
        stale = self.target_dir / "speaking" / "recordings" / "stale.webm"
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_bytes(b"stale recording")
        with old_zip.open("rb") as backup_stream:
            restore_backup(self.target_dir, self.target_db, backup_stream)
        self.assertFalse(stale.exists())
        db.init_db(self.target_db)
        target = db.connect(self.target_db)
        try:
            self.assertEqual(target.execute("SELECT COUNT(*) FROM speaking_questions").fetchone()[0], 0)
        finally:
            target.close()

    @staticmethod
    def _add_topic(conn):
        conn.execute(
            "INSERT INTO speaking_topics(id,title,source,source_id) VALUES('walk-topic','Walking','fixture','walk')"
        )
        return "walk-topic"

