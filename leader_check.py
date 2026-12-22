#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""朝に書いた「先頭に立つ馬」（`pace_scenarios` の leader）が、実際に先頭に立ったかを数える。

2026-12-22 の調べもの（決定ログ同日）で、初角を先頭で通った馬は市場の見込みの約1.5倍勝っていたが、
逃げ候補一覧の1番手が実際に先頭に立ったのは3割台だった。伸ばすべきは「単騎逃げの馬への加点」ではなく
「誰が先頭に立つか」の的中率なので、それを毎週見られるようにする。

**数字を出すだけで、予想の手順・印・勝率・買い目には一切触らない。外部通信もしない。**

## 数え方
- 対象：中央で、`pace_scenarios` に「本線」の先頭の馬が書いてあり、`data_jra/` に初角の通過順があるレース。
  地方は確定結果に通過順を残していないので数えない。直線1000mなど、通過順の無いレースも外す。
- 当たり：書いた馬のどれかが、最初に記録されたコーナーを1番手で通った。
- 書く頭数が増えるほど当たりやすいので、平均の頭数と、同じ頭数をカードの逃げ候補一覧
  （`card.pace_candidates`。直近3走の初角位置だけで並べた機械の順）の上から取った場合を並べる。
  一覧を下回るなら、朝の判断が機械の順より当たっていないということ。
- 朝の一覧はカードを読み直して作る。カードが無い・材料のある馬が足りないレースは、この比較からだけ外す。

使い方: python leader_check.py
"""

import card
import bets

MAIN = '本線'


def first_leaders(jra_races):
    """data_jra のレースから {race_id: 初角を1番手で通った馬番の集合}。通過順の無いレースは入れない。"""
    out = {}
    for race in jra_races:
        leaders = set()
        for h in race.get('horses') or []:
            passes = h.get('_passes') or []
            try:
                if passes and int(passes[0]) == 1:
                    leaders.add(int(h['馬番']))
            except (KeyError, TypeError, ValueError):
                continue
        if leaders:
            out[str(race.get('race_id'))] = leaders
    return out


def card_order(day, load_card=card.load_card):
    """その日のカードから {race_id: 逃げ候補一覧の順に並べた馬番}。カードが無ければ空。"""
    sheet = load_card(day) or {}
    out = {}
    for race in sheet.get('races') or []:
        entries = race.get('entries') or []
        if entries:
            top = card.pace_candidates(race, top=len(entries))['top']
            out[str(race.get('race_id'))] = [r['umaban'] for r in top]
    return out


def collect(days, jra_races, load_sheet=bets.load_sheet, load_card=card.load_card):
    """1レース1件の記録のリスト。"""
    leaders = first_leaders(jra_races)
    records = []
    for day in days:
        sheet = load_sheet(day)
        if not sheet:
            continue
        orders = None
        for race in sheet.races:
            actual = leaders.get(str(race.race_id))
            if race.org != 'jra' or not actual:
                continue
            main, every = set(), set()
            for sc in race.pace_scenarios:
                every |= set(sc['leader'])
                if sc['case'] == MAIN:
                    main |= set(sc['leader'])
            if not main:
                continue
            if orders is None:
                orders = card_order(day, load_card)
            order = orders.get(str(race.race_id)) or []
            records.append({
                'day': day,
                'n_main': len(main),
                'main': bool(main & actual),
                'n_every': len(every),
                'every': bool(every & actual),
                # 同じ頭数を取れないときは比べない
                'card': (bool(set(order[:len(main)]) & actual) if len(order) >= len(main) else None),
            })
    return records


def summarize(records):
    """件数だけの集計。card_* は一覧と比べられたレースに絞った値。"""
    both = [r for r in records if r['card'] is not None]
    n = len(records)
    return {
        'races': n,
        'main': sum(r['main'] for r in records),
        'every': sum(r['every'] for r in records),
        'avg_main': sum(r['n_main'] for r in records) / n if n else 0.0,
        'avg_every': sum(r['n_every'] for r in records) / n if n else 0.0,
        'card_races': len(both),
        'card_main': sum(r['main'] for r in both),
        'card': sum(r['card'] for r in both),
    }


def _rate(hit, n):
    return f'{hit}/{n}（{hit / n:.0%}）' if n else '—'


def render_lines(records, start, end):
    """週次レビューの .md に載せる行。start〜end が今週。"""
    week = summarize([r for r in records if start <= r['day'] <= end])
    total = summarize([r for r in records if r['day'] <= end])

    def row(label, fn):
        return f'| {label} | {fn(week)} | {fn(total)} |'

    def avg(key):
        return lambda s: f'{s[key]:.1f}頭' if s['races'] else '—'

    return [
        '| 指標 | 今週 | 通算 |',
        '|---|---|---|',
        row('「本線」に書いた馬のどれかが先頭に立った', lambda s: _rate(s['main'], s['races'])),
        row('「本線」に書いた頭数の平均', avg('avg_main')),
        row('3つの分岐のどれかに書いた馬が先頭に立った', lambda s: _rate(s['every'], s['races'])),
        row('3つの分岐に書いた頭数の平均', avg('avg_every')),
        row('比較：同じレースの「本線」', lambda s: _rate(s['card_main'], s['card_races'])),
        row('比較：同じ頭数を逃げ候補一覧の上から取った場合', lambda s: _rate(s['card'], s['card_races'])),
        '',
        '「先頭に立った」は、最初に記録されたコーナーを1番手で通ったこと。書く頭数が多いほど当たりやすいので、'
        '頭数と並べて読む。中央だけ（地方は通過順を残していない）。数字を出すだけで、判定はしない。',
        '',
    ]


if __name__ == '__main__':
    import review
    all_days = review.all_bet_days()
    if all_days:
        rows = collect(all_days, review.load_jra_races())
        print('\n'.join(render_lines(rows, all_days[-1], all_days[-1])))
