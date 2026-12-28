#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""着順別の率（rank_probs.py）が、実際の着順に近かったかを採点する（2026-12-28）。

比べる相手は、市場（単勝オッズ）・朝の印・朝の勝率。見るのは次の3つ。

1. **4〜8着以内率まで足すと、順位の見立てが良くなるか**：1〜3着以内率の合計の順と、1〜8着以内率の合計の順を比べる。
2. **今の予想より3着以内に近いか**：印を付けたレースだけで、朝の同じ時刻の値どうしを比べる。
3. **書いた率がそのとおりに起きているか**：複勝率の帯ごとに、見込みと実際を並べる。

朝の勝率と市場の「3着以内の率」は、勝率から Henery 補正の式（`harville_check.HENERY`）で出す。
Harville のままだと人気馬を高く見すぎるのが分かっている（決定ログ 2026-11-06）。

    python3 rank_check.py                          # これまでの記録を採点
    python3 rank_check.py backtest --since 2026-10-24
        # 記録を始める前の開催を、その週より前の結果だけで作った係数で採点する（1週あたり10秒ほど）

外部ライブラリは使わない。外のサイトも見ない。
"""

import argparse
import glob
import logging
import math
import os
import sys
from collections import defaultdict
from datetime import date, timedelta

import bets
import harville_check
import place_odds
import rank_probs

BANDS = (0.0, 0.1, 0.2, 0.35, 0.5, 0.65, 1.01)
GOINGS = ('良', '稍重', '重', '不良')
MARK_ORDER = '◎○▲△'

logger = logging.getLogger('rank_check')


# ----------------------------------------------------------------------
# 材料をそろえる
# ----------------------------------------------------------------------

def place_from_wins(p, lambdas=harville_check.HENERY):
    """{馬番: 勝率} → {馬番: 3着以内率}（Henery 補正）。"""
    out = dict.fromkeys(p, 0.0)
    for order, prob in harville_check.top3_orders(p, lambdas):
        for u in order:
            out[u] += prob
    total = sum(out.values())          # 補正の式は合計が3からわずかにずれる
    return {u: min(v * 3 / total, 1.0) for u, v in out.items()}


def fill_wins(market, stated):
    """朝の勝率（一部の馬だけ書いてある）を全頭に広げる。書いていない馬は、残りを市場の比で分ける。"""
    given = {u: v for u, v in stated.items() if u in market and v and v > 0}
    rest = [u for u in market if u not in given]
    left = max(1.0 - sum(given.values()), 0.02)
    mass = sum(market[u] for u in rest)
    out = dict(given)
    out.update({u: left * market[u] / mass for u in rest})
    return harville_check.normalize(out)


def sheets_by_race(days):
    out = {}
    for day in days:
        try:
            sheet = bets.load_sheet(day)
        except Exception:  # noqa: BLE001 - 古い形式の1日で全体を止めない
            logger.warning('%s の買い目ファイルを読めませんでした', day)
            continue
        for race in (sheet.races if sheet else []):
            if race.org == 'jra':
                out[race.race_id] = race
    return out


def mark_scores(race):
    """印を点数にする（◎が最大。同じ△どうしは書いた順）。"""
    out = {}
    for i, m in enumerate(race.marks):
        if m['mark'] in MARK_ORDER:
            out[m['umaban']] = 100 - 10 * MARK_ORDER.index(m['mark']) - 0.01 * i
    return out


def make_item(result, rates, odds, race=None):
    """1レース・1時点の採点の材料。rates は {'with_odds': {馬番: [8つ]}, 'no_odds': {...}}。"""
    finish = {h['umaban']: h['rank'] for h in result['horses']}
    odds = {u: o for u, o in odds.items() if o and u in finish}
    if set(odds) != set(finish) or any(set(rates[v]) != set(finish) for v in rank_probs.VERSIONS):
        return None      # 記録のあとで取消・除外・競走中止が出たレースは、率の合計が合わないので採点しない
    market = harville_check.market_probabilities(odds)
    item = {'race_id': result['race_id'], 'day': result['day'], 'surface': result['surface'],
            'going': result.get('going'), 'finish': finish, 'market': market, 'rates': rates,
            'marks': None, 'wins': None}
    if race is not None:
        item['marks'] = mark_scores(race) or None
        stated = {int(u): v for u, v in (race.win_probabilities or {}).items()}
        item['wins'] = fill_wins(market, stated) if stated else None
    return item


def collect(which='last', until=None, rank_dir=None, odds_dir=None, results=None):
    """記録（data/rank_probs）と結果（data_jra）を突き合わせる。"""
    rank_dir = rank_dir or rank_probs.OUT_DIR
    odds_dir = odds_dir or place_odds.OUT_DIR
    paths = sorted(glob.glob(os.path.join(rank_dir, '20*.json')))
    days = [date.fromisoformat(os.path.basename(p)[:10]) for p in paths]
    days = [d for d in days if until is None or d <= until]
    if not days:
        return []
    results = {r['race_id']: r for r in (rank_probs.load_results() if results is None else results)}
    sheets = sheets_by_race(days)
    out = []
    for day in days:
        prices = place_odds.load_record(os.path.join(odds_dir, f'{day.isoformat()}.json'))
        for rid, entry in rank_probs.load_day(day, rank_dir).items():
            snap, price = entry.get(which), (prices.get(rid) or {}).get(which)
            if rid not in results or not snap or not price or price['taken_at'] != snap['taken_at']:
                continue               # オッズと率は、同じ回に読んだものどうしだけを使う
            rates = {v: {int(u): row for u, row in snap[v].items()} for v in rank_probs.VERSIONS}
            item = make_item(results[rid], rates, {int(u): v[0] for u, v in price['horses'].items()},
                             sheets.get(rid))
            if item:
                out.append(item)
    return out


# ----------------------------------------------------------------------
# 採点
# ----------------------------------------------------------------------

def _ranks(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for t in order[i:j + 1]:
            out[t] = (i + j) / 2 + 1
        i = j + 1
    return out


def correlation(xs, ys):
    """順位相関（1で完全に一致、0で無関係）。"""
    a, b = _ranks(xs), _ranks(ys)
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den else 0.0


def order_score(scores, finish):
    """(1番手が勝ったか, 上位3頭のうち3着以内に来た数, 順位相関)。印のように一部の馬だけなら相関は None。"""
    ranked = sorted(scores, key=lambda u: (-scores[u], u))
    corr = None
    if set(scores) == set(finish):
        corr = correlation([-scores[u] for u in finish], [finish[u] for u in finish])
    return (float(finish.get(ranked[0]) == 1), float(sum(finish.get(u, 99) <= 3 for u in ranked[:3])), corr)


def place_loss(p3, finish):
    """複勝率のずれ（1頭あたりの対数損失。小さいほど良い）。"""
    total = 0.0
    for u, rank in finish.items():
        p = min(max(p3[u], 1e-6), 1 - 1e-6)
        total -= math.log(p if rank <= 3 else 1 - p)
    return total / len(finish)


def pick(item, version, ks):
    return {u: sum(item['rates'][version][u][k - 1] for k in ks) for u in item['finish']}


TOP3 = range(1, 4)
TOP8 = range(1, rank_probs.DEPTH + 1)
METHODS = {
    '市場（単勝の人気順）': lambda i: i['market'],
    '朝の印': lambda i: i['marks'],
    '朝の勝率': lambda i: i['wins'],
    '機械・勝率だけ': lambda i: pick(i, 'with_odds', [1]),
    '機械・複勝率': lambda i: pick(i, 'with_odds', [3]),
    '機械・1〜3着の合計': lambda i: pick(i, 'with_odds', TOP3),
    '機械・1〜8着の合計': lambda i: pick(i, 'with_odds', TOP8),
    '当日オッズなし・勝率だけ': lambda i: pick(i, 'no_odds', [1]),
    '当日オッズなし・1〜3着の合計': lambda i: pick(i, 'no_odds', TOP3),
    '当日オッズなし・1〜8着の合計': lambda i: pick(i, 'no_odds', TOP8),
}
PLACE_METHODS = {
    '市場（単勝から計算）': lambda i: place_from_wins(i['market']),
    '朝の勝率から計算': lambda i: place_from_wins(i['wins']),
    '機械の複勝率': lambda i: pick(i, 'with_odds', [3]),
    '機械の複勝率（当日オッズなし）': lambda i: pick(i, 'no_odds', [3]),
}
ALL_RACES = [m for m in METHODS if not m.startswith('朝')]
MARKED_RACES = ['市場（単勝の人気順）', '朝の印', '朝の勝率', '機械・複勝率', '機械・1〜3着の合計', '機械・1〜8着の合計']


def paired(xs, ys):
    """同じレースどうしの差 (平均, 誤差の幅＝標準誤差)。"""
    diffs = [x - y for x, y in zip(xs, ys)]
    n = len(diffs)
    mean = sum(diffs) / n
    if n < 2:
        return mean, None
    return mean, math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1) / n)


def _mean(xs):
    return sum(xs) / len(xs)


def _diff(xs, ys, digits=3):
    mean, err = paired(xs, ys)
    return f'{mean:+.{digits}f}' + ('' if err is None else f'±{err:.{digits}f}')


def order_table(items, names):
    base = [order_score(METHODS[names[0]](i), i['finish']) for i in items]
    lines = ['| 並べ方 | 1番手の勝ち | 上位3頭のうち3着以内 | 着順との一致度 |', '|---|---|---|---|']
    for name in names:
        got = [order_score(METHODS[name](i), i['finish']) for i in items]
        cells = [f'{_mean([g[0] for g in got]):.1%}', f'{_mean([g[1] for g in got]):.3f}頭']
        if name != names[0]:
            cells[1] += f'（{_diff([g[1] for g in got], [b[1] for b in base])}）'
        if got[0][2] is None:
            cells.append('—')
        else:
            cells.append(f'{_mean([g[2] for g in got]):.3f}'
                         + ('' if name == names[0] else f'（{_diff([g[2] for g in got], [b[2] for b in base])}）'))
        lines.append(f'| {name} | ' + ' | '.join(cells) + ' |')
    return lines + ['']


def place_table(items, names):
    base = [place_loss(PLACE_METHODS[names[0]](i), i['finish']) for i in items]
    lines = ['| 複勝率の出し方 | ずれ（小さいほど良い） | 市場との差 |', '|---|---|---|']
    for name in names:
        got = [place_loss(PLACE_METHODS[name](i), i['finish']) for i in items]
        lines.append(f'| {name} | {_mean(got):.4f} | ' + ('—' if name == names[0] else _diff(got, base, 4)) + ' |')
    return lines + ['']


def depth_effect(items, version):
    """1〜8着の合計で並べたときと、1〜3着の合計で並べたときの差。((上位3頭), (一致度))。"""
    a = [order_score(pick(i, version, TOP8), i['finish']) for i in items]
    b = [order_score(pick(i, version, TOP3), i['finish']) for i in items]
    return tuple(paired([x[c] for x in a], [y[c] for y in b]) for c in (1, 2))


def calibration(items, rate_of):
    """複勝率の帯ごとに (下端, 上端, 頭数, 見込みの平均, 実際)。"""
    cells = defaultdict(list)
    for i in items:
        rates = rate_of(i)
        for u, rank in i['finish'].items():
            for lo, hi in zip(BANDS, BANDS[1:]):
                if lo <= rates[u] < hi:
                    cells[lo, hi].append((rates[u], rank <= 3))
    return [(lo, hi, len(v), _mean([p for p, _ in v]), _mean([y for _, y in v]))
            for (lo, hi), v in sorted(cells.items())]


def by_condition(items):
    """芝ダ×馬場の重さごと（混ぜない。CLAUDE.md 2026-12-23）。"""
    lines = ['| 芝ダ・馬場 | レース | 上位3頭のうち3着以内：市場 | 機械・複勝率 | 機械・1〜8着の合計 | 複勝率のずれ：市場との差 |',
             '|---|---|---|---|---|---|']
    for surface in ('芝', 'ダ'):
        for going in GOINGS + (None,):
            sel = [i for i in items if i['surface'] == surface
                   and (i['going'] == going if going else i['going'] not in GOINGS)]
            if not sel:
                continue
            hit = lambda name: [order_score(METHODS[name](i), i['finish'])[1] for i in sel]  # noqa: E731, B023
            loss = lambda name: [place_loss(PLACE_METHODS[name](i), i['finish']) for i in sel]  # noqa: E731, B023
            lines.append(f"| {surface}・{going or '不明'} | {len(sel)} | {_mean(hit('市場（単勝の人気順）')):.2f}頭 "
                         f"| {_mean(hit('機械・複勝率')):.2f}頭 | {_mean(hit('機械・1〜8着の合計')):.2f}頭 "
                         f"| {_diff(loss('機械の複勝率'), loss('市場（単勝から計算）'), 4)} |")
    return lines + ['']


def report_lines(last, first, odds_label='発走前の最後のオッズ'):
    """週次レビューに載せる行。last は発走前の最後の値の全レース、first は朝の値（印のあるレースだけ使う）。"""
    lines = ['## 着順別の率（機械の計算）の採点', '']
    if not last:
        return lines + ['まだ結果と突き合わせられる記録がありません（2026-12-28 開始）。', '']
    lines += [f'印・買い目には使っていない記録。{len(last)}レース（平地・{odds_label}）。'
              '（ ）は1行目との差±誤差の幅で、差が幅の2倍に届かないうちは「まだ分からない」と読む。', '']
    lines += ['### 芝ダ×馬場の重さ別', ''] + by_condition(last)
    lines += ['### 全レースの合計', ''] + order_table(last, ALL_RACES)
    lines += place_table(last, [m for m in PLACE_METHODS if not m.startswith('朝')])
    lines += ['### 4〜8着以内率まで足した効果（1〜3着の合計との差）', '']
    for version, label in (('with_odds', '当日オッズあり'), ('no_odds', '当日オッズなし')):
        top3, corr = depth_effect(last, version)
        show = lambda d: f'{d[0]:+.3f}' + ('' if d[1] is None else f'±{d[1]:.3f}')  # noqa: E731
        lines.append(f'- {label}：上位3頭のうち3着以内 {show(top3)}頭、着順との一致度 {show(corr)}')
    lines += ['', '### 複勝率の帯ごとの見込みと実際（機械・当日オッズあり）', '',
              '| 複勝率 | 頭数 | 見込み | 実際 |', '|---|---|---|---|']
    for lo, hi, n, want, got in calibration(last, lambda i: pick(i, 'with_odds', [3])):
        lines.append(f'| {lo:.0%}〜{min(hi, 1):.0%} | {n} | {want:.1%} | {got:.1%} |')
    lines.append('')
    marked = [i for i in first if i['marks'] and i['wins'] and len(i['marks']) >= 3]
    lines += ['### 今の予想との比較（印を付けたレース・朝の値どうし）', '']
    if not marked:
        return lines + ['まだありません。', '']
    lines += [f'{len(marked)}レース。', ''] + order_table(marked, MARKED_RACES)
    lines += place_table(marked, list(PLACE_METHODS))
    machine, stated = ([place_loss(PLACE_METHODS[m](i), i['finish']) for i in marked]
                       for m in ('機械の複勝率', '朝の勝率から計算'))
    return lines + [f'- 複勝率のずれ、機械−朝の勝率：{_diff(machine, stated, 4)}（マイナスなら機械の方が実際に近い）', '']


# ----------------------------------------------------------------------
# 記録を始める前の開催
# ----------------------------------------------------------------------

def _card_odds(cards):
    """カードを作った時点（前夜〜朝）の単勝。{race_id: {馬番: 単勝}}。"""
    out = {}
    for _, card in cards:
        for r in card.get('races') or []:
            odds = (r.get('odds') or {}).get('win_odds') or {}
            out[str(r.get('race_id'))] = {int(u): rank_probs._num(o) for u, o in odds.items()}
    return out


def backtest(since, until=None, trainer=rank_probs.train):
    """週ごとに、その週より前の結果だけで係数を作り直して採点する。(確定オッズの全レース, 朝のオッズの印ありレース)。"""
    results, cards = rank_probs.load_results(), rank_probs.load_cards()
    rows = rank_probs.training_rows(results, cards)
    feats = {race['race_id']: f for race, f in rows}
    morning = _card_odds(cards)
    for rid, entry in place_odds.load_all_records().items():
        morning[rid] = {int(u): v[0] for u, v in entry['first']['horses'].items()}
    until = until or date.fromordinal(max(r['day'] for r in results))
    start = since - timedelta(days=since.weekday())
    last, first = [], []
    while start <= until:
        end = start + timedelta(days=7)
        week = [r for r, _ in rows if max(start, since).toordinal() <= r['day'] < end.toordinal()
                and r['day'] <= until.toordinal()]
        if week:
            model = trainer([x for x in rows if x[0]['day'] < start.toordinal()])
            sheets = sheets_by_race(sorted({date.fromordinal(r['day']) for r in week}))
            for race in week:
                hist = _Fixed(feats[race['race_id']])
                final = {h['umaban']: h['odds'] for h in race['horses']}
                for box, odds in ((last, final), (first, morning.get(race['race_id']) or {})):
                    if set(final) - {u for u, o in odds.items() if o}:
                        continue
                    shaped = {**race, 'horses': [{**h, 'odds': odds[h['umaban']]} for h in race['horses']]}
                    rates = {v: rank_probs.predict(shaped, hist, model, v) for v in rank_probs.VERSIONS}
                    item = make_item(race, rates, {u: odds[u] for u in final}, sheets.get(race['race_id']))
                    if item:
                        box.append(item)
            logger.info('%s の週：%dレース', start, len(week))
        start = end
    return last, first


class _Fixed:
    """計算済みの材料を predict に渡すための入れ物。"""

    def __init__(self, rows):
        self.rows = rows

    def features(self, _race):
        return self.rows


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    parser = argparse.ArgumentParser(description='着順別の率の採点')
    sub = parser.add_subparsers(dest='cmd')
    back = sub.add_parser('backtest', help='記録を始める前の開催を採点する')
    back.add_argument('--since', required=True, help='YYYY-MM-DD')
    back.add_argument('--until', help='YYYY-MM-DD')
    args = parser.parse_args(argv)
    label = {}
    if args.cmd == 'backtest':
        label = {'odds_label': '確定オッズ'}
        last, first = backtest(date.fromisoformat(args.since),
                               date.fromisoformat(args.until) if args.until else None)
    else:
        last, first = collect('last'), collect('first')
    print('\n'.join(report_lines(last, first, **label)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
