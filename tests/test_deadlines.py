# -*- coding: utf-8 -*-
"""期限つきの宿題（deadlines.py、2026-12-15）。"""

import json
from datetime import date

import deadlines

TODAY = date(2026, 12, 15)


def _write(tmp_path, items):
    p = tmp_path / 'deadlines.json'
    p.write_text(json.dumps({'items': items}, ensure_ascii=False), encoding='utf-8')
    return str(p)


def test_overdue_and_soon(tmp_path):
    items = deadlines.load(_write(tmp_path, [
        {'due': '2026-12-08', 'what': 'xhigh の判定', 'source': 'CLAUDE.md', 'done': None},
        {'due': '2026-12-20', 'what': '2週目', 'source': '決定ログ', 'done': None},
        {'due': '2027-01-31', 'what': '先の話', 'source': '決定ログ', 'done': None},
        {'due': '2026-12-01', 'what': '片付いた', 'source': '決定ログ', 'done': '2026-12-02 済'},
    ]))
    lines = deadlines.report_lines(TODAY, items)
    text = '\n'.join(lines)
    assert '期限切れの宿題 1件' in text and '7日超過' in text and 'xhigh の判定' in text
    assert '7日以内が期限の宿題 1件' in text and '2週目' in text
    assert '先の話' not in text and '片付いた' not in text


def test_nothing_due(tmp_path):
    items = deadlines.load(_write(tmp_path, [
        {'due': '2027-01-31', 'what': '先の話', 'source': '', 'done': None}]))
    assert deadlines.report_lines(TODAY, items) == []


def test_unreadable_file_is_reported(tmp_path):
    assert deadlines.load(str(tmp_path / 'none.json')) is None
    assert '読めません' in deadlines.report_lines(TODAY, None)[0]


def test_bad_date_is_skipped(tmp_path):
    items = deadlines.load(_write(tmp_path, [{'due': 'いつか', 'what': 'x'}]))
    assert items == []


def test_repository_file_loads():
    items = deadlines.load()
    assert items, 'data/deadlines.json が読めない・空'
    assert all(i['what'] for i in items)
