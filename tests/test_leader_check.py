#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""朝に書いた先頭の馬の的中（leader_check.py）を架空のレースで確かめる。"""

from datetime import date
from types import SimpleNamespace

import leader_check
import review

DAY = date(2026, 12, 5)
LAST_WEEK = date(2026, 11, 28)


def _result(rid, first_corners):
    return {'race_id': rid, 'horses': [{'馬番': n, '_passes': p} for n, p in first_corners.items()]}


def _race(rid, main, slow=(), org='jra'):
    scenarios = [{'case': '本線', 'leader': list(main)}, {'case': '遅い', 'leader': list(slow)}]
    return SimpleNamespace(race_id=rid, org=org, pace_scenarios=scenarios)


def _card(rid, corners):
    """corners: {馬番: 前走の初角}。10頭立て。"""
    return {'races': [{'race_id': rid, 'entries': [
        {'umaban': n, 'recent': [{'passing': f'{c}-{c}', 'field_size': 10}]} for n, c in corners.items()]}]}


def _collect(races, results, sheet_card=None, days=(DAY,)):
    return leader_check.collect(days, results, load_sheet=lambda d: SimpleNamespace(races=races),
                                load_card=lambda d: sheet_card)


def test_本線の先頭が当たれば数える_2番手や4角先頭では数えない():
    results = [_result('1', {3: [1, 1], 5: [2, 2]}), _result('2', {3: [2, 1], 5: [1, 3]})]
    records = _collect([_race('1', [3]), _race('2', [3])], results)
    assert [r['main'] for r in records] == [True, False]


def test_ほかの分岐だけで当たった分は本線に入れない():
    records = _collect([_race('1', [3], slow=[5])], [_result('1', {3: [4], 5: [1]})])
    assert (records[0]['main'], records[0]['every'], records[0]['n_every']) == (False, True, 2)


def test_地方と通過順の無いレースと分岐の無いレースは外す():
    no_scenario = SimpleNamespace(race_id='3', org='jra', pace_scenarios=[])
    results = [_result('1', {3: [1]}), _result('2', {3: []}), _result('3', {3: [1]})]
    assert _collect([_race('1', [3], org='nar'), _race('2', [3]), no_scenario], results) == []


def test_同じ頭数を一覧の上から取って比べる():
    # 一覧の順は 5（前走1番手）→ 3 → 7。本線は1頭なので一覧も上の1頭だけ
    sheet_card = _card('1', {3: 4, 5: 1, 7: 9})
    records = _collect([_race('1', [3])], [_result('1', {3: [1], 5: [2]})], sheet_card)
    assert (records[0]['main'], records[0]['card']) == (True, False)


def test_カードが無いレースは比較からだけ外す():
    s = leader_check.summarize(_collect([_race('1', [3])], [_result('1', {3: [1]})]))
    assert (s['races'], s['main'], s['card_races']) == (1, 1, 0)


def test_今週と通算を分ける_対象が無い週は横線():
    records = _collect([_race('1', [3])], [_result('1', {3: [1]})], days=(LAST_WEEK,))
    lines = leader_check.render_lines(records, date(2026, 12, 1), date(2026, 12, 7))
    assert lines[2] == '| 「本線」に書いた馬のどれかが先頭に立った | — | 1/1（100%） |'


def test_締めより後のレースは通算に入れない():
    records = _collect([_race('1', [3])], [_result('1', {3: [1]})])
    lines = leader_check.render_lines(records, date(2026, 11, 24), date(2026, 11, 30))
    assert lines[2].endswith('| — | — |')


def test_集計に失敗しても週次レビューは止まらない(monkeypatch):
    monkeypatch.setattr(review.leader_check, 'collect', lambda *a: 1 / 0)
    assert review.leader_report((DAY, DAY), []) is None
    assert review.render_leader(None) == []
