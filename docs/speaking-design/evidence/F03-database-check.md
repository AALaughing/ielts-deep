# F03 — Speaking schema and repository

- Status: PASS.
- Goal: add the isolated Speaking tables and prove a session and answer survive closing and reopening SQLite while legacy tables/data remain unchanged.
- Files changed: `db.py`, `speaking/schema.sql`, `speaking/__init__.py`, `speaking/repository.py`, `tests/test_speaking.py`.
- Automated validation: `.venv\Scripts\python.exe -m unittest discover -s tests -p test_speaking.py -v` — exit 0, 1 test passed. `.venv\Scripts\python.exe -m py_compile db.py speaking\repository.py tests\test_speaking.py` — exit 0.
- Test behavior: created a separate DB below `.testdata/speaking`, wrote a legacy paper sentinel, created a Speaking practice session and answer through the repository, closed the connection, called DB initialization again, reopened the DB, and verified the records and JSON snapshots. The legacy table-name set and sentinel row remained unchanged.
- Save verification: passed after a database close/reopen and repeated schema initialization.
- Production data: `user-data/db/app.sqlite3` was not used by this test and was not modified.
- Limitation: only the new isolated repository test was run. The old full suite still has its separately recorded baseline import failure in Flask/Click due to the Python `_ctypes` DLL.
- Next target: F04.
