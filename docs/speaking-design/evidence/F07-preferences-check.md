# F07 — Favorites, notes, and review flags

- Status: PASS.
- Goal: let the user save a favorite flag, an independent review-pending flag, and a personal note on each question in the local database.
- Files changed: `speaking/repository.py`, `speaking/routes.py`, `static/js/speaking/library.js`, `static/style.css`, `tests/test_speaking.py`.
- Automated test: `.venv\Scripts\python.exe -m unittest discover -s tests -p test_speaking.py -v` — 6 tests passed. The new persistence test closes and reopens SQLite and verifies the favorite, review flag, and personal note; a favorite with no review flag remains absent from review results.
- API integration: isolated Flask test client confirmed star on/off, review on, note save, response validation (HTTP 400), missing question (HTTP 404), and values after recreating the Flask app against the same database.
- Browser acceptance: in the local isolated app, opened the Music topic, clicked favorite and saw “已收藏”; clicked review and saw “待复习”; opened and saved a note. Reload retained both flags and the note. Stopped the test app, recreated it against the same test database, and reloaded; the favorite button showed “取消收藏”, the review button showed “移出待复习”, and the note text remained. The temporary server was stopped after the check.
- Persistence: all changes use existing `speaking_questions.starred`, `review_pending`, and `personal_note` columns. Favorite and review updates only write their supplied field, so toggling one does not reset the other.
- Layout follow-up (2026-11-16): the supplied screenshot showed expanding “添加个人笔记” stretching the neighboring card and pushing its actions down. `.sp-question-grid` now uses `align-items: start`, and `.sp-question-tags` has no auto top margin. In an isolated 2-question browser fixture on `1.5.2`, expanding the left note changed its card height from 272px to 417px; the right card stayed at 272px and its action row remained 123px below its own top edge. The fixture note was empty; no production notes or question rows were opened or changed.
- Next target at the time of the original check: F08.
