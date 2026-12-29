# -*- coding: utf-8 -*-
"""地方の確定単勝の保存（nar_win_odds.py、2026-12-30）。外には取りに行かない。"""

import os
from datetime import date

import nar
import nar_win_odds as nwo

DEC = date(2026, 12, 1)


def _table(month='202612', last=30, rows=3200):
    return {('大井', f'{month}{1 + i % last:02d}', 1 + i // 400, i): 2.5 for i in range(rows)}


def _fill(folder, *months):
    for m in months:
        nwo.write({('大井', f'{m:%Y%m}01', 1, 1): 1.5}, nwo.path_of(m, folder))


PAST = [date(2026, m, 1) for m in range(6, 12)]


def test_終わった月の無い分だけを取る(tmp_path):
    _fill(tmp_path, *PAST)
    assert nwo.missing_months(date(2027, 1, 5), tmp_path) == [DEC]
    assert nwo.missing_months(date(2027, 1, 2), tmp_path) == []      # 月次の更新を待つ
    os.remove(nwo.path_of(date(2026, 8, 1), tmp_path))
    assert nwo.missing_months(date(2027, 1, 5), tmp_path) == [date(2026, 8, 1), DEC]


def test_保存して読み戻せる_2回目は取りに行かない(tmp_path):
    _fill(tmp_path, *PAST)
    asked = []

    def fetch(month):
        asked.append(month)
        return _table()
    assert nwo.save_missing(date(2027, 1, 5), fetch, tmp_path, wait=0) == (['2026-12'], [])
    assert nwo.load(DEC, tmp_path) == _table()
    assert nwo.save_missing(date(2027, 1, 12), fetch, tmp_path, wait=0) == ([], [])
    assert asked == [DEC]


def test_途中や空のファイルと取得の失敗は残さず知らせる(tmp_path):
    _fill(tmp_path, *PAST)

    def broken(month):
        raise nar.NarError('503')
    for fetch, word in ((lambda m: _table(last=20), 'までしか無い'), (lambda m: {}, '0頭'), (broken, '503')):
        saved, failed = nwo.save_missing(date(2027, 1, 5), fetch, tmp_path, wait=0)
        assert saved == [] and word in failed[0]
        assert nwo.missing_months(date(2027, 1, 5), tmp_path) == [DEC]


def test_保存済みの実データが読める():
    table = nwo.load(date(2026, 11, 1))
    assert nwo.problem(table, date(2026, 11, 1)) is None
