# F02 — Same-app navigation and route

- Status: PASS.
- Goal: add a Speaking entry and route in the existing application, while keeping the existing question bank reachable.
- Files changed: `static/js/ui.js`, `static/js/app.js`.
- Behavior: the existing shell now has a “口语练习” link to `#/speaking`; the route renders an in-app Speaking landing page and keeps the existing shell navigation.
- Automated validation: opened the already-running application at `http://127.0.0.1:8787/#/speaking` in the connected Edge browser. It rendered the “口语练习” heading, target 7.0, practice modes, local-data label, and empty-library state. Then selected the shell’s “题库” link; the URL changed to `#/papers` and the existing paper list rendered, including Reading counts. This is an actual browser check, not a mocked route test.
- Manual steps performed: opened the route in a new verification tab; clicked “题库”; observed the old question-bank page. The original launcher targets port 8787 and detected the already-running app via `/api/health`; no second service was started.
- Evidence log: this file records the browser result. The page was not saved as a screenshot artifact.
- Save verification: not applicable; F02 adds only a route and navigation entry.
- Limitation: server restart through `open.cmd` was not performed because an existing healthy instance was already listening; static modules were served by that instance. Backend schema changes are F03.
- Next target: F03.
