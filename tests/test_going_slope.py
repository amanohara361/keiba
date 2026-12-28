# -*- coding: utf-8 -*-
"""重・不良のときの緩い傾斜（2026-12-22）。"""

import pytest

import going_slope as gs


def _e(num=1, **rec):
    return {'umaban': num, 'going_record': rec, 'going_record_by_surface': {'ダート': rec}}


GOOD = {'良': [0, 0, 1, 9], '重': [4, 2, 2, 0]}
BAD = {'良': [4, 3, 2, 1], '重': [0, 0, 0, 8]}


def test_良と稍重では動かさない():
    assert gs.factor(_e(**GOOD), '良', 'ダート') == gs.factor(_e(**GOOD), '稍重', 'ダート') == 1.0


@pytest.mark.parametrize('going', ['重', '不良'])
def test_重と不良では向きどおりに上限の中で動く(going):
    good, bad = _e(良=GOOD['良'], **{going: GOOD['重']}), _e(良=BAD['良'], **{going: BAD['重']})
    assert 1.0 < gs.factor(good, going, 'ダート') <= 1 + gs.CAP
    assert 1 - gs.CAP <= gs.factor(bad, going, 'ダート') < 1.0


def test_経験なし_成績なし_一部だけは動かさない():
    assert gs.factor(_e(良=[3, 0, 0, 2]), '不良', 'ダート') == pytest.approx(1.0)
    assert gs.factor({}, '不良', 'ダート') == 1.0
    assert gs.factor({**_e(**GOOD), 'going_record_partial': True}, '不良', 'ダート') == 1.0


def test_1走の好走ではほとんど動かない():
    assert gs.factor(_e(良=[1, 1, 1, 5], 重=[1, 0, 0, 0]), '重', 'ダート') < 1.12


def test_合計は変わらず_僅差だけ順位が替わる():
    card = {'surface': 'ダート', 'entries': [_e(1, **BAD), _e(2, **GOOD), _e(3, 良=[1, 1, 1, 3])]}
    close = gs.apply({1: 0.21, 2: 0.20, 3: 0.10}, card, '重')
    far = gs.apply({1: 0.35, 2: 0.20, 3: 0.10}, card, '重')
    assert sum(close.values()) == pytest.approx(0.51)
    assert close[2] > close[1]
    assert far[1] > far[2]


def test_稍重_重_不良をまとめない():
    only_yaya = _e(良=[0, 0, 1, 9], 稍重=[5, 2, 1, 0])
    assert gs.factor(only_yaya, '重', 'ダート') == pytest.approx(1.0)      # 稍重の好走で重を上げない
    assert gs.factor(_e(**GOOD), '重', 'ダート') > 1.0
    assert gs.factor(_e(**GOOD), '不良', 'ダート') == pytest.approx(1.0)   # 重の好走で不良を上げない


def test_芝とダートをまとめない():
    horse = {'umaban': 1, 'going_record': {'良': [0, 0, 1, 9], '重': [4, 2, 2, 0]},
             'going_record_by_surface': {'芝': {'良': [0, 0, 1, 9]}, 'ダート': {'重': [4, 2, 2, 0]}}}
    assert gs.factor(horse, '重', '芝') == pytest.approx(1.0)


def test_芝ダ別の成績が無い古いカードは動かさない():
    assert gs.factor({'umaban': 1, 'going_record': GOOD}, '重', 'ダート') == 1.0


def test_地方のカードはgoing_windowで動かす():
    good = {'umaban': 1, 'going_window': {'by_surface': {'ダート': GOOD}}}
    assert gs.factor(good, '重', 'ダート') == gs.factor(_e(**GOOD), '重', 'ダート') > 1.0
    assert gs.factor(good, '不良', 'ダート') == pytest.approx(1.0)
    assert gs.factor(good, '重', '芝') == 1.0


def test_地方のレースは地方のカードを読む(monkeypatch, capsys):
    from types import SimpleNamespace
    race = SimpleNamespace(race_id='R', org='nar', name='地方重賞', win_probabilities={1: 0.20, 2: 0.21},
                           mark_of=lambda k: None)
    seen = []

    def load(day, race_id, org='jra'):
        seen.append(org)
        return {'surface': 'ダート', 'entries': [
            {'umaban': 1, 'going_window': {'by_surface': {'ダート': GOOD}}}, {'umaban': 2}]}
    monkeypatch.setattr(gs.bets, 'load_sheet', lambda day: SimpleNamespace(races=[race]))
    monkeypatch.setattr(gs.uc, 'load_card_race', load)
    monkeypatch.setattr(gs.bet_rebuild, 'load_reference_odds', lambda day: {})
    assert gs.main(['2026-12-29', 'R', '重']) == 0
    out = capsys.readouterr().out
    assert seen == ['nar']
    assert '★' in out and '動かしていない馬: [2]' in out


@pytest.mark.parametrize('same', [[1, 0, 0, 0], [0, 0, 0, 1], [5, 2, 1, 0], [0, 0, 0, 8]])
def test_同じ馬場しか走っていない馬は動かさない(same):
    assert gs.factor(_e(不良=same), '不良', 'ダート') == 1.0
    # 別の芝ダの走りは比べる相手に数えない
    horse = {'umaban': 1, 'going_record_by_surface': {'芝': {'良': [1, 0, 0, 3]}, 'ダート': {'不良': same}}}
    assert gs.factor(horse, '不良', 'ダート') == 1.0
    # 同じ芝ダのほかの馬場を1走でもしていれば、今までどおり動く
    assert gs.factor(_e(不良=same, 良=[0, 0, 1, 1]), '不良', 'ダート') != 1.0
