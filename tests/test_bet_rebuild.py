#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""券種別の組み方の立て直し案（bet_rebuild、案1〜5）の仮想記録。決定ログ 2026-12-14。"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bet_builder  # noqa: E402
import bet_rebuild  # noqa: E402
import check  # noqa: E402
import morning_odds  # noqa: E402
import review  # noqa: E402
from bets import RaceBets  # noqa: E402
from datetime import date  # noqa: E402

WIN_ODDS = {7: 3.0, 11: 5.0, 2: 8.0, 14: 12.0, 9: 15.0, 5: 20.0,
            1: 25.0, 3: 30.0, 4: 40.0, 6: 50.0, 8: 60.0, 10: 80.0,
            12: 100.0, 13: 150.0}
MARKET = bet_builder.market_win_probabilities(WIN_ODDS)


def race(win_probabilities=None, partners=None, marks=None):
    return RaceBets(
        race_id='202601020811', name='テストステークス', start_time='15:25',
        marks=marks or [{'mark': '◎', 'umaban': 7}, {'mark': '○', 'umaban': 11}],
        bets=[], partners=partners or [], win_probabilities=win_probabilities,
    )


def win_only_lookup(bet_type, horses):
    return WIN_ODDS.get(horses[0]) if bet_type == '単勝' else None


# ----------------------------------------------------------------------
# 案1：土台は Harville と払戻率÷オッズの小さい方
# ----------------------------------------------------------------------

def test_土台はHarvilleが甘い組でも払戻率で頭打ちになる():
    c = bet_builder.Candidate('馬連', [[7, 11]], [6.0], 0.0)
    hm = bet_builder.p_quinella(MARKET, (7, 11))
    assert hm * 6.0 > 0.775          # Harville のままなら期待値が払戻率を超える組
    rate, ev, legs = bet_rebuild._evaluate(c, MARKET, MARKET, 7)
    assert legs[0]['base'] == pytest.approx(0.775 / 6.0)
    assert legs[0]['lift'] == pytest.approx(1.0)
    assert ev == pytest.approx(0.775)  # 主観が市場どおりなら期待値は払戻率どまり


def test_持ち上げの上限は組ごとに1_6倍():
    p = bet_builder.blend_subjective(MARKET, {3: 0.5}, 1.0)   # わざと全力で大きく上げる
    c = bet_builder.Candidate('単勝', [[3]], [30.0], 0.0)
    _, _, legs = bet_rebuild._evaluate(c, MARKET, p, 3)
    assert legs[0]['lift'] == pytest.approx(bet_rebuild.LIFT_CAP)


# ----------------------------------------------------------------------
# 案2・案5：持ち上げの作り方
# ----------------------------------------------------------------------

def test_持ち上げは11月11日の混ぜ方で下げた馬は市場のまま():
    p = bet_rebuild.lifted_probabilities(MARKET, {7: 0.1, 3: 0.08})
    lifts = bet_rebuild.horse_lifts(MARKET, p)
    assert lifts[3] > 1.0
    # 7番は市場より下げたが市場のまま。ほかの馬と同じく正規化で少し縮むだけ（他を膨らませない）
    assert lifts[7] == pytest.approx(lifts[11])
    assert lifts[3] == pytest.approx((0.08 / MARKET[3]) ** 0.5 * lifts[11])


def test_朝の後にオッズが開いただけの馬は朝の市場で測ると持ち上げにならない():
    # 朝は3番を市場どおり（主観＝朝の市場）に見ていた。その後3番の単勝が30倍→60倍に開いた
    ref = dict(WIN_ODDS)
    later = {**WIN_ODDS, 3: 60.0}
    m_ref = bet_builder.market_win_probabilities(ref)
    m_now = bet_builder.market_win_probabilities(later)
    overrides = {3: m_ref[3]}
    by_check = bet_rebuild.horse_lifts(m_now, bet_rebuild.lifted_probabilities(m_now, overrides))
    by_ref = bet_rebuild.horse_lifts(m_now, bet_rebuild.lifted_probabilities(m_now, overrides, (), m_ref))
    assert by_check[3] > 1.3            # 検算の市場で測ると上げに見える
    assert by_ref[3] == pytest.approx(by_ref[11])   # 朝の市場で測ると上げではない


def test_馬体重で取り消した馬の上げは使わない():
    p = bet_rebuild.lifted_probabilities(MARKET, {3: 0.08}, withdrawn={3})
    assert p == pytest.approx(MARKET)


# ----------------------------------------------------------------------
# 案4：軸
# ----------------------------------------------------------------------

def test_軸は持ち上げ最大の馬で印とは分ける():
    r = race({3: 0.08, 11: 0.2})
    p = bet_rebuild.lifted_probabilities(MARKET, r.win_probabilities)
    assert bet_rebuild.pick_axis(r, MARKET, p, 'lift') == 3
    assert bet_rebuild.pick_axis(r, MARKET, p, 'honmei') == 7
    # 相手には◎が入る（軸でないので）
    assert bet_rebuild.pool_for(r, 3, MARKET)[0] == 7


def test_上げた馬が居なければ買わない():
    out = bet_rebuild.build(race({7: 0.2}), win_only_lookup, WIN_ODDS)
    assert out['legs'] == [] and out['axis'] is None


def test_線を越えた単勝を買う():
    # 9番（15倍、市場約6.5%）を朝が20%と見た → 持ち上げは上限1.6倍、土台は0.8÷15、期待値 0.8×1.6=1.28
    out = bet_rebuild.build(race({9: 0.20}, partners=[{'umaban': 9, 'reason': 'x'}]),
                            win_only_lookup, WIN_ODDS)
    assert out['bet_type'] == '単勝' and out['axis'] == 9
    assert out['ev'] >= bet_rebuild.EV_LINE


def test_的中率5パーセント未満は線を越えても買わない():
    # 13番（150倍、市場約0.5%）は持ち上げ上限でも的中率1%に届かない
    out = bet_rebuild.build(race({13: 0.05}), win_only_lookup, WIN_ODDS)
    assert out['legs'] == []


def test_朝が見送りと書いたレースは買わない():
    r = race({3: 0.10})
    r.skip_reason = '混戦'
    assert bet_rebuild.build(r, win_only_lookup, WIN_ODDS)['legs'] == []


def test_朝の市場の記録が無ければ案5は買わない():
    out = bet_rebuild.build(race({3: 0.10}), win_only_lookup, WIN_ODDS, use_reference=True)
    assert out['legs'] == [] and '朝に見た市場' in out['note']


# ----------------------------------------------------------------------
# 精算と集計
# ----------------------------------------------------------------------

def _check(win_odds=WIN_ODDS, weights=None):
    return {'win_odds': {str(k): v for k, v in win_odds.items()},
            'priced_odds': {'単勝': {str(k): v for k, v in win_odds.items()}},
            'weights': weights or {}}


def _result(winner, yen):
    return {'payouts': {'単勝': [{'combination': [winner], 'yen': yen}]}}


def test_精算は確定払戻で数え1頭ごとの判定材料も残す():
    r = race({9: 0.20}, partners=[{'umaban': 9, 'reason': 'x'}])
    out = bet_rebuild.settle(r, _result(9, 3100), _check(), {'win_odds': WIN_ODDS, 'source': 'card'})
    assert out['lift']['bet_type'] == '単勝' and out['lift']['returned'] == 3100
    assert out['lift']['hits'] == 1 and out['lift']['staked'] == 100
    assert out['lift_ref']['returned'] == 3100       # 朝の市場＝検算の市場なら案5も同じ
    assert out['singles']['check'] == pytest.approx(out['singles']['ref'])
    assert out['singles']['check']['wins'] == 1
    assert out['singles']['check']['expected'] == pytest.approx(MARKET[9])
    assert out['reference_source'] == 'card'


def test_馬体重の取り消しは検算の記録から再現する():
    r = race({9: 0.20}, partners=[{'umaban': 9, 'reason': 'x'}])
    weights = {'9': {'weight': 480, 'diff': -16, 'age': 5}}
    out = bet_rebuild.settle(r, _result(9, 3100), _check(weights=weights))
    assert 'lift' not in out and 'honmei' not in out


def test_地方と検算の無いレースは数えない():
    r = race({3: 0.10})
    r.org = 'nar'
    assert bet_rebuild.settle(r, _result(3, 3100), _check()) is None
    assert bet_rebuild.settle(race({3: 0.10}), _result(3, 3100), {}) is None


def test_集計は後の期間と通算に分けて最大除くも出す():
    r = race({9: 0.20}, partners=[{'umaban': 9, 'reason': 'x'}])
    hit = bet_rebuild.settle(r, _result(9, 3100), _check(), {'win_odds': WIN_ODDS, 'source': 'card'})
    miss = bet_rebuild.settle(r, _result(7, 300), _check(), {'win_odds': WIN_ODDS, 'source': 'jra_official'})
    history = [
        {'date': date(2026, 12, 13), 'entries': [{'org': 'jra', 'category': review.HIT, 'rebuild': hit}]},
        {'date': date(2026, 12, 19), 'entries': [{'org': 'jra', 'category': review.HIT, 'rebuild': miss},
                                                 {'org': 'jra', 'category': review.UNSETTLED, 'rebuild': hit}]},
    ]
    t = review.rebuild_tracking(history)
    assert t['after']['races'] == 1 and t['all']['races'] == 2
    assert t['all']['lift']['roi'] == pytest.approx(31.0 / 2)
    assert t['all']['lift']['roi_drop_max'] == 0
    assert t['after']['ref_sources'] == {'jra_official': 1}
    text = '\n'.join(review.render_rebuild(t))
    assert '立て直し案' in text and 'JRA公式1R' in text


def test_精算の失敗で週次レビューを止めない():
    class Broken:
        org = 'jra'
        race_id = 'x'
    assert review._safe_rebuild(Broken(), _result(3, 100), _check(), None) is None
    assert review.rebuild_tracking([{'date': date(2026, 12, 19), 'entries': [None]}]) is None


# ----------------------------------------------------------------------
# 朝に見た市場の記録（案5）
# ----------------------------------------------------------------------

def test_朝の記録があればカードより優先し無いレースはカードで埋める(tmp_path):
    cards, morning = tmp_path / 'cards', tmp_path / 'morning'
    cards.mkdir()
    morning.mkdir()
    day = date(2026, 12, 19)
    (cards / '2026-12-19.json').write_text(json.dumps({'races': [
        {'race_id': 'A', 'odds': {'win_odds': {'1': 2.0, '2': 4.0}, 'official_datetime': '前夜'}},
        {'race_id': 'B', 'odds': {'win_odds': {'1': 3.0, '2': 3.0}}},
    ]}), encoding='utf-8')
    (morning / '2026-12-19.json').write_text(json.dumps({'fetched_at': 't', 'races': {
        'A': {'source': 'jra_official', 'updated': '7時45分', 'win_odds': {'1': 2.5, '2': 3.5}}}}),
        encoding='utf-8')
    got = bet_rebuild.load_reference_odds(day, str(morning), str(cards))
    assert got['A'] == {'win_odds': {1: 2.5, 2: 3.5}, 'source': 'jra_official', 'at': '7時45分'}
    assert got['B']['source'] == 'card' and got['B']['win_odds'] == {1: 3.0, 2: 3.0}
    assert bet_rebuild.load_reference_odds(date(2026, 12, 20), str(morning), str(cards)) == {}


def test_morning_oddsは取れたレースだけ残し再実行で上書きする(tmp_path):
    import jra_official

    def fetch(race_id):
        if race_id == 'B':
            raise jra_official.JraError('まだ')
        return {'updated': '7時45分', 'horses': {1: {'win': 2.5}, 2: {'win': None}}}
    got, failed = morning_odds.collect(['A', 'B'], fetch=fetch)
    assert got == {'A': {'source': 'jra_official', 'updated': '7時45分', 'win_odds': {'1': 2.5}}}
    assert set(failed) == {'B'}
    day = date(2026, 12, 19)
    morning_odds.write(day, got, 't1', out_dir=str(tmp_path))
    morning_odds.write(day, {'B': {'source': 'jra_official', 'updated': '8時', 'win_odds': {'1': 3.0}}},
                       't2', out_dir=str(tmp_path))
    data = json.loads((tmp_path / '2026-12-19.json').read_text(encoding='utf-8'))
    assert set(data['races']) == {'A', 'B'} and data['fetched_at'] == 't2'


# ----------------------------------------------------------------------
# 直前検算：値付けだけで買い目は変えない
# ----------------------------------------------------------------------

def test_検算は案4の軸の組も値付けして残し買い目は変えない():
    r = race({3: 0.10}, partners=[{'umaban': 3, 'reason': 'x'}])
    seen = []

    def lookup(bet_type, horses):
        seen.append((bet_type, tuple(sorted(horses))))
        return WIN_ODDS.get(horses[0]) if bet_type == '単勝' else 10.0
    bet_rebuild.price_for_check(r, lookup, WIN_ODDS)
    assert ('馬連', (3, 7)) in seen          # ◎以外（3番）を軸にした組も取りに行く
    assert r.bets == []


def test_検算の値付けが失敗しても検算は止まらない():
    class Broken:
        org = 'jra'
        race_id = 'x'
    check._price_rebuild_pairs(Broken(), lambda *a: None, WIN_ODDS, (), None)
