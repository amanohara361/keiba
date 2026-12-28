"""bias_timing.py：測定時刻で前後に分け、前残りの度合いが続くかを数える。"""
import pytest

import bias_timing as bt


def race(legs):
    return {'horses': [{'_leg': x} for x in legs]}


FRONT = race('逃先先差差差差追追追')     # 3着内は全部前
BACK = race('差差追逃先先差差追追')      # 3着内は全部後ろ


def test_front_index():
    assert bt.front_index([FRONT]) == pytest.approx(1 / 0.3)
    assert bt.front_index([BACK]) == 0
    assert bt.front_index([]) is None


def test_pairs_split_by_time():
    # 13:22 発走は 13:37 に確定扱い、13:23 はまだ。14:22 発走から見直しが間に合う。
    day = ('20270109', '中山', '芝', [
        (bt.minutes('13:22'), FRONT), (bt.minutes('13:23'), BACK),
        (bt.minutes('14:21'), BACK), (bt.minutes('14:22'), FRONT)])
    (early, late), = bt.pairs([day], '芝', '13:37')
    assert early > 0 and late > 0
    assert bt.pairs([day], 'ダ', '13:37') == []


def test_correlation_has_interval():
    r, lo, hi = bt.correlation([(i, i + (i % 3)) for i in range(30)])
    assert lo < r < hi
    assert bt.correlation([(1, 1)] * 9) is None
    assert bt.correlation([(1, 1)] * 20) is None
