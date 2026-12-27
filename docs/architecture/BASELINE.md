# IELTS Local Architecture Baseline (A01)

- Source baseline: `db.APP_VERSION = "1.5.3"`
- VCS status: No `.git` directory present; untouched pre-edit copies saved in `.testdata/architecture/pre-edit-backup/` (`MANIFEST.txt`).
- SQLite `PRAGMA user_version`: `0`
- Flask HTTP routes: `90` routes (excluding static)
- SQLite user tables: `23` tables

## 1. Flask URL Map (Sorted)

| Path | Methods | Endpoint |
|---|---|---|
| `/` | `GET` | `index` |
| `/api/attempts` | `POST` | `create_attempt` |
| `/api/attempts/<int:attempt_id>` | `DELETE` | `delete_attempt_route` |
| `/api/attempts/<int:attempt_id>` | `GET` | `get_attempt` |
| `/api/attempts/<int:attempt_id>/annotations` | `GET` | `get_annotations` |
| `/api/attempts/<int:attempt_id>/annotations` | `PUT` | `put_annotations` |
| `/api/attempts/<int:attempt_id>/audio-next` | `POST` | `audio_next` |
| `/api/attempts/<int:attempt_id>/draft` | `POST` | `draft` |
| `/api/attempts/<int:attempt_id>/essay-revisions` | `GET` | `get_essay_revisions` |
| `/api/attempts/<int:attempt_id>/essay-revisions` | `POST` | `post_essay_revision` |
| `/api/attempts/<int:attempt_id>/essay-revisions/<int:revision_id>` | `DELETE` | `delete_essay_revision_route` |
| `/api/attempts/<int:attempt_id>/essay-revisions/<int:revision_id>` | `PUT` | `put_essay_revision` |
| `/api/attempts/<int:attempt_id>/heartbeat` | `POST` | `heartbeat` |
| `/api/attempts/<int:attempt_id>/highlights/export` | `GET` | `export_highlights` |
| `/api/attempts/<int:attempt_id>/highlights/export-to-desktop` | `POST` | `export_highlights_to_desktop` |
| `/api/attempts/<int:attempt_id>/interrupt` | `POST` | `interrupt` |
| `/api/attempts/<int:attempt_id>/pause` | `POST` | `pause` |
| `/api/attempts/<int:attempt_id>/report` | `GET` | `get_report` |
| `/api/attempts/<int:attempt_id>/resume` | `POST` | `resume` |
| `/api/attempts/<int:attempt_id>/review-position` | `DELETE` | `delete_attempt_review_position` |
| `/api/attempts/<int:attempt_id>/review-position` | `GET` | `get_attempt_review_position` |
| `/api/attempts/<int:attempt_id>/review-position` | `PUT` | `put_attempt_review_position` |
| `/api/attempts/<int:attempt_id>/start` | `POST` | `start` |
| `/api/attempts/<int:attempt_id>/submit` | `POST` | `submit` |
| `/api/attempts/<int:attempt_id>/view` | `PUT` | `put_view` |
| `/api/attempts/<int:attempt_id>/writing/export.md` | `GET` | `export_writing_markdown_route` |
| `/api/audio-check` | `GET` | `audio_check` |
| `/api/backups` | `POST` | `backup` |
| `/api/backups/download/<token>` | `GET` | `download_backup` |
| `/api/backups/prepare` | `POST` | `prepare_backup` |
| `/api/health` | `GET` | `health` |
| `/api/highlights` | `GET` | `list_all_highlights` |
| `/api/highlights/export-all` | `POST` | `export_all_highlights_to_desktop` |
| `/api/highlights/export.csv` | `GET` | `export_highlights_csv_route` |
| `/api/history` | `GET` | `get_history` |
| `/api/imports` | `POST` | `import_paper` |
| `/api/media/<int:version_id>/<asset_id>` | `GET` | `media` |
| `/api/papers` | `GET` | `list_papers` |
| `/api/papers/<int:version_id>/public` | `GET` | `paper_public` |
| `/api/papers/<paper_id>/archive` | `POST` | `archive_paper_route` |
| `/api/papers/<paper_id>/restore` | `POST` | `restore_paper_route` |
| `/api/preflight` | `POST` | `preflight` |
| `/api/restore` | `POST` | `restore` |
| `/api/retries` | `POST` | `retries` |
| `/api/review-positions/latest` | `GET` | `get_latest_review_position` |
| `/api/settings` | `GET` | `get_settings` |
| `/api/settings` | `PUT` | `put_settings` |
| `/api/speaking/answers/<answer_id>/audio` | `GET` | `speaking.get_answer_audio` |
| `/api/speaking/answers/<answer_id>/audio` | `POST` | `speaking.post_answer_audio` |
| `/api/speaking/answers/<answer_id>/draft` | `PUT` | `speaking.put_answer_draft` |
| `/api/speaking/answers/<answer_id>/submit` | `POST` | `speaking.post_answer_submit` |
| `/api/speaking/answers/<answer_id>/transcribe` | `POST` | `speaking.post_answer_transcription` |
| `/api/speaking/answers/<answer_id>/transcript` | `PUT` | `speaking.put_answer_transcript_correction` |
| `/api/speaking/asr/status` | `GET` | `speaking.get_asr_readiness` |
| `/api/speaking/connections/check` | `POST` | `speaking.post_check_connections` |
| `/api/speaking/import` | `POST` | `speaking.post_import_question_pack` |
| `/api/speaking/media/<asset_id>` | `GET` | `speaking.get_media` |
| `/api/speaking/questions` | `GET` | `speaking.get_questions` |
| `/api/speaking/questions` | `POST` | `speaking.post_question` |
| `/api/speaking/questions/<question_id>` | `DELETE` | `speaking.delete_question_route` |
| `/api/speaking/questions/<question_id>` | `GET` | `speaking.get_question` |
| `/api/speaking/questions/<question_id>` | `PUT` | `speaking.update_question` |
| `/api/speaking/questions/random` | `GET` | `speaking.get_random_question` |
| `/api/speaking/sessions` | `GET` | `speaking.get_sessions` |
| `/api/speaking/sessions` | `POST` | `speaking.post_session` |
| `/api/speaking/sessions/<session_id>` | `DELETE` | `speaking.delete_session_route` |
| `/api/speaking/sessions/<session_id>` | `GET` | `speaking.get_session` |
| `/api/speaking/sessions/<session_id>/abort` | `POST` | `speaking.post_session_abort` |
| `/api/speaking/sessions/<session_id>/chat` | `POST` | `speaking.post_session_feedback_chat` |
| `/api/speaking/sessions/<session_id>/event` | `POST` | `speaking.post_session_event` |
| `/api/speaking/sessions/<session_id>/exam` | `GET` | `speaking.get_session_exam` |
| `/api/speaking/sessions/<session_id>/export.md` | `GET` | `speaking.get_session_markdown_export` |
| `/api/speaking/sessions/<session_id>/mock-report` | `POST` | `speaking.post_mock_feedback_report` |
| `/api/speaking/sessions/<session_id>/preflight` | `GET` | `speaking.get_session_preflight` |
| `/api/speaking/sessions/<session_id>/preflight` | `POST` | `speaking.post_session_preflight` |
| `/api/speaking/sessions/<session_id>/prep-notes` | `PUT` | `speaking.put_session_prep_notes` |
| `/api/speaking/sessions/<session_id>/report` | `POST` | `speaking.post_session_feedback_report` |
| `/api/speaking/sessions/<session_id>/retry` | `POST` | `speaking.post_session_retry` |
| `/api/speaking/sessions/<session_id>/start` | `POST` | `speaking.post_session_start` |
| `/api/speaking/sets` | `GET` | `speaking.get_sets` |
| `/api/speaking/sets` | `POST` | `speaking.post_set` |
| `/api/speaking/sets/<set_id>` | `DELETE` | `speaking.delete_set_route` |
| `/api/speaking/sets/<set_id>` | `GET` | `speaking.get_set` |
| `/api/speaking/sets/generate` | `POST` | `speaking.post_generate_set` |
| `/api/speaking/settings` | `GET` | `speaking.get_speaking_settings` |
| `/api/speaking/settings` | `PUT` | `speaking.put_speaking_settings` |
| `/api/speaking/topics` | `GET` | `speaking.get_topics` |
| `/api/synonyms` | `GET` | `list_synonyms` |
| `/api/synonyms/export.csv` | `GET` | `export_synonyms_csv_route` |
| `/api/wrong-items` | `GET` | `get_wrong_items` |

## 2. SQLite Tables & Foreign Keys

Tables: `annotations`, `answers`, `attempts`, `essay_revisions`, `essays`, `events`, `marks`, `paper_versions`, `papers`, `part_timings`, `results`, `review_positions`, `section_runs`, `settings`, `speaking_answers`, `speaking_assets`, `speaking_messages`, `speaking_questions`, `speaking_reports`, `speaking_sessions`, `speaking_sets`, `speaking_topics`, `view_positions`

| Table | Column | References | On Delete |
|---|---|---|---|
| `annotations` | `attempt_id` | `attempts.id` | `CASCADE` |
| `answers` | `attempt_id` | `attempts.id` | `CASCADE` |
| `attempts` | `parent_attempt_id` | `attempts.id` | `NO ACTION` |
| `attempts` | `paper_version_id` | `paper_versions.id` | `NO ACTION` |
| `essay_revisions` | `attempt_id` | `attempts.id` | `CASCADE` |
| `essays` | `attempt_id` | `attempts.id` | `CASCADE` |
| `events` | `attempt_id` | `attempts.id` | `CASCADE` |
| `marks` | `attempt_id` | `attempts.id` | `CASCADE` |
| `paper_versions` | `paper_id` | `papers.id` | `NO ACTION` |
| `part_timings` | `attempt_id` | `attempts.id` | `CASCADE` |
| `results` | `attempt_id` | `attempts.id` | `CASCADE` |
| `review_positions` | `attempt_id` | `attempts.id` | `CASCADE` |
| `section_runs` | `attempt_id` | `attempts.id` | `CASCADE` |
| `speaking_answers` | `question_id` | `speaking_questions.id` | `SET NULL` |
| `speaking_answers` | `session_id` | `speaking_sessions.id` | `CASCADE` |
| `speaking_messages` | `report_id` | `speaking_reports.id` | `CASCADE` |
| `speaking_messages` | `answer_id` | `speaking_answers.id` | `SET NULL` |
| `speaking_messages` | `session_id` | `speaking_sessions.id` | `CASCADE` |
| `speaking_questions` | `prompt_asset_id` | `speaking_assets.id` | `SET NULL` |
| `speaking_questions` | `topic_id` | `speaking_topics.id` | `CASCADE` |
| `speaking_reports` | `session_id` | `speaking_sessions.id` | `CASCADE` |
| `speaking_sessions` | `parent_id` | `speaking_sessions.id` | `SET NULL` |
| `view_positions` | `attempt_id` | `attempts.id` | `CASCADE` |

## 3. Frontend Hash Routes (`static/js/app.js`) & `localStorage` Keys

- Hash routes: `#/`, `#/speaking`, `#/speaking/history`, `#/speaking/sets`, `#/speaking/settings`, `#/speaking/practice/:id`, `#/speaking/preflight/:id`, `#/speaking/exam/:id`, `#/speaking/review/:id`, `#/papers`, `#/preflight/:versionId`, `#/exam/:attemptId`, `#/report/:attemptId`, `#/review/:attemptId`, `#/history`, `#/notes`, `#/synonyms`, `#/settings`, `#/import`
- Lifecycle globals in `static/js/ui.js` & `app.js`: `state.examLeave`, `state.examCleanup`, `state.speakingLeave`, `state.speakingCleanup`, `state.viewCleanup`, `state.routeSeq`, `nextRouteSeq()`, `isRouteCurrent(seq)`
- `localStorage` keys across `static/js/`: `ielts:last-review`, `ielts:review-pos:<attemptId>`, `ielts-theme`, `ielts-reading-font`, `ielts-font-size`, `vocab-limit`, `vocab-layout`, `syn-limit`, `syn-layout`, `reading-left`, `writing-left`, `sp-audio-speed`, plus `AUTO_PASTE_KEY` in `highlights.js`

## 4. Compatibility & Coupling Notes (`tests/`, `tools/`, `speaking/`)

- `tools/convert_aitingxie.py` directly calls private helpers on `exam`: `exam._listening_auto_audio_map`, `exam._listening_item_segment_map`, `exam._listening_block_evidence`, `exam._answer_display`, `exam._listening_snippet`.
- `tests/test_regressions.py` patches `exam._highlights_desktop_dir` and calls `exam.paper_for_attempt`, `exam._auto_review_entry`, `exam._listening_auto_audio_map`, `exam._format_review_explanation`, `backup.create_backup`, `backup.restore_backup`.
- `tests/test_summary_restoration.py` calls `exam._format_review_explanation`, `exam._correct_answer`, and tests hot-loading `keys.json` + `review.json` via `papers.get_paper_version`.
- `tests/test_speaking_asr.py` and `tests/test_speaking_review.py` monkeypatch `speaking.routes.transcribe_local`, `speaking.routes.resolve_model_path`, `speaking.routes.analyze_with_codex`, `speaking.routes.analyze_mock_with_codex`, and `speaking.routes.reply_with_codex`.
