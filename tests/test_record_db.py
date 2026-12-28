#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""検算とオッズの記録を DB に写す処理（record_db.py）。ネットワークには接続しない。"""

import io
import json
import os
import sys
import urllib.error

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import record_db  # noqa: E402

DAY = '2026-12-27'
SNAP1 = {'taken_at': '2026-12-27T07:16+09:00', 'updated': '7時16分', 'horses': {'1': [4.8, 2.0, 2.8]}}
SNAP2 = {'taken_at': '2026-12-27T15:07+09:00', 'updated': '15時07分', 'horses': {'1': [4.4, 1.9, 2.6]}}


class FakeDb:
    """受け口と同じ約束（同じ鍵は中身が違うときだけ直す）で動く偽物。"""

    def __init__(self):
        self.rows = {}

    def write(self, rows):
        changed = 0
        for body in record_db.batches(rows):
            for r in json.loads(body):
                key = (r['kind'], r['day'], r['at'], r['race_id'])
                if self.rows.get(key) != r['payload']:
                    self.rows[key] = r['payload']
                    changed += 1
        return changed

    def read(self, kind, day):
        return {k[2:]: json.loads(v) for k, v in self.rows.items() if k[:2] == (kind, day)}


def put(root, folder, data):
    path = root / 'data' / folder
    path.mkdir(parents=True, exist_ok=True)
    (path / f'{DAY}.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


@pytest.fixture
def root(tmp_path):
    put(tmp_path, 'checks', [
        {'checked_at': 'A', 'races': [{'race_id': '1', 'blocked': False}, {'race_id': '2', 'blocked': True}]},
        {'checked_at': 'B', 'races': []}])
    put(tmp_path, 'place_odds', {'1': {'start': '15:40', 'first': SNAP1, 'last': SNAP1}})
    put(tmp_path, 'morning_odds', {'date': DAY, 'fetched_at': 'M', 'races': {'1': {'win_odds': {'1': 4.4}}}})
    return tmp_path


def test_写すと一致し二度目は何も変えない(root):
    db = FakeDb()
    record_db.sync(db, [DAY], root)
    assert record_db.verify(db, [DAY], root)
    before = dict(db.rows)
    record_db.sync(db, [DAY], root)
    assert db.rows == before


def test_レースの無い検算の回も残る(root):
    rows = record_db.load_rows('check', DAY, root)
    assert rows[('B', '')]['payload'] == {'checked_at': 'B', 'race_ids': []}
    assert rows[('A', '')]['payload']['race_ids'] == ['1', '2']


def test_gitで上書きされた途中のオッズはDBに残り照合は通る(root):
    db = FakeDb()
    record_db.sync(db, [DAY], root)
    put(root, 'place_odds', {'1': {'start': '15:40', 'first': SNAP2, 'last': SNAP2}})
    record_db.sync(db, [DAY], root)
    assert len(db.read('place_odds', DAY)) == 2
    assert record_db.verify(db, [DAY], root)


@pytest.mark.parametrize('kind,key,payload', [
    ('check', ('A', '1'), '{"race_id":"1","blocked":true}'),
    ('check', ('Z', ''), '{}'),
    ('place_odds', (SNAP1['taken_at'], '1'), '{}'),
])
def test_食い違いを見つける(root, kind, key, payload):
    db = FakeDb()
    record_db.sync(db, [DAY], root)
    db.rows[(kind, DAY, *key)] = payload
    assert not record_db.verify(db, [DAY], root)


def test_DBに無い行を見つける(root):
    db = FakeDb()
    record_db.sync(db, [DAY], root)
    del db.rows[('morning_odds', DAY, 'M', '1')]
    assert not record_db.verify(db, [DAY], root)


def test_送る量を分けても行は落ちない():
    rows = [record_db._row('check', DAY, str(i), '', {'x': 'あ' * 50}) for i in range(20)]
    bodies = list(record_db.batches(rows, max_bytes=1000))
    assert len(bodies) > 1 and all(len(b) <= 1100 for b in bodies)
    assert [r['at'] for b in bodies for r in json.loads(b)] == [str(i) for i in range(20)]


def test_読み戻しはページをまたぐ(monkeypatch):
    pages = [{'rows': [{'at': 'A', 'race_id': '1', 'payload': '{}'}], 'more': True},
             {'rows': [{'at': 'B', 'race_id': '', 'payload': '{}'}], 'more': False}]
    urls = []
    client = record_db.Client('https://x', get_token=lambda: 't')
    monkeypatch.setattr(client, '_call', lambda url: urls.append(url) or pages[len(urls) - 1])
    assert set(client.read('check', DAY)) == {('A', '1'), ('B', '')}
    assert 'after_at=A&after_race=1' in urls[1]


@pytest.mark.parametrize('code,calls', [(500, 3), (429, 3), (401, 1)])
def test_一時的な失敗だけやり直す(monkeypatch, code, calls):
    seen = []

    def fail(req, timeout):
        seen.append(req)
        raise urllib.error.HTTPError(req.full_url, code, 'x', {}, io.BytesIO(b'{}'))
    monkeypatch.setattr(record_db.urllib.request, 'urlopen', fail)
    client = record_db.Client('https://x', get_token=lambda: 't', sleep=lambda s: None)
    with pytest.raises(record_db.DbError):
        client.read('check', DAY)
    assert len(seen) == calls


def test_URLが未設定なら何もしない(monkeypatch, capsys):
    monkeypatch.delenv('RECORD_DB_URL', raising=False)
    monkeypatch.setattr(record_db, 'DB_URL', '')
    assert record_db.main(['sync']) == 0
    assert '未設定' in capsys.readouterr().out


def test_Actionsの外で動かしたら失敗を知らせる(monkeypatch, capsys):
    monkeypatch.setenv('RECORD_DB_URL', 'https://x')
    monkeypatch.delenv('ACTIONS_ID_TOKEN_REQUEST_URL', raising=False)
    assert record_db.main(['verify', '--since', DAY]) == 1
    assert '身分証' in capsys.readouterr().err
