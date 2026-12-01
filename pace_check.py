#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""展開の分岐（`pace_scenarios`）の点検（2026-12-01 ユーザー指示「なんとかしろ」）。

朝のnoteは展開の分岐を地の文に書いていたが、片側しか書かない外れが5週続いた
（検証ノート 2026-11-30週：深掘り9件中7件）。
  - 遅くなる側が無い：東山S（2がハナでスロー）、兵庫JG（大外の12が行けず、6が楽に逃げた）
  - 前が崩れる側が無い：11-30 東京7R・河口湖特別（先行5〜6頭で前半平均の想定）
  - 分岐は書いたが、そこで浮く馬が印にも partners にもいない：キャピタルS（8）、サザンスター（5）
注意点への昇格や改訂案（案DD1・EE2）で文章として求めても止まらなかったので、
`unmarked`・`win_reasons` と同じく欄にして、`make_bets.py --show` で落とす。

点検すること（SINCE 以降の、印のある全レース。中央・地方とも）：
  1. 本線・速い・遅い の3つがそろっている
  2. 遅い：先頭に立つ馬（leader）が書いてある。本線の逃げ馬が行けない・控えた場合に
     誰が行くか、を書く欄（兵庫JG・河口湖特別・東山S）
  3. どの分岐にも浮く馬（favored）が1頭以上いる
  4. 浮く馬のうち1頭以上が印か partners にいる。いなければ、その分岐の note に
     印に入れない理由を書く（書けば ✓ で通す。中身の良し悪しは判断しない）

1〜4のどれかに当たったレースは「問題」として数え、`--show` は終了コード1で終わる。
朝の予想はここで止まって直してから push する。

外部ライブラリは使わない。
"""

from datetime import date

import bets

SINCE = date(2026, 12, 2)

PROBLEM = 'problem'
OK = 'ok'


def applies(day, race):
    """点検の対象か。SINCE より前の買い目ファイル（欄が無かった頃）と、印の無いレースは見ない。"""
    return day >= SINCE and bool(race.marks)


def check_race(race, day):
    """[(水準, 知らせる文), ...]。水準は PROBLEM か OK。"""
    if not applies(day, race):
        return []
    scenarios = race.pace_scenarios
    if not scenarios:
        return [(PROBLEM, 'pace_scenarios（展開の分岐：本線・速い・遅い）がありません'
                          '（docs/朝タスク手順.md「展開の分岐を書く」）')]
    out = []
    by_case = {}
    for sc in scenarios:
        by_case.setdefault(sc['case'], []).append(sc)
    for case in bets.PACE_CASES:
        if case not in by_case:
            out.append((PROBLEM, f'展開の分岐「{case}」がありません'))
    covered = {m['umaban'] for m in race.marks} | {p['umaban'] for p in race.partners}
    for sc in scenarios:
        case = sc['case']
        if case == '遅い' and not sc['leader']:
            out.append((PROBLEM, '「遅い」に先頭に立つ馬（leader）がありません。'
                                 '本線の逃げ馬が行けない・控えたときに誰が行くかを書く'))
        if not sc['favored']:
            out.append((PROBLEM, f'「{case}」に浮く馬（favored）がありません'))
            continue
        in_marks = [n for n in sc['favored'] if n in covered]
        favored = '・'.join(str(n) for n in sc['favored'])
        if in_marks:
            continue
        if sc['note'].strip():
            out.append((OK, f'「{case}」で浮く馬（{favored}）は印・partners の外。理由: {sc["note"].strip()}'))
        else:
            out.append((PROBLEM, f'「{case}」で浮く馬（{favored}）が印にも partners にもいません。'
                                 '1頭を印か partners に入れるか、この分岐の note に入れない理由を書く'))
    return out


def has_problem(findings):
    return any(level == PROBLEM for level, _ in findings)
