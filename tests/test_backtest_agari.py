#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""backtest_agari の検証。ネットワーク・data_jra には触れない。"""
import os
import sys

import pytest

pytest.importorskip('numpy')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import backtest_agari as ba  # noqa: E402


def test_best_of_different_runs_is_not_the_same_run():
    # 前半だけ良い走と、上がりだけ良い走。別々に取れば両方良く見えるが、同じ走では両立していない。
    f = ba.features([(2.0, -1.0, 36.5, 80, None), (-1.0, 2.0, 33.0, 80, None)], None)
    assert f['良い所取り'] == 2.0
    assert f['両立'] == -1.0
    assert f['最速上がり'] == -33.0
    assert 'ラップの形' not in f


def test_shape_is_positive_when_the_course_suits():
    # 後半が速い流れ（形がプラス）で指数が高い馬は、後半が速いコースでプラス、前半が速いコースでマイナス。
    past = [(0, 0, 34.0, 90, 1.0), (0, 0, 35.0, 70, -1.0)]
    assert ba.features(past, 0.5)['ラップの形'] > 0
    assert ba.features(past, -0.5)['ラップの形'] < 0


def test_only_recent_runs_are_used():
    old = [(9.0, 9.0, 30.0, 80, None)]
    assert ba.features(old + [(0.0, 0.0, 35.0, 80, None)] * ba.LAST_N, None)['補正上がり'] == 0.0


def _row(n_runs):
    horses = [({'umaban': i, 'finish': i, 'odds': 2.0 * i}, {'補正上がり': float(i), '_n': n_runs}) for i in range(1, 6)]
    return ({'race_id': 'r', 'date': '20270104', 'surface': '芝', 'going': '良'}, horses)


def test_select_needs_enough_past_runs():
    assert ba.select([_row(1)], '補正上がり', 2, 0.5) == []
    assert len(ba.select([_row(2)], '補正上がり', 2, 0.5)) == 1


def test_report_without_races():
    assert '対象のレースがありません' in ba.report([], since='20270101')
