#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""印の順と勝率の順の点検（2026-12-15 ユーザー決定「印は勝率が高い順に振る。◎は本命、○は対抗」）。

12-13 の宿題（◎は勝率最上位か期待値最上位か）の決着。週次検証 12-14週で、検算の市場に主観を
当てた勝率が最上位でない◎は、11-03 以降 40R で2勝（見込み6.2、z−1.9）だった。12-14週は
そういう◎が8Rあり、うち5Rは勝率最上位の馬が勝った。

文章の決まりだけでは守られないので（展開の分岐・好転材料と同じ）、`make_bets.py --show` で止める。

点検すること（SINCE 以降の、印と win_probabilities のある全レース。中央・地方とも）：
  1. ◎の勝率が出走馬でいちばん高い（無印・partners の馬を含む）
  2. ◎ ≥ ○ ≥ ▲ ≥ △ の順（△どうしの順は問わない）

勝率は win_probabilities に書いた値。書いていない馬は、朝に見た市場（data/morning_odds、
無ければ前夜のカードの単勝）で残りを按分する（bet_builder.apply_subjective と同じ）。
市場が無いとき（地方の朝など）は、書いた馬どうしだけで比べ、勝率の無い◎は問題にする。

外部ライブラリは使わない。
"""

from datetime import date

import bet_builder
import bets

SINCE = date(2026, 12, 16)
EPS = 1e-9

PROBLEM = 'problem'
OK = 'ok'


def applies(day, race):
    return day >= SINCE and bool(race.marks)


def market_from_odds(win_odds):
    """{馬番: 単勝オッズ} → 合計1の市場勝率。使えなければ空。"""
    inv = {}
    for k, v in (win_odds or {}).items():
        try:
            o = float(v)
        except (TypeError, ValueError):
            continue
        if o > 0:
            inv[int(k)] = 1.0 / o
    total = sum(inv.values())
    return {k: v / total for k, v in inv.items()} if total > 0 else {}


def probabilities(race, market):
    """馬番 → 勝率。market が空なら書いた分だけ。"""
    wp = dict(race.win_probabilities)
    if not market:
        return wp
    p = bet_builder.apply_subjective(market, wp)
    # 市場に無い馬番（取消・カードとのずれ）に書いた勝率は、そのまま残す
    for k, v in wp.items():
        p.setdefault(k, v)
    return p


def _fmt(p):
    return f'{p:.3f}'


def check_race(race, day, market=None):
    """[(水準, 知らせる文), ...]。"""
    if not applies(day, race):
        return []
    if not race.win_probabilities:
        return []   # 欠けは make_bets.show が別に落とす
    p = probabilities(race, market or {})
    out = []
    honmei = race.horses_for('◎')
    if not honmei:
        return [(PROBLEM, '◎がありません')]
    h = honmei[0]
    if h not in p:
        return [(PROBLEM, f'◎{h} の勝率がありません（win_probabilities に書く）')]

    # 1. ◎が出走馬でいちばん高い
    higher = sorted((k for k, v in p.items() if k != h and v > p[h] + EPS),
                    key=lambda k: -p[k])
    if higher:
        others = '、'.join(f'{race.mark_of(k) or "無印"}{k}（{_fmt(p[k])}）' for k in higher)
        out.append((PROBLEM, f'◎{h}（{_fmt(p[h])}）より勝率の高い馬がいます：{others}。'
                             '◎は勝率がいちばん高い馬にする（印を入れ替えるか、勝率を見直して理由を書く）'))

    # 2. ○ ≥ ▲ ≥ △
    groups = [(m, [n for n in race.horses_for(m) if n in p]) for m in bets.MARK_ORDER]
    groups = [(m, ns) for m, ns in groups if ns]
    for (m_hi, hi), (m_lo, lo) in zip(groups, groups[1:]):
        low_of_hi = min(hi, key=lambda n: p[n])
        high_of_lo = max(lo, key=lambda n: p[n])
        if p[high_of_lo] > p[low_of_hi] + EPS:
            out.append((PROBLEM, f'{m_lo}{high_of_lo}（{_fmt(p[high_of_lo])}）が '
                                 f'{m_hi}{low_of_hi}（{_fmt(p[low_of_hi])}）より勝率が高い。'
                                 '印は勝率の順（◎≥○≥▲≥△）に付ける'))
    missing = [f'{race.mark_of(n)}{n}' for m in bets.MARK_ORDER for n in race.horses_for(m)
               if n not in p]
    if missing:
        out.append((OK, f'勝率が分からない印の馬（市場も無い）：{"・".join(missing)}。順は比べていない'))
    return out


def has_problem(findings):
    return any(level == PROBLEM for level, _ in findings)
