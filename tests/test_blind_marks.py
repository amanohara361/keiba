# -*- coding: utf-8 -*-
"""オッズを伏せた印の影の記録（blind_marks.py・blind_edge.py、2026-12-28）。"""

import io
import json
import math
import os
import random
import subprocess
from datetime import date, datetime
from types import SimpleNamespace

import pytest

import bet_rebuild
import blind_edge
import blind_marks
import facts_sheet

DAY = date(2027, 1, 9)
RID = '202706010111'


def _card():
    recent = [{'date': '2026/12/01', 'ninki': 7, 'odds': 31.4, 'jockey': '津村', 'surface': '芝', 'last3f': 34.0}]
    return {'races': [
        {'race_id': RID, 'venue': '中山', 'race_no': 11, 'name': 'テストS', 'candidate': True, 'surface': '芝',
         'distance': 2000, 'conditions': {'going': '良'}, 'odds': {'win_odds': {'1': 98.7}, 'ninki': {'1': 3}},
         'screening': {'reasons': ['上位人気が割れている']}, 'close_rivals': [{'umaban': 2, 'odds': 98.7}],
         'new_odds_field': 98.7,
         'entries': [{'umaban': n, 'name': f'馬{n}', 'jockey': '津村', 'recent': recent, 'win_odds': 98.7}
                     for n in (1, 2, 3)]},
        {'race_id': '202706010101', 'venue': '中山', 'race_no': 1, 'candidate': False, 'entries': []},
        {'race_id': '202706020111', 'venue': '京都', 'race_no': 11, 'candidate': True, 'entries': []},
    ]}


def _payload(**over):
    race = {'race_id': RID, 'odds_seen': False,
            'blind_marks': [{'mark': '◎', 'umaban': 2}, {'mark': '○', 'umaban': 1}],
            'blind_probabilities': {'1': 0.3, '2': 0.5, '3': 0.2},
            'materials': [{'umaban': 2, 'category': '馬場', 'direction': '+', 'strength': 2, 'reason': 'x'}]}
    return {'races': [{**race, **over}]}


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(facts_sheet, 'load_card', lambda day: _card())
    monkeypatch.setattr(bet_rebuild, 'load_reference_odds', lambda day: {
        RID: {'win_odds': {1: 2.0, 2: 4.0, 3: 98.7}, 'source': 'jra_official', 'at': '7:01'}})
    monkeypatch.setattr(blind_marks, 'BLIND_DIR', str(tmp_path / 'blind'))
    monkeypatch.setattr(blind_marks.tempfile, 'gettempdir', lambda: str(tmp_path))
    monkeypatch.setenv('CLAUDE_EFFORT', 'xhigh')
    return tmp_path


def _seal(tmp_path, payload):
    f = tmp_path / 'out.json'
    f.write_text(json.dumps(payload), encoding='utf-8')
    return blind_marks.main(['seal', '2027-01-09', '--venue', '中山', str(f)])


def _record():
    return blind_marks.load_record(blind_marks.record_path(DAY, '中山'))


def test_openは候補レースだけを当日のオッズと人気なしで出す(env, capsys):
    assert blind_marks.main(['open', '2027-01-09', '--venue', '中山']) == 0
    out = capsys.readouterr().out
    text = (env / 'keiba_blind' / '2027-01-09_中山.json').read_text(encoding='utf-8')
    for s in (out, text):
        assert '98.7' not in s and '割れている' not in s
    card = json.loads(text)
    assert [r['race_id'] for r in card['races']] == [RID]
    assert card['races'][0]['entries'][0]['recent'][0]['odds'] == 31.4  # 近走の人気・オッズは過去の事実なので残す


def test_sealが通るまでオッズは出ない(env, capsys):
    assert _seal(env, _payload(blind_probabilities={'1': 0.3, '2': 0.7})) == 1
    got = capsys.readouterr()
    assert '98.7' not in got.out + got.err and _record() is None
    assert _seal(env, _payload()) == 0
    assert '3:98.7' in capsys.readouterr().out


def test_sealした後は書き直せない(env):
    assert _seal(env, _payload()) == 0
    before = _record()
    assert _seal(env, _payload(blind_probabilities={'1': 0.1, '2': 0.8, '3': 0.1})) == 1
    assert _record() == before


def test_係数0の影の勝率は朝の市場と同じ(env):
    _seal(env, _payload())
    market = _record()['races'][RID]['market']
    assert market['shadow_probabilities'] == market['market_probabilities']
    assert market['market_probabilities']['1'] == pytest.approx(0.5 / (0.5 + 0.25 + 1 / 98.7), abs=1e-4)


@pytest.mark.parametrize('over, word', [
    ({'blind_probabilities': {'1': 0.3, '2': 0.5, '3': 0.1}}, '合計'),
    ({'blind_probabilities': {'1': 0.3, '2': 0.7, '3': 0}}, '以上'),
    ({'blind_probabilities': {'1': 0.3, '2': 0.5, '3': float('nan')}}, '以上'),
    ({'blind_marks': [{'mark': '◎', 'umaban': 1}]}, '最上位'),
    ({'blind_marks': []}, '必ず1頭'),
    ({'materials': [{'umaban': 2, 'category': '馬場', 'reason': 'x'}]}, 'direction'),
    ({'odds_seen': None}, 'odds_seen'),
    ({'race_id': '1'}, '対象でない'),
])
def test_形が違えば通さない(over, word):
    with pytest.raises(blind_marks.BlindError, match=word):
        blind_marks.validate(_payload(**over), blind_marks.select_races(_card(), '中山'))


def test_書いていないレースがあれば通さない():
    with pytest.raises(blind_marks.BlindError, match='書いていない'):
        blind_marks.validate({'races': []}, blind_marks.select_races(_card(), '中山'))


def test_skipは理由を残してオッズを出す(env, capsys):
    assert blind_marks.main(['skip', '2027-01-09', '--venue', '中山', '--reason', '時間切れ']) == 0
    assert '3:98.7' in capsys.readouterr().out
    assert _record()['runs'][0]['skipped'] == '時間切れ' and blind_marks.load_day(DAY) == {}


def test_モデルの版はフックから_無ければ不明のまま(env, capsys):
    _seal(env, _payload())
    out = capsys.readouterr().out
    run = _record()['runs'][0]
    assert (run['model'], run['effort'], run['source']) == ('不明', 'xhigh', 'env')
    assert any(s.startswith('⚠') and '不明' in s for s in blind_marks.status_lines(DAY, [RID]))
    event = {'tool_response': {'stdout': out}, 'model': 'claude-opus-5-6', 'effort': {'level': 'high'}, 'agent_id': 'a1'}
    assert blind_marks.record_run_settings(event) == ('2027-01-09_中山.json', 0)
    run = blind_marks.load_day(DAY)[RID]['run']
    assert (run['model'], run['effort'], run['source'], run['agent_id']) == ('claude-opus-5-6', 'high', 'hook', 'a1')
    assert [s[0] for s in blind_marks.status_lines(DAY, [RID])] == ['✓']


def test_フックは関係ない入力や壊れた入力でも0で終わる(env, monkeypatch):
    for text in ('こわれた', '{}', json.dumps({'tool_response': '[blind-run:../x.json#0]', 'model': 'm'})):
        monkeypatch.setattr('sys.stdin', io.StringIO(text))
        assert blind_marks.main(['hook']) == 0
    root = blind_marks.ROOT
    done = subprocess.run([os.path.join(root, '.claude/hooks/blind-run.sh')], input='{"tool_response": "[blind-run:無い.json#0]"}',
                          text=True, env={**os.environ, 'CLAUDE_PROJECT_DIR': root}, capture_output=True)
    assert (done.returncode, done.stdout) == (0, '')


def test_記録の無いレースと壊れたファイルは知らせるだけ(env):
    assert '記録が無い' in blind_marks.status_lines(DAY, [RID])[0]
    assert blind_marks.status_lines(date(2026, 12, 27), [RID]) == []  # 始める前の日には出さない
    os.makedirs(blind_marks.BLIND_DIR)
    with open(blind_marks.record_path(DAY, '中山'), 'w') as f:
        f.write('{')
    assert '読めません' in blind_marks.status_lines(DAY)[0]


# ---- 判定 ----

def _result(odds, winner):
    return {'finishing_order': [{'umaban': n, 'odds': o, 'rank': 1 if n == winner else 2} for n, o in odds.items()]}


def _blind(p, odds_seen=False):
    top = max(p, key=p.get)
    return {'odds_seen': odds_seen, 'blind_marks': [{'mark': '◎', 'umaban': top}], 'materials': [],
            'blind_probabilities': {str(k): v for k, v in p.items()}, 'run': {'model': 'm', 'effort': 'xhigh'}}


def _collect(blind, results, day=DAY):
    return blind_edge.collect([day], lambda d: blind, lambda d: None, results.get)


def test_判定に使えないレースは外す():
    p, odds = {1: 0.6, 2: 0.4}, {1: 2.0, 2: 3.0}
    dead = _result(odds, 1)
    dead['finishing_order'][1]['rank'] = 1
    blind = {'a': _blind(p), 'b': _blind(p, odds_seen=True), 'c': _blind(p), 'd': _blind(p), 'e': _blind(p),
             'f': _blind({**p, 3: 0.1})}
    results = {'a': _result(odds, 1), 'b': _result(odds, 1), 'c': dead, 'e': _result({**odds, 9: 5.0}, 1),
               'f': _result(odds, 1)}
    got = _collect(blind, results)
    assert [r['race_id'] for r in got] == ['a', 'f']      # d は結果なし、e は勝率の無い馬が出走、f は3番が取消
    assert got[0]['final'][1] == pytest.approx(0.6)
    assert _collect(blind, results, day=date(2026, 12, 27)) == []


def _simulate(alpha, n=300, seed=1):
    """勝率 ∝ 確定オッズ × 伏せた勝率^α のとおりに勝ち馬を決めた架空のレース。"""
    rng = random.Random(seed)
    records = []
    for i in range(n):
        def draw():
            raw = [math.exp(rng.gauss(0, 1)) for _ in range(10)]
            return {k: v / sum(raw) for k, v in enumerate(raw, 1)}
        final, blind = draw(), draw()
        w = [final[k] * blind[k] ** alpha for k in final]
        winner = rng.choices(list(final), w)[0]
        records.append({'day': DAY, 'race_id': str(i), 'winner': winner, 'final': final, 'blind': blind, 'scores': {},
                        'odds': {k: 0.8 / v for k, v in final.items()}, 'blind_honmei': max(blind, key=blind.get),
                        'honmei': max(final, key=final.get), 'model': 'm', 'effort': 'xhigh'})
    return records


def test_上乗せがあれば合格_無ければ不合格():
    good = blind_edge.judge(_simulate(0.5))
    assert good['passed'] and good['ci'][0] < 0.5 < good['ci'][1]
    assert not blind_edge.judge(_simulate(0.0))['passed']
    assert not blind_edge.judge(_simulate(-0.5))['passed']


def test_届くまでαを出さず_届いたら先頭300Rだけで決める():
    records = _simulate(0.5, n=320)
    text = '\n'.join(blind_edge.render_lines(records[:299]))
    assert '対象 299R / 300R' in text and 'α =' not in text
    assert blind_edge.judge(records) == {**blind_edge.judge(records[:300]), 'races': 320}
    assert '判定：合格' in '\n'.join(blind_edge.render_lines(records))


def test_材料の係数を入れると向きどおりに動く():
    m = [{'umaban': 1, 'category': '馬場', 'direction': '-', 'strength': 2}]
    p = blind_edge.shadow_probabilities({1: 0.5, 2: 0.5}, m, {'馬場': 0.1})
    assert p[1] < 0.5 and sum(p.values()) == pytest.approx(1)
    assert set(blind_edge.COEFS.values()) <= {0.0}


def test_0件でも週次レビューの行は作れる():
    assert '対象 0R / 300R' in '\n'.join(blind_edge.render_lines([]))
