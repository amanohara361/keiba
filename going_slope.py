#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""馬場が重・不良に悪化したときの、ごく緩い勝率の傾斜（2026-12-22 ユーザー「印替えまでに至る傾斜をすごく緩くすれば」）。

昼の見直しは、道悪1〜2走の成績や「経験なし」を理由に人の感覚で勝率を動かしていて、
動かした向きに情報が無かった（上げた33頭も下げた32頭も人気なり）。動かす幅を機械で決める。

- 良・稍重は動かさない。重・不良のときだけ動かす。
- 適性＝**今回と同じ芝ダ・同じ馬場（重なら重だけ、不良なら不良だけ）**の3着内率を、その馬自身の同じ芝ダの通算の率へ
  5走分寄せて、通算との差を取る。稍重・重・不良や、芝とダートをまとめない（2026-12-23。それまでは全部まとめていた）。
  1〜2走の好走・凡走ではほとんど動かず、道悪の経験が無い馬は0（上げも下げもしない）。
- 倍率＝exp(SLOPE×適性)。上下 CAP まで。
- 同じ芝ダで今回と同じ馬場しか走っていない馬は動かさない（2026-12-28〜）。ほかの馬場と比べられず、
  通算を25%へ寄せる計算だけで、不良の新馬を1勝しただけの馬が×1.10になっていた。
- 地方のカードには通算の馬場別成績が無いので、going_window（地方所属馬は直近6か月の地方の全走）で同じ計算をする。
  馬場の率も比べる通算の率も同じ範囲の走りから取るので、範囲が短い馬は0へ寄るだけで向きは偏らない（2026-12-28〜）。
- 馬場別成績が一部の走りだけの馬（going_record_partial）と、芝ダ別の成績が無い古いカードの馬は動かさない。

SLOPE は測った値よりかなり小さい。カードのあるダートの重・不良14Rでは係数 9.7（95% 2.6〜15以上）だったが、
カードに載らなかった51R（data_jra の過去走だけで計算）では −4.5（−12.7〜3.3）と逆向きで、確かめられていない。
どちらも、道悪と芝ダをまとめていた頃の適性で測った値。今の適性では測っていない。

使い方：
    python going_slope.py 2026-12-26 202606050611 重
朝の勝率に倍率を掛けた後の勝率と順位を出す。ファイルは書き換えない。
"""

import math
import sys
from datetime import date

import bet_rebuild
import bets
import mark_order
import unmarked_check as uc

SLOPE = 1.0
CAP = 0.15
SHRINK = 5       # 道悪の成績を通算へ寄せる走数
BASE_RUNS = 4    # 通算の3着内率を 25% へ寄せる走数
BASE_RATE = 0.25
HEAVY = ('重', '不良')


def aptitude(entry, going, surface):
    """今回と同じ芝ダ・同じ馬場の3着内率 − 同じ芝ダの通算の3着内率（少ない走りは0へ寄せる）。分からなければ0。"""
    window = entry.get('going_window')
    if window:   # 地方のカード（nar_card.py）
        entry = {'going_record_by_surface': window.get('by_surface')}
    rec, split = uc.going_record_for(entry, surface)
    if not rec or not split or entry.get('going_record_partial'):
        return 0.0
    runs = sum(sum(v) for v in rec.values())
    same = rec.get(uc._full_going(going)) or [0, 0, 0, 0]
    if runs == sum(same):   # ほかの馬場で走っていない（または走りが無い）馬は、比べる相手が無い
        return 0.0
    base = (sum(sum(v[:3]) for v in rec.values()) + BASE_RATE * BASE_RUNS) / (runs + BASE_RUNS)
    return (sum(same[:3]) + SHRINK * base) / (sum(same) + SHRINK) - base


def factor(entry, going, surface):
    if uc._full_going(going) not in HEAVY:
        return 1.0
    return min(1 + CAP, max(1 - CAP, math.exp(SLOPE * aptitude(entry, going, surface))))


def apply(probabilities, card_race, going):
    """{馬番: 勝率} に倍率を掛け、合計を元のまま保つ。"""
    entries = {e.get('umaban'): e for e in (card_race or {}).get('entries') or []}
    surface = uc.today_conditions(card_race).get('surface')
    raw = {k: v * factor(entries.get(k) or {}, going, surface) for k, v in probabilities.items()}
    total = sum(raw.values())
    scale = sum(probabilities.values()) / total if total else 1.0
    return {k: v * scale for k, v in raw.items()}


def table(race, card_race, going, market):
    """[(馬番, 印, 朝の勝率, 倍率, 新しい勝率, 朝の順位, 新しい順位), ...] を新しい順位の順で返す。"""
    before = mark_order.probabilities(race, market)
    after = apply(before, card_race, going)
    entries = {e.get('umaban'): e for e in (card_race or {}).get('entries') or []}
    surface = uc.today_conditions(card_race).get('surface')

    def ranks(p):
        return {k: i for i, k in enumerate(sorted(p, key=lambda k: (-p[k], k)), 1)}
    rb, ra = ranks(before), ranks(after)
    return [(k, race.mark_of(k) or '無', before[k], factor(entries.get(k) or {}, going, surface), after[k], rb[k], ra[k])
            for k in sorted(after, key=ra.get)]


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3 or uc._full_going(args[2]) is None:
        print('使い方: python going_slope.py YYYY-MM-DD race_id 良|稍重|重|不良')
        return 2
    day, race_id, going = date.fromisoformat(args[0]), args[1], args[2]
    sheet = bets.load_sheet(day)
    race = next((r for r in sheet.races if r.race_id == race_id), None) if sheet else None
    card_race = uc.load_card_race(day, race_id, org=race.org) if race else None
    if race is None or card_race is None:
        print('買い目ファイルかカードに、そのレースがありません')
        return 1
    ref = bet_rebuild.load_reference_odds(day).get(race_id) or {}
    rows = table(race, card_race, going, mark_order.market_from_odds(ref.get('win_odds')))
    print(f'{race.name} 馬場 {going}（{"動かす" if uc._full_going(going) in HEAVY else "良・稍重なので動かさない"}）')
    for k, mark, b, f, a, rb, ra in rows:
        print(f'  {mark}{k}: {b:.3f} ×{f:.2f} → {a:.3f}  順位 {rb}→{ra}{" ★" if rb != ra else ""}')
    if race.org == 'nar':
        entries = {e.get('umaban'): e for e in card_race.get('entries') or []}
        missing = [k for k, *_ in rows if not (entries.get(k) or {}).get('going_window')]
        if missing:
            print(f'  馬場別成績がカードに無く、動かしていない馬: {sorted(missing)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
