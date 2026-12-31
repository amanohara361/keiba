#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""重賞の回顧：印を付けた馬・3着以内の馬が「なぜ走ったか／走らなかったか」を馬ごとに貯める（2026-12-31〜）。

    python kaiko.py todo                       # 結果が出ていて回顧がまだの重賞
    python kaiko.py draft 202606050811         # 回顧を書くための材料（事実・朝の予想・近走）を表示する
    python kaiko.py fill 書いたもの.json          # 書いた中身を点検し、機械の事実と合わせて保存する
    python kaiko.py check [race_id ...]        # 書き方の点検（終了コード1なら直す）
    python kaiko.py show 2027-01-05 [--venue 中山] [--going 芝=稍重]   # その日の出走馬の回顧と、今回との照合
    python kaiko.py horse クロワデュノール       # 1頭の回顧を全部
    python kaiko.py stats                      # どの項目が何頭ぶん、何を根拠に埋まったか
    python kaiko.py followup                   # 回顧を書いた馬の次走は、市場の見込みより走ったか
    python kaiko.py nar-facts [YYYY-MM ...]    # 地方のダート交流重賞の結果を取り込む（Actions だけ）

置き場所は data/kaiko/{race_id}.json（形は data/kaiko/README.md）。手順は docs/重賞の回顧手順.md。
印・勝率・買い目は動かさない。カードの各馬に `kaiko` として全部の回顧を付け（attach）、朝の予想が読む。

確かさは書き手が決めず、根拠の種類から機械が決める（clarity_of）。
  裁決、または談話と記録がそろう → はっきり ／ 談話だけ・記録だけ → たぶん ／ 推測だけ → 不明
どこにも書かれていない不利は「不明」。「不利なし」とは書けない（check が止める）。

外部ライブラリは使わない。
"""

import argparse
import collections
import glob
import json
import math
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

import jra_bias

ROOT = os.path.dirname(os.path.abspath(__file__))
KAIKO_DIR = os.path.join(ROOT, 'data', 'kaiko')
NAR_DIR = os.path.join(KAIKO_DIR, 'nar')
EXTRA_GLOB = os.path.join(KAIKO_DIR, 'jra_extra_*.json')
JST = timezone(timedelta(hours=9))

ITEMS = {
    '馬場': ('合った', '合わなかった'),
    '距離': ('合った', '長かった', '短かった'),
    '不利': ('あり',),
    '位置取り': ('うまく運べた', '損があった'),
    '砂': ('問題なかった', '嫌がった'),
    'ペース': ('向いた', '向かなかった'),
    'バイアス': ('逆らった', '沿った'),
    '臨戦': ('順調', '割引材料あり'),
}
BASES = ('裁決', '談話', '記録', '推測')
MORNING = ('朝に分かっていた', '一部は朝に分かっていた', '後から分かった')
CLARITY = ('はっきり', 'たぶん', '不明')
GOINGS = ('良', '稍重', '重', '不良')
# 不利の種類・起きた所・度合い（2026-12-31 ユーザー依頼）。度合いは書き手が決めず、数字と「書かれている事実」から機械が決める（size_of）。
KINDS = ('出遅れ', '接触・挟まれ', '進路なし', '外を回った', '馬場の悪い所', 'その他', '不明')
PLACES = ('発走', '道中', '直線')
SAID = ('減速', '軽い')        # 出典に書かれていること。減速＝ブレーキ・手綱を引いた・動けなくなった、軽い＝少し・影響は小さい
SIZES = ('大', '小', '不明')
TAGGED = ('不利', '位置取り')   # タグを書ける項目。不利には必ず1つ以上
START_LOSS = 0.5            # 発馬の遅れ（秒。各馬ラップがあるレースだけ）
BACK_SHIFT = 0.3            # 最初のコーナーの位置が、近3走の平均より頭数の何割うしろか
DROP = 3                    # 道中の1つのコーナー間で下げた順位

MAX_TEXT = 60               # 記事を写さず自分の言葉で短く書く
MAX_SUMMARY = 80
MAX_QUOTE = 15              # かぎ括弧の中の長さ。これを超えると引き写しとみなす
SINCE = '20260801'
BACKFILL_DAYS = 14          # レースからこれより後に書いた回顧は「さかのぼり」（答え合わせに混ぜない）
GRADES = ('G1', 'G2', 'G3')

# ペースとバイアスの基準（2026-12-31 に先に決めた。結果を見て動かさない）
PACE_GAP = 0.8              # 前後半の差（前半600m−上がり600m）が、同じ場・芝ダ・距離の平均から0.8秒以上
PACE_MIN = 5                # 平均を出すのに要るレース数
GOING_MIN = 20              # 馬場状態のずれを直すのに要るレース数
BIAS_MIN_RACES = 4          # 同じ日・場・芝ダ・馬場状態の、そのレース以外の鞍数
BIAS_Z = 1.5


# ----------------------------------------------------------------------
# 読み込み
# ----------------------------------------------------------------------
def _load(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _int(x):
    v = _num(x)
    return int(v) if v is not None else None


def _digits(text):
    return re.sub(r'\D', '', str(text or ''))


def horse_key(name):
    """馬名をそろえる（空白と、外国産・地方所属の印を落とす）。"""
    return re.sub(r'^[\(（]?[外地市][\)）]|[\s\u3000]', '', str(name or ''))


def load_records(kaiko_dir=None):
    out = []
    for path in sorted(glob.glob(os.path.join(kaiko_dir or KAIKO_DIR, '[0-9]*.json'))):
        rec = _load(path)
        if rec:
            out.append(rec)
    return sorted(out, key=lambda r: (r.get('date') or '', r.get('race_id') or ''))


def lanes(text):
    """コーナー通過順の文字列 → {馬番: (内から何頭目, 並んでいた頭数)}。

    JRA・地方とも、( ) の中は1馬身未満で並んだ馬群を内側の馬から書く。単独の馬は (1, 1)。
    """
    out = {}
    for group, single in re.findall(r'[(（]([^)）]*)[)）]|(\*?\s*\d+)', text or ''):
        nums = [int(x) for x in re.findall(r'\d+', group or single)]
        for i, n in enumerate(nums):
            out.setdefault(n, (i + 1, len(nums)))
    return out


def first600(race):
    """前半600mの秒。2500mのように最初の区間が100mのレースは、600mの位置を区間の半分で出す。

    ラップが無いレース（地方の多くの場）は、走破−上がり3F を600mあたりに直した値で代える。
    """
    laps, dist = race.get('ラップ') or [], race.get('距離')
    if len(laps) >= 5 and dist:
        return round(sum(laps[:3]) + (laps[3] / 2 if dist % 200 == 100 else 0), 1)
    win, last = race.get('勝ちタイム'), race.get('上がり3F')
    if win and last and dist and dist > 600:
        return round((win - last) / (dist - 600) * 600, 1)
    return None


def half_gap(race):
    """前半600m−上がり600m。小さいほど前半が速い。クラスの差は前後半の両方に出るので、引けばほぼ消える。"""
    first, last = first600(race), race.get('上がり3F')
    return None if first is None or last is None else first - last


def load_jra(root=ROOT):
    """data_jra の平地の全レース。馬場状態とコーナーの並びが欠けた分は jra_extra で補う。"""
    extra = {}
    for path in sorted(glob.glob(EXTRA_GLOB)):
        extra.update((_load(path) or {}).get('races') or {})
    out = []
    for race in jra_bias.load_all():
        if race.get('馬場') not in ('芝', 'ダ'):
            continue
        ex = extra.get(str(race['race_id'])) or {}
        race['馬場状態'] = race.get('馬場状態') or ex.get('going')
        race['コーナー'] = race.get('コーナー') or ex.get('corners') or {}
        out.append(race)
    return out


# ----------------------------------------------------------------------
# ペースとバイアス（基準はファイルの頭の定数。毎回同じ条件で付ける）
# ----------------------------------------------------------------------
def add_residuals(races):
    """各馬に「人気から見て何着ぶん上に来たか」（0〜1。＋が人気以上）を付ける。"""
    bins = collections.defaultdict(list)
    for r in races:
        hs = [h for h in r['horses'] if _num(h.get('単勝') or h.get('人気')) and _int(h.get('着順'))]
        key = '単勝' if all(_num(h.get('単勝')) for h in hs) else '人気'
        hs.sort(key=lambda h: _num(h.get(key)) or 999)
        n = len(hs)
        for i, h in enumerate(hs):
            h['_bin'] = int((i + .5) / n * 10)
            h['_pct'] = (_int(h['着順']) - .5) / n
            bins[h['_bin']].append(h['_pct'])
        for h in r['horses']:
            h['_lane4'] = lanes((r.get('コーナー') or {}).get('4')).get(_int(h.get('馬番')))
    mean = {k: sum(v) / len(v) for k, v in bins.items()}
    for r in races:
        for h in r['horses']:
            if '_bin' in h:
                h['_res'] = mean[h['_bin']] - h['_pct']
    return races


def _split(races, kind):
    """(有利かを見る側, 反対側) の人気との差の並び。前後＝逃げ先行/差し追込、枠＝内/外の3分の1、
    4角の内外＝馬群の最内/いちばん外。"""
    a, b = [], []
    for r in races:
        n = r.get('頭数') or len(r['horses'])
        for h in r['horses']:
            if '_res' not in h:
                continue
            side = None
            if kind == '前後':
                side = {'逃': 1, '先': 1, '差': 0, '追': 0}.get(h.get('_leg'))
            elif kind == '枠':
                pos = (_int(h.get('馬番')) - .5) / n
                side = 1 if pos <= 1 / 3 else 0 if pos > 2 / 3 else None
            elif h.get('_lane4') and h['_lane4'][1] > 1:
                i, m = h['_lane4']
                side = 1 if i == 1 else 0 if i == m else None
            if side is not None:
                (a if side else b).append(h['_res'])
    return a, b


def _effect(races, kind):
    a, b = _split(races, kind)
    if len(a) < 8 or len(b) < 8:
        return None
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    var = sum((x - ma) ** 2 for x in a) / len(a) ** 2 + sum((x - mb) ** 2 for x in b) / len(b) ** 2
    return ma - mb, math.sqrt(var)


BIAS_WORDS = {'前後': ('前有利', '後ろ有利'), '枠': ('内枠有利', '外枠有利'), '4角の内外': ('内有利', '外有利')}


def day_bias(race, races):
    """その日のバイアス。**そのレース自身を除き**、同じ日・場・芝ダ・馬場状態の鞍だけで測る。

    返り値 {'races': 鞍数, 'verdict': [...], 'z': {...}}。鞍数が足りなければ verdict は ['判断保留']。
    """
    same = [r for r in races if r is not race and r['日付'] == race['日付'] and r['競馬場'] == race['競馬場']
            and r['馬場'] == race['馬場'] and r.get('馬場状態') == race.get('馬場状態')
            and str(r['race_id']) != str(race['race_id'])]
    if not race.get('馬場状態') or len(same) < BIAS_MIN_RACES:
        return {'races': len(same), 'verdict': ['判断保留'], 'z': {}}
    usual = [r for r in races if r['競馬場'] == race['競馬場'] and r['馬場'] == race['馬場']]
    verdict, zs = [], {}
    for kind, words in BIAS_WORDS.items():
        today, base = _effect(same, kind), _effect(usual, kind)
        if not today or not base or not today[1]:
            continue
        z = (today[0] - base[0]) / today[1]
        zs[kind] = round(z, 1)
        if abs(z) >= BIAS_Z:
            verdict.append(words[0] if z > 0 else words[1])
    return {'races': len(same), 'verdict': verdict or ['偏りは見えない'], 'z': zs}


def going_shift(races):
    """馬場状態ごとの前後半の差のずれ（同じ場・距離の平均から何秒前傾になるか）。{(芝ダ, 馬場状態): 秒}

    道悪は上がりがかかるので、差をそのまま比べると芝の道悪はみな「速い」に寄る
    （2026年下期 芝：良+0.1 稍重−0.3 重−0.5 不良−0.9。2026-12-31）。GOING_MIN 鞍に足りない馬場状態は直さない。
    """
    cells, shift = collections.defaultdict(list), collections.defaultdict(list)
    rows = [(r, half_gap(r)) for r in races]
    rows = [(r, g) for r, g in rows if g is not None and r.get('馬場状態')]
    for r, g in rows:
        cells[(r['競馬場'], r['馬場'], r['距離'])].append(g)
    for r, g in rows:
        cell = cells[(r['競馬場'], r['馬場'], r['距離'])]
        if len(cell) > PACE_MIN:
            shift[(r['馬場'], r['馬場状態'])].append(g - (sum(cell) - g) / (len(cell) - 1))
    return {k: sum(v) / len(v) for k, v in shift.items() if len(v) >= GOING_MIN}


def pace_of(race, races, shift=None):
    """流れ。前後半の差を同じ場・距離の平均と比べて 速い・平均・遅い、前後半の差そのもので質を言う。
    比べるときは馬場状態のずれ（going_shift）を引く。

    前半の時計だけを比べると、クラスの高い重賞はほとんど「速い」になる（2026-12-31 に52レースで29レース）。
    同じ場・距離が5鞍に足りなければ、ほかの場も含む同じ距離で代える（base に書く）。
    """
    first, last, mine = first600(race), race.get('上がり3F'), half_gap(race)
    out = {'first600': first, 'last600': last, 'tempo': None, 'shape': None, 'gap': None, 'base': None, 'base_races': 0}
    if mine is None:
        return out
    shift = going_shift(races) if shift is None else shift
    adj = lambda r: half_gap(r) - shift.get((r['馬場'], r.get('馬場状態')), 0)
    out['shape'] = '消耗戦（前半が速い）' if mine <= -1.0 else '瞬発力勝負（後半が速い）' if mine >= 1.0 else '平坦'
    pool = [r for r in races if str(r['race_id']) != str(race['race_id']) and r['馬場'] == race['馬場']
            and r['距離'] == race['距離'] and half_gap(r) is not None]
    for name, rows in (('同じ場', [r for r in pool if r['競馬場'] == race['競馬場']]), ('全場', pool)):
        out['base'], out['base_races'] = name, len(rows)
        if len(rows) >= PACE_MIN:
            out['gap'] = round(adj(race) - sum(map(adj, rows)) / len(rows), 1)
            out['tempo'] = '速い' if out['gap'] <= -PACE_GAP else '遅い' if out['gap'] >= PACE_GAP else '平均'
            break
    return out


def good_run(horse):
    """好走：3着以内、または4・5着で人気より上の着順。"""
    rank, pop = _int(horse.get('着順')), _int(horse.get('人気'))
    return rank is not None and (rank <= 3 or (rank <= 5 and pop is not None and rank < pop))


def pace_side(race, horse):
    """流れをどちら側で受けたか。最初のコーナーと4角の位置がどちらも前なら「前」、どちらも後ろなら「後ろ」。

    前にいて失速した馬は「前」（4角だけを見ると、つぶれた先行馬が「後ろで向いた」になる）。
    後ろから4角までに押し上げた馬は、どちらとも言えないので None。
    """
    n = race.get('頭数') or len(race['horses'])
    first = _int(str(horse.get('通過') or '').split('-')[0])
    front = [jra_bias.leg_style(first, n) in ('逃', '先')] if first else []
    leg = horse.get('_leg')
    if front and front[0]:
        return '前'
    if leg in ('差', '追'):
        return '後ろ'
    return '前' if leg in ('逃', '先') and not front else None


def _against(race, horse, bias):
    """その日の偏りのうち (逆らったもの, 沿ったもの)。"""
    leg, n = horse.get('_leg'), race.get('頭数') or len(race['horses'])
    front, back = leg in ('逃', '先'), leg in ('差', '追')
    pos = (_int(horse.get('馬番')) - .5) / n
    lane = horse.get('_lane4') or (1, 1)
    inner, outer = lane[1] > 1 and lane[0] == 1, lane[1] > 1 and lane[0] == lane[1]
    sides = {'前有利': (back, front), '後ろ有利': (front, back), '内枠有利': (pos > 2 / 3, pos <= 1 / 3),
             '外枠有利': (pos <= 1 / 3, pos > 2 / 3), '内有利': (outer, inner), '外有利': (inner, outer)}
    words = [w for w in bias.get('verdict') or [] if w in sides]
    return [w for w in words if sides[w][0]], [w for w in words if sides[w][1]]


def machine_items(race, horse, pace, bias):
    """記録だけで決まる項目（ペース・バイアス）を機械が埋める。条件が当てはまらなければ書かない（＝不明）。"""
    items, side = {}, pace_side(race, horse)
    front, back = side == '前', side == '後ろ'
    if pace.get('tempo') in ('速い', '遅い') and (front or back):
        good = back if pace['tempo'] == '速い' else front
        items['ペース'] = {'v': '向いた' if good else '向かなかった', 'ev': [
            {'basis': '記録', 'text': f"前後半の差が平均より{abs(pace['gap'])}秒{'前' if pace['tempo'] == '速い' else '後'}傾の流れを"
                                    f"{'前め' if front else '中団より後ろ'}で受けた"}]}
    against, along = _against(race, horse, bias)
    if against or along:
        items['バイアス'] = {'v': '逆らった' if against else '沿った', 'ev': [
            {'basis': '記録', 'text': f"{'・'.join(against or along)}の日（ほかの{bias['races']}鞍で測定）"}]}
    return items


def flags_of(race, horse, pace, bias):
    """流れ・バイアスに逆らった好走に付ける印。条件は毎回同じ。"""
    if not good_run(horse):
        return []
    out, side = [], pace_side(race, horse)
    front, back = side == '前', side == '後ろ'
    if pace.get('tempo') == '速い' and front:
        out.append('展開に逆らった好走：速い流れを前で')
    if pace.get('tempo') == '遅い' and back:
        out.append('展開に逆らった好走：遅い流れを後ろから')
    hit = _against(race, horse, bias)[0]
    if hit:
        out.append('バイアスに逆らった好走：' + '・'.join(hit) + 'の日')
    return out


# ----------------------------------------------------------------------
# 確かさ・今回との照合
# ----------------------------------------------------------------------
def clarity_of(cause, items):
    """根拠の種類から確かさを決める。書き手の自信は使わない。"""
    bases = {e.get('basis') for e in (items.get(cause.get('item')) or {}).get('ev') or []}
    if '裁決' in bases or {'談話', '記録'} <= bases:
        return 'はっきり'
    return 'たぶん' if bases & {'談話', '記録'} else '不明'


def early_shift(passing, field, past):
    """最初のコーナーの位置が、近3走の平均より頭数の何割うしろか（＋がうしろ）。past は entry_runs の形で新しい順。"""
    def rel(text, n):
        p, n = _int(str(text or '').split('-')[0]), _int(n)
        return (p - .5) / n if p and n else None
    now, usual = rel(passing, field), [x for x in (rel(r.get('passing'), r.get('field')) for r in past[:3]) if x is not None]
    return round(now - sum(usual) / len(usual), 2) if now is not None and usual else None


def size_of(tag, facts):
    """不利の度合い。大・小・不明。数字で分かるものは数字で、無ければ出典に書かれた事実（said）で決める。"""
    kind, place, said = tag.get('kind'), tag.get('place'), tag.get('said')
    if kind == '外を回った':
        m = re.search(r'内から(\d+)頭目', facts.get('lane4') or '')
        lane = int(m.group(1)) if m else 0
        return '大' if lane >= 4 else '小' if lane == 3 else '不明'
    if kind == '出遅れ' or place == '発走':
        loss, shift = facts.get('start_loss'), facts.get('early_shift')
        if loss is not None:
            return '大' if loss >= START_LOSS else '小'
        if shift is not None:
            return '大' if shift >= BACK_SHIFT else '小'
    elif place == '道中':
        pos = [int(x) for x in re.findall(r'\d+', facts.get('passing') or '')]
        if any(b - a >= DROP for a, b in zip(pos, pos[1:])):
            return '大'
    return {'減速': '大', '軽い': '小'}.get(said, '不明')


def troubles_of(horse):
    """[(種類, 起きた所, 度合い)]。不利と位置取りに付いたタグを集める。"""
    return [(t['kind'], t.get('place'), size_of(t, horse.get('facts') or {}))
            for name in TAGGED for t in ((horse.get('items') or {}).get(name) or {}).get('tags') or []]


def overall_clarity(horse):
    want = '+' if ((horse.get('facts') or {}).get('rank') or 9) <= 3 else '-'
    causes = horse.get('causes') or []
    causes = [c for c in causes if c.get('dir') == want] or causes
    got = [clarity_of(c, horse.get('items') or {}) for c in causes]
    return min(got, key=CLARITY.index) if got else '不明'


GONE, STAYS, LATER = '消えている', '残っている', '当日確認'


def status_of(cond, today, run_date=None):
    """その理由が今回も当てはまるか。today は today_of() の形。分からなければ「当日確認」。

    cond は1つ以上の条件。どれか1つでも消えていれば「消えている」（条件が重なって初めて負けた、と読むため）。
    """
    got = []
    surface, dist = today.get('surface'), today.get('distance')
    if cond.get('surface') and surface:
        got.append(STAYS if cond['surface'] == surface else GONE)
    if cond.get('going'):
        going = today.get('going')
        got.append(LATER if not going else STAYS if going in cond['going'] else GONE)
    if cond.get('dist_from') and dist:
        got.append(STAYS if dist >= cond['dist_from'] else GONE)
    if cond.get('dist_to') and dist:
        got.append(STAYS if dist <= cond['dist_to'] else GONE)
    if cond.get('turn'):
        got.append(LATER if not today.get('turn') else STAYS if cond['turn'] == today['turn'] else GONE)
    if cond.get('venue'):
        got.append(LATER if not today.get('venue') else STAYS if today['venue'] in cond['venue'] else GONE)
    if cond.get('draw'):
        n, u = today.get('field_size'), today.get('umaban')
        if not n or not u:
            got.append(LATER)
        else:
            side = '内' if (u - .5) / n <= 1 / 3 else '外' if (u - .5) / n > 2 / 3 else '中'
            got.append(STAYS if side == cond['draw'] else GONE)
    if cond.get('after_oversea'):
        last = today.get('last_oversea')
        got.append(STAYS if last and (not run_date or last > run_date) else GONE)
    if cond.get('layoff'):
        days = today.get('days_since')
        got.append(LATER if days is None else STAYS if days >= cond['layoff'] else GONE)
    if cond.get('jockey'):
        now = re.sub(r'^[△▲☆◇★]', '', str(today.get('jockey') or ''))[:2]
        got.append(LATER if not now else STAYS if now == cond['jockey'][:2] else GONE)
    if cond.get('field_from'):
        n = today.get('field_size')
        got.append(LATER if not n else STAYS if n >= cond['field_from'] else GONE)
    if cond.get('kinryo_from'):
        kg = _num(today.get('kinryo'))
        got.append(LATER if not kg else STAYS if kg >= cond['kinryo_from'] else GONE)
    if cond.get('once'):
        got.append(GONE)
    if cond.get('habit') or cond.get('ability'):
        got.append(STAYS)
    if cond.get('weight') or cond.get('state') or cond.get('pace') or cond.get('bias'):
        got.append(LATER)
    if not got:
        return LATER
    return GONE if GONE in got else LATER if LATER in got else STAYS


COND_KEYS = {'surface', 'going', 'dist_from', 'dist_to', 'turn', 'venue', 'draw', 'after_oversea', 'layoff', 'jockey',
             'field_from', 'kinryo_from',
             'once', 'habit', 'ability', 'weight', 'state', 'pace', 'bias'}
JRA_VENUES = '札幌 函館 福島 新潟 東京 中山 中京 京都 阪神 小倉'.split()
NAR_VENUES = '門別 盛岡 水沢 浦和 船橋 大井 川崎 金沢 笠松 名古屋 園田 姫路 高知 佐賀 帯広'.split()


def is_oversea(meeting):
    m = str(meeting or '').strip()
    return bool(m) and not any(v in m for v in JRA_VENUES + NAR_VENUES)


def entry_runs(entry):
    """カードの近走を {date, race, rank, field, oversea, days} に寄せる（中央・地方の両方の形）。"""
    out = {}
    for r in (entry.get('recent') or []) + (entry.get('jra_recent_runs') or []):
        d = _digits(r.get('date'))
        out[d] = {'date': d, 'race': r.get('race'), 'rank': r.get('rank'), 'field': r.get('field_size'),
                  'where': r.get('meeting'), 'oversea': is_oversea(r.get('meeting')),
                  'surface': r.get('surface'), 'distance': r.get('distance'), 'going': r.get('going'),
                  'weight': r.get('weight'), 'jockey': r.get('jockey'), 'margin': r.get('margin'),
                  'passing': r.get('passing'), 'last3f': r.get('last3f'), 'race_id': r.get('race_id')}
    for r in entry.get('recent_runs') or []:
        d = _digits(r.get('date'))
        out[d] = {'date': d, 'race': r.get('race_name'), 'rank': r.get('finish'), 'field': r.get('field_size'),
                  'where': r.get('venue'), 'oversea': False, 'surface': r.get('surface'),
                  'distance': r.get('distance'), 'going': r.get('going'), 'weight': r.get('horse_weight'),
                  'jockey': r.get('jockey'), 'passing': '-'.join(str(c) for c in r.get('corners') or [] if c),
                  'last3f': r.get('last_3f')}
    return sorted(out.values(), key=lambda r: r['date'], reverse=True)


def _surface(text):
    return '芝' if '芝' in str(text or '') else 'ダ' if 'ダ' in str(text or '') else None


def _days(a, b):
    try:
        return (datetime.strptime(b, '%Y%m%d') - datetime.strptime(a, '%Y%m%d')).days
    except (TypeError, ValueError):
        return None


def today_of(card_race, entry, day, going=None):
    cond = card_race.get('conditions') or {}
    runs = [r for r in entry_runs(entry) if r['date'] < day]
    overs = [r['date'] for r in runs if r['oversea']]
    return {
        'surface': _surface(card_race.get('surface') or cond.get('surface')),
        'distance': card_race.get('distance') or cond.get('distance'),
        'going': going or cond.get('going') or card_race.get('going') or None,
        'turn': card_race.get('turn') or cond.get('turn'), 'venue': card_race.get('venue'),
        'field_size': card_race.get('field_size') or len(card_race.get('entries') or []),
        'umaban': entry.get('umaban'), 'jockey': entry.get('jockey'),
        'kinryo': entry.get('kinryo') or entry.get('weight_carried'),
        'days_since': _days(runs[0]['date'], day) if runs else None,
        'last_oversea': max(overs) if overs else None,
    }


# ----------------------------------------------------------------------
# カードへの付与（card.py・nar_card.py から呼ぶ）
# ----------------------------------------------------------------------
def notes_for(name, day, records):
    """その馬の、day より前の回顧を新しい順に全部。"""
    out = []
    for rec in records:
        if (rec.get('date') or '') >= day:
            continue
        for h in rec.get('horses') or []:
            if horse_key(h.get('name')) == horse_key(name):
                out.append((rec, h))
    return out[::-1]


def note_view(rec, horse, today):
    """カードに載せる1件。市場の数字は当時の人気だけ（当日のオッズは入らない）。"""
    items = horse.get('items') or {}
    causes = []
    for c in horse.get('causes') or []:
        causes.append({'item': c['item'], 'dir': c['dir'], 'text': c['text'], 'clarity': clarity_of(c, items),
                       'now': status_of(c.get('cond') or {}, today, rec['date'])})
    f = horse.get('facts') or {}
    view = {'date': rec['date'], 'race_id': rec['race_id'], 'race': rec['name'], 'grade': rec.get('grade'),
            'condition': f"{rec.get('venue')}{rec.get('surface')}{rec.get('distance')}{rec.get('going') or ''}",
            'rank': f.get('rank'), 'field': rec.get('field_size'), 'ninki': f.get('ninki'), 'mark': horse.get('mark'),
            'summary': horse.get('summary'), 'clarity': overall_clarity(horse), 'causes': causes}
    if f.get('flags'):
        view['flags'] = f['flags']
    if troubles_of(horse):
        view['troubles'] = [f"{k}{f'（{p}）' if p else ''}・度合い{s}" for k, p, s in troubles_of(horse)]
    return view


def attach(card_race, day, records=None, going=None):
    """1レースの各馬に entries[].kaiko を付ける。付けた件数を返す。going を渡すと今の馬場で照合し直す。"""
    records = load_records() if records is None else records
    day, count = _digits(day), 0
    for entry in card_race.get('entries') or []:
        today = today_of(card_race, entry, day, going)
        entry.pop('kaiko', None)
        views = [note_view(rec, h, today) for rec, h in notes_for(entry.get('name'), day, records)]
        if views:
            entry['kaiko'] = views
            count += len(views)
    return count


def _last_loss(entry):
    """直近の走りが回顧のある負けなら (その回顧, 確かさのある負けの理由)。"""
    views = entry.get('kaiko') or []
    if not views:
        return None
    v = views[0]
    runs = entry_runs(entry)
    if runs and runs[0]['date'] > v['date'] or not v.get('rank') or v['rank'] <= 3:
        return None
    bad = [c for c in v['causes'] if c['dir'] == '-' and c['clarity'] != '不明']
    return (v, bad) if bad else None


def reason_gone(entry):
    """直近の負けの理由（はっきり・たぶん）が、今回は**全部**消えている馬なら、その文。無ければ None。"""
    v, bad = _last_loss(entry) or (None, [])
    if not bad or any(c['now'] != GONE for c in bad):
        return None
    return (f"回顧：{v['race']}{v['rank']}着の理由は今回消えている（"
            + '、'.join(f"{c['text']}＝{c['clarity']}" for c in bad) + '）')


def headline(entry):
    """馬名の横に出す一言。全部消えた馬と、一部だけ消えた馬（残りも併記）を分ける。"""
    if reason_gone(entry):
        return '　◀ 負けた理由が今回は消えている'
    _, bad = _last_loss(entry) or (None, [])
    gone, rest = [c for c in bad if c['now'] == GONE], [c for c in bad if c['now'] != GONE]
    if not gone:
        return ''
    return f"　◁ 負けた理由のうち{'・'.join(c['item'] for c in gone)}は消えている（{'・'.join(c['item'] + 'は' + c['now'] for c in rest)}）"


def view_lines(views):
    """1頭ぶんを、朝に一目で読める形にする。"""
    out = []
    for v in views:
        d = v['date']
        head = (f"{d[:4]}/{d[4:6]}/{d[6:]} {v['race']}（{v.get('grade') or ''}・{v['condition']}）"
                f"{v.get('mark') or '無印'} {v['rank']}着/{v['field']}頭・{v['ninki']}人気")
        out.append(f"{head}：{v['summary']}【{v['clarity']}】")
        for c in v['causes']:
            what = '好走の助け' if c['dir'] == '+' else '負けた理由' if (v.get('rank') or 9) > 3 else '割引だった点'
            out.append(f"    {what}（{c['item']}・{c['clarity']}）{c['text']} → 今回は{c['now']}")
        if v.get('troubles'):
            out.append('    不利の種類：' + '、'.join(v['troubles']))
        out += [f'    ★{x}' for x in v.get('flags') or []]
    return out


def sheet_lines(card_race):
    """カードに付いている回顧を馬番順に並べる（facts_sheet.py・show）。無ければ空。"""
    out = []
    for entry in sorted(card_race.get('entries') or [], key=lambda e: e.get('umaban') or 0):
        if entry.get('kaiko'):
            out.append(f"- {entry.get('umaban')} {entry.get('name')}{headline(entry)}")
            out += ['  ' + x for x in view_lines(entry['kaiko'])]
    return out


# ----------------------------------------------------------------------
# 下書き
# ----------------------------------------------------------------------
def card_and_bets(race_id, day, org):
    iso = f'{day[:4]}-{day[4:6]}-{day[6:]}'
    card = _load(os.path.join(ROOT, 'data', 'cards', *(['nar'] if org == 'nar' else []), f'{iso}.json'), {})
    sheet = _load(os.path.join(ROOT, 'data', 'bets', f'{iso}.json'), {})
    pick = lambda d: next((r for r in d.get('races') or [] if str(r.get('race_id')) == str(race_id)), None)
    return pick(card), pick(sheet)


def nar_race(race_id):
    return _load(os.path.join(NAR_DIR, f'{race_id}.json'))


def org_of(race_id):
    """地方の race_id は先頭8桁が年月日（nar.race_id）。中央は 年＋場コード（01〜10）＋回＋日＋R。"""
    if os.path.exists(os.path.join(NAR_DIR, f'{race_id}.json')):
        return 'nar'
    return 'jra' if '01' <= str(race_id)[4:6] <= '10' and any(
        str(r['race_id']) == str(race_id) for r in _jra_races()) else 'nar'


_JRA = None


def _jra_races():
    global _JRA
    if _JRA is None:
        _JRA = add_residuals(load_jra())
    return _JRA


def _gap(horse, winner):
    a, b = jra_bias.to_sec(horse.get('タイム') or ''), jra_bias.to_sec(winner.get('タイム') or '')
    return round(a - b, 1) if a and b else None


def _agari_ranks(race):
    vals = sorted(v for v in (_num(h.get('上り')) for h in race['horses']) if v)
    return {_int(h['馬番']): vals.index(_num(h['上り'])) + 1 for h in race['horses'] if _num(h.get('上り'))}


def build_draft(race_id, now=None, extra=()):
    """事実を埋めた下書き。(記録, 結果のレース, カードのレース, 朝の予想) を返す。"""
    org = org_of(race_id)
    if org == 'nar':
        race = nar_race(race_id)
        if not race:
            raise SystemExit(f'{race_id} の結果がありません（kaiko.py nar-facts を Actions で回す）')
        pace, bias = race['_pace'], race['_bias']
        for h in race['horses']:
            h['_lane4'] = lanes((race.get('コーナー') or {}).get('4')).get(_int(h['馬番']))
    else:
        races = _jra_races()
        race = next((r for r in races if str(r['race_id']) == str(race_id)), None)
        if not race:
            raise SystemExit(f'{race_id} の結果が data_jra にありません')
        pace, bias = pace_of(race, races), day_bias(race, races)
    day = race['日付']
    card, sheet = card_and_bets(race_id, day, org)
    entries = {e.get('umaban'): e for e in (card or {}).get('entries') or []}
    marks = {m['umaban']: m['mark'] for m in (sheet or {}).get('marks') or []}
    partners = {p['umaban'] for p in (sheet or {}).get('partners') or []}
    now = now or datetime.now(JST)
    days = _days(day, now.strftime('%Y%m%d'))
    rec = {
        'race_id': str(race_id), 'org': org, 'date': day, 'venue': race['競馬場'], 'race_no': race['R'],
        'name': nar_name(race['レース名']) if org == 'nar' else (card or {}).get('name') or race['レース名'],
        'grade': race.get('格') or (card or {}).get('grade'),
        'surface': race['馬場'], 'distance': race['距離'], 'going': race.get('馬場状態'), 'field_size': race['頭数'],
        'written_at': now.isoformat(timespec='seconds'), 'backfilled': bool(days is not None and days > BACKFILL_DAYS),
        'pace': pace, 'bias': bias, 'race_note': '', 'sources': [], 'horses': [],
    }
    laps = None
    if org == 'jra':
        import jra_laps
        laps = jra_laps.load_race(str(race_id))
    agari, winner = _agari_ranks(race), race['horses'][0]
    for h in race['horses']:
        u, rank = _int(h['馬番']), _int(h['着順'])
        flags = flags_of(race, h, pace, bias)
        why = ([marks[u]] if u in marks else []) + ([f'{rank}着'] if rank <= 3 else []) + (['逆行の好走'] if flags else [])
        if not why and u in extra:
            why = ['理由あり']
        if not why:
            continue
        facts = {'rank': rank, 'ninki': _int(h.get('人気')), 'odds': _num(h.get('単勝')), 'gap': _gap(h, winner),
                 'passing': h.get('通過') or None, 'last3f': _num(h.get('上り')), 'last3f_rank': agari.get(u),
                 'jockey': h.get('騎手'), 'weight': h.get('馬体重') or None}
        if h.get('_lane4') and h['_lane4'][1] > 1:
            facts['lane4'] = f"4角は{h['_lane4'][1]}頭の並びの内から{h['_lane4'][0]}頭目"
        lap = jra_laps.summarize(laps, umaban=u) if laps else None
        if lap:
            facts['start_loss'] = lap['start_loss']
        if flags:
            facts['flags'] = flags
        horse = {'umaban': u, 'name': h['馬名'], 'mark': marks.get(u) or ('partners' if u in partners else None),
                 'why': why, 'facts': facts}
        runs = [r for r in entry_runs(entries.get(u) or {}) if r['date'] < day]
        shift = early_shift(h.get('通過'), race['頭数'], runs)
        if shift is not None:
            facts['early_shift'] = shift
        if runs:
            p = runs[0]
            horse['prev'] = {'date': p['date'], 'race': p['race'], 'where': p['where'], 'rank': p['rank'],
                             'days': _days(p['date'], day), 'oversea': p['oversea'],
                             'surface': _surface(p['surface']), 'distance': p['distance'], 'going': p['going']}
        horse.update({'items': machine_items(race, h, pace, bias), 'causes': [], 'summary': '', 'morning': ''})
        rec['horses'].append(horse)
    return rec, race, card, sheet


def read_tag(tag):
    """'出遅れ'・['接触・挟まれ', '直線', '減速'] → {kind, place, said}。2つ目以降は順番を問わない。"""
    if isinstance(tag, dict):
        return tag
    words = [tag] if isinstance(tag, str) else list(tag)
    out = {'kind': words[0]}
    for w in words[1:]:
        out['said' if w in SAID else 'place'] = w
    return out


def fill(race_id, body, now=None):
    """書いた中身を下書きに流し込む。body は {race_note, sources, horses: {馬番: {items, causes, summary, morning}}}。

    根拠は ["談話", "短い文", "出典id"] の並びでよい。機械が埋めた ペース・バイアス の根拠は残し、書いた根拠を足す。
    対象外の馬番を書けば、その馬も「理由あり」として加える。
    """
    written = {int(k): v for k, v in (body.get('horses') or {}).items()}
    rec, *_ = build_draft(race_id, now, extra=set(written))
    rec['race_note'], rec['sources'] = body.get('race_note') or '', body.get('sources') or []
    known = {h['umaban'] for h in rec['horses']}
    if set(written) - known:
        raise SystemExit(f'結果に無い馬番：{sorted(set(written) - known)}')
    for h in rec['horses']:
        got = written.get(h['umaban']) or {}
        for name, item in (got.get('items') or {}).items():
            ev = [dict(zip(('basis', 'text', 'src'), e)) if isinstance(e, list) else e for e in item.get('ev') or []]
            machine = (h['items'].get(name) or {}).get('ev') or []
            h['items'][name] = {'v': item.get('v'), 'ev': machine + ev}
            if item.get('tags'):          # ["出遅れ", "発走", "減速"] の並びでもよい（後ろは省ける）
                h['items'][name]['tags'] = [read_tag(t) for t in item['tags']]
        for k in ('causes', 'summary', 'morning'):
            h[k] = got.get(k) or h[k]
    return rec


def brief(rec, race, card, sheet):
    """回顧を書く人に渡す材料。朝に分かっていたこと（印の理由・近走・馬場成績）と結果を分けて並べる。"""
    p, b = rec['pace'], rec['bias']
    out = [f"【{rec['name']}】{rec['date']} {rec['venue']}{rec['race_no']}R {rec['surface']}{rec['distance']} "
           f"{rec['going'] or '馬場不明'} {rec['field_size']}頭",
           f"流れ：{p['tempo'] or '判断保留'}（前半600m {p['first600']}秒・上がり600m {p['last600']}秒、前後半の差は"
           f"{p['base']}{p['base_races']}鞍の平均から {p['gap']}秒。マイナスほど前半が速い）・{p['shape']}",
           f"ラップ：{race.get('ラップ')}",
           f"その日のバイアス（このレースを除く同じ馬場状態の{b['races']}鞍）：{'・'.join(b['verdict'])} {b['z']}",
           f"コーナー：{race.get('コーナー')}", '', '■ 朝の予想（レース前に書いたもの）']
    if sheet:
        out.append('note：' + str(sheet.get('note') or '')[:900])
        for s in sheet.get('pace_scenarios') or []:
            out.append(f"  展開 {s.get('case')}：先頭{s.get('leader')} 浮く{s.get('favored')} {s.get('note')}")
    entries = {e.get('umaban'): e for e in (card or {}).get('entries') or []}
    reasons = collections.defaultdict(list)
    for w in (sheet or {}).get('win_reasons') or []:
        reasons[w['umaban']].append(f"{w['category']}{w.get('direction', '')} {w['reason']}")
    for x in ((sheet or {}).get('partners') or []) + ((sheet or {}).get('unmarked') or []):
        reasons[x['umaban']].append(x.get('reason', ''))
    out += ['', '■ 対象の馬']
    for h in rec['horses']:
        f, e = h['facts'], entries.get(h['umaban']) or {}
        out.append(f"● {h['umaban']} {h['name']}（{'・'.join(h['why'])}）{f}")
        for r in reasons.get(h['umaban'], [])[:4]:
            out.append(f'    朝の理由：{r}')
        rec_by = e.get('going_record_by_surface') or e.get('going_window') or e.get('going_record')
        if rec_by:
            out.append(f'    朝までの馬場別成績（1着-2着-3着-着外）：{rec_by}')
        for r in [r for r in entry_runs(e) if r['date'] < rec['date']][:5]:
            out.append(f"    近走 {r['date']} {r['where']} {r['race']} {r['surface']}{r['distance']}{r['going']} "
                       f"{r['rank']}着/{r['field']} 差{r['margin'] if r.get('margin') else '?'} 通過{r['passing']} "
                       f"体重{r['weight']} {r['jockey']}{'（海外）' if r['oversea'] else ''}")
    # 機械が拾った負け（unlucky.py）に★を付ける。談話に不利があれば、対象外の馬でも足す目安になる。
    import unlucky
    hit = {row['umaban'] for d in unlucky.load_days() if d['date'] == rec['date'] for r in d['races']
           if r['race_id'] == rec['race_id'] for row in r['horses'] if unlucky.flagged(row)}
    others = [f"{'★' if _int(h['馬番']) in hit else ''}{_int(h['馬番'])} {h['馬名']} {h['着順']}着" for h in race['horses']
              if _int(h['馬番']) not in {x['umaban'] for x in rec['horses']}]
    out += ['', '■ 対象外の馬（不利・体調など、負けた理由がはっきり書かれていたら足す。★は数字で不利の重なりが見えた馬）', '、'.join(others)]
    return '\n'.join(out)


# ----------------------------------------------------------------------
# 点検
# ----------------------------------------------------------------------
def check_record(rec):
    """書き方の問題を並べる。空なら合格。"""
    bad = []
    ids = {s.get('id') for s in rec.get('sources') or []}
    for s in rec.get('sources') or []:
        if not s.get('id') or not s.get('title') or not str(s.get('url', '')).startswith('https://'):
            bad.append(f"出典 {s.get('id')} に id・title・https の url がそろっていない")
    for h in rec.get('horses') or []:
        who = f"{h.get('umaban')} {h.get('name')}"
        items = h.get('items') or {}
        for name, item in items.items():
            if name not in ITEMS:
                bad.append(f'{who}：知らない項目 {name}')
                continue
            if item.get('v') not in ITEMS[name]:
                bad.append(f"{who}：{name} は {'／'.join(ITEMS[name])} のどれか。分からない項目は書かない（{item.get('v')}）")
            if not item.get('ev'):
                bad.append(f'{who}：{name} に根拠が無い')
            if name == '砂' and rec.get('surface') != 'ダ':
                bad.append(f'{who}：芝のレースに砂は書かない')
            tags = item.get('tags') or []
            if name == '不利' and not tags:
                bad.append(f"{who}：不利に種類のタグが無い（{'／'.join(KINDS)}）")
            if tags and name not in TAGGED:
                bad.append(f"{who}：{name} にタグは書けない（{'・'.join(TAGGED)} だけ）")
            for t in tags:
                if t.get('kind') not in KINDS or t.get('place') not in (None,) + PLACES or t.get('said') not in (None,) + SAID:
                    bad.append(f"{who}：{name} のタグが決まりに無い（{t}）")
            for e in item.get('ev') or []:
                if e.get('basis') not in BASES:
                    bad.append(f"{who}：{name} の根拠は {'／'.join(BASES)}（{e.get('basis')}）")
                if e.get('basis') in ('談話', '裁決') and e.get('src') not in ids:
                    bad.append(f'{who}：{name} の{e.get("basis")}に出典の id が無い')
                if name == '不利' and e.get('basis') == '推測':
                    bad.append(f'{who}：不利を推測で書かない')
                bad += _text_problems(f'{who}：{name}', e.get('text'), MAX_TEXT)
        for c in h.get('causes') or []:
            if c.get('item') not in items:
                bad.append(f"{who}：理由の項目 {c.get('item')} が items に無い")
            if c.get('dir') not in ('+', '-'):
                bad.append(f'{who}：理由の dir は + か -')
            cond = c.get('cond') or {}
            if not cond or set(cond) - COND_KEYS:
                bad.append(f'{who}：理由の cond が空か、知らない条件 {sorted(set(cond) - COND_KEYS)}')
            if set(cond.get('going') or []) - set(GOINGS):
                bad.append(f'{who}：馬場は {GOINGS}')
            bad += _text_problems(f'{who}：理由', c.get('text'), MAX_TEXT)
        bad += _text_problems(f'{who}：まとめ', h.get('summary'), MAX_SUMMARY)
        if h.get('morning') not in MORNING and h.get('causes'):
            bad.append(f"{who}：morning は {'／'.join(MORNING)}")
    return bad


def _text_problems(where, text, limit):
    text = str(text or '')
    if not text.strip():
        return [f'{where} の文が空']
    out = [f'{where} が{len(text)}字（{limit}字まで）'] if len(text) > limit else []
    if any(len(q) > MAX_QUOTE for q in re.findall(r'「([^」]*)」', text)):
        out.append(f'{where} に長い引用（自分の言葉で書く）')
    if re.search(r'不利(は)?(なし|無し|なかった|無かった)', text):
        out.append(f'{where} に「不利なし」（どこにも書かれていないだけなら不明）')
    return out


# ----------------------------------------------------------------------
# 対象の一覧・集計
# ----------------------------------------------------------------------
def graded_races(since=SINCE, until='99999999'):
    """結果が出ている対象の重賞 [(日付, race_id, org, 名前, 格)]。中央の平地重賞と、地方のダート交流重賞。"""
    done = {str(r['race_id']) for r in jra_bias.load_all()}
    out = []
    for path in sorted(glob.glob(os.path.join(ROOT, 'data', 'cards', '20*.json'))):
        card = _load(path, {})
        d = _digits(card.get('date'))
        if not since <= d <= until:
            continue
        for r in card.get('races') or []:
            if r.get('grade') in GRADES and r.get('surface') != '障' and str(r['race_id']) in done:
                out.append((d, str(r['race_id']), 'jra', r['name'], r['grade']))
    for path in glob.glob(os.path.join(NAR_DIR, '*.json')):
        r = _load(path, {})
        if since <= r.get('日付', '') <= until:
            out.append((r['日付'], str(r['race_id']), 'nar', nar_name(r['レース名']), r['格']))
    return sorted(out)


def todo(since=SINCE, until='99999999', kaiko_dir=None):
    have = {r['race_id'] for r in load_records(kaiko_dir) if any(h.get('summary') for h in r['horses'])}
    return [x for x in graded_races(since, until) if x[1] not in have]


def stats_lines(records):
    horses = [(r, h) for r in records for h in r['horses'] if h.get('summary')]
    n = len(horses)
    out = [f'回顧 {len(records)}レース・{n}頭', '', '| 項目 | 埋まった頭数 | 裁決 | 談話 | 記録 | 推測だけ | 不明 |',
           '|---|---|---|---|---|---|---|']
    for name in ITEMS:
        target = [h for r, h in horses if name != '砂' or r['surface'] == 'ダ']
        got = [h['items'][name] for h in target if name in h['items']]
        bases = [{e['basis'] for e in x['ev']} for x in got]
        cell = [sum(b in s for s in bases) for b in ('裁決', '談話', '記録')]
        out.append(f"| {name} | {len(got)}/{len(target)} | {cell[0]} | {cell[1]} | {cell[2]} | "
                   f"{sum(s == {'推測'} for s in bases)} | {len(target) - len(got)} |")
    cl = collections.Counter(overall_clarity(h) for _, h in horses if h['facts']['rank'] > 3)
    lost = sum(cl.values())
    out += ['', f'4着以下 {lost}頭の「負けた理由」：' + '・'.join(f'{k} {cl[k]}頭' for k in CLARITY)]
    kinds = collections.defaultdict(collections.Counter)
    for _, h in horses:
        for kind, _, size in troubles_of(h):
            kinds[kind][size] += 1
    out.append('不利の種類と度合い：' + ('・'.join(
        f"{k} {sum(kinds[k].values())}（{'・'.join(f'{s}{kinds[k][s]}' for s in SIZES if kinds[k][s])}）"
        for k in KINDS if k in kinds) or 'なし'))
    fl = collections.Counter(x.split('：')[0] for _, h in horses for x in h['facts'].get('flags') or [])
    out.append('逆らった好走：' + ('・'.join(f'{k} {v}頭' for k, v in fl.items()) or 'なし'))
    return out


def _next_runs(races):
    runs = collections.defaultdict(list)
    for r in sorted(races, key=lambda r: r['日付']):
        hs = [h for h in r['horses'] if _num(h.get('単勝'))]
        total = sum(1 / _num(h['単勝']) for h in hs)
        for h in hs:
            runs[horse_key(h['馬名'])].append((r, h, 1 / _num(h['単勝']) / total))
    return runs


def followup(records, races):
    """回顧を書いた馬の次走（中央の平地）を、確定単勝の見込みと比べる。{(さかのぼりか, 群): [(勝ったか, 見込み)]}"""
    runs, out = _next_runs(races), collections.defaultdict(list)
    for rec in records:
        for h in rec['horses']:
            if not h.get('summary'):
                continue
            nxt = next((x for x in runs[horse_key(h['name'])] if x[0]['日付'] > rec['date']), None)
            if not nxt:
                continue
            race, run, p = nxt
            back = _digits(rec['written_at'])[:8] >= race['日付']
            today = {'surface': race['馬場'], 'distance': race['距離'], 'going': race.get('馬場状態'),
                     'venue': race['競馬場'], 'field_size': race['頭数'], 'umaban': _int(run['馬番']),
                     'jockey': run.get('騎手'), 'kinryo': run.get('斤量'), 'days_since': _days(rec['date'], race['日付'])}
            view = note_view(rec, h, today)
            groups = []
            if h['facts']['rank'] > 3:
                bad = [c for c in view['causes'] if c['dir'] == '-' and c['clarity'] != '不明']
                groups.append('負けた理由が消えている' if bad and all(c['now'] == GONE for c in bad)
                              else '負けた理由が残る・当日しだい' if bad else '負けた理由が不明')
                groups += sorted({f'不利の種類：{k}' for k, _, _ in troubles_of(h)} | {f'不利の度合い：{s}' for _, _, s in troubles_of(h)})
            groups += [x.split('：')[0] for x in h['facts'].get('flags') or []]
            for g in groups:
                out[(back, g)].append((_int(run['着順']) == 1, p))
    return out


def followup_lines(records, races):
    got = followup(records, races)
    out = ['| 群 | 次走の頭数 | 勝ち／市場の見込み | 比 |', '|---|---|---|---|']
    for (back, g), xs in sorted(got.items()):
        w, e = sum(x for x, _ in xs), sum(p for _, p in xs)
        sd = math.sqrt(sum(p * (1 - p) for _, p in xs))
        out.append(f"| {g}{'（さかのぼって書いた分・参考）' if back else ''} | {len(xs)} | {w}／{e:.1f} | "
                   f'{w / e:.2f}倍 ±{sd / e:.2f} |')
    return out if got else ['（まだ次走が無い）']


AGAINST_SINCE = '20270101'   # ここから先の好走だけで判定する（追跡台帳。見つけた期間は 2026-07-26〜12-27）
AGAINST = ('好走ぜんぶ', '展開：遅い流れを後ろから', '展開：速い流れを前で', 'バイアスに逆らった')


def against_next(races, since=AGAINST_SINCE):
    """中央の平地**全レース**で、流れ・バイアスに逆らって好走した馬の次走。機械の条件だけなので書き手に左右されない。"""
    runs, shift = _next_runs(races), going_shift(races)
    out = {k: [] for k in AGAINST}
    for race in races:
        if race['日付'] < since:
            continue
        good = [h for h in race['horses'] if _int(h.get('着順')) and good_run(h)]
        if not good:
            continue
        pace, bias = pace_of(race, races, shift), day_bias(race, races)
        for h in good:
            nxt = next((x for x in runs[horse_key(h['馬名'])] if x[0]['日付'] > race['日付']), None)
            if not nxt:
                continue
            got = (_int(nxt[1]['着順']) == 1, nxt[2])
            flags = ''.join(flags_of(race, h, pace, bias))
            for k, word in zip(AGAINST, ('', '遅い流れを後ろから', '速い流れを前で', 'バイアスに逆らった')):
                if word in flags:
                    out[k].append(got)
    return out


def against_lines(races, since=AGAINST_SINCE):
    got = against_next(races, since)
    if not got[AGAINST[0]]:
        return [f'（{since[:4]}-{since[4:6]}-{since[6:]} 以降の好走馬の次走はまだ無い）']
    out = ['| 好走の中身 | 次走の頭数 | 勝ち／市場の見込み | 比 |', '|---|---|---|---|']
    for k, xs in got.items():
        w, e = sum(x for x, _ in xs), sum(p for _, p in xs)
        sd = math.sqrt(sum(p * (1 - p) for _, p in xs))
        out.append(f'| {k} | {len(xs)} | {w}／{e:.1f} | ' + (f'{w / e:.2f}倍 ±{sd / e:.2f} |' if e else '— |'))
    return out


TAG = '【回顧】'
LOSS_TAG = '【重なり】'      # 不利の重なった負け（unlucky.py）


def usage(sheets):
    """朝の予想が回顧・各馬ラップを根拠に使った頭数。sheets は data/bets の中身の並び。"""
    out = collections.Counter()
    for sheet in sheets:
        for race in sheet.get('races') or []:
            for tag in (TAG, '【ラップ】', LOSS_TAG):
                texts = [(w.get('umaban'), w.get('reason')) for w in race.get('win_reasons') or []]
                texts += [(x.get('umaban'), x.get('reason'))
                          for x in (race.get('partners') or []) + (race.get('unmarked') or [])]
                out[tag] += len({u for u, t in texts if tag in str(t or '')})
                out[tag + 'note'] += tag in str(race.get('note') or '')
    return out


def unwritten(end):
    """回顧がまだの重賞を (今週ぶん, 前の週までの書き漏れ) に分ける。end は集計の終わり（月曜の date）。"""
    rows = todo(until=end.strftime('%Y%m%d'))
    start = (end - timedelta(days=6)).strftime('%Y%m%d')
    return [x for x in rows if x[0] >= start], [x for x in rows if x[0] < start]


def late_lines(end):
    """週次レビューのメールの冒頭に出す書き漏れ。無ければ空（週次検証が書かなかった週に気づくため）。"""
    late = unwritten(end)[1]
    return [f"⚠ 重賞の回顧の書き漏れ {len(late)}レース（週次検証が書いていない）：" + '、'.join(x[3] for x in late)] if late else []


def review_lines(end):
    """週次レビューに載せる節。end は集計の終わり（date）。"""
    until = end.strftime('%Y%m%d')
    records = [r for r in load_records() if r['date'] <= until]
    left, late = unwritten(end)
    out = ['## 重賞の回顧（なぜ走ったか・走らなかったか）', '',
           '`kaiko.py` の出力。手順は docs/重賞の回顧手順.md、判定の条件は追跡台帳。', '']
    names = lambda rows: '、'.join(f'{n}（{g}・{i}）' for _, i, _, n, g in rows)
    if late:
        out += [f'⚠ **前の週までに書かれていない回顧 {len(late)}レース**：{names(late)}', '']
    if left:
        out.append(f'**今週書く回顧 {len(left)}レース**（週次検証で書く）：{names(left)}')
    if not left and not late:
        out.append('結果が出ている対象の重賞は、すべて回顧がある。')
    out += [''] + stats_lines(records) + ['', '回顧を書いた馬の次走（中央・平地）：', '']
    out += followup_lines(records, _jra_races())
    out += ['', f'流れ・バイアスに逆らって好走した馬の次走（中央の平地全レース、{AGAINST_SINCE[:4]}年1月以降の好走だけ）：', '']
    out += against_lines(_jra_races())
    sheets = [_load(p, {}) for p in sorted(glob.glob(os.path.join(ROOT, 'data', 'bets', '20*.json')))]
    u = usage(sheets)
    out += ['', f"朝の予想で根拠に使った頭数：{TAG} {u[TAG]}頭・【ラップ】 {u['【ラップ】']}頭・{LOSS_TAG} {u[LOSS_TAG]}頭"
                f"（note だけに書いたレースは {u[TAG + 'note']}・{u['【ラップ】note']}・{u[LOSS_TAG + 'note']}）", '']
    return out


# ----------------------------------------------------------------------
# 地方のダート交流重賞の結果（Actions だけ。keiba.go.jp はセッションから届かない）
# ----------------------------------------------------------------------
JPN = re.compile(r'(Jpn|ＪＰＮ|JPN)\s*(III|II|I|Ｉ{1,3}|[ⅠⅡⅢ])'
                 r'|(?<![A-Za-zＡ-Ｚａ-ｚ])(?:G|Ｇ)\s*(III|II|I|Ｉ{1,3}|[ⅠⅡⅢ])(?![A-Za-zＡ-Ｚａ-ｚ])')


ZEN = str.maketrans('０１２３４５６７８９', '0123456789')


def nar_grade(name):
    m = JPN.search(str(name or ''))
    if not m:
        return None
    roman = (m.group(2) or m.group(3)).translate(str.maketrans({'Ｉ': 'I', 'Ⅰ': 'I', 'Ⅱ': 'II', 'Ⅲ': 'III'}))
    return ('Jpn' if m.group(1) else 'G') + str(len(roman))


def nar_name(name):
    """'第２８回 ジャパンダートクラシックJpnＩ３歳選定馬重賞' → 'ジャパンダートクラシック'。"""
    text = re.sub(r'^第[０-９0-9]+回\s*', '', str(name or '')).strip()
    m = JPN.search(text)
    return re.sub(r'[（〔［(].*$', '', text[:m.start()] if m else text).strip() or text


def nar_races_from(data):
    """月次CSV → 中央と同じ形のレース。ダートだけ。"""
    import nar
    import nar_csv
    horses = collections.defaultdict(list)
    for row in data['horselist']:
        horses[nar_csv.rkey(row)].append(row)
    out = []
    for r in data['racelist']:
        if r.get('競馬場') in nar_csv.EXCLUDED_VENUES or '芝' in (r.get('芝ダート区分') or ''):
            continue
        fin = sorted((h for h in horses.get(nar_csv.rkey(r), []) if (h.get('着順') or '').isdigit()),
                     key=lambda h: int(h['着順']))
        corners = {}
        for i in range(1, 9):
            text, label = r.get(f'コーナー通過順{i}'), nar._int((r.get(f'コーナー名称{i}') or '').translate(ZEN)[:1])
            if text:                          # 6回回るレースは、同じ角の後の周で上書きする（最後の4角が残る）
                corners[str(label or i)] = text
        if not fin or not corners:
            continue
        order = [nar_csv.parse_corner(r[f'コーナー通過順{i}']) for i in range(1, 9) if r.get(f'コーナー通過順{i}')]
        n = len(fin)
        laps = [v for v in (_num(r.get(f'ハロンタイム{i}')) for i in range(1, 16)) if v]
        race = {
            'race_id': nar.race_id(r['競馬場'], r['競走年月日'], r['レース番号']), '競馬場': r['競馬場'],
            '日付': r['競走年月日'], 'R': int(r['レース番号']), 'レース名': (r['レース名'] or '').strip(), '馬場': 'ダ',
            '距離': nar._int(r['距離']), '馬場状態': (r.get('馬場') or '').strip() or None, '頭数': n,
            '上がり3F': _num(r.get('上がり3F')), 'ラップ': laps,
            'コーナー': corners, 'horses': [],
        }
        for h in fin:
            u = int(h['馬番'])
            pos = [o.index(u) + 1 for o in order if u in o]
            t = nar_csv.to_sec(h.get('タイム') or '')
            race['horses'].append({
                '着順': int(h['着順']), '馬番': u, '馬名': (h.get('馬名') or '').strip(),
                '騎手': (h.get('騎手名') or '').strip(), 'タイム': f'{int(t // 60)}:{t % 60:04.1f}' if t else '',
                '通過': '-'.join(map(str, pos)), '_leg': jra_bias.leg_style(pos[-1] if pos else None, n),
                '上り': (h.get('上がり3F') or '').strip(), '人気': (h.get('人気') or '').strip(),
                '馬体重': '{}({})'.format((h.get('馬体重') or '').strip(), (h.get('馬体重増減') or '').strip())})
        race['勝ちタイム'] = jra_bias.to_sec(race['horses'][0]['タイム'])
        out.append(race)
    return out


def nar_facts(months, fetch=None):
    """指定の月のダート交流重賞を data/kaiko/nar/ に保存する。保存した race_id を返す。"""
    import nar
    fetch = fetch or (lambda month: nar.race_data(nar.MONTHLY, month))
    pool = []
    for month in months:
        pool += nar_races_from(fetch(month))
    add_residuals(pool)
    os.makedirs(NAR_DIR, exist_ok=True)
    saved = []
    for race in pool:
        grade = nar_grade(race['レース名'])
        if not grade:
            continue
        out = {k: v for k, v in race.items()}
        out.update({'格': grade, '_pace': pace_of(race, pool), '_bias': day_bias(race, pool)})
        out['horses'] = [{k: v for k, v in h.items() if k in ('_leg',) or not k.startswith('_')} for h in race['horses']]
        with open(os.path.join(NAR_DIR, f"{race['race_id']}.json"), 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
            f.write('\n')
        saved.append(race['race_id'])
    return saved


# ----------------------------------------------------------------------
def save(rec, kaiko_dir=None):
    path = os.path.join(kaiko_dir or KAIKO_DIR, f"{rec['race_id']}.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
        f.write('\n')
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description='重賞の回顧を馬ごとに貯める')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('todo')
    p.add_argument('--since', default=SINCE)
    p = sub.add_parser('draft')
    p.add_argument('race_ids', nargs='+')
    p = sub.add_parser('fill')
    p.add_argument('files', nargs='+')
    p = sub.add_parser('check')
    p.add_argument('race_ids', nargs='*')
    p = sub.add_parser('show')
    p.add_argument('day')
    p.add_argument('--venue')
    p.add_argument('--org', default='jra', choices=['jra', 'nar'])
    p.add_argument('--going', action='append', default=[], help='芝=稍重 のように、今の馬場で照合し直す')
    p = sub.add_parser('horse')
    p.add_argument('name')
    sub.add_parser('stats')
    sub.add_parser('followup')
    p = sub.add_parser('nar-facts')
    p.add_argument('months', nargs='*')
    a = ap.parse_args(argv)

    if a.cmd == 'todo':
        left = todo(_digits(a.since))
        for d, i, org, n, g in left:
            print(f'{d} {i} {org} {g} {n}')
        print(f'回顧がまだの重賞：{len(left)}レース')
    elif a.cmd == 'draft':
        for rid in a.race_ids:
            rec, race, card, sheet = build_draft(rid)
            print(brief(rec, race, card, sheet) + '\n')
    elif a.cmd == 'fill':
        bad = 0
        for path in a.files:
            for body in (lambda x: x if isinstance(x, list) else [x])(_load(path) or sys.exit(f'{path} が読めない')):
                rec = fill(str(body['race_id']), body)
                problems = check_record(rec)
                bad += len(problems)
                print(f"{rec['race_id']} {rec['name']} {len(rec['horses'])}頭 "
                      + ('保存' if not problems else '直すまで保存しない'))
                for text in problems:
                    print('  ⚠ ' + text)
                if not problems:
                    save(rec)
        return 1 if bad else 0
    elif a.cmd == 'check':
        recs = [r for r in load_records() if not a.race_ids or r['race_id'] in a.race_ids]
        bad = 0
        for r in recs:
            for text in check_record(r):
                bad += 1
                print(f"⚠ {r['race_id']} {r['name']} {text}")
        print(f'{len(recs)}レースを点検、問題 {bad}件')
        return 1 if bad else 0
    elif a.cmd == 'show':
        iso = f'{_digits(a.day)[:4]}-{_digits(a.day)[4:6]}-{_digits(a.day)[6:]}'
        card = _load(os.path.join(ROOT, 'data', 'cards', *(['nar'] if a.org == 'nar' else []), f'{iso}.json'))
        if not card:
            print('カードが無い', file=sys.stderr)
            return 1
        going = dict(x.split('=') for x in a.going)
        records = load_records()
        for r in card['races']:
            if a.venue and r.get('venue') != a.venue:
                continue
            attach(r, a.day, records, going.get(_surface(r.get('surface'))))
            lines = sheet_lines(r)
            if lines:
                print(f"【重賞の回顧】{r['venue']}{r['race_no']}R {r['name']}")
                print('\n'.join(lines) + '\n')
    elif a.cmd == 'horse':
        for rec, h in notes_for(a.name, '99999999', load_records()):
            print('\n'.join(view_lines([note_view(rec, h, {})])))
    elif a.cmd == 'stats':
        print('\n'.join(stats_lines(load_records())))
    elif a.cmd == 'followup':
        print('\n'.join(followup_lines(load_records(), _jra_races())))
    elif a.cmd == 'nar-facts':
        today = datetime.now(JST).date()
        months = [datetime.strptime(m, '%Y-%m').date() for m in a.months]
        if not months:            # 今月と前月（前月は平均を出すのにも使う）
            first = today.replace(day=1)
            months = [(first - timedelta(days=1)).replace(day=1), first]
        print('保存：', nar_facts(months))
    return 0


if __name__ == '__main__':
    sys.exit(main())
