# F05 — Import questions and local audio

- Status: PASS.
- Goal: import the real source questions and referenced full audio into the existing local data directory, serve audio by database asset ID, and keep repeated imports idempotent.
- Files changed: `app.py`, `speaking/routes.py`, `speaking/media.py`, `speaking/importer.py`, `speaking/repository.py`, `tools/convert_speaking.py`, `tests/test_speaking.py`.
- User data protection: created the pre-import backup `user-data/backups/ielts-backup-20261115-222444.zip` (293,717,862 bytes). Import only adds/updates Speaking-prefixed rows and writes under `user-data/speaking/assets`; it does not delete or rewrite old IELTS tables/files.
- Actual import command: `.venv\Scripts\python.exe tools\convert_speaking.py --import --data-dir user-data` — exit 0. Result: 92 topics, 642 questions, 4,362 audio files, 1,899,520,344 bytes; all 4,362 files reused on the successful retry after the initial copy; 642/642 questions linked to extension records; 0 missing audio mappings/files. Database row counts verified as 92/642/4362.
- Retry behavior: bulk metadata and per-question short transactions are idempotent. A complete isolated-corpus import succeeded, and the production retry succeeded without copying files again. The small unit test also repeats import and verifies counts stay fixed while `starred` and `personal_note` survive.
- Media route validation: Flask test client against the real `user-data` directory returned HTTP 200 and `audio/mpeg` for P1, P2, P3, Band 6, and Band 7 sample files. A byte-range request returned HTTP 206 with 10 bytes, confirming browser-style streaming support without needing the source website.
- Evidence: `evidence/F05-import.json` contains the real import counts. `.venv\Scripts\python.exe -m unittest discover -s tests -p test_speaking.py -v` — 3 tests passed. Python compilation passed.
- Limitation: actual speaker output through the browser was not verified. The temporary test port was unreachable from the browser automation tab, and the browser security policy denied opening `file://` media. The route delivered the actual audio bytes and range responses; the integrated page player remains part of F08.
- Next target: F06.
