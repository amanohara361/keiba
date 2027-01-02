#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""◎の成績を、1番人気の単勝オッズの帯ごとに記録する（2027-01-02 ユーザー「それやってみるか」）。

うちの◎が市場より当たるのは、1番人気が堅いレースか、割れたレースかを後で見分けるための記録。
**オッズの帯だけで買う・買わないは決めない**（同日 ユーザー「オッズがこういう分布だから買う、という分類はできなさそう」）。

**帯と判定の条件は、中央の2027年の結果を1件も見る前（2027-01-02）に決めた。後から動かさない**（決定ログ・追跡台帳）。

- 対象：◎・発走前の検算の単勝・確定結果があるレース。見送ったレースも含む。中央と地方は混ぜない。
- 帯：発走前の最後の検算の、いちばん低い単勝。1倍台・2倍台・3倍台・4倍以上（買う判断のときに見えている値。
  条件 A・B と同じ。review.prestart_filter）。
- ◎の勝ちの見込み：確定単勝を割り戻した市場の勝率。◎が取消・除外のレースは返還なので数えない。
- 比べる相手：同じレースの1番人気。◎と1番人気に同じ差が出るなら、印の力ではなく市場の癖。
- 判定（中央・SINCE 以降の先頭600Rで1回だけ）：4つの帯では1つずつがたまらないので、堅い側（3倍未満）と
  割れた側（3倍以上）の2つだけを比べる。倍率の差が z 2以上・前半と後半で同じ向き・1番人気には同じ差が無い、で「差がある」。
  4つの帯の数字は眺めるだけで、判定に使わない。
- 2026年は参考（同じ期間を見て話を始めたので、判定に入れない）。

外部通信はしない。数字を出すだけで、予想・印・勝率・買い目には触らない。
"""

import math
from datetime import date

import reason_check

SINCE = date(2027, 1, 1)
TARGET_RACES = 600
MIN_Z = 2.0
SPLIT = 3.0
BANDS = [(0, 2.0, '1倍台（堅い）'), (2.0, 3.0, '2倍台'), (3.0, 4.0, '3倍台'), (4.0, math.inf, '4倍以上（割れた）')]
FIRM, SPREAD = '3倍未満', '3倍以上'
SURFACES, GOINGS = ('芝', 'ダ'), ('良', '稍重', '重', '不良')


def _horse(n, odds, ranks, final, places):
    won = ranks.get(n) == 1
    return {'umaban': n, 'won': won, 'p': final[n],
            'win_yen': 100 * odds[n] if won else 0, 'place_yen': places.get(n, 0)}


def collect(days, load_sheet, load_prestart, cached_result, jra_races=(), until=None):
    """日付・race_id 順の記録と、検算の単勝が無くて数えられなかったレース数 {主催者: [日付]}。"""
    tracks = {str(r.get('race_id')): (r.get('馬場'), r.get('馬場状態')) for r in jra_races}
    records, missing = [], {'jra': [], 'nar': []}
    for day in sorted(days):
        sheet = load_sheet(day) if until is None or day <= until else None
        if not sheet:
            continue
        checks = load_prestart(day)
        for race in sorted(sheet.races, key=lambda r: str(r.race_id)):
            race_id, org = str(race.race_id), race.org or 'jra'
            honmei = race.horses_for('◎')
            result = cached_result(race_id)
            odds, ranks = reason_check.final_odds_and_ranks(result)
            if not honmei or odds is None or honmei[0] not in odds:
                continue
            seen = {int(k): float(v) for k, v in ((checks.get(race_id) or {}).get('win_odds') or {}).items() if v}
            if not seen:
                missing.setdefault(org, []).append(day)
                continue
            fav = min(seen, key=lambda n: (seen[n], n))
            total = sum(1.0 / o for o in odds.values())
            final = {n: 1.0 / o / total for n, o in odds.items()}
            places = {int(x['combination'][0]): x['yen'] for x in (result.get('payouts') or {}).get('複勝') or []}
            records.append({'day': day, 'race_id': race_id, 'org': org, 'fav_odds': seen[fav],
                            'track': tracks.get(race_id, (None, None)), 'same': honmei[0] == fav,
                            'honmei': _horse(honmei[0], odds, ranks, final, places),
                            # 検算のあとで取消になった1番人気は数えない
                            'fav': _horse(fav, odds, ranks, final, places) if fav in odds else None})
    return records, missing


def stats(horses):
    """勝ち・見込み・倍率・倍率の誤差（1標準誤差）・単勝と複勝の回収率。"""
    rows = [h for h in horses if h]
    n = len(rows)
    if not n:
        return {'n': 0}
    wins, exp = sum(h['won'] for h in rows), sum(h['p'] for h in rows)
    return {'n': n, 'wins': wins, 'exp': exp, 'ratio': wins / exp,
            'se': math.sqrt(sum(h['p'] * (1 - h['p']) for h in rows)) / exp,
            'win': sum(h['win_yen'] for h in rows) / (100 * n), 'place': sum(h['place_yen'] for h in rows) / (100 * n)}


def gap(records, key='honmei'):
    """割れた側（3倍以上）の倍率 − 堅い側（3倍未満）の倍率。どちらかが0Rなら None。"""
    firm = stats([r[key] for r in records if r['fav_odds'] < SPLIT])
    spread = stats([r[key] for r in records if r['fav_odds'] >= SPLIT])
    if not firm['n'] or not spread['n']:
        return None
    se = math.hypot(firm['se'], spread['se'])
    diff = spread['ratio'] - firm['ratio']
    return {'firm': firm, 'spread': spread, 'diff': diff, 'z': diff / se if se else 0.0}


def judge(records, target=TARGET_RACES):
    """中央・SINCE 以降の先頭 target レースでの1回だけの判定。"""
    rows = [r for r in records if r['org'] == 'jra' and r['day'] >= SINCE]
    out = {'races': len(rows), 'final': None}
    if len(rows) < target:
        return out
    used, half = rows[:target], target // 2
    whole, first, later, fav = gap(used), gap(used[:half]), gap(used[half:]), gap(used, 'fav')
    if not (whole and first and later and fav):
        return out
    sign = 1 if whole['diff'] > 0 else -1
    market = fav['z'] * sign >= MIN_Z
    out['final'] = {'whole': whole, 'first': first, 'later': later, 'fav': fav, 'market': market,
                    'better': SPREAD if sign > 0 else FIRM,
                    'found': abs(whole['z']) >= MIN_Z and first['diff'] * sign > 0 and later['diff'] * sign > 0
                    and not market}
    return out


def _wins(s):
    return f'{s["wins"]}/{s["exp"]:.1f}（{s["ratio"]:.2f}倍±{s["se"]:.2f}）' if s['n'] else '—'


def _table(records):
    if not records:
        return ['まだ対象のレースが無い。']
    lines = ['| 1番人気の単勝 | R（◎＝1番人気） | ◎の勝ち/見込み | ◎の単勝・複勝 | 1番人気の勝ち/見込み | 1番人気の単勝 |',
             '|---|---|---|---|---|---|']
    groups = [(label, lo, hi) for lo, hi, label in BANDS] + [
        (f'**{FIRM}（まとめ）**', 0, SPLIT), (f'**{SPREAD}（まとめ）**', SPLIT, math.inf)]
    for label, lo, hi in groups:
        rows = [r for r in records if lo <= r['fav_odds'] < hi]
        h, f = stats([r['honmei'] for r in rows]), stats([r['fav'] for r in rows])
        if not h['n']:
            lines.append(f'| {label} | 0 | — | — | — | — |')
            continue
        fav_roi = f'{f["win"]:.0%}' if f['n'] else '—'
        lines.append(f'| {label} | {h["n"]}（{sum(r["same"] for r in rows)}） | {_wins(h)} | '
                     f'{h["win"]:.0%}・{h["place"]:.0%} | {_wins(f)} | {fav_roi} |')
    return lines


def _track_table(records):
    """芝ダ×馬場状態に分けた◎の勝ち/見込み（CLAUDE.md：まとめるなら、分けた結果と件数を先に見せる）。"""
    lines = [f'| 馬場 | {FIRM} | {SPREAD} |', '|---|---|---|']
    known = [(s, g) for s in SURFACES for g in GOINGS]
    for label, match in [(f'{s}・{g}', lambda t, k=(s, g): t == k) for s, g in known] + [
            ('記録なし・障害', lambda t: t not in known)]:
        rows = [r for r in records if match(tuple(r['track']))]
        if not rows:
            continue
        cells = [stats([r['honmei'] for r in rows if (r['fav_odds'] < SPLIT) is firm]) for firm in (True, False)]
        lines.append(f'| {label} | ' + ' | '.join(
            f'{c["n"]}R {c["wins"]}/{c["exp"]:.1f}' if c['n'] else '—' for c in cells) + ' |')
    return lines


def _judge_line(j):
    f = j['final']
    if not f:
        return (f'- 中央 {j["races"]}R / {TARGET_RACES}R。判定前（目安：{FIRM}と{SPREAD}の◎の倍率の差が z{MIN_Z:.0f}以上・'
                '前半後半とも同じ向き・1番人気には同じ差が無い）。')
    if f['found']:
        verdict = f'{f["better"]}のほうが当たる。印と勝率の付け方の見直しに使うかを会話で決める'
    elif f['market']:
        verdict = '1番人気にも同じ差があるので市場の癖とみる。印の力とは言えない'
    else:
        verdict = 'この件数では差が見えない（差が無いとは言えない）。記録を続けるかを会話で決める'
    return (f'- 判定（先頭{TARGET_RACES}R）：{FIRM} {_wins(f["whole"]["firm"])}、{SPREAD} {_wins(f["whole"]["spread"])}、'
            f'差 {f["whole"]["diff"]:+.2f}（z{f["whole"]["z"]:+.1f}。前半 {f["first"]["diff"]:+.2f}・後半 {f["later"]["diff"]:+.2f}、'
            f'1番人気は z{f["fav"]["z"]:+.1f}）→ {verdict}')


def render_lines(records, missing=None, week=None):
    """週次レビューの .md に載せる行。week は (開始日, 終了日)。"""
    jra = [r for r in records if r['org'] == 'jra']
    after, before = [r for r in jra if r['day'] >= SINCE], [r for r in jra if r['day'] < SINCE]
    nar = [r for r in records if r['org'] == 'nar' and r['day'] >= SINCE]
    lines = ['発走前の最後の検算で、いちばん低い単勝が何倍だったかでレースを分けた◎の成績（見送ったレースも含む）。'
             '記録だけで、オッズの帯だけで買う・買わないは決めない（`fav_bands.py`・決定ログ 2027-01-02）。', '',
             _judge_line(judge(records))]
    if week:
        lines.append(f'- 今週の中央：{sum(week[0] <= r["day"] <= week[1] for r in after)}R。')
    skipped = {org: sum(d >= SINCE for d in days) for org, days in (missing or {}).items()}
    if any(skipped.values()):
        lines.append(f'- ⚠ 発走前の検算の単勝が無く、数えられなかったレース：中央 {skipped.get("jra", 0)}R・地方 {skipped.get("nar", 0)}R。')
    for title, rows in ((f'中央（{SINCE.year}年〜・判定に使う）', after), ('中央（2026年・参考。判定には入れない）', before)):
        lines += ['', f'### {title}', '']
        if rows:
            lines += ['芝ダ・馬場状態に分けた◎の勝ち/見込み（件数が少ないので眺めるだけ）：', ''] + _track_table(rows) + ['', '全部まとめて：', '']
        lines += _table(rows)
    lines += ['', f'### 地方（{SINCE.year}年〜・参考。判定しない）', ''] + _table(nar)
    return lines + ['', '見込みは確定単勝から出した市場の勝率の合計で、1倍を超えた分が市場より当たった分。±は1標準誤差で、'
                    '±の2倍より小さいずれは偶然でもよく出る。◎と1番人気が同じ帯で同じように良ければ、印ではなく市場の癖。', '']


if __name__ == '__main__':
    import bets
    import review
    print('\n'.join(render_lines(*collect(review.all_bet_days(), bets.load_sheet, review.load_prestart_checks,
                                          review.cached_result, review.load_jra_races()))))
