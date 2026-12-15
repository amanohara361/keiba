# -*- coding: utf-8 -*-
"""印の順と勝率の順の点検（2026-12-15）。"""

from datetime import date

import bets
import mark_order

DAY = date(2026, 12, 20)
OLD_DAY = date(2026, 12, 13)


def _race(wp, marks=None):
    marks = marks or [{'mark': '◎', 'umaban': 1}, {'mark': '○', 'umaban': 2},
                      {'mark': '▲', 'umaban': 3}, {'mark': '△', 'umaban': 4},
                      {'mark': '△', 'umaban': 5}]
    sheet = bets.parse_sheet({'date': str(DAY), 'races': [{
        'race_id': '202606050811', 'name': 'テストS', 'marks': marks,
        'win_probabilities': {str(k): v for k, v in wp.items()}}]})
    return sheet.races[0]


def test_in_order_passes():
    race = _race({1: 0.30, 2: 0.20, 3: 0.15, 4: 0.10, 5: 0.12})
    assert not mark_order.has_problem(mark_order.check_race(race, DAY))


def test_honmei_not_top_is_problem():
    race = _race({1: 0.20, 2: 0.25, 3: 0.15, 4: 0.10, 5: 0.10})
    found = mark_order.check_race(race, DAY)
    assert mark_order.has_problem(found)
    assert any('◎1' in t and '○2' in t for _, t in found)


def test_lower_mark_above_higher_is_problem():
    race = _race({1: 0.30, 2: 0.20, 3: 0.10, 4: 0.12, 5: 0.05})
    found = mark_order.check_race(race, DAY)
    assert mark_order.has_problem(found)
    assert any('△4' in t and '▲3' in t for _, t in found)


def test_unmarked_horse_above_honmei_via_market():
    # ◎1 は書いた0.20、無印6は市場で0.5前後 → ◎より高い
    race = _race({1: 0.20, 2: 0.15, 3: 0.10, 4: 0.05, 5: 0.05})
    market = mark_order.market_from_odds({1: 5.0, 2: 6.0, 3: 10.0, 4: 20.0, 5: 20.0, 6: 1.5})
    found = mark_order.check_race(race, DAY, market)
    assert mark_order.has_problem(found)
    assert any('無印6' in t for _, t in found)


def test_missing_marks_filled_from_market():
    # ◎だけ書いた。○以下は市場の按分で比べる
    race = _race({1: 0.40})
    market = mark_order.market_from_odds({1: 3.0, 2: 4.0, 3: 6.0, 4: 10.0, 5: 12.0})
    assert not mark_order.has_problem(mark_order.check_race(race, DAY, market))


def test_no_market_compares_written_only():
    race = _race({1: 0.30, 3: 0.10})
    found = mark_order.check_race(race, DAY)
    assert not mark_order.has_problem(found)
    assert any('勝率が分からない' in t for _, t in found)


def test_honmei_without_probability_is_problem_without_market():
    race = _race({2: 0.30})
    assert mark_order.has_problem(mark_order.check_race(race, DAY))


def test_before_since_not_checked():
    race = _race({1: 0.10, 2: 0.30})
    assert mark_order.check_race(race, OLD_DAY) == []


def test_market_from_odds_ignores_bad_values():
    m = mark_order.market_from_odds({'1': 2.0, '2': 0.0, '3': 'x', '4': 2.0})
    assert set(m) == {1, 4}
    assert abs(sum(m.values()) - 1.0) < 1e-9
