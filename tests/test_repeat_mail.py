#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「問題なし」のメールが数分差で2通届かないこと（2026-12-28）。

14:07 には中央用と地方用の検算が両方起動し、16時台は遅れた schedule の便が重なる。
どちらも全レースを見るので、同じ本文が2通届いていた。
"""

import os
import sys
from datetime import date, datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bets  # noqa: E402
import card_health  # noqa: E402
import check  # noqa: E402
import conditions as conditions_module  # noqa: E402
import odds as odds_module  # noqa: E402
from bets import BetSheet, RaceBets  # noqa: E402

DAY = date(2026, 8, 2)


def _race(race_id='202601020811', name='クイーンステークス', win_probabilities=None):
    return RaceBets(
        race_id=race_id, name=name, start_time='17:25',
        marks=[{'mark': '◎', 'umaban': 7}, {'mark': '○', 'umaban': 11}, {'mark': '△', 'umaban': 14}],
        bets=[], confidence='B', subjective_hit_rate=0.35,
        win_probabilities={7: 0.35, 11: 0.20, 14: 0.12} if win_probabilities is None else win_probabilities)


@pytest.fixture
def mails(tmp_path, monkeypatch):
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))
    monkeypatch.setattr(card_health, 'CARDS_DIR', str(tmp_path / 'cards'))
    monkeypatch.setattr(check, 'health_problems', lambda day, verdicts: [])

    def fake_fetch(race_id, bet_type):
        tables = {'単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                         '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
                  '馬連': {'0711': ['11.2', '11.5', '3']}, 'ワイド': {'0714': ['9.0', '9.4', '4']}}
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:00:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                           'surface': '芝', 'distance': 1800})
    sent = []
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send', lambda self, subject, body: sent.append(subject) or True)
    bets.save_sheet(BetSheet(date=DAY, races=[_race()]))
    return sent


def _check(hm, *extra):
    return check.main(['--date', DAY.isoformat(), '--now', f'{DAY.isoformat()}T{hm}',
                       '--no-html', '--no-md', *extra])


@pytest.mark.parametrize('first, second', [
    ('14:08', '14:11'), ('14:08', '14:09'),   # 中央用と地方用が同時に起動（12/26・12/27）
    ('16:08', '16:11'), ('16:04', '16:08'),   # 遅れた schedule の便が重なる（12/26・12/27）
])
def test_数分差の問題なしは1通だけ(mails, first, second):
    assert _check(first) == check.EXIT_OK
    assert _check(second) == check.EXIT_OK
    assert mails == [f'直前検算 問題なし（{first}）']
    assert len(bets.load_checks(DAY)) == 2     # 検算の記録は減らない


def test_1時間おきの定時の問題なしは毎回届く(mails):
    for hm in ('12:08', '13:08', '14:08', '14:11', '15:08'):
        _check(hm)
    assert mails == [f'直前検算 問題なし（{hm}）' for hm in ('12:08', '13:08', '14:08', '15:08')]


def test_メールを送らなかった検算は数えない(mails):
    """発走12分前の検算（quiet）の直後でも、定時の「問題なし」は届く。"""
    _check('13:55', '--quiet-if-clean')
    _check('14:08')
    assert mails == ['直前検算 問題なし（14:08）']


def test_送信に失敗した回は数えない(mails, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(check.Mailer, 'send', lambda self, subject, body: False)
        assert _check('14:08') == check.EXIT_ERROR
    _check('14:11')
    assert mails == ['直前検算 問題なし（14:11）']


def test_買い目が変われば直後でも届く(mails, monkeypatch):
    _check('14:08')
    monkeypatch.setattr(check, '_detect_bet_changes',
                        lambda verdicts, previous: [('クイーンステークス', ['単勝 7'], ['単勝 11'])])
    _check('14:11')
    assert mails == ['直前検算 問題なし（14:08）', '直前検算 買い目変更あり（14:11）']


def test_要確認は直後でも毎回届く(mails, monkeypatch):
    _check('14:08')
    monkeypatch.setattr(check, 'health_problems', lambda day, verdicts: [
        {'key': 'turn', 'label': '回り', 'filled': 0, 'total': 6}])
    _check('14:09')
    _check('14:11')
    assert mails[1:] == ['【要確認】カードの欄が読めていません（回り）'] * 2


def test_入力欠落も直後でも毎回届く(mails):
    _check('14:08')
    bets.save_sheet(BetSheet(date=DAY, races=[_race(win_probabilities={})]))
    _check('14:09')
    _check('14:11')
    assert len(mails) == 3
    assert all(s.startswith('【要確認】') for s in mails[1:])


def test_要確認のあとに直ったら問題なしが届く(mails, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(check, 'health_problems', lambda day, verdicts: [
            {'key': 'turn', 'label': '回り', 'filled': 0, 'total': 6}])
        _check('14:08')
    _check('14:11')
    assert mails[-1] == '直前検算 問題なし（14:11）'


def test_対象レースが増えたら直後でも届く(mails):
    _check('14:08')
    bets.save_sheet(BetSheet(date=DAY, races=[_race(), _race('202601020812', '最終レース')]))
    _check('14:11')
    assert mails == ['直前検算 問題なし（14:08）', '直前検算 問題なし（14:11）']


def test_間隔は30分まで():
    now = datetime(2026, 8, 2, 14, 38, tzinfo=bets.JST)
    entry = {'checked_at': '2026-08-02T14:08:00+09:00', 'races': [], 'mail': check.MAIL_CLEAN}
    assert check._clean_mail_is_repeat([entry], [], now)
    assert not check._clean_mail_is_repeat([entry], [], now.replace(minute=39))
    # 昔の記録には mail が無い
    assert not check._clean_mail_is_repeat([{**entry, 'mail': None}], [], now)
