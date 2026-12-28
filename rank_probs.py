#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中央の全頭の「k着以内に入る率」（k=1〜8）を機械で計算し、記録する（2026-12-28）。

## なぜこれがあるか

今までは勝率しか見積もらず、連対・3着内は勝率から式で間接的に出していた。複勝を買っているのに
複勝率の見立てが無い、という指摘（ユーザー、2026-12-28）を受けて足した。着順ごとの率を別々に出して
互いに補正すると順位の見立てが良くなるか、を記録で確かめるのも目的。

**記録と表示だけで、印・朝の勝率・買い目には使わない。** 朝の予想が書く欄も増やさない。

## 仕組み

1. **1頭ごとの材料**（レース前に分かるものだけ）：近5走の着順・着差・当時の単勝・距離・芝ダ、間隔、
   斤量、枠、騎手の成績。どれも同じレースの平均との差で見る。馬体重は発走1時間前まで出ないので使わない。
2. **kごとに別の式**（ロジスティック回帰）で「k着以内か」を当てる。オッズを使う版と使わない版の2通り。
3. **8つの率の補正**：別々に出した率は「3着以内の率の合計が3にならない」「4着以内の率が3着以内より低い」が起きる。
   1頭ごとに全着順の率の合計が1、着順ごとに全馬の率の合計が1になるよう、両方を交互に合わせる（`reconcile`）。

式の係数は `data/rank_probs/model.json`。週次レビューのたびに、それまでの結果で作り直す（`train`）。
どの係数で出した率かが分かるよう、記録に `model`（学習に使った最後の開催日）を残す。

## 使い方

    python3 rank_probs.py train                     # data_jra とカードから係数を作り直す
    python3 rank_probs.py show 202606050811         # 記録した率を表で見る
    python3 rank_check.py                           # 記録と結果を突き合わせて採点（週次レビューにも出る）

記録は `place_odds.py snapshot`（直前検算のたびに動く）が、読んだオッズ表をそのまま使って行う。
**外のサイトへの取得は1回も増えない。** 外部ライブラリは使わない。
"""

import argparse
import glob
import json
import logging
import math
import os
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import date
from operator import mul

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(ROOT, 'data', 'rank_probs')
MODEL_PATH = os.path.join(OUT_DIR, 'model.json')
CARDS_DIR = os.path.join(ROOT, 'data', 'cards')
JRA_DIR = os.path.join(ROOT, 'data_jra')

DEPTH = 8            # 何着以内まで出すか
MARKET_COLUMNS = 3   # market_columns の数
MIN_FIELD = 5        # これより少ない頭数のレースは出さない・学習にも使わない
RECENT = 5           # 近何走を見るか
JOCKEY_PRIOR = 20    # 騎手の成績を平均へ寄せる騎乗数

FEATURES = (
    'kinryo', 'waku', 'jockey', 'runs', 'last_pos', 'mean_pos', 'best_pos', 'last_odds', 'mean_odds',
    'last_margin', 'mean_margin', 'same_surface_pos', 'interval', 'distance_change',
    'win_share', 'top3_share', 'surface_same',
)

logger = logging.getLogger('rank_probs')


# ----------------------------------------------------------------------
# 小さな部品
# ----------------------------------------------------------------------

def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _ordinal(text):
    """'2026/12/27'・'20261227'・'2026-12-27' → 通し日。読めなければ None。"""
    digits = re.sub(r'\D', '', str(text or ''))
    if len(digits) != 8:
        return None
    try:
        return date(int(digits[:4]), int(digits[4:6]), int(digits[6:])).toordinal()
    except ValueError:
        return None


def _seconds(text):
    m = re.fullmatch(r'(?:(\d+):)?(\d+(?:\.\d+)?)', str(text or ''))
    return 60 * int(m.group(1) or 0) + float(m.group(2)) if m else None


def _surface(text):
    head = str(text or '')[:1]
    return head if head in ('芝', 'ダ', '障') else None


def waku_of(umaban, field_size):
    """馬番と頭数から枠番を出す（JRA の割り当て方。9頭以上は外の枠から2頭・3頭になる）。"""
    if field_size <= 8:
        return umaban
    if field_size <= 16:
        single = 16 - field_size          # 1頭だけの枠の数（内から）
        return umaban if umaban <= single else single + (umaban - single + 1) // 2
    triple = field_size - 16              # 3頭の枠の数（外から）
    pairs = 2 * (8 - triple)
    return (umaban + 1) // 2 if umaban <= pairs else 8 - triple + (umaban - pairs + 2) // 3


def jockey_key(name):
    """騎手名の書き方の違い（減量の印・空白・イニシャル）をそろえる。

    デムーロ兄弟だけはイニシャルを残さないと区別できない。
    """
    text = unicodedata.normalize('NFKC', str(name or ''))
    text = re.sub(r'[☆★◇◆△▲▽▼◎○\s.・]', '', text)
    m = re.fullmatch(r'([A-Z])(.+)', text)
    if m and not m.group(2).startswith('デム'):
        text = m.group(2)
    return text


# 略し方だけでは2人以上に当てはまる騎手。中央で乗っている方にそろえる（2026-12-28 時点）。
JOCKEY_ALIASES = {'原': '原優介', '吉村': '吉村誠之助', '松本': '松本大輝', '石川': '石川裕紀人'}


class JockeyNames:
    """略された騎手名（横山武・鮫島駿・ルメー）を、正式な名前に1つに決まるときだけ直す。

    結果のページは騎手名を3〜4文字に略し、JRA 公式とカードは正式な名前で書く。
    候補が2人以上いて決められない略し方は、そのままにする（別の騎手の成績を混ぜない）。
    """

    def __init__(self, names):
        self.keys = {k for k in map(jockey_key, names) if k}
        self._memo = {}

    @staticmethod
    def _abbreviates(short, full):
        if len(short) >= len(full) or short[0] != full[0]:
            return False
        rest = iter(full)
        return all(ch in rest for ch in short)

    def canonical(self, name):
        key = jockey_key(name)
        if key not in self._memo:
            self._memo[key] = self._resolve(key)
        return self._memo[key]

    def _resolve(self, key):
        key = JOCKEY_ALIASES.get(key, key)
        longer = [k for k in self.keys if key and self._abbreviates(key, k)]
        if not longer:
            return key
        # 候補どうしも略し方の違い（吉村誠之・吉村誠之助）なら、いちばん長いものにそろえる。
        top = max(longer, key=lambda k: (len(k), k))
        return top if all(k == top or self._abbreviates(k, top) for k in longer) else key


# ----------------------------------------------------------------------
# 過去の走りと騎手の成績
# ----------------------------------------------------------------------

class History:
    """馬ごとの過去走と、騎手の3着内の成績。日付の順に足していく。"""

    def __init__(self, names):
        self.names = names
        self.runs = defaultdict(dict)                 # 馬名 → {通し日: 走り}
        self.jockeys = defaultdict(lambda: [0, 0.0])  # 騎手 → [騎乗数, 3着内−見込み の合計]

    def add_card(self, card):
        """カードの近走を足す。同じ日の走りが結果から入っていれば、そちらを残す。"""
        for race in card.get('races') or []:
            for horse in race.get('entries') or []:
                for run in horse.get('recent') or []:
                    day, rank, n = _ordinal(run.get('date')), _num(run.get('rank')), _num(run.get('field_size'))
                    if day is None or not rank or not n or rank < 1 or n < 2:
                        continue
                    margin = _num(run.get('margin'))
                    self.runs[horse.get('name')].setdefault(day, {
                        'pos': (min(rank, n) - 1) / (n - 1), 'rank': rank,
                        'odds': _num(run.get('odds')),
                        'margin': None if margin is None else max(margin, 0.0),
                        'surface': _surface(run.get('surface')), 'distance': _num(run.get('distance'))})

    def add_race(self, race):
        """終わったレース（training_race の形）を足す。"""
        n = len(race['horses'])
        best = min((h['time'] for h in race['horses'] if h['time'] is not None), default=None)
        for h in race['horses']:
            self.runs[h['name']][race['day']] = {
                'pos': (h['rank'] - 1) / (n - 1), 'rank': h['rank'], 'odds': h['odds'],
                'margin': None if h['time'] is None or best is None else h['time'] - best,
                'surface': race['surface'], 'distance': race['distance']}
            tally = self.jockeys[self.names.canonical(h['jockey'])]
            tally[0] += 1
            tally[1] += (h['rank'] <= 3) - min(3.0 / n, 1.0)

    def _raw(self, horse, race):
        past = self.runs.get(horse['name']) or {}
        runs = [(d, past[d]) for d in sorted(past, reverse=True) if d < race['day']][:RECENT]
        rides, plus = self.jockeys.get(self.names.canonical(horse.get('jockey')), (0, 0.0))
        raw = {'kinryo': _num(horse.get('kinryo')),
               'waku': waku_of(horse['umaban'], race['field_size']),
               'jockey': plus / (rides + JOCKEY_PRIOR),
               'runs': float(len(runs))}
        if not runs:
            return raw
        mean = lambda values: sum(values) / len(values) if values else None  # noqa: E731
        got = lambda key: [r[key] for _, r in runs if r[key] is not None]    # noqa: E731
        odds = [-math.log(o) for o in got('odds') if o > 0]
        margins = [min(m, 5.0) for m in got('margin')]
        last_day, last = runs[0]
        raw.update({
            'last_pos': last['pos'], 'mean_pos': mean(got('pos')), 'best_pos': min(got('pos')),
            'last_odds': -math.log(last['odds']) if last['odds'] else None, 'mean_odds': mean(odds),
            'last_margin': None if last['margin'] is None else min(last['margin'], 5.0),
            'mean_margin': mean(margins),
            'same_surface_pos': mean([r['pos'] for _, r in runs if r['surface'] == race['surface']]),
            'interval': float(min(race['day'] - last_day, 200)),
            'distance_change': (None if last['distance'] is None or race['distance'] is None
                                else (race['distance'] - last['distance']) / 100.0),
            'win_share': sum(r['rank'] == 1 for _, r in runs) / len(runs),
            'top3_share': sum(r['rank'] <= 3 for _, r in runs) / len(runs),
            'surface_same': float(last['surface'] == race['surface']),
        })
        return raw

    def features(self, race):
        """1レース分の材料。[1頭ごとの (レース内の平均との差…, 過去走が無いか)] を返す。"""
        raws = [self._raw(h, race) for h in race['horses']]
        rows = [[] for _ in raws]
        for name in FEATURES:
            values = [r.get(name) for r in raws]
            known = [v for v in values if v is not None]
            mean = sum(known) / len(known) if known else 0.0
            for row, v in zip(rows, values):
                row.append(0.0 if v is None else v - mean)
        for row, raw in zip(rows, raws):
            row.append(0.0 if raw['runs'] else 1.0)
        return rows


# ----------------------------------------------------------------------
# 読み込み
# ----------------------------------------------------------------------

def _read(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def result_race(race):
    """data_jra の1レースを、学習・採点に使う形にする。使えないレースは None。"""
    surface, day = _surface(race.get('馬場')), _ordinal(race.get('日付'))
    horses = []
    for h in race.get('horses') or []:
        rank, umaban, odds = _num(h.get('着順')), _num(h.get('馬番')), _num(h.get('単勝'))
        if not rank or not umaban or not odds:
            continue
        horses.append({'name': h.get('馬名'), 'umaban': int(umaban), 'rank': int(rank), 'odds': odds,
                       'kinryo': _num(h.get('斤量')), 'jockey': h.get('騎手'),
                       'time': _seconds(h.get('タイム'))})
    if surface not in ('芝', 'ダ') or day is None or len(horses) < MIN_FIELD:
        return None
    field = max([int(_num(race.get('頭数')) or 0), len(horses)] + [h['umaban'] for h in horses])
    return {'race_id': str(race.get('race_id')), 'day': day, 'surface': surface,
            'going': race.get('馬場状態'), 'distance': _num(race.get('距離')),
            'field_size': min(field, 18), 'horses': horses}


def load_results(jra_dir=JRA_DIR):
    out = []
    for path in sorted(glob.glob(os.path.join(jra_dir, '*.json'))):
        data = _read(path) or []
        for race in data if isinstance(data, list) else data.get('races', []):
            parsed = result_race(race)
            if parsed:
                out.append(parsed)
    return sorted(out, key=lambda r: (r['day'], r['race_id']))


def load_cards(cards_dir=CARDS_DIR):
    """[(通し日, カード)] を日付の順に返す（中央だけ）。"""
    out = []
    for path in glob.glob(os.path.join(cards_dir, '20*.json')):
        day, card = _ordinal(os.path.basename(path)[:10]), _read(path)
        if day is not None and isinstance(card, dict):
            out.append((day, card))
    return sorted(out, key=lambda x: x[0])


def jockey_names(results, cards, extra=()):
    names = {h['jockey'] for r in results for h in r['horses']}
    names |= {e.get('jockey') for _, c in cards for r in c.get('races') or [] for e in r.get('entries') or []}
    return JockeyNames([n for n in list(names) + list(extra) if n])


def history_until(day, results, cards, extra_jockeys=()):
    """day（通し日）の朝の時点で分かっていた過去走。その日のカードまで、結果は前の日まで。"""
    hist = History(jockey_names(results, cards, extra_jockeys))
    for d, card in cards:
        if d <= day:
            hist.add_card(card)
    for race in results:
        if race['day'] < day:
            hist.add_race(race)
    return hist


def training_rows(results, cards):
    """レースごとに、その朝の時点の材料を作る。[(race, 材料)]。後から分かった走りは使わない。"""
    hist = History(jockey_names(results, cards))
    out, queue, pending = [], list(cards), []
    for race in results:
        if pending and pending[0]['day'] != race['day']:
            for done in pending:
                hist.add_race(done)
            pending = []
        while queue and queue[0][0] <= race['day']:
            hist.add_card(queue.pop(0)[1])
        out.append((race, hist.features(race)))
        pending.append(race)
    return out


# ----------------------------------------------------------------------
# 当てはめ
# ----------------------------------------------------------------------

# 係数を0に寄せる強さ（標準化した材料に対して）。オッズを使う版は、オッズが既に知っていることを
# 材料が二重に数えないよう強く寄せる（弱いと3着以内までの率が、オッズだけの式より悪くなった。
# 2026-12-28 の検証）。オッズそのものの係数には、ほとんど掛けない。
RIDGES = {'with_odds': 1000.0, 'no_odds': 300.0}
VERSIONS = tuple(RIDGES)
COLUMNS = FEATURES + ('no_runs', 'field_size')


def _sigmoid(z):
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def _logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def _solve(a, b):
    """連立方程式 a x = b（ガウスの消去法・部分ピボット）。"""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        pivot = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[pivot] = m[pivot], m[c]
        for r in range(c + 1, n):
            f = m[r][c] / m[c][c]
            if f:
                m[r] = [x - f * y for x, y in zip(m[r], m[c])]
    x = [0.0] * n
    for c in reversed(range(n)):
        x[c] = (m[c][n] - sum(m[c][j] * x[j] for j in range(c + 1, n))) / m[c][c]
    return x


def fit_logistic(columns, target, offset, ridges):
    """ロジスティック回帰（ニュートン法）。戻り値 {'mean', 'sd', 'coef'}。coef の先頭は切片。"""
    n = len(target)
    means, sds, cols = [], [], [[1.0] * n]
    for col in columns:
        mean = sum(col) / n
        sd = math.sqrt(sum((v - mean) ** 2 for v in col) / n) or 1.0
        means.append(mean)
        sds.append(sd)
        cols.append([(v - mean) / sd for v in col])
    penalty = [1e-6] + list(ridges)
    size = len(cols)
    beta = [0.0] * size
    for _ in range(25):
        z = list(offset)
        for b, col in zip(beta, cols):
            if b:
                z = [s + b * v for s, v in zip(z, col)]
        p = [_sigmoid(s) for s in z]
        resid = [t - q for t, q in zip(target, p)]
        grad = [sum(map(mul, col, resid)) - pen * b for col, pen, b in zip(cols, penalty, beta)]
        w = [q * (1 - q) for q in p]
        hess = [[0.0] * size for _ in range(size)]
        for i in range(size):
            wc = list(map(mul, w, cols[i]))
            for j in range(i, size):
                hess[i][j] = hess[j][i] = sum(map(mul, wc, cols[j]))
            hess[i][i] += penalty[i]
        step = _solve(hess, grad)
        beta = [b + s for b, s in zip(beta, step)]
        if max(map(abs, step)) < 1e-6:
            break
    return {'mean': means, 'sd': sds, 'coef': beta}


def market_columns(odds):
    """{馬番: 単勝} → {馬番: [市場の勝率の対数, その2乗, 市場の勝率]}。

    対数だけだと、複勝率35〜50%と出した馬を高く見すぎた（見込み42%で実際38%）。曲がりを足すと消え、
    1〜8着のどの率でもずれが小さくなった（2026-12-28 の検証。50〜65%の馬はまだ4ポイントほど低めに出る）。
    """
    total = sum(1.0 / o for o in odds.values())
    logs = {k: -math.log(o * total) for k, o in odds.items()}
    return {k: [v, v * v, math.exp(v)] for k, v in logs.items()}


def train(rows):
    """training_rows の結果から係数を作る。"""
    if not rows:
        raise ValueError('学習に使えるレースがありません')
    table, ranks, fields = [], [], []
    for race, feats in rows:
        market = market_columns({h['umaban']: h['odds'] for h in race['horses']})
        n = len(race['horses'])
        for h, f in zip(race['horses'], feats):
            table.append(f + [float(n)] + market[h['umaban']])
            ranks.append(h['rank'])
            fields.append(n)
    model = {'trained_through': date.fromordinal(max(r['day'] for r, _ in rows)).isoformat(),
             'races': len(rows), 'horses': len(table), 'columns': list(COLUMNS)}
    for version in VERSIONS:
        extra = MARKET_COLUMNS if version == 'with_odds' else 0
        width = len(COLUMNS) + extra
        ridges = [RIDGES[version]] * len(COLUMNS) + [1.0] * extra
        model[version] = {}
        for k in range(1, DEPTH + 1):
            use = [i for i, n in enumerate(fields) if n > k]
            columns = [[table[i][c] for i in use] for c in range(width)]
            model[version][str(k)] = fit_logistic(
                columns, [float(ranks[i] <= k) for i in use],
                [math.log(k / (fields[i] - k)) for i in use], ridges)
    return model


# ----------------------------------------------------------------------
# 率を出す
# ----------------------------------------------------------------------

def _increasing(values):
    """並びを、増える（減らない）並びへ直す（隣どうしが逆なら平均にまとめる）。"""
    blocks = []
    for v in values:
        blocks.append([v, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            v2, n2 = blocks.pop()
            v1, n1 = blocks.pop()
            blocks.append([(v1 * n1 + v2 * n2) / (n1 + n2), n1 + n2])
    return [v for v, n in blocks for _ in range(n)]


def reconcile(table, rounds=50):
    """別々に出した率をつじつまの合う形に補正する。table[馬][k-1] = k着以内率（k は頭数未満）。

    1. k着以内率の合計を k にする（k着以内に入るのはちょうど k 頭）。1頭ずつ同じだけ有利・不利を動かす。
    2. 1頭ごとに、k が増えて率が下がるところを直す。
    2 で 1 が少し崩れるので、両方そろうまで繰り返す（ふつう数回でそろう）。
    """
    table = [list(row) for row in table]
    depth = len(table[0])
    for _ in range(rounds):
        for c in range(depth):
            logits = [_logit(row[c]) for row in table]
            shift = 0.0
            for _ in range(50):
                p = [_sigmoid(z + shift) for z in logits]
                step = (c + 1 - sum(p)) / max(sum(q * (1 - q) for q in p), 1e-9)
                step = max(-2.0, min(2.0, step))
                shift += step
                if abs(step) < 1e-10:
                    break
            for row, z in zip(table, logits):
                row[c] = _sigmoid(z + shift)
        if all(a <= b + 1e-7 for row in table for a, b in zip(row, row[1:])):
            break
        table = [_increasing(row) for row in table]
    return table


def predict(race, hist, model, version='with_odds'):
    """{馬番: [1着以内率, …, 8着以内率]}。頭数が8以下なら、頭数以上の着順は1.0。

    race は {'day', 'surface', 'distance', 'field_size', 'horses': [{name, umaban, odds, kinryo, jockey}]}。
    """
    horses = race['horses']
    n = len(horses)
    depth = min(DEPTH, n - 1)
    market = market_columns({h['umaban']: h['odds'] for h in horses}) if version == 'with_odds' else {}
    table = []
    for h, f in zip(horses, hist.features(race)):
        x = f + [float(n)] + market.get(h['umaban'], [])
        row = []
        for k in range(1, depth + 1):
            m = model[version][str(k)]
            z = m['coef'][0] + math.log(k / (n - k))
            z += sum(b * (v - mean) / sd for b, v, mean, sd in zip(m['coef'][1:], x, m['mean'], m['sd']))
            row.append(_sigmoid(z))
        table.append(row)
    return {h['umaban']: row + [1.0] * (DEPTH - depth) for h, row in zip(horses, reconcile(table))}


def load_model(path=MODEL_PATH):
    model = _read(path)
    if not model or model.get('columns') != list(COLUMNS):
        return None
    return model


# ----------------------------------------------------------------------
# 記録
# ----------------------------------------------------------------------

def live_race(day, card_race, entrants):
    """発走前のオッズ表から、predict に渡す形を作る。出せないレースは None。

    entrants は {馬番: {name, win, kinryo, jockey}}（jra_official.parse_win の horses と同じ項目）。
    取消でオッズが無い馬は外す。枠番を馬番から出すので、頭数は取消の前の数を使う。
    """
    surface = _surface(card_race.get('surface'))
    horses = [{'name': h.get('name'), 'umaban': int(u), 'odds': _num(h.get('win')),
               'kinryo': _num(h.get('kinryo')), 'jockey': h.get('jockey')}
              for u, h in sorted(entrants.items(), key=lambda x: int(x[0]))]
    field = max([h['umaban'] for h in horses], default=0)
    horses = [h for h in horses if h['odds'] and h['name']]
    if surface not in ('芝', 'ダ') or not MIN_FIELD <= len(horses) or field > 18:
        return None
    return {'day': day.toordinal(), 'surface': surface, 'distance': _num(card_race.get('distance')),
            'field_size': field, 'horses': horses}


class Recorder:
    """1日分の率を計算する。過去走は最初に1回だけ読む。"""

    def __init__(self, day, model=None, cards_dir=CARDS_DIR, jra_dir=JRA_DIR):
        self.day = day
        self.model = model or load_model()
        self.card_races = {}
        self.hist = None
        self._dirs = (cards_dir, jra_dir)
        card = _read(os.path.join(cards_dir, f'{day.isoformat()}.json')) or {}
        for r in card.get('races') or []:
            self.card_races[str(r.get('race_id'))] = r

    def rates(self, race_id, entrants):
        """{'with_odds': {馬番: [8つ]}, 'no_odds': {...}}。出せなければ None。"""
        race = live_race(self.day, self.card_races.get(str(race_id)) or {}, entrants)
        if not race or not self.model:
            return None
        if self.hist is None:
            cards_dir, jra_dir = self._dirs
            self.hist = history_until(self.day.toordinal(), load_results(jra_dir), load_cards(cards_dir),
                                      [h['jockey'] for h in race['horses']])
        return {v: predict(race, self.hist, self.model, v) for v in VERSIONS}


def path_for(day, out_dir=OUT_DIR):
    return os.path.join(out_dir, f'{day.isoformat()}.json')


def _packed(rates):
    return {str(u): [round(p, 4) for p in row] for u, row in sorted(rates.items())}


def record(day, now, parsed_by_race, out_dir=OUT_DIR, recorder=None):
    """place_odds が読んだオッズ表から、全レースの率を記録する。戻り値は記録したレース数。

    形：{race_id: {'start', 'first': {...}, 'last': {...}}}。first は朝の最初の回、last は発走前の最後の回。
    1回分は {'taken_at', 'model', 'with_odds': {馬番: [1〜8着以内率]}, 'no_odds': {...}}。
    """
    recorder = recorder or Recorder(day)
    if not recorder.model:
        logger.warning('着順別の率の係数（%s）が無いので記録しません', os.path.relpath(MODEL_PATH, ROOT))
        return 0
    path = path_for(day, out_dir)
    book = _read(path) or {}
    done = 0
    for race_id, (start, parsed) in parsed_by_race.items():
        rates = recorder.rates(race_id, parsed.get('horses') or {})
        if not rates:
            continue
        snap = {'taken_at': now.isoformat(timespec='minutes'), 'model': recorder.model['trained_through']}
        snap.update({v: _packed(r) for v, r in rates.items()})
        entry = book.setdefault(str(race_id), {})
        entry['start'] = start
        entry.setdefault('first', snap)
        entry['last'] = snap
        done += 1
    if done:
        os.makedirs(out_dir, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(_dump(book))
    return done


def _dump(book):
    """1頭1行の JSON（差分が読めて、ファイルも大きくならない）。"""
    text = json.dumps(book, ensure_ascii=False, indent=1, sort_keys=True)
    return re.sub(r'\[\s+([^\[\]]*?)\s+\]', lambda m: '[' + re.sub(r'\s+', ' ', m.group(1)) + ']', text) + '\n'


def load_day(day, out_dir=OUT_DIR):
    return _read(path_for(day, out_dir)) or {}


# ----------------------------------------------------------------------
# 表示（検算のページ・メール）
# ----------------------------------------------------------------------

SHOWN = (('勝率', 1), ('連対率', 2), ('複勝率', 3))
NOTE = '機械の計算（オッズ込み）。記録中で、印・朝の勝率・買い目には使っていない'


def attach(day, verdicts, recorder=None, out_dir=OUT_DIR):
    """検算の判定に rank_rates（{馬番: [8つ]}）を付ける。発走済みのレースは発走前の最後の記録を付ける。

    おまけの表示なので、どこで失敗しても検算は止めない。
    """
    saved = load_day(day, out_dir)
    for v in verdicts:
        v.rank_rates = {}
        if v.race.org != 'jra':
            continue
        try:
            rates = None
            if v.win_table and v.entries:
                recorder = recorder or Recorder(day)
                entrants = {u: {**e, 'win': (v.win_table.get(u) or (None,))[0]} for u, e in v.entries.items()}
                rates = recorder.rates(v.race.race_id, entrants)
            if rates:
                v.rank_rates = rates['with_odds']
            else:
                last = (saved.get(str(v.race.race_id)) or {}).get('last') or {}
                v.rank_rates = {int(u): row for u, row in (last.get('with_odds') or {}).items()}
        except Exception:  # noqa: BLE001 - 表示のおまけで本番の検算を止めない
            logger.exception('%s: 着順別の率を出せませんでした（買い目には影響しません）', v.race.race_id)
    return verdicts


def shown_rows(verdict):
    """表示用に [(馬番, 勝率, 連対率, 複勝率)] を複勝率の高い順で返す。"""
    rates = getattr(verdict, 'rank_rates', None) or {}
    rows = [(u,) + tuple(row[k - 1] for _, k in SHOWN) for u, row in rates.items()]
    return sorted(rows, key=lambda r: (-r[3], -r[1], r[0]))


def _marked_texts(verdict, only=None):
    rates = getattr(verdict, 'rank_rates', None) or {}
    return [f"{m['mark']}{m['umaban']} " + '/'.join(f"{rates[m['umaban']][k - 1]:.0%}" for _, k in SHOWN)
            for m in verdict.race.marks
            if m['umaban'] in rates and only in (None, m['mark'])]


def mail_line(verdict):
    """メール用の1行。印の馬だけ、勝率/連対率/複勝率。出せなければ None。"""
    bits = _marked_texts(verdict)
    return '機械の勝率/連対率/複勝率: ' + '、'.join(bits) if bits else None


def honmei_text(verdict):
    """「問題なし」の短いメール用に、◎だけ。出せなければ空。"""
    return '、'.join(_marked_texts(verdict, only='◎'))


# ----------------------------------------------------------------------

def show(race_id):
    for path in sorted(glob.glob(os.path.join(OUT_DIR, '20*.json')), reverse=True):
        entry = (_read(path) or {}).get(str(race_id))
        if entry:
            snap = entry['last']
            print(f"{race_id} 発走 {entry['start']} / 記録 {snap['taken_at']} / 係数 {snap['model']} まで")
            print('馬番 ' + ' '.join(f'{k}着内' for k in range(1, DEPTH + 1)))
            for u, row in sorted(snap['with_odds'].items(), key=lambda x: -x[1][2]):
                print(f'{u:>4} ' + ' '.join(f'{p:5.0%}' for p in row))
            return 0
    print(f'{race_id} の記録がありません')
    return 1


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    parser = argparse.ArgumentParser(description='中央の全頭の1〜8着以内率を計算して記録する')
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('train', help='data_jra とカードから係数を作り直す')
    sub.add_parser('show', help='記録した率を表で見る').add_argument('race_id')
    args = parser.parse_args(argv)
    if args.cmd == 'show':
        return show(args.race_id)
    model = train(training_rows(load_results(), load_cards()))
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(MODEL_PATH, 'w', encoding='utf-8') as f:
        f.write(_dump(_rounded(model)))
    print(f"係数を作り直しました：{model['trained_through']} までの {model['races']}レース・{model['horses']}頭")
    return 0


def _rounded(value):
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, list):
        return [_rounded(v) for v in value]
    if isinstance(value, dict):
        return {k: _rounded(v) for k, v in value.items()}
    return value


if __name__ == '__main__':
    sys.exit(main())
