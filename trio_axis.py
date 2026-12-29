#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3連複「◎○の2頭軸で、3頭目をほかの印へ流す」を買っていたら、の仮想成績（2026-12-29 ユーザー「集計に足して」）。

印のボックスはガミと抜けが多い。軸2頭を固定して3頭目だけ広げる形が効くかを、実際には買わずに追う。

**測り方と目安は、2027年の結果を1件も見る前（2026-12-29）に決めた。後から動かさない**（決定ログ・追跡台帳）。

- 対象：中央・8頭以上で、◎○とほかの印・確定結果があるレース。見送ったレースも含む。
- 買い方：◎−○−（▲・△の1頭ずつ）の3連複を各100円。印はその日の最後の印、払戻は確定払戻。
  - ◎か○が取消・除外なら全部返還なので数えない。3頭目が取消・除外なら、その1点だけ除く。競走中止は外れに数える。
- 比べる相手：同じレースで、同じ点数を人気順に買った場合（1・2番人気の2頭軸で、3番人気から順に流す）。
  印の行だけが良ければ印の効き、両方が良ければ買い方の効き。
- 見込み：確定単勝から出した、その組が当たる率の合計（Henery 補正。harville_check.HENERY）。
- 形は 2026-08〜12 の成績を見て選んだので、2026年は参考。判定は SINCE 以降だけで行う。
- 途中の打ち切り（先頭300R）：的中が見込みの1.0倍未満なら、記録をやめるかを会話で決める。
- 判定（先頭600Rで1回だけ）：的中が見込みの1.25倍以上・z 2以上・前半後半とも1倍超・回収率100%以上。
  全部満たせば、買うかを会話で決める。満たさなければ買わない。

外部通信はしない。数字を出すだけで、予想・買い目には触らない。
"""

import math
from datetime import date

import harville_check
import reason_check
import results as results_module

SINCE = date(2027, 1, 1)
STOP_RACES, TARGET_RACES = 300, 600
MIN_RATIO, MIN_Z, MIN_ROI = 1.25, 2.0, 1.0
MIN_FIELD = 8
MARK_ORDER = '◎○▲△'
SIDES = (('marks', '◎○から印へ'), ('popular', '人気順で同じ点数'))


def _line(axis, thirds, trios, payouts):
    """2頭軸の1レース分。{'points', 'returned', 'p'}。p はどれか1点が当たる見込み。"""
    combos = [(*axis, u) for u in thirds]
    return {'points': len(combos),
            'returned': sum(results_module.payout_for(payouts, '3連複', c) for c in combos),
            'p': sum(trios.get(frozenset(c), 0.0) for c in combos)}


def score(race, result):
    """1レースの {'marks', 'popular'}。買えない・精算できないレースは None。"""
    honmei, taikou = race.horses_for('◎')[:1], race.horses_for('○')[:1]
    odds, ranks = reason_check.final_odds_and_ranks(result)
    payouts = (result or {}).get('payouts') or {}
    if not honmei or not taikou or odds is None or not payouts.get('3連複'):
        return None
    ran = set(ranks) | {h['umaban'] for h in result.get('non_finishers') or []
                        if h.get('status') in ('中止', '失格')}
    axis = honmei + taikou
    thirds = [u for mark in MARK_ORDER for u in race.horses_for(mark) if u in ran and u not in axis]
    if len(ran) < MIN_FIELD or not set(axis) <= ran or not thirds:
        return None
    trios = harville_check.trio_probabilities(harville_check.market_probabilities(odds), harville_check.HENERY)
    total = sum(trios.values())          # 補正の式は合計が1からわずかにずれる
    trios = {k: v / total for k, v in trios.items()}
    ninki = {h['umaban']: h.get('ninki') or 99 for h in result['finishing_order']}
    popular = sorted(odds, key=lambda u: (odds[u], ninki.get(u, 99), u))
    return {'marks': _line(axis, thirds, trios, payouts),
            'popular': _line(popular[:2], popular[2:2 + len(thirds)], trios, payouts)}


def collect(days, load_sheet, cached_result, until=None):
    """日付・race_id 順に、1レースごとの {'day', 'race_id', 'marks', 'popular'}。"""
    records = []
    for day in sorted(days):
        sheet = load_sheet(day) if until is None or day <= until else None
        for race in sorted(sheet.races if sheet else [], key=lambda r: str(r.race_id)):
            if (race.org or 'jra') != 'jra':
                continue
            scored = score(race, cached_result(race.race_id))
            if scored:
                records.append({'day': day, 'race_id': str(race.race_id), **scored})
    return records


def stats(lines):
    n = len(lines)
    if not n:
        return {'n': 0}
    points, returned = sum(x['points'] for x in lines), [x['returned'] for x in lines]
    hits, exp = sum(y > 0 for y in returned), sum(x['p'] for x in lines)
    var = sum(x['p'] * (1 - x['p']) for x in lines)
    return {'n': n, 'points': points, 'hits': hits, 'exp': exp, 'ratio': hits / exp,
            'z': (hits - exp) / math.sqrt(var),
            'gami': sum(0 < x['returned'] < 100 * x['points'] for x in lines),
            'roi': sum(returned) / (100 * points),
            'roi_ex_max': (sum(returned) - max(returned)) / (100 * points)}


def judge(records, stop=STOP_RACES, target=TARGET_RACES):
    """SINCE 以降の先頭 stop レースでの打ち切りと、先頭 target レースでの1回だけの判定。"""
    lines = [r['marks'] for r in records if r['day'] >= SINCE]
    out = {'races': len(lines), 'interim': None, 'final': None}
    if len(lines) >= stop:
        s = stats(lines[:stop])
        out['interim'] = {**s, 'stop': s['ratio'] < 1}
    if len(lines) >= target:
        whole = stats(lines[:target])
        first, later = stats(lines[:target // 2]), stats(lines[target // 2:target])
        out['final'] = {**whole, 'first': first, 'later': later,
                        'passed': whole['ratio'] >= MIN_RATIO and whole['z'] >= MIN_Z and whole['roi'] >= MIN_ROI
                        and first['ratio'] > 1 and later['ratio'] > 1}
    return out


def _row(period, label, lines):
    s = stats(lines)
    if not s['n']:
        return f'| {period} | {label} | 0 | — | — | — | — | — |'
    return (f'| {period} | {label} | {s["n"]} | {s["points"]}（{s["points"] / s["n"]:.1f}） | '
            f'{s["hits"]}（{s["hits"] / s["n"]:.0%}） | {s["exp"]:.1f}（{s["ratio"]:.2f}倍・z{s["z"]:+.1f}） | '
            f'{s["gami"]} | {s["roi"]:.0%}（{s["roi_ex_max"]:.0%}） |')


def render_lines(records, week=None):
    """週次レビューの .md に載せる行。week は (開始日, 終了日)。"""
    j = judge(records)
    lines = [f'中央・8頭以上。◎○を軸に、3頭目をほかの印へ1点100円ずつ流していたら、の成績。実際には買っていない'
             f'（`trio_axis.py`・決定ログ 2026-12-29）。判定に使うのは {SINCE.isoformat()} 以降だけ。', '']
    if j['final']:
        f = j['final']
        lines.append(f'- 判定（先頭{TARGET_RACES}R）：的中 {f["ratio"]:.2f}倍・z{f["z"]:+.1f}、前半 {f["first"]["ratio"]:.2f}倍・'
                     f'後半 {f["later"]["ratio"]:.2f}倍、回収率 {f["roi"]:.0%} → '
                     f'{"目安に届いた（買うかを会話で決める）" if f["passed"] else "目安に届かない（買わない）"}')
    else:
        lines.append(f'- {j["races"]}R / {TARGET_RACES}R。判定前（目安：的中が見込みの{MIN_RATIO}倍以上・z{MIN_Z:.0f}以上・'
                     f'前半後半とも1倍超・回収率{MIN_ROI:.0%}以上）。')
    if j['interim']:
        s = j['interim']
        lines.append(f'- 途中の確認（先頭{STOP_RACES}R）：的中 {s["ratio"]:.2f}倍 → '
                     f'{"1倍未満。記録をやめるかを会話で決める" if s["stop"] else "続ける"}')
    after = [r for r in records if r['day'] >= SINCE]
    periods = [(f'{SINCE.year}年〜', after),
               ('2026年（形を選んだ期間・参考）', [r for r in records if r['day'] < SINCE])]
    if week:
        periods.insert(0, ('今週', [r for r in records if week[0] <= r['day'] <= week[1]]))
    lines += ['', '| 期間 | 2頭軸 | R | 点数（1Rあたり） | 的中 | 見込み（倍率） | ガミ | 回収率（最大の払戻を抜く） |',
              '|---|---|---|---|---|---|---|---|']
    lines += [_row(period, label, [r[key] for r in rows]) for period, rows in periods for key, label in SIDES]
    return lines + ['', '見込みは確定単勝から計算した的中数。印の行だけが良ければ印の効き、両方が良ければ買い方の効き。'
                    '途中の数字で買い方は変えない。', '']


if __name__ == '__main__':
    import bets
    import review
    print('\n'.join(render_lines(collect(review.all_bet_days(), bets.load_sheet, review.cached_result))))
