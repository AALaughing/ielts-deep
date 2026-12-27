# F04 — Parse and validate the existing question corpus

- Status: PASS.
- Goal: parse the real source array, join extension materials by string-normalized `topic_issues_id`/`source_question_id`, preserve Part 2 cue lines, and report counts without writing to the app database.
- Files changed: `speaking/importer.py`, `tools/convert_speaking.py`, `tests/test_speaking.py`.
- Automated command: `.venv\Scripts\python.exe tools\convert_speaking.py --dry-run` — exit 0. `.venv\Scripts\python.exe -m unittest discover -s tests -p test_speaking.py -v` — exit 0, 2 tests passed. Python compilation passed.
- Actual source result: 92 topics; 642 unique questions; P1=241, P2=58, P3=343; all 642 standard questions matched extension records; 625 questions have reference material and 17 correctly report no source reference. All 625 question-prompt audio links resolve.
- Part 2 association check: the report contains two real cue cards. “喜欢或不喜欢的高建筑” links to three P3 questions from the same topic; “有趣视频” links to three P3 questions from its same topic. Cue extraction produced four cue lines for each while preserving the full cleaned prompt.
- Audio mapping check: 4,362 deduplicated prompt and complete Band 6/7 example audio files are mapped to local source paths; 0 referenced mappings or files are missing. Their combined source size is 1,899,520,344 bytes (about 1.77 GiB). Word-level point clips are excluded from this total and are not copied by the importer.
- Evidence: `evidence/F04-dry-run.json` contains the machine-readable counts and P2/P3 examples. Dry-run made no database writes and copied no files.
- Known limitation: this validates the current corpus at `E:\雅思资料库\Aitingxie_QuestionBank\data\external\aitingxie\parsed\speaking.json`; another computer must provide that file or pass an alternate `--source` path.
- Next target: F05.
