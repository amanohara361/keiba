#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""オッズを伏せた勝率が、確定オッズに何を足せたかを測る（段階3・合否の測り方）。

**測り方と合格の線は、結果を1件も見る前（2026-12-28）に決めた。後から動かさない**（決定ログ 2026-12-28・追跡台帳）。
動かすなら SINCE を進めて数え直す。

- 勝率 ∝ 確定単勝オッズの勝率 ×（伏せた勝率）^α。α=0 なら、伏せた勝率は確定オッズに何も足していない。
- 対象：中央・SINCE 以降で、伏せた勝率があり（odds_seen が true の回は除く）、確定オッズがあり、勝ち馬が1頭のレース。
  取消・除外の馬は外して割り戻す。競走中止の馬は含める。モデルの版が「不明」のレースも含める。
- 日付・race_id 順の先頭300Rで1回だけ判定する。届くまで α は出さない（途中の値を見て線を動かさないため）。
- 合格＝次の2つを両方満たす。
  1. 前半150Rで推定した α が正で、それを後半150Rに当てた対数尤度の合計が、確定オッズのままを上回る。
  2. 300R全体の α の95%の幅が0より上にある。
- 合格しても自動では何も変えない。会話で承認にかける。

材料の係数（影の勝率 COEFS）は今は全部0で、影の勝率は朝の市場と同じ。300Rで材料全体の係数も参考に出す（合否には使わない）。
外部通信はしない。数字を出すだけで、予想・買い目には触らない。
"""

import math
from datetime import date

import reason_check

SINCE = date(2027, 1, 1)
TARGET_RACES = 300

# 市場を土台にした影の勝率：市場 × exp(Σ 係数 × 向き×強さ)。係数を変えるときは版も変える。
COEF_VERSION = 'v0（全区分0＝市場のまま）'
COEFS = {}


def material_scores(materials):
    """{馬番: {区分: Σ 向き×強さ}}。"""
    out = {}
    for w in materials or []:
        cell = out.setdefault(int(w['umaban']), {})
        sign = 1 if w['direction'] == '+' else -1
        cell[w['category']] = cell.get(w['category'], 0) + sign * w['strength']
    return out


def shadow_probabilities(market, materials, coefs=None):
    """市場の勝率 {馬番: p} に材料の係数を掛けて割り戻す。"""
    coefs = COEFS if coefs is None else coefs
    scores = material_scores(materials)
    raw = {n: p * math.exp(sum(coefs.get(c, 0.0) * s for c, s in scores.get(n, {}).items()))
           for n, p in market.items()}
    total = sum(raw.values())
    return {n: v / total for n, v in raw.items()}


def collect(days, load_day, load_sheet, cached_result):
    """判定に使えるレースを日付・race_id 順に並べる。"""
    records = []
    for day in sorted(days):
        if day < SINCE:
            continue
        blind = load_day(day)
        if not blind:
            continue
        sheet = load_sheet(day)
        marks = {str(r.race_id): r for r in (sheet.races if sheet else [])}
        for race_id in sorted(blind):
            b = blind[race_id]
            odds, ranks = reason_check.final_odds_and_ranks(cached_result(race_id))
            if odds is None or b.get('odds_seen'):
                continue
            p = {int(k): v for k, v in b['blind_probabilities'].items()}
            inv = {n: 1.0 / o for n, o in odds.items() if o > 0 and n in p}
            winners = [n for n, r in ranks.items() if r == 1]
            # 勝率の無い馬が走っていたら、確定オッズの勝率を作り直すことになるので使わない
            if len(inv) != len(odds) or len(winners) != 1 or winners[0] not in inv:
                continue
            total = sum(inv.values())
            race = marks.get(race_id)
            records.append({
                'day': day, 'race_id': race_id, 'winner': winners[0], 'odds': odds,
                'final': {n: v / total for n, v in inv.items()}, 'blind': {n: p[n] for n in inv},
                'scores': {n: sum(c.values()) for n, c in material_scores(b['materials']).items()},
                'blind_honmei': next(m['umaban'] for m in b['blind_marks'] if m['mark'] == '◎'),
                'honmei': next((n for n in inv if race and race.mark_of(n) == '◎'), None),
                'model': b['run']['model'].split('[')[0], 'effort': b['run']['effort'],
            })
    return records


def _rows(records, x):
    """reason_check.fit_one_coef に渡す形。x(record, 馬番) が係数の掛かる値。"""
    return [(r['day'], [(math.log(r['final'][n]), x(r, n), n == r['winner']) for n in sorted(r['final'])])
            for r in records]


def _log_blind(r, n):
    return math.log(r['blind'][n])


def gain(records, alpha):
    """α を当てたときの対数尤度の合計 − 確定オッズのままの合計。"""
    total = 0.0
    for r in records:
        z = {n: math.log(q) + alpha * _log_blind(r, n) for n, q in r['final'].items()}
        top = max(z.values())
        norm = top + math.log(sum(math.exp(v - top) for v in z.values()))
        total += z[r['winner']] - norm - math.log(r['final'][r['winner']])
    return total


def judge(records, target=TARGET_RACES):
    """事前登録した判定。届く前は件数だけ。"""
    out = {'races': len(records), 'target': target, 'ready': len(records) >= target}
    if not out['ready']:
        return out
    used = records[:target]
    half = target // 2
    first, _ = reason_check.fit_one_coef(_rows(used[:half], _log_blind))
    alpha, se = reason_check.fit_one_coef(_rows(used, _log_blind))
    later = gain(used[half:], first)
    lo, hi = (alpha - 1.96 * se, alpha + 1.96 * se) if se else (None, None)
    beta, beta_se = reason_check.fit_one_coef(_rows(used, lambda r, n: r['scores'].get(n, 0)))
    return {**out, 'first_alpha': first, 'later_gain': later, 'alpha': alpha, 'ci': (lo, hi),
            'material': (beta, beta_se),
            'passed': bool(se) and first > 0 and later > 0 and lo > 0}


def _honmei_cell(records, key):
    """◎の 頭数・勝ち・見込み・z・平均オッズ・1番人気の数・単勝回収率。"""
    rows = [(r, r[key]) for r in records if r[key] in r['final']]
    if not rows:
        return '—'
    n = len(rows)
    wins = sum(r['winner'] == h for r, h in rows)
    exp = sum(r['final'][h] for r, h in rows)
    var = sum(r['final'][h] * (1 - r['final'][h]) for r, h in rows)
    fav = sum(r['odds'][h] == min(r['odds'].values()) for r, h in rows)
    odds = sum(r['odds'][h] for r, h in rows) / n
    roi = sum(r['odds'][h] for r, h in rows if r['winner'] == h) / n
    z = f'{(wins - exp) / math.sqrt(var):+.2f}' if var > 0 else '—'
    return f'{n} | {wins} / {exp:.1f} | {z} | {odds:.1f}倍 | {fav} | {roi:.0%}'


def render_lines(records, target=TARGET_RACES):
    """週次レビューの .md に載せる行。"""
    j = judge(records, target)
    lines = [f'中央・{SINCE.isoformat()}〜。オッズを見ずに書いた全頭の勝率が、確定オッズに何かを足せたか（α）を'
             f'{target}Rで1回だけ判定する。本番の印・買い目には使っていない（`blind_edge.py`・決定ログ 2026-12-28）。', '']
    if not j['ready']:
        lines += [f'- 対象 {j["races"]}R / {target}R。判定前（α は届くまで出さない）。', '']
    else:
        lo, hi = j['ci']
        b, b_se = j['material']
        ci = f'{lo:+.2f}〜{hi:+.2f}' if lo is not None else '—'
        lines += [f'- 前半の α = {j["first_alpha"]:+.2f}。後半に当てた対数尤度の差 {j["later_gain"]:+.2f}（正なら確定オッズのままを上回る）。',
                  f'- 全体の α = {j["alpha"]:+.2f}（95%の幅 {ci}）。',
                  f'- 判定：{"合格（使い方を会話で決める）" if j["passed"] else "不合格（伏せた勝率は使わない）"}',
                  f'- 参考：材料全体の係数 {b:+.3f}' + (f'（標準誤差 {b_se:.3f}）' if b_se else ''), '']
    if not records:
        return lines
    lines += ['参考表（判定はしない）。見込みは確定単勝オッズから出した市場の勝率の合計。', '',
              '| ◎ | R | 勝ち / 見込み | z | 平均オッズ | 1番人気 | 単勝回収率 |', '|---|---|---|---|---|---|---|']

    def pair(label, rs):
        out = []
        for name, key in (('伏せた◎', 'blind_honmei'), ('本番の◎', 'honmei')):
            cell = _honmei_cell(rs, key)
            out.append(f'| {label}{name} | {cell} |' if cell != '—' else f'| {label}{name} | — | — | — | — | — | — |')
        return out

    lines += pair('', records)
    half = len(records) // 2
    if half:
        lines += pair('前半 ', records[:half]) + pair('後半 ', records[half:])
    versions = sorted({(r['model'], r['effort']) for r in records})
    if len(versions) > 1 or '不明' in versions[0]:
        for model, effort in versions:
            lines += pair(f'{model}・{effort} ', [r for r in records if (r['model'], r['effort']) == (model, effort)])
    else:
        lines += ['', f'モデルの版と effort はすべて {versions[0][0]}・{versions[0][1]}。']
    same = [r for r in records if r['honmei'] is not None]
    if same:
        lines += ['', f'伏せた◎と本番の◎が同じ馬：{sum(r["honmei"] == r["blind_honmei"] for r in same)}/{len(same)}R。']
    return lines + ['']


if __name__ == '__main__':
    import bets
    import blind_marks
    import review
    print('\n'.join(render_lines(collect(review.all_bet_days(), blind_marks.load_day, bets.load_sheet,
                                         review.cached_result))))
