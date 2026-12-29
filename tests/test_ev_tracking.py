# -*- coding: utf-8 -*-
"""期待値がいちばん高い印の馬の仮想成績（ev_tracking.py、2026-12-29）。"""

from datetime import date

import pytest

import bets
import ev_tracking
import review

DAY = date(2027, 1, 9)
RID = '202706010311'


def _sheet(**extra):
    return bets.parse_sheet({'date': str(DAY), 'races': [{
        'race_id': RID, 'name': 'テストS',
        'marks': [{'mark': '◎', 'umaban': 1}, {'mark': '○', 'umaban': 2}, {'mark': '▲', 'umaban': 3}],
        'win_probabilities': {'1': 0.4, '2': 0.25, '3': 0.1}, **extra}]})


CHECK = {RID: {'win_odds': {'1': 2.0, '2': 4.0, '3': 5.0, '4': 50.0}}}   # 期待値 0.8・1.0・0.5。4は無印


def _result(winner=2, scratched=()):
    odds = {1: 2.0, 2: 5.0, 3: 5.0, 4: 40.0}
    return {'finishing_order': [{'umaban': n, 'odds': o, 'rank': 1 if n == winner else 2 + n}
                                for n, o in odds.items() if n not in scratched],
            'payouts': {'複勝': [{'combination': [2], 'yen': 180}]}}


def _blind(odds_seen=False):
    return {RID: {'odds_seen': odds_seen, 'blind_marks': [{'mark': '◎', 'umaban': 3}, {'mark': '○', 'umaban': 1}],
                  'blind_probabilities': {'1': 0.3, '2': 0.2, '3': 0.4, '4': 0.1}}}


def _collect(result, sheet=None, blind=None, check=CHECK, day=DAY):
    return ev_tracking.collect([day], lambda d: sheet or _sheet(), lambda d: check, lambda d: blind or {},
                               lambda r: result)


def test_印の馬から期待値最大を選び_確定オッズと払戻で精算する():
    r, = _collect(_result())
    assert r['honmei']['umaban'] == 1 and not r['honmei']['won']
    assert (r['ev']['umaban'], r['ev']['value']) == (2, pytest.approx(1.0))
    assert (r['ev']['win_yen'], r['ev']['place_yen']) == (500, 180)
    assert not r['has_blind']


def test_伏せた勝率は伏せた印から選ぶ():
    r, = _collect(_result(), blind=_blind())
    assert r['blind_ev']['umaban'] == 3          # 0.4×5.0＝2.0。無印の4（0.1×50＝5.0）は選ばない
    r, = _collect(_result(), blind=_blind(odds_seen=True))
    assert not r['has_blind'] and r['blind_ev'] is None


def test_取消は次点に替えず数えない():
    r, = _collect(_result(winner=1, scratched=(2,)))
    assert r['ev'] is None and r['honmei']['won']


def test_対象外():
    assert _collect(_result(), sheet=_sheet(org='nar')) == []
    assert _collect(_result(), check={}) == []
    assert _collect(None) == []
    assert _collect(_result(), day=date(2026, 12, 27)) == []
    assert len(_collect(_result(), sheet=_sheet(skip_reason='客観：近走なし'))) == 1


def _records(pattern, n=300):
    return [{'has_blind': True, 'honmei': None, 'ev': None, 'blind_ev': {
        'won': pattern(i), 'p': 0.1, 'odds': 8.0, 'value': 1.2, 'win_yen': 800 * pattern(i), 'place_yen': 0}}
        for i in range(n)]


def test_判定は300Rで1回だけ():
    good = _records(lambda i: i % 7 == 0)        # 43勝／見込み30
    assert not ev_tracking.judge(good[:299])['ready']
    assert ev_tracking.judge(good)['passed']
    assert ev_tracking.judge(good + _records(lambda i: False, 100)) == {**ev_tracking.judge(good), 'races': 400}
    assert not ev_tracking.judge(_records(lambda i: i % 10 == 0))['passed']
    assert not ev_tracking.judge(_records(lambda i: i < 45))['passed']      # 前半だけ


def test_週次レビューに載る():
    assert '0R / 300R' in '\n'.join(ev_tracking.render_lines([]))
    text = '\n'.join(ev_tracking.render_lines(_collect(_result(), blind=_blind())))
    assert '| 期待値最大（本番の勝率） | 1 | 1 / 0.2 |' in text and '期待値最大（伏せた勝率）' in text
    assert review.render_ev(None) == []
    assert '仮想：期待値' in review.render_ev(ev_tracking.render_lines([]))[0]
