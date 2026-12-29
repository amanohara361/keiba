#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""月別の成績（週次レビューの付録）。記録だけで、判定も買い方の変更もしない。

動画の「何月に勝ち、何月に負けたか」を毎年ためる（2026-12-30 ユーザー承認）。
1か月は芝・ダートに分けると20〜40レースしかなく、回収率は偶然で大きく動く。
そのため回収率には誤差の幅を必ず添え、結論は1年分たまってから出す
（決定ログ 2026-12-30「月別の成績を週次レビューに足す」）。
"""

import glob
import json
import logging
import math
import os
import re
from datetime import date

import bet_gates

logger = logging.getLogger(__name__)

SURFACES = ('芝', 'ダ')
LONGSHOT_NINKI = 6  # 「荒れた」の物差し：6番人気以下の勝ち


def load_dated_races(data_dir):
    """data_jra/ の [(開催日, レース)]。日付はファイル名（YYYYMMDD_場.json）にしか無い。"""
    out = []
    for path in sorted(glob.glob(os.path.join(data_dir, '*.json'))):
        m = re.match(r'(\d{4})(\d{2})(\d{2})_', os.path.basename(path))
        if not m:
            continue
        with open(path, encoding='utf-8') as f:
            out += [(date(*map(int, m.groups())), race) for race in json.load(f)]
    return out


def roi_with_error(returns):
    """100円ずつ買った払戻の列 -> (回収率%, 95%の誤差幅)。2件未満は幅を出せないので None。"""
    n = len(returns)
    if not n:
        return None, None
    mean = sum(returns) / n
    if n < 2:
        return mean, None
    var = sum((x - mean) ** 2 for x in returns) / (n - 1)
    return mean, 1.96 * math.sqrt(var / n)


def _simple_returns(entries, name):
    bets_ = [(e.get('simple_bets') or {}).get(name) for e in entries]
    return [b['returned'] / b['staked'] * 100 for b in bets_ if b and b['staked']]


def own_months(history, org, not_scored, surface_of=None):
    """予想したレースを (年, 月) ごとに集計する。"""
    groups = {}
    for day in history:
        for e in day['entries']:
            if e.get('org', 'jra') == org and e['category'] not in not_scored:
                groups.setdefault((day['date'].year, day['date'].month), []).append((day['date'], e))
    rows = []
    for ym, dated in sorted(groups.items()):
        entries = [e for _, e in dated]
        kept = [e for e in entries if e['staked'] > 0 and not e['blocked']]
        horse_rows = [(d, org, e['horse_rows']) for d, e in dated if e.get('horse_rows')]
        stat = bet_gates.honmei_since(horse_rows, org, date.min) if horse_rows else None
        rows.append({
            'ym': ym, 'races': len(entries), 'bought': len(kept),
            'staked': sum(e['staked'] for e in kept),
            'returned': sum(e['returned'] for e in kept),
            'win': _simple_returns(entries, '◎単勝'),
            'place': _simple_returns(entries, '◎複勝'),
            'win_stat': (stat or {}).get('win'),
            'by_surface': {s: _simple_returns(
                [e for e in entries if (surface_of or {}).get(str(e.get('race_id'))) == s], '◎単勝')
                for s in SURFACES},
        })
    return rows


def market_months(dated_races):
    """中央の全レース（予想していないものも含む）の荒れ方を、月×芝ダで数える。障害は除く。"""
    groups = {}
    for day, race in dated_races:
        if race.get('馬場') not in SURFACES:
            continue
        winners = [h for h in race['horses'] if h.get('着順') == 1]
        favorites = [h for h in race['horses'] if str(h.get('人気')) == '1']
        if not winners or not favorites:
            continue
        g = groups.setdefault((day.year, day.month, race['馬場']),
                              {'races': 0, 'heavy': 0, 'fav_win': 0, 'long_win': 0, 'fav_returns': []})
        g['races'] += 1
        g['heavy'] += race.get('馬場状態') in ('稍重', '重', '不良')
        # 1番人気が同じオッズで2頭いる・同着のレースは、当たった割合で数える
        won = [h for h in favorites if h['着順'] == 1]
        g['fav_win'] += len(won) / len(favorites)
        g['long_win'] += any(str(h.get('人気')).isdigit() and int(h['人気']) >= LONGSHOT_NINKI
                             for h in winners)
        g['fav_returns'].append(sum(float(h['単勝']) * 100 for h in won) / len(winners) / len(favorites))
    return groups


def _roi_cell(returns):
    mean, err = roi_with_error(returns)
    if mean is None:
        return '—'
    return f'{mean:.0f}%' + (f'±{err:.0f}' if err is not None else '') + f'（{len(returns)}R）'


def _ym(ym):
    return f'{ym[0]}-{ym[1]:02d}'


def _money(row):
    if not row['staked']:
        return '— | —'
    return (f"{row['returned'] - row['staked']:+,}円 | "
            f"{row['returned'] / row['staked'] * 100:.0f}%")


def render_lines(own, market):
    """own = [(見出し, own_months() の戻り値)]"""
    lines = [
        '## 月別の成績（記録のみ・買い方は変えない）', '',
        '収支は買い目どおりに買った場合の計算（実際の購入額ではない）。◎単勝・◎複勝は、見送りも含む全レースを'
        '100円ずつ買った場合の回収率。±は95%の誤差の幅で、**幅が重なる月どうしは差があると言えない**。'
        '買い方・手順・AIの版が途中で変わっているので、月の差がそのまま季節の差ではない。'
        '判断は1年分たまってから（決定ログ 2026-12-30）。', '']
    for label, rows in own:
        if not rows:
            continue
        split = any(r['by_surface'][s] for r in rows for s in SURFACES)
        lines += [f'### {label}', '',
                  '| 月 | 予想 | 購入 | 収支 | 回収率 | ◎単勝 | '
                  + ('◎単勝・芝 | ◎単勝・ダート | ' if split else '')
                  + '◎複勝 | ◎の勝ち（実数/市場の見込み） |',
                  '|' + '---|' * (10 if split else 8)]
        for r in rows:
            st = r['win_stat']
            surf = ''.join(f"{_roi_cell(r['by_surface'][s])} | " for s in SURFACES) if split else ''
            lines.append(
                f"| {_ym(r['ym'])} | {r['races']}R | {r['bought']}R | {_money(r)} | {_roi_cell(r['win'])} | "
                f"{surf}{_roi_cell(r['place'])} | "
                + (f"{st['actual']}/{st['expected']:.1f}" if st else '—') + ' |')
        lines.append('')
    if market:
        lines += ['### 中央の全レースの荒れ方（予想していないレースも含む）', '',
                  '| 月 | 芝ダ | レース（うち良以外） | 1番人気の勝率 | 6番人気以下の勝ち | 1番人気の単勝回収率 |',
                  '|---|---|---|---|---|---|']
        order = sorted(market, key=lambda k: (k[0], k[1], SURFACES.index(k[2])))
        for key in order:
            g = market[key]
            n = g['races']
            mean, err = roi_with_error(g['fav_returns'])
            lines.append(f"| {_ym(key)} | {'芝' if key[2] == '芝' else 'ダート'} | {n}R（{g['heavy']}R） | "
                         f"{g['fav_win'] / n:.0%} | {g['long_win'] / n:.0%} | "
                         f'{mean:.0f}%' + (f'±{err:.0f}' if err is not None else '') + ' |')
        lines.append('')
    return lines


def report(history, not_scored, orgs, data_dir):
    """週次レビューに載せる行。失敗しても本体を止めない（失敗したことは表に出す）。"""
    try:
        dated = load_dated_races(data_dir)
        surface_of = {str(r.get('race_id')): r.get('馬場') for _, r in dated}
        own = [(label, own_months(history, org, not_scored, surface_of)) for org, label in orgs]
        return render_lines(own, market_months(dated))
    except Exception:  # noqa: BLE001 - 付録の集計なので本体を止めない
        logger.exception('月別の成績の集計に失敗しました')
        return ['## 月別の成績', '', '集計に失敗した（実行ログを確認すること）。', '']
