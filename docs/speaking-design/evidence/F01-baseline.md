# F01 — Baseline and isolated test data

- Status: PASS.
- Goal: record the current test baseline and production data path, and establish a separate speaking test-data directory without clearing user data.
- Files changed: `docs/speaking-design/IMPLEMENTATION_STATUS.md`; `.testdata/speaking/README.md`.
- Production data path: `user-data/db/app.sqlite3` (from `app.py`'s `default_data_dir()` and `DB_PATH` configuration). It was not opened for writing or modified during F01.
- Isolated test data path: `.testdata/speaking/`; reserved for `create_app(data_dir=..., seed_demo=False)` and local speaking tests. Existing unrelated entries in `.testdata/` were left untouched.
- Baseline command: `.venv\Scripts\python.exe -m unittest discover -s tests -v`.
- Actual result: exit code 1 before any tests ran. `test_core` failed to import because Python 3.13 could not load `_ctypes` (`ImportError: DLL load failed while importing _ctypes`). The failure occurred while importing Flask/Click, before application tests; `Ran 1 test`, `FAILED (errors=1)`.
- Evidence: command output captured in the implementation session on 2026-11-15; exact error is `ImportError: DLL load failed while importing _ctypes` from `E:\anaconda3\Lib\ctypes\__init__.py`.
- Manual steps: verified `app.py` selects `user-data` as the Windows default and derives `db/app.sqlite3`; created only the ignored, isolated `.testdata/speaking/` directory and its README. No real question bank or user database was cleared.
- Limitation: the existing test suite cannot currently run until the configured Python runtime's `_ctypes` DLL issue is resolved or a working project interpreter is available.
- Next target: F02.
