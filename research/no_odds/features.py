"""公開データ（CSV）から、レース前に分かる材料だけを作る（決めごと.md の 4）。

日付の順に読み、「その日より前の結果」だけで材料を作ってから、その日の結果を過去に足す。
タイム指数の基準も、月の初めに、それより前の3年分の結果だけで作り直す。
"""
import math
import os
from collections import defaultdict

import numpy as np
import pandas as pd

GOING = ('良', '稍重', '重', '不良')
PAST_ODDS = ('o_last', 'o_mean', 'o_best', 'o_beat')
BODY = ('bw', 'bwd')
NAN = float('nan')
WANT = {'レースID': 'rid', 'レース日付': 'date', '競馬場名': 'venue', '競争条件': 'cond', 'リステッド・重賞競走': 'grade',
        '障害区分': 'jump', '芝・ダート区分': 'surface', '右左回り・直線区分': 'turn', '内・外・襷区分': 'inout',
        '距離(m)': 'distance', '馬場状態1': 'going', '着順': 'fin', '着順注記': 'note', '枠番': 'waku', '馬番': 'num',
        '馬名': 'name', '性別': 'sex', '馬齢': 'age', '斤量': 'kg', '騎手': 'jockey', 'タイム': 'time',
        '1コーナー': 'c1', '2コーナー': 'c2', '3コーナー': 'c3', '4コーナー': 'c4', '上り': 'f3', '単勝': 'odds',
        '人気': 'pop', '馬体重': 'bw', '場体重増減': 'bwd', '調教師': 'trainer', '賞金(万円)': 'prize'}
NUMS = ('distance', 'fin', 'waku', 'num', 'age', 'kg', 'c1', 'c2', 'c3', 'c4', 'f3', 'odds', 'pop', 'bw', 'bwd', 'prize')


def grade_of(cond, grade):
    """クラスを、時代で変わる呼び名によらない形にする。"""
    if grade in ('G1', 'G2', 'G3', 'L'):
        return grade
    for k in ('新馬', '未出走', '未勝利'):
        if k in cond:
            return k
    if '勝クラス' in cond:
        return cond[cond.index('勝クラス') - 1] + '勝'
    if '万下' in cond:
        v = int(''.join(c for c in cond.split('歳')[-1] if c.isdigit()))
        return '1勝' if v <= 500 else '2勝' if v <= 1000 else '3勝'
    return 'OP'


def read(folder, since='1986-01-01', until='2021-12-31'):
    """使う列だけを読み、日付・レース・馬番の順に並べる。取消・除外は最初からいないものとする。"""
    path = os.path.join(folder, '19860105-20210731_race_result.csv')
    df = pd.read_csv(path, encoding='utf-8-sig', dtype=str, usecols=list(WANT)).rename(columns=WANT)
    df = df[(df.date >= since) & (df.date <= until)]
    df = df[~df.note.isin(['取', '除'])].copy()
    for k in NUMS:
        df[k] = pd.to_numeric(df[k], errors='coerce')
    t = df.time.str.split(':', n=1, expand=True)
    df['time'] = pd.to_numeric(t[0], errors='coerce') * 60 + pd.to_numeric(t[1], errors='coerce')
    old = df.date < '2001-01-01'                           # 2000年までは数え年
    df['age'] = df.age - old
    df['two'] = df.cond.str.contains('3歳(?!以上)', regex=True).where(old, df.cond.str.contains('2歳'))
    kind = {k: grade_of(*k) for k in set(zip(df.cond, df.grade.fillna('')))}
    df['cls'] = [kind[k] for k in zip(df.cond, df.grade.fillna(''))]
    df['jump'] = df.jump.notna()
    df['course'] = df.turn.fillna('') + df.inout.fillna('')
    df['hid'] = df.name + '/' + (df.date.str[:4].astype(int) - df.age).astype('Int64').astype(str)
    df['day'] = (pd.to_datetime(df.date) - pd.Timestamp('1970-01-01')).dt.days
    df = df.drop(columns=['note', 'turn', 'inout', 'cond', 'grade', 'waku', 'name'])
    return df.sort_values(['day', 'rid', 'num'], kind='stable').reset_index(drop=True)


class Horse:
    __slots__ = ('id', 'num', 'fin', 'kg', 'sex', 'age', 'jid', 'tid', 'time', 'f3', 'bw', 'bwd', 'pop', 'odds',
                 'pos', 'gap', 'f3z', 'early', 'late', 'idx')


class Run:
    __slots__ = ('day', 'fin', 'pos', 'gap', 'f3z', 'early', 'late', 'idx', 'surface', 'distance', 'venue', 'going',
                 'prize', 'kg', 'jid', 'odds', 'pop_pos')


class Race:
    __slots__ = ('rid', 'day', 'date', 'venue', 'surface', 'distance', 'course', 'going', 'cls', 'two', 'prize', 'n', 'h')


def none(x):
    return None if x != x else x


def races(df):
    """平地のレースを日付の順に返す。"""
    year = df.date.str[:4]
    for _, part in df.groupby(year, sort=True):
        col = {k: part[k].tolist() for k in part.columns}
        rid = col['rid']
        i, size = 0, len(rid)
        while i < size:
            j = i
            while j < size and rid[j] == rid[i]:
                j += 1
            if not col['jump'][i] and j - i >= 2 and col['surface'][i] in ('芝', 'ダート'):
                yield one(col, i, j)
            i = j


def one(col, i, j):
    r = Race()
    r.rid, r.day, r.date, r.venue = col['rid'][i], col['day'][i], col['date'][i], col['venue'][i]
    r.surface, r.distance, r.course = col['surface'][i], col['distance'][i], col['course'][i]
    r.going, r.cls, r.two, r.n = col['going'][i], col['cls'][i], bool(col['two'][i]), j - i
    r.h, best, f3, prize = [], None, [], 0.0
    for k in range(i, j):
        h = Horse()
        h.id, h.num, h.sex, h.jid, h.tid = col['hid'][k], int(col['num'][k]), col['sex'][k], col['jockey'][k], col['trainer'][k]
        h.fin = none(col['fin'][k])
        h.kg, h.age, h.time, h.f3 = none(col['kg'][k]), none(col['age'][k]), none(col['time'][k]), none(col['f3'][k])
        h.bw, h.bwd, h.pop, h.odds = none(col['bw'][k]), none(col['bwd'][k]), none(col['pop'][k]), none(col['odds'][k])
        if h.odds is not None and h.odds < 1:
            h.odds = None
        pas = [col[c][k] for c in ('c1', 'c2', 'c3', 'c4') if col[c][k] == col[c][k]]
        h.early, h.late = ((pas[0] - 1) / (r.n - 1), (pas[-1] - 1) / (r.n - 1)) if pas else (None, None)
        h.pos = ((h.fin or r.n) - 1) / (r.n - 1)
        h.idx = None
        if h.time and h.fin:
            best = h.time if best is None else min(best, h.time)
            if h.f3:
                f3.append(h.f3)
        if h.fin == 1 and col['prize'][k] == col['prize'][k]:
            prize = max(prize, col['prize'][k])
        r.h.append(h)
    mean = sum(f3) / len(f3) if f3 else None
    sd = (math.sqrt(sum((x - mean) ** 2 for x in f3) / len(f3)) or 1.0) if f3 else 1.0
    for h in r.h:
        h.gap = min(h.time - best, 5.0) if h.time and best else None
        h.f3z = (mean - h.f3) / sd if h.f3 and mean else None
    r.prize = prize
    return r


class Speed:
    """タイム指数。基準（場×芝ダ×距離×回り）・馬場差（日×場×芝ダ）・クラス差を交互に当てはめる。"""
    WINDOW = 1096                                         # 直前3年だけ（コースの改修・時計の時代差を持ち越さない）

    def __init__(self):
        self.obs, self.C, self.K = [], {}, {}

    @staticmethod
    def cls(r):
        return ('2歳' if r.two else '3歳') + r.cls if r.cls in ('新馬', '未勝利', '未出走') else r.cls

    @staticmethod
    def course(r):
        return (r.venue, r.surface, r.distance, r.course)

    def add_day(self, day):
        """その日の馬場差を今の基準から出し、各走に指数を付け、その日の結果を基準の材料に足す。"""
        group = defaultdict(list)
        for r in day:
            top = sorted((h.fin, h.time) for h in r.h if h.time and h.fin)[:3]
            if len(top) < 3:
                continue
            y = sum(math.log(t) for _, t in top) / 3
            key = (r.day, r.venue, r.surface)
            self.obs.append((r.day, self.course(r), key, self.cls(r), y))
            c = self.C.get(self.course(r))
            if c is not None:
                group[key].append(y - c - self.K.get(self.cls(r), 0.0))
        for r in day:
            c = self.C.get(self.course(r))
            g = group.get((r.day, r.venue, r.surface))
            if c is None or not g:
                continue
            v = sum(g) / (len(g) + 1.0)                    # 少ない日は0へ寄せる
            for h in r.h:
                if h.time:
                    h.idx = max(80 + 1000 * (c + v - math.log(h.time)) + 2 * ((h.kg or 56) - 56), 20.0)

    def refit(self, day, rounds=25):
        self.obs = [x for x in self.obs if x[0] >= day - self.WINDOW]
        if not self.obs:
            return
        y = np.array([x[4] for x in self.obs])
        keys, code, size = [], [], []
        for i in (1, 2, 3):
            table = {}
            code.append(np.array([table.setdefault(x[i], len(table)) for x in self.obs]))
            keys.append(list(table))
            size.append(np.bincount(code[-1]))
        eff = [np.zeros(len(k)) for k in keys]
        for _ in range(rounds):
            for i in range(3):
                rest = y - sum(eff[k][code[k]] for k in range(3) if k != i)
                eff[i] = np.bincount(code[i], rest) / size[i]
            ref = eff[2][keys[2].index('1勝')] if '1勝' in keys[2] else 0.0
            shift = eff[1].mean()
            eff[2] -= ref
            eff[1] -= shift
            eff[0] += ref + shift
        self.C = {k: float(v) for k, v, n in zip(keys[0], eff[0], size[0]) if n >= 3}
        self.K = {k: float(v) for k, v in zip(keys[2], eff[2])}


class Rate:
    """過去の成績の平均。少ない数は0（平均）へ寄せ、古い成績は軽くする。"""

    def __init__(self, prior, half):
        self.t, self.prior, self.half = {}, prior, half

    def get(self, key):
        s = self.t.get(key)
        return s[0] / (s[1] + self.prior) if s else 0.0

    def add(self, key, v, day):
        s = self.t.get(key)
        if s is None:
            self.t[key] = [v, 1.0, day]
            return
        if day != s[2]:
            w = 0.5 ** ((day - s[2]) / self.half)
            s[0], s[1], s[2] = s[0] * w, s[1] * w, day
        s[0] += v
        s[1] += 1


def mean(xs):
    return sum(xs) / len(xs) if xs else NAN


class Builder:
    def __init__(self):
        self.runs = defaultdict(list)                      # 馬 → 過去の走り（古い順）
        self.elo = {}
        self.jw, self.jp, self.tw, self.tp = (Rate(100, 730) for _ in range(4))
        self.jt, self.gate = Rate(40, 730), Rate(60, 1095)
        self.speed, self.month = Speed(), None

    def features(self, r):
        early = {h.id: mean([x.early for x in self.runs[h.id][-3:] if x.early is not None]) for h in r.h}
        fronts = sum(1 for v in early.values() if v <= 0.15)
        return [self.horse(r, h, self.runs[h.id], early[h.id], fronts) for h in r.h]

    def horse(self, r, h, p, early3, fronts):
        last = p[-1] if p else None
        five, three = p[-5:], p[-3:]
        same = [x for x in p if x.surface == r.surface]
        near = [x for x in same if abs(x.distance - r.distance) <= 200]
        idx = [x.idx for x in same if x.idx is not None]
        nidx = [x.idx for x in near if x.idx is not None]
        gap5 = [x.gap for x in five if x.gap is not None]
        past = [-math.log(x.odds) for x in five if x.odds]
        jw = self.jw.get(h.jid)
        f = {
            'runs': min(len(p), 20), 'no_runs': float(not p), 'same_runs': min(len(same), 20),
            'last_pos': last.pos if last else NAN, 'pos3': mean([x.pos for x in three]), 'pos5': mean([x.pos for x in five]),
            'best5': min([x.pos for x in five], default=NAN), 'last_gap': last.gap if last and last.gap is not None else NAN,
            'gap3': mean([x.gap for x in three if x.gap is not None]), 'min_gap5': min(gap5, default=NAN),
            'win5': mean([float(x.fin == 1) for x in five]), 'top3_5': mean([float((x.fin or 99) <= 3) for x in five]),
            'same_pos': mean([x.pos for x in same[-5:]]), 'near_pos': mean([x.pos for x in near[-5:]]),
            'here_pos': mean([x.pos for x in same if x.venue == r.venue][-5:]),
            'idx_last': idx[-1] if idx else NAN, 'idx_max3': max(idx[-3:], default=NAN), 'idx_mean3': mean(idx[-3:]),
            'idx_max': max(idx, default=NAN), 'idx_near': max(nidx[-3:], default=NAN),
            'f3_last': last.f3z if last and last.f3z is not None else NAN,
            'f3_3': mean([x.f3z for x in three if x.f3z is not None]),
            'early3': early3, 'late3': mean([x.late for x in three if x.late is not None]), 'fronts': fronts,
            'gain3': mean([x.early - x.pos for x in three if x.early is not None]),
            'dist_chg': (r.distance - last.distance) / 100 if last else NAN,
            'surf_chg': float(last.surface != r.surface) if last else NAN,
            'interval': min(r.day - last.day, 400) if last else NAN, 'since_rest': self.since_rest(p, r.day),
            'sex_f': float(h.sex == '牝'), 'sex_g': float(h.sex == 'セ'), 'age': h.age or NAN,
            'kg': h.kg or NAN, 'kg_chg': h.kg - last.kg if last and last.kg and h.kg else NAN,
            'num': h.num, 'num_rel': (h.num - 1) / max(r.n - 1, 1), 'n': r.n,
            'gate_bias': self.gate.get((Speed.course(r), self.zone(h, r))),
            'cls_chg': math.log((r.prize + 100) / (last.prize + 100)) if last else NAN,
            'best_cls': math.log((max([x.prize for x in p if (x.fin or 99) <= 3], default=0) + 100) / (r.prize + 100)),
            'elo': self.elo.get(h.id, 1500.0), 'elo_known': min(len(p), 5),
            'jw': jw, 'jp': self.jp.get(h.jid), 'tw': self.tw.get(h.tid), 'tp': self.tp.get(h.tid),
            'jt': self.jt.get((h.jid, h.tid)), 'j_same': float(last.jid == h.jid) if last else NAN,
            'j_up': jw - self.jw.get(last.jid) if last else NAN,
            'bw': h.bw or NAN, 'bwd': h.bwd if h.bwd is not None else NAN,
            'dist': r.distance, 'turf': float(r.surface == '芝'), 'month': int(r.date[5:7]), 'two': float(r.two),
            'prize': math.log(r.prize + 100),
            'o_last': -math.log(last.odds) if last and last.odds else NAN, 'o_mean': mean(past),
            'o_best': max(past, default=NAN), 'o_beat': mean([x.pop_pos - x.pos for x in five if x.pop_pos is not None]),
        }
        for k in GOING:                                    # 馬場の重さは分けたまま
            on = r.going == k
            xs = [x.pos for x in same if x.going == k] if on else []
            f['g_pos_' + k], f['g_n_' + k] = mean(xs), min(len(xs), 10)
        f['going_lv'] = GOING.index(r.going) if r.going in GOING else NAN
        return f

    @staticmethod
    def zone(h, r):
        return int(3 * (h.num - 1) / max(r.n, 1))

    @staticmethod
    def since_rest(p, day):
        c, prev = 0, day
        for x in reversed(p):
            if c >= 8 or prev - x.day > 90:
                break
            c, prev = c + 1, x.day
        return c

    def add_day(self, day):
        self.speed.add_day(day)
        for r in day:
            n = r.n
            before = [10 ** (self.elo.get(h.id, 1500.0) / 400) for h in r.h]
            for h, me in zip(r.h, before):
                w, t3 = float(h.fin == 1) - 1 / n, float((h.fin or 99) <= 3) - min(3 / n, 1)
                self.jw.add(h.jid, w, r.day)
                self.jp.add(h.jid, t3, r.day)
                self.tw.add(h.tid, w, r.day)
                self.tp.add(h.tid, t3, r.day)
                self.jt.add((h.jid, h.tid), t3, r.day)
                self.gate.add((Speed.course(r), self.zone(h, r)), 0.5 - h.pos, r.day)
                a = h.fin or 99
                gain = 0.0                                 # 自分どうしは 0.5−0.5＝0
                for other, him in zip(r.h, before):
                    b = other.fin or 99
                    gain += (1.0 if a < b else 0.5 if a == b else 0.0) - me / (me + him)
                self.elo[h.id] = self.elo.get(h.id, 1500.0) + 32 * gain / max(n - 1, 1) * (1.5 if len(self.runs[h.id]) < 3 else 1.0)
            for h in r.h:
                x = Run()
                x.day, x.fin, x.pos, x.gap, x.f3z, x.early, x.late, x.idx = r.day, h.fin, h.pos, h.gap, h.f3z, h.early, h.late, h.idx
                x.surface, x.distance, x.venue, x.going, x.prize = r.surface, r.distance, r.venue, r.going, r.prize
                x.kg, x.jid, x.odds, x.pop_pos = h.kg, h.jid, h.odds, (h.pop - 1) / (n - 1) if h.pop else None
                self.runs[h.id].append(x)


def target(r):
    """予想の対象か（決めごとの2）。"""
    return (r.n >= 5 and r.cls not in ('新馬', '未出走') and sum(h.fin == 1 for h in r.h) == 1
            and all(h.odds for h in r.h))


def build(df, start='1995-01-01'):
    """材料の表。start より前は過去走の蓄えにだけ使う。"""
    from array import array
    b, X, names = Builder(), array('f'), None
    race, horse = defaultdict(list), defaultdict(list)

    def flush(day):
        nonlocal names
        month = day[0].date[:7]
        if month != b.month:
            b.month = month
            b.speed.refit(day[0].day)
        if day[0].date >= start:
            for r in day:
                if not target(r):
                    continue
                fs = b.features(r)
                names = names or list(fs[0])
                for f in fs:
                    X.extend([f[k] for k in names])
                for k in ('rid', 'day', 'date', 'surface', 'going', 'cls', 'n'):
                    race[k].append(getattr(r, k))
                for h in r.h:
                    horse['win'].append(h.fin == 1)
                    horse['odds'].append(h.odds)
                    horse['pop'].append(h.pop or NAN)
                    horse['num'].append(h.num)
        b.add_day(day)
    day = []
    for r in races(df):
        if day and r.day != day[0].day:
            flush(day)
            day = []
        day.append(r)
    if day:
        flush(day)
    out = {k: np.array(v) for k, v in {**race, **horse}.items()}
    out['names'] = names
    out['X'] = np.frombuffer(X, dtype=np.float32).reshape(-1, len(names))
    return out
