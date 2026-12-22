# -*- coding: utf-8 -*-
"""重・不良のときの緩い傾斜（2026-12-22）。"""

import pytest

import going_slope as gs


def _e(num=1, **rec):
    return {'umaban': num, 'going_record': rec}


GOOD = {'良': [0, 0, 1, 9], '重': [4, 2, 2, 0]}
BAD = {'良': [4, 3, 2, 1], '重': [0, 0, 0, 8]}


def test_良と稍重では動かさない():
    assert gs.factor(_e(**GOOD), '良') == gs.factor(_e(**GOOD), '稍重') == 1.0


@pytest.mark.parametrize('going', ['重', '不良'])
def test_重と不良では向きどおりに上限の中で動く(going):
    assert 1.0 < gs.factor(_e(**GOOD), going) <= 1 + gs.CAP
    assert 1 - gs.CAP <= gs.factor(_e(**BAD), going) < 1.0


def test_経験なし_成績なし_一部だけは動かさない():
    assert gs.factor(_e(良=[3, 0, 0, 2]), '不良') == pytest.approx(1.0)
    assert gs.factor({}, '不良') == 1.0
    assert gs.factor({**_e(**GOOD), 'going_record_partial': True}, '不良') == 1.0


def test_1走の好走ではほとんど動かない():
    assert gs.factor(_e(良=[1, 1, 1, 5], 重=[1, 0, 0, 0]), '重') < 1.12


def test_合計は変わらず_僅差だけ順位が替わる():
    card = {'entries': [_e(1, **BAD), _e(2, **GOOD), _e(3, 良=[1, 1, 1, 3])]}
    close = gs.apply({1: 0.21, 2: 0.20, 3: 0.10}, card, '重')
    far = gs.apply({1: 0.35, 2: 0.20, 3: 0.10}, card, '重')
    assert sum(close.values()) == pytest.approx(0.51)
    assert close[2] > close[1]
    assert far[1] > far[2]
