# F08 — Reference ideas, examples, bilingual view, and audio

- Status: PASS.
- Goal: display source ideas and Band 6/7 source examples on demand, switch English/Chinese, play local source audio, and give an honest empty state when no source material exists.
- Files changed: `speaking/repository.py`, `speaking/routes.py`, `static/js/speaking/library.js`, `static/style.css`, `tests/test_speaking.py`.
- Automated tests: `.venv\Scripts\python.exe -m unittest discover -s tests -p test_speaking.py -v` — 7 tests passed. Added detail serialization coverage for bilingual ideas, local audio URLs, absent audio, and missing references. `node --check static/js/speaking/library.js` and Python compilation passed.
- Actual corpus verification, read-only SQLite: 642 questions; 625 with source ideas; 17 without. All 3,738 non-null Band 6/7 audio references resolved to imported asset rows and existing local files.
- Actual API verification on question `aitingxie:speaking:1180` (Shopping): detail returned 3 ideas with both `en` and `zh`; question, Band 6, and Band 7 audio URLs each returned HTTP 200 with `audio/mpeg` and non-empty bytes (29,532 / 336,732 / 434,172 bytes). Response contained no user score field. Missing question returned HTTP 404.
- Browser check against current code and actual local corpus: searched `Do you like shopping?`, expanded the source material, read the three Chinese ideas and both source examples per idea, toggled to English and verified English headings and sample text, and confirmed seven native audio controls point to `/api/speaking/media/...`. Each Band label explicitly says the source label is not the learner's score. A real Part 2 item with no reference showed “暂无来源参考，仍可直接练习。” The temporary server only served GET requests and was stopped; no personal user fields were changed.
- Limitation: browser control inspection verified the local MP3 routes and player controls; it did not measure audible speaker output. The media route itself returned real MP3 bytes. F05 records the speaker-output limitation separately.
- Next target: F09.
