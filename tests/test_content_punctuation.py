"""Safety regressions for display-text cleaning and compatible disk reloads."""
import copy
import json
import sqlite3
import tempfile
from pathlib import Path

import pytest
import papers
from tools.audit_content_punctuation import token_selfcheck
from tools.content_punctuation import normalize_content, normalize_text
from tools.convert_aitingxie import clean_html, text_runs


def test_whitelist_quotes_and_idempotence():
    assert token_selfcheck() == 8
    for value in ["'word,' she said 'more'", "don't children's parents'", 'She said "hello," then left.']:
        assert normalize_text(value) == value
    assert normalize_text('word" text "next') == 'word "text" next'
    assert normalize_text("' text '") == "'text'"
    assert normalize_text('word\u200b ,word\ufeff\u00a0 next') == 'word, word next'
    assert normalize_text('2,4,6-trichloroanisole (TCA),which forms') == '2,4,6-trichloroanisole (TCA), which forms'


def fixture():
    return {'listening': {'parts': [], 'timeline': []},
            'reading': {'passages': [{'id': 'p1', 'groupIds': ['g1'], 'blocks': [
                {'id': 'b1', 'type': 'paragraph', 'runs': [{'type': 'text', 'text': 'Kept  exactly ,here'}]}]}]},
            'writing': {'tasks': [{'id': 'w1', 'minWords': 150, 'blocks': [
                {'id': 'wb1', 'type': 'paragraph', 'runs': [{'type': 'text', 'text': 'Write  this.'}, {'type': 'gap', 'itemId': 'i1'}]}]}]},
            'groups': [{'id': 'g1', 'instruction': 'Choose  one.', 'presentation': 'matching', 'blocks': [
                {'id': 'table', 'type': 'table', 'rows': [[{'runs': [{'type': 'text', 'text': 'visit'}, {'type': 'gap', 'itemId': 'i1'}, {'type': 'text', 'text': 'parks'}]}]]},
                {'id': 'flow', 'type': 'flowchart', 'nodes': [{'id': 'n1', 'runs': [{'type': 'text', 'text': '( step )'}]}]}],
                'items': [{'id': 'i1', 'numbers': [1], 'input': 'single', 'prompt': '1【   】', 'options': [{'id': 'A', 'text': 'Option  A'}]}]}]}


def test_highlights_tables_nodes_and_gap_boundaries():
    content = fixture()
    original = copy.deepcopy(content)
    changes, _ = normalize_content(content, {'b1', 'question:i1', 'flow'})
    assert changes
    assert content['reading'] == original['reading']
    assert content['groups'][0]['items'] == original['groups'][0]['items']
    assert content['groups'][0]['blocks'][1] == original['groups'][0]['blocks'][1]
    runs = content['groups'][0]['blocks'][0]['rows'][0][0]['runs']
    assert runs == [{'type': 'text', 'text': 'visit '}, {'type': 'gap', 'itemId': 'i1'}, {'type': 'text', 'text': ' parks'}]
    assert not normalize_content(content, {'b1', 'question:i1', 'flow'})[0]
    assert text_runs('visit$900$parks, $901$.', [1, 2], [0]) == [
        {'type': 'text', 'text': 'visit '}, {'type': 'gap', 'itemId': '__ITEM_1'},
        {'type': 'text', 'text': ' parks, '}, {'type': 'gap', 'itemId': '__ITEM_2'}, {'type': 'text', 'text': '.'}]
    assert clean_html('Name:&nbsp;    Andrea<br>9:30') == 'Name: Andrea\n9:30'
    content = fixture()
    before = copy.deepcopy(content['groups'][0]['items'])
    normalize_content(content, {'question-bank:g1:A'})
    assert content['groups'][0]['items'] == before


def test_identity_accepts_display_edits_but_rejects_structural_changes():
    before = fixture()
    corrected = copy.deepcopy(before)
    normalize_content(corrected)
    assert papers._content_identity(before) == papers._content_identity(corrected)
    mutations = [
        (('groups', 0, 'items', 0, 'options', 0, 'id'), 'B'),
        (('groups', 0, 'items', 0, 'id'), 'other'),
        (('groups', 0, 'items', 0, 'numbers'), [2]),
        (('groups', 0, 'items', 0, 'input'), 'multi'),
        (('writing', 'tasks', 0, 'id'), 'other'),
        (('writing', 'tasks', 0, 'minWords'), 250),
        (('writing', 'tasks', 0, 'blocks', 0, 'id'), 'other'),
        (('writing', 'tasks', 0, 'blocks', 0, 'runs', 1, 'itemId'), 'other'),
    ]
    for path, value in mutations:
        changed = copy.deepcopy(corrected)
        target = changed
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        assert papers._content_identity(before) != papers._content_identity(changed), path


def test_options_and_writing_actually_hot_reload_without_database_changes():
    content = fixture()
    corrected = copy.deepcopy(content)
    normalize_content(corrected)
    snapshot = {'schemaVersion': 1, 'paperId': 'example', 'version': '1', 'title': 'Example',
                'examType': 'academic', 'assets': [], **content,
                'keys': {'i1': {'kind': 'single', 'correctOptionId': 'A', 'maxScore': 1}}}
    with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(':memory:') as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript('CREATE TABLE papers(id TEXT,title TEXT); CREATE TABLE paper_versions(id INTEGER,paper_id TEXT,manifest_json TEXT,asset_root TEXT);')
        raw = json.dumps(snapshot)
        conn.execute('INSERT INTO papers VALUES(?,?)', ('example', 'Example'))
        conn.execute('INSERT INTO paper_versions VALUES(?,?,?,?)', (1, 'example', raw, 'papers/example/1'))
        root = Path(tmp) / 'papers/example/1'
        root.mkdir(parents=True)
        (root / 'review.json').write_text('{"items":{}}', encoding='utf-8')
        (root / 'content.json').write_text(json.dumps(corrected), encoding='utf-8')
        _, loaded = papers.get_paper_version(conn, 1, tmp)
        assert all(loaded[k] == corrected[k] for k in content)
        assert conn.execute('SELECT manifest_json FROM paper_versions').fetchone()[0] == raw
        assert loaded['keys'] == snapshot['keys']
