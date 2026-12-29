# -*- coding: utf-8 -*-
"""中央の主観の見送りを止める点検（2026-12-29）。"""

from datetime import date

import pytest

import bets
import skip_check

DAY = date(2027, 1, 4)


def _race(**extra):
    return bets.parse_sheet({'date': str(DAY), 'races': [{
        'race_id': '202706010111', 'name': 'テストS',
        'marks': [{'mark': '◎', 'umaban': 1}], **extra}]}).races[0]


@pytest.mark.parametrize('extra', [
    {'skip_reason': '上位5頭が拮抗した混戦'},
    {'skip_reason': '客観：'},
    {'note': '全体に見送り寄り'},
])
def test_subjective_skip_is_problem(extra):
    assert skip_check.check_race(_race(**extra), DAY)


@pytest.mark.parametrize('extra', [
    {},
    {'skip_reason': '客観：カードに近走が無い馬が4頭いて◎を決められない'},
    {'note': '混戦。9番は減点方式で見送り'},
    {'org': 'nar', 'skip_reason': '2頭より下が混戦'},
])
def test_allowed(extra):
    assert skip_check.check_race(_race(**extra), DAY) is None


def test_old_days_are_not_checked():
    assert skip_check.check_race(_race(skip_reason='混戦'), date(2026, 12, 27)) is None


def test_show_counts_it_as_problem(monkeypatch, capsys):
    import make_bets
    race = _race(skip_reason='混戦')
    sheet = bets.parse_sheet({'date': str(DAY), 'races': [race.to_dict()]})
    monkeypatch.setattr(make_bets.bets, 'load_sheet', lambda day: sheet)
    assert make_bets.show(DAY) > 0
    assert '主観の見送りは中央ではしない' in capsys.readouterr().out
