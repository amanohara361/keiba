# -*- coding: utf-8 -*-
"""検算ページに出す結果（day_results.py）のテスト。ネットワークには出ない。"""

import json
import os
import sys
from datetime import date, datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bets  # noqa: E402
import day_results  # noqa: E402
from bets import Bet, BetSheet, RaceBets  # noqa: E402

DAY = date(2027, 1, 5)
RESULT = {'finishing_order': [{'rank': 1, 'umaban': 3, 'name': 'カチウマ', 'ninki': 2},
                              {'rank': 2, 'umaban': 1, 'name': 'ニチャク'}, {'rank': 3, 'umaban': 2, 'name': 'サンチャク'},
                              {'rank': 4, 'umaban': 4, 'name': 'ヨンチャク'}],
          'non_finishers': [{'umaban': 5, 'status': '取消'}, {'umaban': 6, 'status': '中止'}],
          'payouts': {'単勝': [{'combination': [3], 'yen': 450}],
                      '複勝': [{'combination': [3], 'yen': 150}, {'combination': [1], 'yen': 120}],
                      '馬単': [{'combination': [3, 1], 'yen': 900}]}}


def _race(rid='202706010101', start='15:00', bet_list=(), org='jra', mark=3):
    return RaceBets(rid, 'テストS', start, [{'mark': '◎', 'umaban': mark}], list(bet_list), org=org)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))
    return tmp_path


def _update(home, races, hhmm='15:15', source=lambda race, day: RESULT):
    bets.save_sheet(BetSheet(date=DAY, races=races))
    now = datetime(2027, 1, 5, *map(int, hhmm.split(':')), tzinfo=bets.JST)
    counts = day_results.update(DAY, now, jra=source, nar_source=source, out_dir=str(home / 'out'))
    return counts, day_results.load(DAY, str(home / 'out'))


def test_着順と払戻と買い目の当たり外れを書く(home):
    race = _race(bet_list=[Bet('単勝', [3], 200), Bet('複勝', [4])])
    counts, saved = _update(home, [race])
    assert counts == (1, 0)
    got = saved['202706010101']
    assert got['top'][0] == {'rank': 1, 'umaban': 3, 'name': 'カチウマ', 'mark': '◎', 'ninki': 2}
    assert ['馬単', '3→1', 900] in got['payouts'] and got['out']['6'] == '中止'
    assert [(b['label'], b['stake'], b['back']) for b in got['bets']] == [('的中', 200, 900), ('外れ', 100, 0)]


def test_取消の馬の買い目は返還で競走中止は外れ(home):
    _, saved = _update(home, [_race(bet_list=[Bet('単勝', [5]), Bet('単勝', [6])])])
    assert [(b['label'], b['back']) for b in saved['202706010101']['bets']] == [('返還', 100), ('外れ', 0)]


def test_取りやめは全部返還(home):
    result = {'cancelled': True, 'finishing_order': [], 'payouts': {}}
    _, saved = _update(home, [_race(org='nar', bet_list=[Bet('単勝', [3])])], source=lambda r, d: result)
    assert saved['202706010101']['cancelled'] and saved['202706010101']['bets'][0]['back'] == 100


def test_発走前に止めたレースは買っていない扱い(home):
    bets.save_check_result(DAY, {'checked_at': '2027-01-05T14:48:00+09:00',
                                 'races': [{'race_id': '202706010101', 'blocked': True, 'odds_meta': {}}]})
    _, saved = _update(home, [_race(bet_list=[Bet('単勝', [3])])])
    assert saved['202706010101']['bets'] == [] and saved['202706010101']['top']


def test_発走15分後から読み取れた分は取り直さない(home):
    asked = []

    def source(race, day):
        asked.append(race.race_id)
        return RESULT

    races = [_race('202706010101', '15:00'), _race('202706010102', '15:40')]
    assert _update(home, races, '15:14', source)[0] == (0, 0) and asked == []
    _update(home, races, '15:15', source)
    _update(home, races, '15:55', source)
    assert asked == ['202706010101', '202706010102']


def test_1レース失敗しても残りは記録し未確定は書かない(home):
    def source(race, day):
        if race.race_id == '202706010101':
            raise OSError('403')
        return RESULT if race.race_id == '202706010102' else None

    counts, saved = _update(home, [_race('202706010101'), _race('202706010102'), _race('202706010103')], source=source)
    assert counts == (1, 1) and list(saved) == ['202706010102']


def test_買い目の無い中央は蓄積から読みページを取りに行かない(tmp_path, monkeypatch):
    monkeypatch.setattr(day_results.jra_bias, 'DATA', str(tmp_path))
    (tmp_path / '20270105_中山.json').write_text(json.dumps([{
        'race_id': '202706010101', '払戻': RESULT['payouts'],
        'horses': [{'着順': 1, '馬番': 3, '馬名': 'カチウマ', '人気': '2'}]}]), encoding='utf-8')
    monkeypatch.setattr(day_results.results, 'fetch_nk', lambda rid: pytest.fail('取りに行った'))
    assert day_results.fetch_jra(_race(), DAY)['finishing_order'][0]['ninki'] == 2


@pytest.mark.parametrize('today, expected', [(DAY, [('daily', None)]), (date(2027, 1, 6), [('monthly', DAY)])])
def test_地方は当日なら当日ファイル過ぎた日は月次を1度だけ読む(monkeypatch, today, expected):
    """月次ファイルの更新は午前2時頃で、当日の結果が入っていない（2026-12-31 に「まだ確定していません」が続いた）。"""
    calls = []
    monkeypatch.setattr(day_results.nar, 'today_jst', lambda: today)
    monkeypatch.setattr(day_results.nar, 'race_data',
                        lambda kind, month=None: calls.append((kind, month)) or {'horselist': [], 'payback': []})
    source = day_results.NarSource()
    for rid in ('202701054409', '202701054410'):
        assert source(_race(rid, org='nar'), DAY) is None
    assert calls == expected
