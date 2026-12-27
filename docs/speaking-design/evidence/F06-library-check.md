# F06 — Search, filters, and pagination

- Status: PASS.
- Goal: make the imported Speaking corpus convenient to browse by keyword, Part, topic, favorite, and review status, with stable 24-question pages.
- Files changed: `speaking/repository.py`, `speaking/routes.py`, `static/js/app.js`, `static/js/speaking/library.js`, `static/style.css`, `tests/test_speaking.py`.
- Automated test: `.venv\Scripts\python.exe -m unittest discover -s tests -p test_speaking.py -v` — 5 tests passed. Coverage includes combined filters, independent favorite/review flags, empty filters, and stable non-overlapping pages.
- Frontend syntax: `node --check static/js/app.js` and `node --check static/js/speaking/library.js` — passed.
- Isolated HTTP integration: Flask test client against `.testdata/speaking/api-f06-*` verified Part 2 filtering, keyword search, topic listing, combined favorite/review filtering, unique pagination, and clearing filters; all assertions passed.
- Real imported corpus, read-only SQLite connection: 642 total questions, 58 Part 2 questions, 92 topics. Search for `building` returned 10 results and every displayed result matched the prompt or topic. The first two 24-item pages contained 48 distinct IDs.
- Browser check: opened the current code in a temporary local test instance on port 8789 with an isolated database. Confirmed the library screen renders; Part 2 produced 2 fixture questions; searching `song` while Part 2 was selected produced 1 matching question and retained both filters in the URL; clearing returned all 5 initial fixture questions; a 50-question fixture rendered 24 cards per page and navigation to offset 24 showed items 25–48 with no repeated cards. Two-column desktop layout was visually inspected. Temporary test server was stopped. No production rows were added by this browser test.
- Runtime note: the original browser check used an isolated current-code instance because the then-running port 8787 process had stale routes. Port 8787 has since been restarted to `1.5.2`; current `/api/health` and Speaking routes are available.
- Next target at the time of this check: F07.
