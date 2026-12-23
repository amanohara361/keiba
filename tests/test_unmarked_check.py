#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""無印にした理由（unmarked）とカードの近走の突き合わせ。ネットワークには接続しない。"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bets  # noqa: E402
import unmarked_check as uc  # noqa: E402


def race(unmarked=None, partners=None):
    payload = {
        'date': '2026-11-08',
        'races': [{
            'race_id': '202605050211',
            'name': 'テストステークス',
            'start_time': '15:30',
            'marks': [{'mark': '◎', 'umaban': 7}, {'mark': '○', 'umaban': 4}],
            'partners': partners or [],
            'bets': [],
        }],
    }
    if unmarked is not None:
        payload['races'][0]['unmarked'] = unmarked
    return bets.parse_sheet(payload).races[0]


def jra_card(going='良'):
    """AR共和国杯の6番（2026-11-08）を縮めたもの。京都大賞典は稍重の1.0秒差。"""
    return {
        'surface': '芝', 'distance': 2500,
        'conditions': {'going': going, 'surface': '芝', 'distance': 2500},
        'entries': [{'umaban': 6, 'recent': [
            {'date': '2026/10/04', 'race': '京都大賞典(GII)', 'rank': 12, 'margin': '1.0',
             'going': '稍', 'surface': '芝', 'distance': 2400, 'passing': '8-8-11-12'},
            {'date': '2026/03/22', 'race': '阪神大賞典(GII)', 'rank': 9, 'margin': '2.4',
             'going': '良', 'surface': '芝', 'distance': 3000, 'passing': '5-5-6-8'},
            {'date': '2025/11/02', 'race': '某S', 'rank': 10, 'margin': '1.8',
             'going': '良', 'surface': '芝', 'distance': 2500, 'passing': '3-3-3-5'},
        ]}],
    }


def test_書き出しても無印の理由が残る():
    r = race([{'umaban': 6, 'reason': '京都大賞典12着', 'loss_date': '2026/10/04'}])
    assert r.to_dict()['unmarked'] == [
        {'umaban': 6, 'reason': '京都大賞典12着', 'loss_date': '2026/10/04'}]


def test_無印の理由が無い古いファイルも読める():
    r = race()
    assert r.unmarked == []
    assert 'unmarked' not in r.to_dict()


def test_loss_dateが日付でなければ弾く():
    with pytest.raises(bets.BetsError):
        race([{'umaban': 6, 'reason': 'x', 'loss_date': '前走'}])


def test_着差1秒5未満と馬場違いを知らせる():
    notes = uc.check_race(
        race([{'umaban': 6, 'reason': '京都大賞典12着', 'loss_date': '2026/10/04'}]), jra_card())
    (num, text), = notes
    assert num == 6
    assert '1.5秒未満' in text and '馬場が違う' in text and '1.0秒差' in text


def test_距離違いを知らせる():
    (_, text), = uc.check_race(
        race([{'umaban': 6, 'reason': '阪神大賞典9着2.4秒', 'loss_date': '20260322'}]), jra_card())
    assert '距離が違う' in text and '1.5秒未満' not in text


def test_基準どおりの負けは知らせるだけで切ってよい():
    (_, text), = uc.check_race(
        race([{'umaban': 6, 'reason': '1.8秒差', 'loss_date': '2025-11-02'}]), jra_card())
    assert '基準どおり' in text


def test_朝に馬場が未発表なら馬場は比べない():
    (_, text), = uc.check_race(
        race([{'umaban': 6, 'reason': 'x', 'loss_date': '2026/10/04'}]), jra_card(going=None))
    assert '馬場が違う' not in text and '1.5秒未満' in text


def test_負けを理由にしてloss_dateが無ければ知らせる():
    (num, text), = uc.check_race(race([{'umaban': 6, 'reason': '逃げて崩れ'}]), jra_card())
    assert num == 6 and 'loss_date' in text


def test_負け以外の理由なら日付は要らない():
    assert uc.check_race(race([{'umaban': 6, 'reason': '初ダートで血統も合わない'}]), jra_card()) == []


def test_印やpartnersの馬は無印に書かない():
    (num, text), = uc.check_race(
        race([{'umaban': 9, 'reason': 'x'}], partners=[{'umaban': 9, 'reason': 'y'}]), jra_card())
    assert num == 9 and 'partners' in text


def test_無印の理由が空なら知らせる():
    (num, text), = uc.check_race(race([]), jra_card())
    assert num is None and 'unmarked' in text


def test_地方の2着は大敗ではない():
    card = {'surface': 'ダート', 'distance': 1200, 'going': '稍重', 'entries': [
        {'umaban': 13, 'recent_runs': [
            {'date': '20261022', 'race_name': '特別', 'finish': 2, 'margin': '3/4',
             'going': '重', 'surface': 'ダート', 'distance': 1200, 'corners': [1, 1]}]}]}
    (_, text), = uc.check_race(race([{'umaban': 13, 'reason': '逃げて崩れ', 'loss_date': '20261022'}]), card)
    assert '大敗ではない' in text and '勝ち馬と3/4' in text


def test_地方の3着以下は勝ち馬との差を確かめるよう知らせる():
    card = {'surface': 'ダート', 'distance': 1200, 'going': '良', 'entries': [
        {'umaban': 13, 'recent_runs': [
            {'date': '20260730', 'race_name': 'ポラリスSS', 'finish': 9, 'margin': '2',
             'going': '良', 'surface': 'ダート', 'distance': 1200, 'corners': [1, 1]}]}]}
    (_, text), = uc.check_race(race([{'umaban': 13, 'reason': '大敗', 'loss_date': '2026/07/30'}]), card)
    assert '前の馬との差' in text


def test_負け以外の理由を書けば条件違いでも警告にしない():
    r = race([{'umaban': 6, 'loss_date': '2026/10/04',
               'reason': '京都大賞典12着。負け以外の理由：近5走の最初のコーナーがすべて10番手以下の追込で、前残りの想定では届かない'}])
    (num, text, level), = uc.check_race_levels(r, jra_card())
    assert num == 6 and level == uc.OK and '負け以外の理由あり' in text and '1.5秒未満' in text


def test_見出しだけで中身が無ければ警告のまま():
    r = race([{'umaban': 6, 'loss_date': '2026/10/04', 'reason': '京都大賞典12着。負け以外の理由：なし'}])
    (_, text, level), = uc.check_race_levels(r, jra_card())
    assert level == uc.WARN and 'この負けだけでは切らない' in text


def test_負け以外の理由が無ければ警告():
    r = race([{'umaban': 6, 'loss_date': '2026/10/04', 'reason': '京都大賞典12着'}])
    (_, _, level), = uc.check_race_levels(r, jra_card())
    assert level == uc.WARN


def test_基準どおりの負けは警告にしない():
    r = race([{'umaban': 6, 'reason': '1.8秒差', 'loss_date': '2025-11-02'}])
    (_, _, level), = uc.check_race_levels(r, jra_card())
    assert level == uc.INFO


def _nar_card_9th():
    return {'surface': 'ダート', 'distance': 1200, 'going': '良', 'entries': [
        {'umaban': 13, 'recent_runs': [
            {'date': '20260730', 'race_name': 'ポラリスSS', 'finish': 9, 'margin': '2',
             'going': '良', 'surface': 'ダート', 'distance': 1200, 'corners': [1, 1]}]}]}


def test_地方の条件差の無い負けも負け以外の理由を書けば警告にしない():
    r = race([{'umaban': 13, 'loss_date': '20260730',
               'reason': 'ポラリスSS9着。負け以外の理由：近5走すべて4角5番手以下で、逃げ馬3頭の展開では前が止まらない'}])
    (num, text, level), = uc.check_race_levels(r, _nar_card_9th())
    assert num == 13 and level == uc.OK and '負け以外の理由あり' in text


def test_地方の条件差の無い負けで見出しだけなら警告のまま():
    r = race([{'umaban': 13, 'loss_date': '20260730', 'reason': 'ポラリスSS9着。負け以外の理由：なし'}])
    (_, text, level), = uc.check_race_levels(r, _nar_card_9th())
    assert level == uc.WARN and '前の馬との差' in text


# ----------------------------------------------------------------------
# 好転材料（2026-12-08）
# ----------------------------------------------------------------------

def upturn_card(going='良', oikiri='C', kinryo=57.0, jockey='角田和', last3f=34.5):
    """鳴尾記念の10番（2026-12-05）を縮めたもの。負けた七夕賞は稍重、今日は良。"""
    return {
        'surface': '芝', 'distance': 1800,
        'conditions': {'going': going, 'surface': '芝', 'distance': 1800},
        'entries': [
            {'umaban': 10, 'kinryo': kinryo, 'jockey': jockey,
             'going_record': {'良': [2, 3, 0, 7], '稍重': [0, 0, 0, 2]},
             'oikiri': {'rank': oikiri, 'critic': '良化遅い'},
             'recent': [
                 {'date': '2026/11/21', 'surface': 'ダート', 'going': '良', 'kinryo': 57.0,
                  'jockey': '坂井瑠星', 'last3f': 37.6},
                 {'date': '2026/07/12', 'surface': '芝', 'going': '稍', 'kinryo': 56.0,
                  'jockey': '横山典弘', 'last3f': last3f},
             ]},
            {'umaban': 7, 'recent': [{'date': '2026/11/01', 'surface': '芝', 'last3f': 33.0}]},
            {'umaban': 4, 'recent': [{'date': '2026/11/01', 'surface': '芝', 'last3f': 33.5}]},
        ],
    }


def test_upturn_going_against_loss_run():
    r = race(unmarked=[{'umaban': 10, 'reason': '七夕賞6着1.2。', 'loss_date': '2026/07/12'}])
    notes = uc.check_upturn_levels(r, upturn_card())
    assert len(notes) == 1
    num, text, level = notes[0]
    assert num == 10 and level == uc.WARN
    assert '今日の良 2-3-0-7' in text and '稍重 0-0-0-2' in text


def test_upturn_note_turns_ok():
    reason = '七夕賞6着1.2。好転材料：今日の良は2-3-0-7で、負けた七夕賞は稍重。それでも切る理由は格。'
    r = race(unmarked=[{'umaban': 10, 'reason': reason, 'loss_date': '2026/07/12'}])
    assert uc.check_upturn_levels(r, upturn_card())[0][2] == uc.OK


def test_upturn_nothing_when_same_going():
    r = race(unmarked=[{'umaban': 10, 'reason': 'x', 'loss_date': '2026/11/21'}])
    # 負けた走りも今日も良なら馬場の材料は無い。ほかの材料も無い
    assert uc.check_upturn_levels(r, upturn_card()) == []


def test_upturn_weight_oikiri_last3f():
    r = race(partners=[{'umaban': 10, 'reason': 'x'}])
    card = upturn_card(oikiri='A', kinryo=54.0, jockey='△柴田裕', last3f=32.9)
    text = uc.check_upturn_levels(r, card)[0][1]
    assert '-3' in text and '減量騎手' in text and '追い切りA' in text and '出走馬で1位' in text


def test_upturn_oikiri_b_and_jockey_alone_do_not_trigger():
    r = race(unmarked=[{'umaban': 10, 'reason': 'x', 'loss_date': '2026/11/21'}])
    assert uc.check_upturn_levels(r, upturn_card(oikiri='B', jockey='川田')) == []


def test_oikiri_note_mismatch():
    payload = {'date': '2026-12-05', 'races': [{
        'race_id': '202607040111', 'name': '飛騨S', 'start_time': '15:15',
        'marks': [{'mark': '◎', 'umaban': 10}], 'partners': [], 'bets': [],
        'note': '【手順2】追い切りA：4（文句なし）・12（鋭く伸る）。C：1（完調手前）・3（出来は良）。【勝率】…'}]}
    r = bets.parse_sheet(payload).races[0]
    card = {'entries': [{'umaban': 3, 'oikiri': {'rank': 'B'}}, {'umaban': 4, 'oikiri': {'rank': 'A'}},
                        {'umaban': 1, 'oikiri': {'rank': 'C'}}, {'umaban': 12, 'oikiri': {'rank': 'A'}}]}
    assert uc.check_oikiri_note(r, card) == [(3, 'note は追い切りC、カードはB。カードの oikiri.rank を写してください')]


def test_好転材料の馬場は_負けた走りと今回の芝ダを混ぜない():
    card = upturn_card()
    card['entries'][0]['going_record_by_surface'] = {
        '芝': {'稍重': [0, 0, 0, 2]}, 'ダート': {'良': [2, 3, 0, 7]}}   # 良の好走はダートだけ
    r = race(unmarked=[{'umaban': 10, 'reason': '七夕賞6着1.2。', 'loss_date': '2026/07/12'}])
    assert not any('今日の良' in text for _, text, _ in uc.check_upturn_levels(r, card))
