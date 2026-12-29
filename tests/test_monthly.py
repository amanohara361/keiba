# -*- coding: utf-8 -*-
import json
from datetime import date

import monthly
import review


def entry(race_id='1', org='jra', category=review.HIT, staked=200, returned=300, blocked=False, win=300):
    return {'race_id': race_id, 'org': org, 'category': category, 'staked': staked,
            'returned': returned, 'blocked': blocked,
            'simple_bets': {'◎単勝': {'staked': 100, 'returned': win},
                            '◎複勝': {'staked': 100, 'returned': 0}}}


def race(surface='芝', winner_ninki='1', going='良', odds='2.0'):
    other = '2' if winner_ninki == '1' else '1'
    return {'race_id': 'x', '馬場': surface, '馬場状態': going, 'horses': [
        {'着順': 1, '人気': winner_ninki, '単勝': odds}, {'着順': 2, '人気': other, '単勝': '3.0'}]}


def test_年が違えば同じ月でも分け_未確定と他の主催は入れない():
    history = [
        {'date': date(2026, 12, 5), 'entries': [entry(), entry(org='nar'),
                                                entry(category=review.UNSETTLED)]},
        {'date': date(2027, 12, 4), 'entries': [entry(returned=0, win=0)]}]
    rows = monthly.own_months(history, 'jra', review.NOT_SCORED)
    assert [(r['ym'], r['races'], r['returned']) for r in rows] == [((2026, 12), 1, 300), ((2027, 12), 1, 0)]


def test_止めたレースと見送りは収支に入れず_本命の回収率には入れる():
    history = [{'date': date(2027, 1, 5), 'entries': [
        entry(), entry(blocked=True), entry(category=review.SKIPPED, staked=0, returned=0, win=0)]}]
    r = monthly.own_months(history, 'jra', review.NOT_SCORED)[0]
    assert (r['races'], r['bought'], r['staked'], r['returned']) == (3, 1, 200, 300)
    assert r['win'] == [300, 300, 0]


def test_芝とダートを分ける():
    history = [{'date': date(2027, 1, 5), 'entries': [entry('1', win=300), entry('2', win=0)]}]
    r = monthly.own_months(history, 'jra', review.NOT_SCORED, {'1': '芝', '2': 'ダ'})[0]
    assert r['by_surface'] == {'芝': [300], 'ダ': [0]}


def test_誤差の幅は1件では出さない():
    assert monthly.roi_with_error([]) == (None, None)
    assert monthly.roi_with_error([150]) == (150, None)
    mean, err = monthly.roi_with_error([0, 200])
    assert mean == 100 and round(err) == 196


def test_荒れ方は障害を除き芝ダ別に数える():
    d = date(2027, 7, 3)
    g = monthly.market_months([(d, race()), (d, race(winner_ninki='6', going='重')),
                               (d, race(surface='障')), (d, race(surface='ダ'))])
    turf = g[2027, 7, '芝']
    assert (turf['races'], turf['heavy'], turf['fav_win'], turf['long_win']) == (2, 1, 1, 1)
    assert turf['fav_returns'] == [200, 0]
    assert set(g) == {(2027, 7, '芝'), (2027, 7, 'ダ')}


def test_表の列数がそろい週次レビューに載る(tmp_path):
    (tmp_path / '20270105_中山.json').write_text(json.dumps([dict(race(), race_id='1')]), encoding='utf-8')
    history = [{'date': date(2027, 1, 5), 'entries': [entry('1'), entry('9', org='nar')]}]
    lines = monthly.report(history, review.NOT_SCORED, review.ORGS, str(tmp_path))
    assert '| 2027-01 | 1R | 1R | +100円 | 150% |' in '\n'.join(lines)
    width = None
    for line in lines:
        if not line.startswith('|'):
            width = None
            continue
        width = width or line.count('|')
        assert line.count('|') == width
    s = review.summarize([])
    text = review.render([], s, s, (date(2027, 1, 1), date(2027, 1, 7)), monthly_lines=lines)
    assert '## 月別の成績' in text


def test_壊れたデータでも本体を止めず失敗を表に出す(tmp_path):
    (tmp_path / '20270105_中山.json').write_text('{', encoding='utf-8')
    assert '集計に失敗した' in '\n'.join(monthly.report([], review.NOT_SCORED, review.ORGS, str(tmp_path)))
