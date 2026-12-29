# -*- coding: utf-8 -*-
"""3連複「◎○の2頭軸で印へ」の仮想成績（trio_axis.py、2026-12-29）。"""

from datetime import date

import pytest

import bets
import review
import trio_axis

DAY = date(2027, 1, 9)
RID = '202706010311'
MARKS = [('◎', 3), ('○', 1), ('▲', 5), ('△', 7), ('△', 8)]


def _sheet(marks=MARKS, **extra):
    return bets.parse_sheet({'date': str(DAY), 'races': [{
        'race_id': RID, 'name': 'テストS', 'marks': [{'mark': m, 'umaban': u} for m, u in marks], **extra}]})


def _result(top3=(1, 3, 7), yen=2500, gone=(), pulled_up=(), field=9):
    """馬番の小さい順に人気。gone は取消、pulled_up は競走中止。"""
    rest = [n for n in range(1, field + 1) if n not in top3 + gone + pulled_up]
    return {'finishing_order': [{'umaban': n, 'rank': i, 'odds': 1.0 + n, 'ninki': n}
                                for i, n in enumerate(list(top3) + rest, 1)],
            'non_finishers': [{'umaban': n, 'status': '取消'} for n in gone]
            + [{'umaban': n, 'status': '中止', 'odds': 1.0 + n} for n in pulled_up],
            'payouts': {'3連複': [{'combination': sorted(top3), 'yen': yen}]}}


def _collect(result, sheet=None, **kw):
    return trio_axis.collect([DAY], lambda d: sheet or _sheet(), lambda r: result, **kw)


def test_軸2頭と残りの印の組を買い_人気順は同じ点数にする():
    r, = _collect(_result())
    assert (r['marks']['points'], r['marks']['returned']) == (3, 2500)          # 1-3-5・1-3-7・1-3-8
    assert (r['popular']['points'], r['popular']['returned']) == (3, 0)         # 1-2-3・1-2-4・1-2-5
    assert 0 < r['marks']['p'] < r['popular']['p'] < 1
    r, = _collect(_result(top3=(2, 1, 4)))
    assert (r['marks']['returned'], r['popular']['returned']) == (0, 2500)


def test_軸の片方しか来なければ外れ():
    r, = _collect(_result(top3=(3, 5, 7)))
    assert r['marks']['returned'] == 0


def test_取消は返還_競走中止は外れ():
    assert _collect(_result(gone=(3,), top3=(1, 2, 7))) == []
    assert _collect(_result(gone=(1,), top3=(2, 3, 7))) == []
    r, = _collect(_result(gone=(8,)))
    assert r['marks']['points'] == r['popular']['points'] == 2
    r, = _collect(_result(top3=(1, 2, 7), pulled_up=(3,)))
    assert (r['marks']['points'], r['marks']['returned']) == (3, 0)


def test_対象外():
    assert _collect(None) == []
    assert _collect(_result(field=7), sheet=_sheet(MARKS[:4])) == []             # 8頭未満
    assert _collect(_result(), sheet=_sheet(org='nar')) == []
    assert _collect(_result(), sheet=_sheet(MARKS[:2])) == []                    # 3頭目の印が無い
    assert _collect(_result(), sheet=_sheet([('◎', 3), ('▲', 5), ('△', 7)])) == []
    assert _collect(_result(), until=date(2027, 1, 8)) == []
    assert len(_collect(_result(), sheet=_sheet(skip_reason='客観：近走なし'))) == 1


def test_集計はガミと最大払戻を抜いた回収率を出す():
    lines = [{'points': 3, 'returned': y, 'p': 0.1} for y in (0, 200, 1300, 0)]
    s = trio_axis.stats(lines)
    assert (s['points'], s['hits'], s['gami']) == (12, 2, 1)
    assert (s['ratio'], s['roi'], s['roi_ex_max']) == (pytest.approx(5), pytest.approx(1.25), pytest.approx(200 / 1200))


def _records(hit, n=600, yen=3500, day=DAY):
    return [{'day': day, 'race_id': str(i), 'popular': {'points': 3, 'returned': 0, 'p': 0.1},
             'marks': {'points': 3, 'returned': yen if hit(i) else 0, 'p': 0.1}} for i in range(n)]


def test_判定は先頭600Rで1回だけ():
    good = _records(lambda i: i % 7 == 0)                                        # 86本／見込み60
    assert trio_axis.judge(good[:599])['final'] is None
    j = trio_axis.judge(good)
    assert j['final']['passed'] and not j['interim']['stop']
    assert trio_axis.judge(good + _records(lambda i: False, 200))['final'] == j['final']
    assert not trio_axis.judge(_records(lambda i: i % 7 == 0, yen=2000))['final']['passed']   # 回収率100%未満
    assert not trio_axis.judge(_records(lambda i: i % 10 == 0))['final']['passed']
    assert not trio_axis.judge(_records(lambda i: i < 90))['final']['passed']                 # 前半だけ


def test_途中の確認は先頭300R():
    bad = _records(lambda i: i % 12 == 0, 300)
    assert trio_axis.judge(bad[:299])['interim'] is None
    assert trio_axis.judge(bad)['interim']['stop']


def test_2026年の成績は判定に入れない():
    old = _records(lambda i: True, 700, day=date(2026, 12, 27))
    assert trio_axis.judge(old) == {'races': 0, 'interim': None, 'final': None}
    text = '\n'.join(trio_axis.render_lines(old + _records(lambda i: i == 0, 5), (date(2027, 1, 4), date(2027, 1, 10))))
    assert '- 5R / 600R' in text
    assert '| 今週 | ◎○から印へ | 5 | 15（3.0） | 1（20%） |' in text
    assert '| 2027年〜 | ◎○から印へ | 5 |' in text and '| 2026年（形を選んだ期間・参考） | ◎○から印へ | 700 |' in text


def test_週次レビューに載る_失敗しても止まらない(monkeypatch):
    assert '仮想：3連複' in review.render_trio_axis(trio_axis.render_lines([]))[0]
    assert review.render_trio_axis(None) == []
    monkeypatch.setattr(trio_axis, 'collect', lambda *a, **k: 1 / 0)
    assert review.trio_axis_report((DAY, DAY)) is None
