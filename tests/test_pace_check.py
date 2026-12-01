# -*- coding: utf-8 -*-
"""展開の分岐（pace_scenarios）の読み込みと点検（2026-12-01）。"""

from datetime import date

import pytest

import bets
import make_bets
import pace_check
from bets import BetSheet, BetsError

DAY = date(2026, 12, 5)
OLD_DAY = date(2026, 11, 30)


def _raw(pace=None, partners=None):
    raw = {
        'race_id': '202605050911',
        'name': 'テストS',
        'marks': [{'mark': '◎', 'umaban': 3}, {'mark': '○', 'umaban': 4},
                  {'mark': '▲', 'umaban': 16}],
        'partners': partners if partners is not None else [{'umaban': 7, 'reason': '差し'}],
        'win_probabilities': {'3': 0.3},
    }
    if pace is not None:
        raw['pace_scenarios'] = pace
    return raw


def _race(pace=None, partners=None):
    sheet = bets.parse_sheet({'date': str(DAY), 'races': [_raw(pace, partners)]})
    return sheet.races[0]


FULL = [
    {'case': '本線', 'leader': [16], 'favored': [3, 4], 'note': ''},
    {'case': '速い', 'leader': [16, 1], 'favored': [7], 'note': ''},
    {'case': '遅い', 'leader': [5], 'favored': [16], 'note': ''},
]


def test_3つそろって印にいれば問題なし():
    assert pace_check.check_race(_race(FULL), DAY) == []


def test_欄が無ければ問題():
    found = pace_check.check_race(_race(), DAY)
    assert pace_check.has_problem(found)
    assert 'pace_scenarios' in found[0][1]


def test_遅い側が欠けたら問題():
    found = pace_check.check_race(_race(FULL[:2]), DAY)
    assert pace_check.has_problem(found)
    assert any('「遅い」がありません' in t for _, t in found)


def test_遅いに先頭の馬が無ければ問題():
    pace = FULL[:2] + [{'case': '遅い', 'favored': [16]}]
    found = pace_check.check_race(_race(pace), DAY)
    assert any('leader' in t for _, t in found)


def test_浮く馬が印にもpartnersにもいなければ問題():
    pace = FULL[:1] + [{'case': '速い', 'favored': [8, 9]}] + FULL[2:]
    found = pace_check.check_race(_race(pace), DAY)
    assert pace_check.has_problem(found)
    assert any('8・9' in t for _, t in found)


def test_印に入れない理由を書けば通す():
    pace = FULL[:1] + [{'case': '速い', 'favored': [8], 'note': '8は着差2.0秒で力が足りない'}] + FULL[2:]
    found = pace_check.check_race(_race(pace), DAY)
    assert not pace_check.has_problem(found)
    assert found[0][0] == pace_check.OK


def test_欄ができる前の日は見ない():
    assert pace_check.check_race(_race(), OLD_DAY) == []


def test_知らないcaseは読み込みで落とす():
    with pytest.raises(BetsError):
        _race([{'case': 'ハイ', 'favored': [1]}])


def test_保存して読み直しても残る():
    race = _race(FULL)
    again = bets.parse_sheet({'date': str(DAY), 'races': [race.to_dict()]}).races[0]
    assert again.pace_scenarios == race.pace_scenarios


def test_showは分岐の欠けを問題として数える(monkeypatch, capsys):
    sheet = BetSheet(date=DAY, races=[_race()], source='cloud')
    monkeypatch.setattr(make_bets.bets, 'load_sheet', lambda day: sheet)
    assert make_bets.show(DAY) == 1
    assert '展開の分岐' in capsys.readouterr().out


def test_showは分岐がそろえば問題なし(monkeypatch, capsys):
    sheet = BetSheet(date=DAY, races=[_race(FULL)], source='cloud')
    monkeypatch.setattr(make_bets.bets, 'load_sheet', lambda day: sheet)
    monkeypatch.setattr(make_bets.unmarked_check, 'load_card_race', lambda *a, **k: None)
    assert make_bets.show(DAY) == 0
