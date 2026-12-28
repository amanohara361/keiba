# -*- coding: utf-8 -*-
"""地方のカードの馬場別成績 going_window（2026-12-28）。"""

from datetime import date

import nar_card


def _run(day, finish, going='不良', surface='ダート'):
    return {'date': day, 'finish': finish, 'going': going, 'surface': surface, 'style': None,
            'distance': 1600, 'venue': '大井', 'jockey': 'A'}


def _annotate(runs, **entry):
    e = {'name': 'テスト', 'birth': '', 'belongs_jra': False, **entry}
    nar_card.annotate([e], {('テスト', ''): runs}, date(2026, 12, 28), 1600)
    return e


def test_カードに載る5走より前の走りも数え_当日以降は数えない():
    runs = [_run('20261228', 1)] + [_run(f'202612{d:02d}', 1) for d in range(20, 13, -1)] + [_run('20261101', 9, '良')]
    e = _annotate(runs)
    assert len(e['recent_runs']) == nar_card.RECENT_RUNS
    assert e['going_window']['by_surface'] == {'ダート': {'不良': [7, 0, 0, 0], '良': [0, 0, 0, 1]}}
    assert e['going_window']['runs'] == 8


def test_走りが無い馬と中央所属馬は地方の走りから作らない():
    assert 'going_window' not in _annotate([])
    assert 'going_window' not in _annotate([_run('20261201', 1)], belongs_jra=True)


def test_中央所属馬は馬場がすべて分かるときだけ作る():
    known = [{'rank': 1, 'going': '不', 'surface': 'ダート'}, {'rank': 5, 'going': '稍', 'surface': '芝'},
             {'rank': None, 'going': None, 'surface': 'ダート'}]
    e = {'jra_recent_runs': known}
    nar_card.add_going_window(e)
    assert e['going_window']['by_surface'] == {'ダート': {'不良': [1, 0, 0, 0]}, '芝': {'稍重': [0, 0, 0, 1]}}
    for bad in ({'jra_recent_runs': known + [{'rank': 2, 'going': None, 'surface': 'ダート'}]},
                {'jra_recent_runs': known, 'jra_partial': True}, {}):
        nar_card.add_going_window(bad)
        assert 'going_window' not in bad
