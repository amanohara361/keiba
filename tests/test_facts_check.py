# -*- coding: utf-8 -*-
"""◎の大事な事実を理由で扱ったかの点検（2026-12-22）。"""

from datetime import date

import pytest

import bets
import facts_check as fc
import facts_sheet

DAY = date(2026, 12, 26)


def _entry(num=5, **kw):
    e = {'umaban': num, 'jockey': '高倉稜', 'kinryo': 55,
         'going_record': {'良': [1, 0, 0, 0]},
         'recent': [{'jockey': '武豊', 'kinryo': 55}]}
    return {**e, **kw}


def _card(*entries, going='良'):
    return {'going': going, 'surface': '芝', 'distance': 1200, 'entries': list(entries)}


def _race(**kw):
    raw = {'race_id': '202607040509', 'name': 'テストS',
           'marks': [{'mark': '◎', 'umaban': 5}, {'mark': '○', 'umaban': 11}], **kw}
    return bets.parse_sheet({'date': str(DAY), 'races': [raw]}).races[0]


def _reason(text):
    return [{'umaban': 5, 'category': 'その他', 'reason': text}]


def test_乗り替わりに触れていない本命は止まる():
    found = fc.check_race(_race(), _card(_entry()), DAY)
    assert [(n, k) for n, k, _, _ in found] == [(5, '乗り替わり')]
    assert fc.has_problem(found)


@pytest.mark.parametrize('kw', [
    {'win_reasons': _reason('武豊から高倉稜への乗り替わり')},
    {'fact_checks': [{'umaban': 5, 'fact': '乗り替わり', 'reason': '単勝に織り込み済みとみる'}]},
])
def test_触れていれば通る(kw):
    found = fc.check_race(_race(**kw), _card(_entry()), DAY)
    assert found and not fc.has_problem(found)


@pytest.mark.parametrize('ack', [
    {'umaban': 5, 'fact': '乗り替わり', 'reason': '済み'},
    {'umaban': 5, 'fact': '斤量', 'reason': '単勝に織り込み済みとみる'},
    {'umaban': 11, 'fact': '乗り替わり', 'reason': '単勝に織り込み済みとみる'},
])
def test_中身の無い記入や別の事実別の馬では通らない(ack):
    assert fc.has_problem(fc.check_race(_race(fact_checks=[ack]), _card(_entry()), DAY))


def test_四つの事実を拾う():
    e = _entry(kinryo=57, blinker_change='on')
    assert [k for k, _ in fc.key_facts(e, _card(e, going='稍重'))] == ['乗り替わり', '馬場', '斤量', 'ブリンカー']


def test_馬場は経験の無さに触れたときだけ通る():
    e = _entry(jockey='武豊')
    card = _card(e, going='稍重')
    assert fc.has_problem(fc.check_race(_race(win_reasons=_reason('重賞は初めて')), card, DAY))
    assert not fc.has_problem(fc.check_race(_race(win_reasons=_reason('稍重は経験なし')), card, DAY))


def test_成績が一部だけの馬は経験なしと決めつけない():
    e = _entry(jockey='武豊', going_record_partial=True)
    card = _card(e, going='稍重')
    assert '経験なし' not in facts_sheet.going_text(e, '稍重')
    assert '不明' in facts_sheet.going_text(e, '稍重')
    assert fc.check_race(_race(), card, DAY) == []


def test_本命以外と地方と開始前は見ない():
    assert fc.check_race(_race(), _card(_entry(num=11)), DAY) == []
    assert fc.check_race(_race(org='nar'), _card(_entry()), DAY) == []
    assert fc.check_race(_race(), _card(_entry()), date(2026, 12, 20)) == []
    assert fc.check_race(_race(), None, DAY) == []


def test_欄は保存しても残り_種類の間違いは弾く():
    ack = [{'umaban': 5, 'fact': '馬場', 'reason': '血統から問題ないとみる'}]
    assert _race(fact_checks=ack).to_dict()['fact_checks'] == ack
    with pytest.raises(bets.BetsError):
        _race(fact_checks=[{'umaban': 5, 'fact': '天気', 'reason': 'x'}])


def test_別の芝ダの成績しか無ければ経験なしとして扱う():
    e = _entry(jockey='武豊', going_record={'重': [1, 0, 0, 0]},
               going_record_by_surface={'ダート': {'重': [1, 0, 0, 0]}})
    assert [k for k, _ in fc.key_facts(e, _card(e, going='重'))] == ['馬場']
