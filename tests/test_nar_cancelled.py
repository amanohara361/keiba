#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主催者が取りやめたレース（競走取止め）を「結果未確定」と分けて数えることの検証。

2026-12-06 の佐賀6R・高知7R は4R以降が取止めになり、月次CSVの出馬表には
全馬「着順が空・着差が '競走取止め'」の行が残った。着順が1つも無いので
nar.results_for が None を返し、週次レビューが「結果を取得できていない」と警告した。

フィクスチャ（tests/fixtures/nar_cancelled_*.csv）は**架空のデータ**。
列名と「着差の欄に '競走取止め' が入る」という形だけが実物由来の事実である。
ネットワークには接続しない。
"""

import csv
import os
import sys
from datetime import date

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bets  # noqa: E402
import nar  # noqa: E402
import review  # noqa: E402

CANCELLED_RID = '202612065506'   # 佐賀 6R（取止め）
NORMAL_RID = '202612065503'      # 佐賀 3R（通常どおり確定）
PENDING_RID = '202612065508'     # 佐賀 8R（行はあるが着順も取止めも無い）
ABSENT_RID = '202612065510'      # 佐賀 10R（CSVに行が無い）


def load(name):
    with open(os.path.join(HERE, 'fixtures', name), encoding='utf-8') as f:
        return list(csv.DictReader(f))


def fetcher(type_, day):
    return {
        'racelist': [],
        'horselist': load('nar_cancelled_horselist.csv'),
        'payback': load('nar_cancelled_payback.csv'),
    }


def no_odds(month):
    return {}


def race(rid, name='テスト'):
    return bets.RaceBets(
        race_id=rid, name=name, start_time='15:00',
        marks=[{'mark': '◎', 'umaban': 1}],
        bets=[bets.Bet('単勝', [1]), bets.Bet('複勝', [1])],
        org='nar')


# ----------------------------------------------------------------------
# nar.py
# ----------------------------------------------------------------------

def test_split_race_idで佐賀6Rになる():
    assert nar.split_race_id(CANCELLED_RID) == ('20261206', '佐賀', 6)


def test_全馬が競走取止めなら取止めと判定する():
    rows = load('nar_cancelled_horselist.csv')
    assert nar.race_cancelled(rows, CANCELLED_RID) is True


def test_確定したレースもまだ走っていないレースも行の無いレースも取止めではない():
    rows = load('nar_cancelled_horselist.csv')
    assert nar.race_cancelled(rows, NORMAL_RID) is False
    assert nar.race_cancelled(rows, PENDING_RID) is False
    assert nar.race_cancelled(rows, ABSENT_RID) is False


def test_取止めのレースはNoneではなく取止めの印つきで返す():
    result = nar.results_for(CANCELLED_RID, fetcher=fetcher, odds_fetcher=no_odds)
    assert result['cancelled'] is True
    assert result['finishing_order'] == []
    assert result['race_id'] == CANCELLED_RID


def test_通常のレースの結果は変わらない():
    result = nar.results_for(NORMAL_RID, fetcher=fetcher, odds_fetcher=no_odds)
    assert 'cancelled' not in result
    assert [(h['rank'], h['umaban']) for h in result['finishing_order']] == [(1, 2), (2, 1), (3, 3)]
    assert result['payouts']['単勝'] == [{'combination': [2], 'yen': 350}]


def test_着順の出ていないレースは今までどおりNone():
    assert nar.results_for(PENDING_RID, fetcher=fetcher, odds_fetcher=no_odds) is None
    assert nar.results_for(ABSENT_RID, fetcher=fetcher, odds_fetcher=no_odds) is None


# ----------------------------------------------------------------------
# review.py
# ----------------------------------------------------------------------

def cancelled_result():
    return nar.results_for(CANCELLED_RID, fetcher=fetcher, odds_fetcher=no_odds)


def test_取止めは取止めに分類し精算しない():
    entry = review.review_race(race(CANCELLED_RID), cancelled_result(), None)
    assert entry['category'] == review.CANCELLED
    assert entry['staked'] == 0 and entry['returned'] == 0


def test_取止めは的中率にも回収率にも結果未確定にも入れない():
    normal = nar.results_for(NORMAL_RID, fetcher=fetcher, odds_fetcher=no_odds)
    entries = [
        review.review_race(race(CANCELLED_RID), cancelled_result(), None),
        review.review_race(race(NORMAL_RID), normal, None),
    ]
    alone = review.summarize(entries[1:])
    summary = review.summarize(entries)
    assert summary['cancelled'] == 1
    assert summary['unsettled'] == 0
    assert summary['settled'] == 1
    # 通常のレースの数字は、取止めが混ざっても1つも変わらない
    for key in ('virtual', 'disciplined', 'skipped', 'bet_miss', 'predict_miss',
                'honmei_races', 'honmei_win', 'honmei_place'):
        assert summary[key] == alone[key], key


def test_取止めだけなら取得失敗の警告を出さない():
    entries = [review.review_race(race(CANCELLED_RID), cancelled_result(), None)]
    summary = review.summarize(entries)
    period = (date(2026, 12, 1), date(2026, 12, 7))
    text = review.render([], summary, summary, period)
    assert '取得できていない' not in text
    assert '取止め：1レース' in text
    mail = review.render_mail(summary, period, 'x.md')
    assert '暫定値' not in mail
    assert '取止め 1' in mail


def test_取得失敗の警告は今までどおり出る():
    entries = [review.review_race(race(PENDING_RID), None, None)]
    summary = review.summarize(entries)
    text = review.render([], summary, summary, (date(2026, 12, 1), date(2026, 12, 7)))
    assert '1レースの結果を取得できていない' in text


def test_取止めは保存し取り直さないが確定結果としては読ませない(monkeypatch, tmp_path):
    monkeypatch.setattr(review, 'RESULTS_DIR', str(tmp_path))
    calls = []
    fetched = cancelled_result()

    def results_for(rid):
        calls.append(rid)
        return fetched

    monkeypatch.setattr(review.nar_module, 'results_for', results_for)
    first = review.get_result(CANCELLED_RID, org='nar')
    second = review.get_result(CANCELLED_RID, org='nar')
    assert first['cancelled'] and second['cancelled']
    assert calls == [CANCELLED_RID]          # 2回目は保存済みを読む
    # backtest_* や edge_check は cached_result を「走って確定したレース」として読む
    assert review.cached_result(CANCELLED_RID) is None
