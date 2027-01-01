#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前半と上がりの分解・ラップの形は、人気（確定単勝）を超える情報を持つか（2027-01-01）。

各馬の走破を「前半（走破−上がり3F）」と「上がり3F」に分け、speed_index と同じ当てはめで、
それぞれコース・その日の馬場差・クラス・斤量を補正する。過去5走まで（同じ芝ダ、そのレースより前）から作る。
- 両立：同じ1走の中で前半も上がりも良かったか（2つの低い方の、走ごとの最高）
- 良い所取り：前半の最高と上がりの最高を別々の走から取ったもの（両立との比べ用）
- 最速上がり：補正しない上がりの最速（いま事実の表に出している数字と同じ考え方）
- 補正上がり：補正した上がりの最高
- ラップの形：後半が速い流れほど走る馬か × 今回のコースは後半が速くなりやすいか（それより前の日のレースだけで出す）

見方は backtest_speed_index と同じ（条件付きロジットの b の t値）。芝ダ・馬場状態ごとの内訳も必ず出す。
使い方: python backtest_agari.py [--since 20270101] [--md 出力先]
"""
import argparse
import copy
import glob
import json
import os
import sys
from collections import defaultdict

import numpy as np

import backtest_speed_index as bt
import speed_index as si

LAST_N = 5
FEATURES = ('両立', '良い所取り', '最速上がり', '補正上がり', 'ラップの形')
CONDITIONS = ((1, 0.7), (2, 0.5))   # (要る過去走の数, 出走馬のうち値がある割合の下限)
MIN_SHAPE_RACES = 5
MIN_FIT = 30


def load_extra():
    """(レース, 馬番) → 上がり3F と、レース → (馬場状態, 前半3F−上がり3F)。"""
    last3f, info = {}, {}
    for path in glob.glob(os.path.join(si.ROOT, 'data_jra', '*.json')):
        with open(path, encoding='utf-8') as f:
            for race in json.load(f):
                a, b = race.get('前半3F'), race.get('上がり3F')
                info[race['race_id']] = (race.get('馬場状態'), a - b if a and b else None)
                for h in race['horses']:
                    v = si._float(h.get('上り'))
                    if v:
                        last3f[(race['race_id'], h['馬番'])] = v
    return last3f, info


def part_index(races, last3f, part):
    """走破の代わりに前半（'first'）か上がり（'last'）を入れた指数。ばらつきを1にそろえる。"""
    out = []
    for race in copy.deepcopy(races):
        runs = []
        for run in race['runs']:
            v = last3f.get((race['race_id'], run['umaban']))
            if v and run['time'] - v > 5:
                run['time'] = v if part == 'last' else run['time'] - v
                runs.append(run)
        if len(runs) >= 3:
            race['runs'] = runs
            out.append(race)
    si.index_runs(out)
    vals = {(r['race_id'], x['umaban']): x['index'] for r in out for x in r['runs'] if x['index'] is not None}
    p16, mid, p84 = np.percentile(list(vals.values()), [16, 50, 84])
    return {k: (v - mid) / ((p84 - p16) / 2) for k, v in vals.items()}


def features(past, course_shape):
    """past は (前半, 上がり, 補正なし上がり, 走破指数, 流れの形) の並び（古い順）。"""
    past = past[-LAST_N:]
    first, last = [p[0] for p in past], [p[1] for p in past]
    out = {'両立': max(min(p[0], p[1]) for p in past), '良い所取り': min(max(first), max(last)),
           '最速上がり': -min(p[2] for p in past), '補正上がり': max(last)}
    shaped = [p for p in past if p[4] is not None]
    if len(shaped) >= 2 and course_shape is not None:
        mean = sum(p[3] for p in shaped) / len(shaped)
        out['ラップの形'] = course_shape * sum((p[3] - mean) * p[4] for p in shaped) / len(shaped)
    return out


def build():
    races = sorted(si.index_runs(si.load_results()), key=lambda r: r['date'])
    last3f, info = load_extra()
    first, last = part_index(races, last3f, 'first'), part_index(races, last3f, 'last')
    hist, shapes, rows = defaultdict(list), defaultdict(list), []
    by_day = defaultdict(list)
    for race in races:
        by_day[race['date']].append(race)
    for day in sorted(by_day):
        made = []
        for race in by_day[day]:
            s, gap = race['surface'], info[race['race_id']][1]
            # 流れの形・コースの形は、同じ芝ダ・距離の、前日までの平均との差
            pool = shapes[(s, race['distance'])]
            base = sum(g for _, g in pool) / len(pool) if len(pool) >= MIN_SHAPE_RACES else None
            here = [g for v, g in pool if v == race['venue']]
            course = sum(here) / len(here) - base if base is not None and len(here) >= MIN_SHAPE_RACES else None
            made.append((race, gap, gap - base if gap is not None and base is not None else None))
            horses = []
            for run in race['runs']:
                past = hist[(run['name'], s)]
                horses.append((run, dict(features(past, course), _n=len(past)) if past else {'_n': 0}))
            if len(horses) >= bt.MIN_FIELD and all(x['odds'] is not None for x in race['runs']):
                rows.append((dict(race, going=info[race['race_id']][0]), horses))
        for race, gap, shape in made:
            if gap is not None:
                shapes[(race['surface'], race['distance'])].append((race['venue'], gap))
            for run in race['runs']:
                k = (race['race_id'], run['umaban'])
                if k in first and k in last and run['index'] is not None:
                    hist[(run['name'], race['surface'])].append((first[k], last[k], last3f[k], run['index'], shape))
    return rows


def select(rows, feature, min_runs, cover):
    out = []
    for race, horses in rows:
        kept = [(run, {feature: f[feature]} if feature in f and f['_n'] >= min_runs else {}) for run, f in horses]
        vals = [f[feature] for _, f in kept if f]
        if len(vals) >= cover * len(kept) and len(set(vals)) > 1:
            out.append((race, kept))
    return out


def coef(races, feature):
    if len(races) < MIN_FIT:
        return f'{len(races)}Rのみ（判定しない）'
    b, se, _, n = bt.clogit(races, feature)
    return f'{b[1]:+.3f} ±{1.96 * se[1]:.3f}（t {b[1] / se[1]:+.1f}、{n}R）'


def report(rows, since='', until='99999999'):
    rows = [r for r in rows if since <= r[0]['date'] <= until]
    days = sorted(r[0]['date'] for r in rows)
    if not days:
        return '対象のレースがありません。\n'
    out = ['# 前半と上がりの分解・ラップの形のバックテスト（中央、data_jra）', '',
           f'`python backtest_agari.py` の出力。期間 {days[0]}〜{days[-1]}。指標の意味は backtest_agari.py の冒頭。', '',
           '**注意**：補正の基準（コース・クラス）は全期間で推定している。オッズは確定単勝。過去走は 2026-07-26 以降の中央の分だけ。',
           'b は人気に足したときの上乗せ（±は95%の幅）。幅が0をまたぐものは「まだ見えていない」で、「差がない」ではない。']
    for min_runs, cover in CONDITIONS:
        out += ['', f'## 過去{min_runs}走以上ある馬が{cover:.0%}以上のレース', '',
                '| 指標 | 1位の勝率 | 1位の単勝回収率 | 同じレースの1番人気の回収率 | 人気への上乗せ b |', '|---|---|---|---|---|']
        picked = {f: select(rows, f, min_runs, cover) for f in FEATURES}
        for f, races in picked.items():
            if not races:
                out.append(f'| {f} | 0R | - | - | - |')
                continue
            n, w, _, ret, _ = bt.summary(races, lambda r, hs, f=f: bt.top_by(hs, f)[0][0])
            _, _, _, fav, _ = bt.summary(races, lambda r, hs: min(hs, key=lambda h: h[0]['odds'])[0])
            out.append(f'| {f} | {bt.pct(w, n)} | {ret / n:.0f}% | {fav / n:.0f}% | {coef(races, f)} |')
        out += ['', '期間を半分に分けた b（日付順）：', '', '| 指標 | 前の半分 | 後の半分 |', '|---|---|---|']
        for f, races in picked.items():
            h = len(races) // 2
            out.append(f'| {f} | {coef(races[:h], f)} | {coef(races[h:], f)} |')
        out += ['', '芝ダ・馬場状態ごとの b：', '', '| 芝ダ・馬場 | ' + ' | '.join(FEATURES) + ' |', '|---' * (len(FEATURES) + 1) + '|']
        for s in ('芝', 'ダ'):
            for g in (None, '良', '稍重', '重', '不良'):
                cells = [coef([r for r in picked[f] if r[0]['surface'] == s and (g is None or r[0]['going'] == g)], f)
                         for f in FEATURES]
                out.append(f'| {s}{g or "（全部）"} | ' + ' | '.join(cells) + ' |')
    return '\n'.join(out) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--since', default='')
    parser.add_argument('--until', default='99999999')
    parser.add_argument('--md')
    args = parser.parse_args(argv)
    text = report(build(), args.since, args.until)
    if args.md:
        with open(args.md, 'w', encoding='utf-8') as f:
            f.write(text)
    print(text)


if __name__ == '__main__':
    sys.exit(main())
