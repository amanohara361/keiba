#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""期待値がいちばん高い印の馬の単勝＋複勝を買っていたら、の仮想成績（2026-12-29 ユーザー「足しておいて」）。

印は勝率順のまま、買う馬だけ期待値で選ぶ形を、実際には買わずに追う。

**測り方と目安は、1件も見る前（2026-12-29）に決めた。後から動かさない**（決定ログ・追跡台帳）。

- 対象：中央・SINCE 以降で、印と勝率・発走前の検算の単勝・確定結果があるレース。見送ったレースも含む。
- 期待値＝勝率 × 発走前の最後の検算の単勝。印の馬の中で最大の1頭を、毎レース単勝100円＋複勝100円。
  - 本番の勝率：win_probabilities。書いていない馬は検算の市場で按分（bet_builder.apply_subjective）。印は本番の印。
  - 伏せた勝率：data/blind/ のオッズを見ずに書いた勝率と印。odds_seen が true の回は除く。
- 選んだ馬が取消・除外なら、そのレースは返還なので数えない（次点に替えない）。
- 同じレースの本番の◎の単勝＋複勝と並べる。伏せた勝率は記録のあるレースだけなので、◎も同じレースで数え直す。
- 目安（伏せた勝率の行・先頭300Rで1回だけ）：勝ちが見込みの1.25倍以上、z が2以上、前半・後半とも1倍超。
  3つとも満たせば、期待値で買う形への切り替えを会話で決める。満たさなければ切り替えない。
- 見込みは確定単勝を割り戻した市場の勝率の合計。払戻は確定払戻。

外部通信はしない。数字を出すだけで、予想・買い目には触らない。
"""

import math
from datetime import date

import bet_builder
import reason_check

SINCE = date(2027, 1, 1)
TARGET_RACES = 300
MIN_RATIO, MIN_Z = 1.25, 2.0


def best_horse(marked, p, seen):
    """(期待値, 馬番)。印の馬のうち、勝率×検算の単勝が最大の馬。同点は馬番の小さいほう。"""
    values = [(p[n] * seen[n], -n) for n in marked if n in p and n in seen]
    if not values:
        return None
    value, n = max(values)
    return value, -n


def _pick(n, value, odds, ranks, final, places):
    """1頭の成績。出走していなければ None（返還）。"""
    if n not in final:
        return None
    won = ranks.get(n) == 1
    return {'umaban': n, 'value': value, 'won': won, 'p': final[n], 'odds': odds[n],
            'win_yen': 100 * odds[n] if won else 0, 'place_yen': places.get(n, 0)}


def collect(days, load_sheet, load_prestart, load_blind, cached_result):
    """日付・race_id 順に、1レースごとの {'honmei', 'ev', 'blind_ev'}。"""
    records = []
    for day in sorted(days):
        if day < SINCE:
            continue
        sheet = load_sheet(day)
        if not sheet:
            continue
        checks, blinds = load_prestart(day), load_blind(day)
        for race in sorted(sheet.races, key=lambda r: str(r.race_id)):
            race_id = str(race.race_id)
            honmei = race.horses_for('◎')
            if (race.org or 'jra') != 'jra' or not honmei or not race.win_probabilities:
                continue
            seen = {int(k): float(v) for k, v in ((checks.get(race_id) or {}).get('win_odds') or {}).items() if v}
            result = cached_result(race_id)
            odds, ranks = reason_check.final_odds_and_ranks(result)
            if not seen or odds is None:
                continue
            total = sum(1.0 / o for o in odds.values() if o > 0)
            final = {n: 1.0 / o / total for n, o in odds.items() if o > 0}
            places = {int(x['combination'][0]): x['yen'] for x in (result.get('payouts') or {}).get('複勝') or []}

            def pick(found):
                return _pick(found[1], found[0], odds, ranks, final, places) if found else None

            p = bet_builder.apply_subjective(bet_builder.market_win_probabilities(seen), race.win_probabilities)
            record = {'day': day, 'race_id': race_id, 'has_blind': False, 'blind_ev': None,
                      'honmei': pick((None, honmei[0])),
                      'ev': pick(best_horse([m['umaban'] for m in race.marks], p, seen))}
            blind = blinds.get(race_id)
            if blind and not blind.get('odds_seen'):
                record['has_blind'] = True
                record['blind_ev'] = pick(best_horse(
                    [int(m['umaban']) for m in blind['blind_marks']],
                    {int(k): v for k, v in blind['blind_probabilities'].items()}, seen))
            records.append(record)
    return records


def stats(picks):
    """選んだ馬の集計。None（返還・記録なし）は除く。"""
    rows = [x for x in picks if x]
    n = len(rows)
    if not n:
        return {'n': 0}
    wins, exp = sum(x['won'] for x in rows), sum(x['p'] for x in rows)
    var = sum(x['p'] * (1 - x['p']) for x in rows)
    win_yen = [x['win_yen'] for x in rows]
    values = [x['value'] for x in rows if x['value'] is not None]
    return {'n': n, 'wins': wins, 'exp': exp, 'ratio': wins / exp, 'z': (wins - exp) / math.sqrt(var) if var > 0 else None,
            'win': sum(win_yen) / (100 * n), 'win_ex_max': (sum(win_yen) - max(win_yen)) / (100 * n),
            'place': sum(x['place_yen'] for x in rows) / (100 * n), 'odds': sum(x['odds'] for x in rows) / n,
            'over_one': sum(v >= 1 for v in values) if values else None}


def judge(records, target=TARGET_RACES):
    """伏せた勝率の期待値で選んだ馬の、先頭 target レースでの1回だけの判定。"""
    picks = [r['blind_ev'] for r in records if r['blind_ev']]
    if len(picks) < target:
        return {'races': len(picks), 'ready': False}
    used, half = picks[:target], target // 2
    whole, first, later = stats(used), stats(used[:half]), stats(used[half:])
    return {'races': len(picks), 'ready': True, 'whole': whole, 'first': first, 'later': later,
            'passed': whole['ratio'] >= MIN_RATIO and (whole['z'] or 0) >= MIN_Z
            and first['ratio'] > 1 and later['ratio'] > 1}


def _row(label, picks):
    s = stats(picks)
    if not s['n']:
        return f'| {label} | 0 | — | — | — | — | — | — | — |'
    z = f'{s["z"]:+.1f}' if s['z'] is not None else '—'
    over = f'{s["over_one"]}R' if s['over_one'] is not None else '—'
    return (f'| {label} | {s["n"]} | {s["wins"]} / {s["exp"]:.1f} | {s["ratio"]:.2f}倍 | {z} | '
            f'{s["win"]:.0%}（{s["win_ex_max"]:.0%}） | {s["place"]:.0%} | {s["odds"]:.1f}倍 | {over} |')


def render_lines(records, target=TARGET_RACES):
    """週次レビューの .md に載せる行。"""
    j = judge(records, target)
    lines = [f'中央・{SINCE.isoformat()}〜。印の馬のうち「勝率×検算の単勝」がいちばん高い1頭を、毎レース単勝100円＋複勝100円買っていたら、の成績。'
             '実際には買っていない（`ev_tracking.py`・決定ログ 2026-12-29）。', '']
    if j['ready']:
        lines += [f'- 判定（伏せた勝率・先頭{target}R）：勝ち {j["whole"]["ratio"]:.2f}倍・z{j["whole"]["z"]:+.1f}、'
                  f'前半 {j["first"]["ratio"]:.2f}倍・後半 {j["later"]["ratio"]:.2f}倍 → '
                  f'{"目安に届いた（切り替えを会話で決める）" if j["passed"] else "目安に届かない（切り替えない）"}', '']
    else:
        lines += [f'- 伏せた勝率 {j["races"]}R / {target}R。判定前（目安：勝ちが見込みの{MIN_RATIO}倍以上・z{MIN_Z:.0f}以上・前半後半とも1倍超）。', '']
    if not records:
        return lines
    blind = [r for r in records if r['has_blind']]
    lines += ['| 買う馬 | R | 勝ち / 見込み | 倍率 | z | 単勝（最大の払戻を抜く） | 複勝 | 平均オッズ | 期待値1以上 |',
              '|---|---|---|---|---|---|---|---|---|',
              _row('本番の◎（今の形）', [r['honmei'] for r in records]),
              _row('期待値最大（本番の勝率）', [r['ev'] for r in records])]
    if blind:
        lines += [_row('伏せた記録のあるレースの本番の◎', [r['honmei'] for r in blind]),
                  _row('期待値最大（伏せた勝率）', [r['blind_ev'] for r in blind])]
    return lines + ['', '見込みは確定単勝から出した市場の勝率の合計。途中の数字で買い方は変えない。', '']


if __name__ == '__main__':
    import bets
    import blind_marks
    import review
    print('\n'.join(render_lines(collect(review.all_bet_days(), bets.load_sheet, review.load_prestart_checks,
                                         blind_marks.load_day, review.cached_result))))
