#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""その時刻までに終わったレースの前残りの度合いが、後のレースにも続くかを数える（2026-12-28）。

    python bias_timing.py                      # 2027-01-04 以降（追跡台帳の判定に使う期間）
    python bias_timing.py 20260809 20261227    # 期間を指定

data/cards/ の発走時刻と data_jra/ の結果から後で再現する。13:37 の測定を別に保存しなくてよい。
前残り指数＝3着内の逃げ・先行の割合 ÷ 全馬の逃げ・先行の割合。その場・芝ダの同じ期間の平均を引いて比べる。
印・勝率・買い目には使わない。
"""

import collections
import glob
import json
import math
import os
import re
import sys

import jra_bias

ROOT = os.path.dirname(os.path.abspath(__file__))
SINCE = '20270104'
CONFIRMED = 15              # 発走から15分で確定とみなす（jra_bias.do_live と同じ）
CUTS = {'11:37': 13 * 60 + 2, '13:37': 14 * 60 + 22}   # 測定時刻: 見直しが間に合う最初の発走（分）


def minutes(hm):
    h, m = hm.split(':')[:2]
    return int(h) * 60 + int(m)


def front_index(races):
    """前残り指数。レースが無い・脚質が分からないなら None。"""
    top = top_front = runners = front = 0
    for r in races:
        for i, h in enumerate(r['horses']):
            leg = h.get('_leg', '?')
            if leg == '?':
                continue
            is_front = leg in '逃先'
            runners += 1
            front += is_front
            if i < 3:
                top += 1
                top_front += is_front
    return (top_front / top) / (front / runners) if top and front else None


def load(since, until, root=ROOT):
    """[(日付, 場, 芝ダ, [(発走の分, レース)])]。発走時刻の分からないレースは除く。"""
    out = []
    for path in sorted(glob.glob(os.path.join(root, 'data_jra', '*.json'))):
        m = re.match(r'(\d{8})_(.+)\.json$', os.path.basename(path))
        if not m or not since <= m.group(1) <= until:
            continue
        d, venue = m.groups()
        card = os.path.join(root, 'data', 'cards', f'{d[:4]}-{d[4:6]}-{d[6:]}.json')
        if not os.path.exists(card):
            continue
        with open(card, encoding='utf-8') as f:
            start = {r['race_id']: minutes(r['start_time'])
                     for r in json.load(f)['races'] if r.get('start_time')}
        groups = collections.defaultdict(list)
        with open(path, encoding='utf-8') as f:
            for r in json.load(f):
                if r['race_id'] in start and r['馬場'] in ('芝', 'ダ'):
                    groups[r['馬場']].append((start[r['race_id']], jra_bias.attach_legs(r)))
        out += [(d, venue, s, rs) for s, rs in groups.items()]
    return out


def pairs(days, surface, cut):
    """[(測定までの指数, 見直しが間に合うレースの指数)]。どちらも場の平均との差。"""
    pool = collections.defaultdict(list)
    for _, venue, s, rs in days:
        if s == surface:
            pool[venue] += [r for _, r in rs]
    base = {v: front_index(rs) for v, rs in pool.items()}
    out = []
    for _, venue, s, rs in days:
        if s != surface or base[venue] is None:
            continue
        early = front_index([r for t, r in rs if t + CONFIRMED <= minutes(cut)])
        late = front_index([r for t, r in rs if t >= CUTS[cut]])
        if early is not None and late is not None:
            out.append((early - base[venue], late - base[venue]))
    return out


def correlation(xy):
    """相関と95%の幅（Fisher の z）。10組未満・ばらつき無しなら None。"""
    n = len(xy)
    if n < 10:
        return None
    mx, my = sum(x for x, _ in xy) / n, sum(y for _, y in xy) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x, _ in xy))
    sy = math.sqrt(sum((y - my) ** 2 for _, y in xy))
    if not sx or not sy:
        return None
    r = sum((x - mx) * (y - my) for x, y in xy) / sx / sy
    if abs(r) >= 1:
        return r, r, r
    z, w = math.atanh(r), 1.96 / math.sqrt(n - 3)
    return r, math.tanh(z - w), math.tanh(z + w)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    since = args[0] if args else SINCE
    until = args[1] if len(args) > 1 else '99999999'
    days = load(since, until)
    print(f'前残りの度合いは後のレースにも続くか（{since}〜）')
    for surface in ('芝', 'ダ'):
        for cut in CUTS:
            xy = pairs(days, surface, cut)
            c = correlation(xy)
            text = f'相関 {c[0]:+.2f}（95%の幅 {c[1]:+.2f}〜{c[2]:+.2f}）' if c else '件数不足'
            print(f'  {surface} {cut}まで: {len(xy)}場日  {text}')


if __name__ == '__main__':
    main()
