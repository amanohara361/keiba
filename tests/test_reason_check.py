#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""勝率を動かした理由の区分（win_reasons）の点検と集計。ネットワークには接続しない。"""

import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bets  # noqa: E402
import reason_check as rc  # noqa: E402


def race(win_probabilities, win_reasons=None, org='jra', race_id='202605050211'):
    payload = {
        'date': '2026-11-14',
        'races': [{
            'race_id': race_id, 'org': org, 'name': 'テスト', 'start_time': '15:30',
            'marks': [{'mark': '◎', 'umaban': 1}], 'bets': [],
            'win_probabilities': {str(k): v for k, v in win_probabilities.items()},
            **({'win_reasons': win_reasons} if win_reasons is not None else {}),
        }],
    }
    return bets.parse_sheet(payload).races[0]


def result(rows):
    """rows: [(馬番, 着順, 単勝オッズ)]"""
    return {'race_id': 'x', 'finishing_order': [
        {'rank': r, 'umaban': n, 'odds': o} for n, r, o in rows]}


DAY = date(2026, 11, 14)


def test_理由の無い馬番を返す():
    r = race({1: 0.3, 2: 0.2, 3: 0.1},
             [{'umaban': 1, 'category': '馬場', 'reason': 'a'},
              {'umaban': 3, 'category': '展開', 'reason': 'b'}])
    assert rc.missing_reasons(r) == [2]


def test_欄が空なら全馬が欠け_check_raceは1行にまとめる():
    r = race({1: 0.3, 2: 0.2})
    assert rc.missing_reasons(r) == [1, 2]
    notes = rc.check_race(r)
    assert len(notes) == 1 and notes[0][0] is None


def test_勝率が無いレースは知らせない():
    assert rc.check_race(race({})) == []


def test_そろっていれば知らせない():
    r = race({1: 0.3}, [{'umaban': 1, 'category': '条件', 'direction': '+', 'strength': 2,
                         'reason': 'a'}])
    assert rc.check_race(r) == []


def test_向きか強さが欠けた行の馬番を知らせる():
    r = race({1: 0.3, 2: 0.2, 3: 0.1},
             [{'umaban': 1, 'category': '条件', 'direction': '+', 'strength': 2, 'reason': 'a'},
              {'umaban': 2, 'category': '状態', 'direction': '-', 'reason': 'b'},
              {'umaban': 3, 'category': '馬場', 'strength': 1, 'reason': 'c'},
              {'umaban': 3, 'category': '展開', 'reason': 'd'}])
    assert rc.missing_weights(r) == [2, 3]
    assert [n for n, _ in rc.check_race(r)] == [2, 3]


def test_向きと強さの積を区分ごとに足す():
    r = race({1: 0.3, 2: 0.2},
             [{'umaban': 1, 'category': '状態', 'direction': '+', 'strength': 2, 'reason': 'a'},
              {'umaban': 1, 'category': '状態', 'direction': '-', 'strength': 1, 'reason': 'b'},
              {'umaban': 1, 'category': '馬場', 'direction': '+', 'strength': 3, 'reason': 'c'},
              {'umaban': 2, 'category': '展開', 'direction': '-', 'strength': 2, 'reason': 'd'},
              {'umaban': 2, 'category': '相手', 'reason': '欠け（数えない）'}])
    assert rc.net_scores(r) == {1: {'状態': 1, '馬場': 3}, 2: {'展開': -2}}
    assert rc.net_scores(r, categories=('状態', '馬場')) == {1: {'状態': 1, '馬場': 3}}


def test_空データ():
    a = rc.analyze([])
    assert a['by_org'] == {} and a['horses'] == 0
    assert 'まだ記録がありません（2026-11-14 の朝の予想から）' in rc.render_lines(a)


def test_見込み勝利数と回収率と上げ下げ():
    # オッズ 2,4,4 → 逆数 .5,.25,.25 合計1.0 → 市場 .5,.25,.25
    r = race({1: 0.6, 2: 0.2},
             [{'umaban': 1, 'category': '馬場', 'reason': 'a'},
              {'umaban': 1, 'category': '展開', 'reason': 'b'},
              {'umaban': 2, 'category': '展開', 'reason': 'c'}])
    res = result([(1, 1, 2.0), (2, 2, 4.0), (3, 3, 4.0)])
    a = rc.analyze([(DAY, r, res)])
    cats = a['by_org']['jra']['cats']
    assert set(cats) == {'馬場', '展開'}          # 先頭の区分だけで数える
    b = rc.finish(cats['馬場'])
    assert (b['n'], b['wins'], b['place']) == (1, 1, 1)
    assert b['expected'] == pytest.approx(0.5)
    assert b['roi'] == pytest.approx(2.0)
    t = rc.finish(cats['展開'])
    assert (t['n'], t['wins'], t['place']) == (1, 0, 1)
    assert t['roi'] == 0
    blk = a['by_org']['jra']
    assert blk['up']['n'] == 1 and blk['down']['n'] == 1     # 1番は上げ、2番は下げ
    assert rc.finish(blk['all'])['expected'] == pytest.approx(0.75)
    assert a['horses'] == 2
    text = '\n'.join(rc.render_lines(a))
    assert '30頭未満の区分は判定しない' in text and '中央' in text


def test_区分の無い馬は区分なしに入り_地方は別に数える():
    r = race({1: 0.5}, [], org='nar')
    res = result([(1, 2, 2.0), (2, 1, 2.0)])
    a = rc.analyze([(DAY, r, res)])
    assert list(a['by_org']) == ['nar']
    assert rc.NO_CATEGORY in a['by_org']['nar']['cats']
    assert a['horses'] == 0     # 区分のある馬がいなければ「記録なし」と出す
    assert 'まだ記録がありません' in '\n'.join(rc.render_lines(a))


def test_確定オッズの無いレースは数えない():
    r = race({1: 0.5}, [{'umaban': 1, 'category': '馬場', 'reason': 'a'}])
    assert rc.analyze([(DAY, r, {'finishing_order': [{'rank': 1, 'umaban': 1}]})])['by_org'] == {}


# ----------------------------------------------------------------------
# コース適性の事前登録（係数1つ、2026-12-15）
# ----------------------------------------------------------------------

import math  # noqa: E402
import random  # noqa: E402

CDAY = date(2026, 12, 19)


def test_コース適性は区分として通る():
    r = race({1: 0.3}, win_reasons=[{'umaban': 1, 'category': 'コース適性', 'direction': '+',
                                     'strength': 2, 'reason': '中山芝2000：急坂の皐月賞3着'}])
    assert rc.net_scores(r, categories={'コース適性'}) == {1: {'コース適性': 2}}


def test_コース適性の行は中央と開始日以降だけ():
    wr = [{'umaban': 2, 'category': 'コース適性', 'direction': '+', 'strength': 2, 'reason': 'x'}]
    res = result([(1, 1, 2.0), (2, 2, 4.0), (3, 3, 8.0)])
    recs = [(CDAY, race({2: 0.3}, wr), res),
            (date(2026, 12, 13), race({2: 0.3}, wr), res),
            (CDAY, race({2: 0.3}, wr, org='nar'), res)]
    rows = rc.course_rows(recs)
    assert len(rows) == 1
    day, horses = rows[0]
    assert day == CDAY
    assert [x for _lp, x, _w in horses] == [0, 2, 0]
    assert [w for _lp, _x, w in horses] == [True, False, False]
    assert abs(sum(math.exp(lp) for lp, _x, _w in horses) - 1) < 1e-9


def test_係数1つの推定は真の値の近くに戻る():
    rng = random.Random(0)
    rows = []
    for _ in range(3000):
        lp = [math.log(p) for p in (0.4, 0.3, 0.2, 0.1)]
        xs = [rng.choice((-1, 0, 0, 1, 2)) for _ in lp]
        w = [math.exp(a + 0.4 * x) for a, x in zip(lp, xs)]
        u, acc, win = rng.random() * sum(w), 0.0, 0
        for i, v in enumerate(w):
            acc += v
            if u <= acc:
                win = i
                break
        rows.append((CDAY, [(a, x, i == win) for i, (a, x) in enumerate(zip(lp, xs))]))
    beta, se = rc.fit_one_coef(rows)
    assert abs(beta - 0.4) < 3 * se
    assert se < 0.1


def test_材料が無ければ係数は0で区間なし():
    rows = [(CDAY, [(math.log(0.5), 0, True), (math.log(0.5), 0, False)])]
    assert rc.fit_one_coef(rows) == (0.0, None)


def test_300Rに届くまでは判定しない():
    res = result([(1, 1, 2.0), (2, 2, 4.0)])
    recs = [(CDAY, race({1: 0.5}, [{'umaban': 1, 'category': 'コース適性', 'direction': '+',
                                    'strength': 1, 'reason': 'x'}]), res)] * 5
    fit = rc.course_fit(recs)
    assert fit == {'races': 5, 'target': 300, 'ready': False, 'horses_with_x': 5}
    assert '判定前' in '\n'.join(rc.course_fit_lines(fit))


def test_届いたら判定の行が出る():
    rng = random.Random(1)
    recs = []
    for i in range(300):
        xs = {1: rng.choice((0, 1, 2)), 2: 0, 3: rng.choice((-1, 0))}
        wr = [{'umaban': n, 'category': 'コース適性', 'direction': '+' if x > 0 else '-',
               'strength': abs(x), 'reason': 'x'} for n, x in xs.items() if x]
        winner = 1 if rng.random() < 0.5 else rng.choice((2, 3))
        rows = [(n, 1 if n == winner else 2 + (n != 1), o) for n, o in ((1, 3.0), (2, 3.0), (3, 3.0))]
        recs.append((CDAY, race({1: 0.4}, wr or None), result(rows)))
    fit = rc.course_fit(recs)
    assert fit['ready'] and fit['races'] == 300
    text = '\n'.join(rc.course_fit_lines(fit))
    assert 'β =' in text and '判定：' in text


# ----------------------------------------------------------------------
# コース適性の資質名（2026-12-16）
# ----------------------------------------------------------------------

import re  # noqa: E402


@pytest.mark.parametrize('text, want', [
    ('持続力（粘り）：阪神芝2000で好位から押し切り', '持続力（粘り）'),
    ('持続力(ロングスパート):中山芝2000で3角からまくって2着', '持続力（ロングスパート）'),
    ('パワー（洋芝）：函館で2勝', 'パワー（洋芝）'),
    ('勝ちパターン：逃げ切り型のコースで逃げ馬', '勝ちパターン'),
    ('持続力：まくり', None),          # 分けた語は括弧まで要る
    ('パワー：坂', None),
    ('中山芝2000：急坂の皐月賞3着', None),
    ('先行力', None),
    ('', None),
])
def test_資質名を読む(text, want):
    assert rc.course_trait(text) == want


def test_資質名の無いコース適性の行だけを返す():
    r = race({1: 0.3, 2: 0.2, 3: 0.1}, win_reasons=[
        {'umaban': 1, 'category': 'コース適性', 'direction': '+', 'strength': 2, 'reason': '器用さ：福島で2勝'},
        {'umaban': 2, 'category': 'コース適性', 'direction': '+', 'strength': 1, 'reason': '中山が得意'},
        {'umaban': 3, 'category': '展開', 'direction': '+', 'strength': 1, 'reason': '単騎で逃げ'},
    ])
    assert rc.bad_course_traits(r) == [2]


def test_表の資質名はすべて決めた語():
    """docs/コース特性.md・コース特性_地方.md の表に出る資質名が COURSE_TRAITS からはみ出さない。"""
    here = os.path.join(os.path.dirname(__file__), '..', 'docs')
    for name in ('コース特性.md', 'コース特性_地方.md'):
        text = open(os.path.join(here, name), encoding='utf-8').read()
        table = text.split('<!-- table:start -->')[1].split('<!-- table:end -->')[0]
        for line in table.splitlines():
            if not re.match(r'\| \S+(芝|ダ)', line):
                continue
            cell = [c.strip() for c in line.split('|')][6]
            if cell == '—':
                continue
            for item in cell.split('<br>'):
                word = re.sub(r'^[④⑤]補 ', '', item).split('【')[0]
                assert word in rc.COURSE_TRAITS, (name, line[:40], word)


def test_資質別とコース別の参考表():
    wr = [{'umaban': 2, 'category': 'コース適性', 'direction': '+', 'strength': 2, 'reason': '器用さ：小回りで3勝'},
          {'umaban': 3, 'category': 'コース適性', 'direction': '-', 'strength': 1, 'reason': '瞬発力：直線の長いコースで凡走'}]
    res = result([(1, 2, 2.0), (2, 1, 4.0), (3, 3, 4.0)])
    recs = [(CDAY, race({2: 0.3}, wr), res), (CDAY, race({2: 0.3}, wr), res),
            (date(2026, 12, 13), race({2: 0.3}, wr), res)]   # 開始日前は数えない
    bd = rc.course_breakdown(recs, course_of=lambda d, r: '福島芝2000')
    assert bd['trait']['器用さ']['+'][:2] == [2, 2]
    assert abs(bd['trait']['器用さ']['+'][2] - 0.5) < 1e-9      # 1/4 ÷ (1/2+1/4+1/4) が2R
    assert bd['trait']['瞬発力']['-'][:2] == [2, 0]
    assert bd['course']['福島芝2000']['+'][0] == 2
    lines = rc.course_breakdown_lines(bd)
    assert any(l.startswith('| 器用さ | 2頭 2勝/見込み0.5') for l in lines)
    assert any(l.startswith('| 福島芝2000 |') for l in lines)
    assert rc.course_breakdown_lines(rc.course_breakdown([])) == []
