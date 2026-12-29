#!/usr/bin/env python3
"""オッズなしの勝率 f を作り、確定単勝への上積みを測る（決めごと.md）。

    python3 model.py check <csvの場所>          # データの点検（オッズと払戻の一致、年ごとの抜け）
    python3 model.py leak <csvの場所>           # 未来の情報が材料に混ざっていないか（〜2014年だけ使う）
    python3 model.py shuffle <csvの場所>        # 着順をレース内でかき混ぜて通す（〜2014年だけ）
    python3 model.py dev <csvの場所>            # 2010〜2014年で式の形・b・α を決める（〜2014年だけ読む）
    python3 model.py look <csvの場所>           # 上積みの出どころを疑う（2013〜2014年だけ）
    python3 model.py final-shuffle <csvの場所>  # 採点の道具の動作確認（着順をかき混ぜる）
    python3 model.py final <csvの場所>          # 2018-01〜2021-07 を1回だけ採点する

ログは公開される。馬ごと・レースごとの行は出さず、集計だけを出す。
"""
import json
import os
import sys
import time
from datetime import date

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import features as F  # noqa: E402

START = time.time()
Z = 2.24
CROSS = ('idx_max3', 'elo', 'pos3', 'f3_3', 'early3', 'num_rel', 'kg', 'age')   # 芝・ダで効き方が違いうる材料
RACE_ONLY = ('n', 'dist', 'turf', 'month', 'two', 'prize', 'going_lv', 'fronts')
# 名前: (種類, 寄せの強さ) または (種類, 本数, 葉, 学習率, 葉の最小数)。後ろの2つは結果を見る前に足した（決めごと.md 末尾）
SPECS = {'ロジット30': ('linear', 30), 'ロジット100': ('linear', 100), 'ロジット300': ('linear', 300),
         '木150': ('tree', 150, 15, 0.04, 150), '木300': ('tree', 300, 15, 0.04, 150),
         '大きい木400': ('tree', 400, 63, 0.05, 500), '大きい木800': ('tree', 800, 63, 0.05, 500)}


def say(*a):
    print(f'[{(time.time() - START) / 60:5.1f}分]', *a, flush=True)


def ordinal(s):
    return (date.fromisoformat(s) - date(1970, 1, 1)).days


def year(y):
    return ordinal(f'{y}-01-01')


class Table:
    """全レースを1枚の表にする。g[k]:g[k+1] が k 番目のレース。"""

    def __init__(self, t, version='A', body=True, shuffle=None):
        pick = [i for i, k in enumerate(t['names'])
                if (version == 'B' or k not in F.PAST_ODDS) and (body or k not in F.BODY)]
        self.names = [t['names'][i] for i in pick]
        self.X = t['X'][:, pick]
        self.g = np.concatenate([[0], np.cumsum(t['n'])])
        self.idx = np.repeat(np.arange(len(t['n'])), t['n'])
        self.day, self.t = t['day'], t
        y = t['win'].astype(float)
        if shuffle is not None:
            key = np.random.default_rng(shuffle).random(len(y))
            y = y[np.lexsort((key, self.idx))]
        self.y = y
        inv = 1 / t['odds']
        self.odds = t['odds']
        self.logm = np.log(inv / np.add.reduceat(inv, self.g[:-1])[self.idx])

    def center(self, X):
        ok = np.isfinite(X)
        s = np.add.reduceat(np.where(ok, X, 0), self.g[:-1], axis=0, dtype=np.float64)
        c = np.add.reduceat(ok, self.g[:-1], axis=0, dtype=np.float64)
        return np.where(ok, X - (s / np.maximum(c, 1))[self.idx], 0).astype(np.float32)

    def logp(self, score):
        top = np.maximum.reduceat(score, self.g[:-1])[self.idx]
        z = np.exp(score - top)
        return score - top - np.log(np.add.reduceat(z, self.g[:-1]))[self.idx]

    def ll(self, logp):
        """レースごとの、勝ち馬に付けた確率の対数。"""
        return np.add.reduceat(logp * self.y, self.g[:-1])

    def linear(self):
        if not hasattr(self, '_lin'):
            n, cols = self.names, []
            turf = self.X[:, n.index('turf')] > 0
            for i, k in enumerate(n):
                if k in RACE_ONLY:
                    continue
                cols.append(self.X[:, i])
                if k in CROSS:
                    cols.append(np.where(turf, self.X[:, i], np.nan))
            cols += [self.X[:, n.index(k)] ** 2 for k in ('interval', 'age', 'num_rel', 'bwd') if k in n]
            self._lin = np.column_stack([self.center(c[:, None]) for c in cols])
        return self._lin

    def tree(self):
        if not hasattr(self, '_tree'):
            keep = [i for i, k in enumerate(self.names) if k not in RACE_ONLY]
            self._tree = np.column_stack([self.X, self.center(self.X[:, keep])])
        return self._tree


def groups(T, use):
    size = np.diff(T.g)[use]
    start = np.concatenate([[0], np.cumsum(size)])[:-1]
    return start, np.repeat(np.arange(len(size)), size)


def softmax(s, start, ix):
    p = np.exp(s - np.maximum.reduceat(s, start)[ix])
    return p / np.add.reduceat(p, start)[ix]


def clogit(T, X, use, ridge, rounds=15):
    """レースの中で1頭が勝つロジット。use は使うレースの印。"""
    m = use[T.idx]
    Xu, yu = X[m], T.y[m]
    start, ix = groups(T, use)
    b = np.zeros(X.shape[1])
    pen = np.full(X.shape[1], float(ridge))
    for _ in range(rounds):
        p = softmax(Xu @ b, start, ix)
        XP = Xu * p[:, None].astype(X.dtype)
        avg = np.add.reduceat(XP, start, axis=0, dtype=np.float64)
        H = (XP.T @ Xu).astype(np.float64) - avg.T @ avg + np.diag(pen + 1e-9)
        d = np.linalg.solve(H, Xu.T.astype(np.float64) @ (yu - p) - pen * b)
        b += d
        if np.abs(d).max() < 1e-6:
            break
    return b, np.sqrt(np.diag(np.linalg.inv(H)))


def fit(T, names, use, test):
    """names の式をそれぞれ学習し、test のレースの点数を返す。"""
    import lightgbm as lgb
    out, m, want = {}, use[T.idx], test[T.idx]
    lin = [k for k in names if SPECS[k][0] == 'linear']
    if lin:
        X = T.linear()
        sd = X[m].std(0, dtype=np.float64)
        scale = np.where(sd > 1e-6, sd, 1).astype(np.float32)
        Z_ = np.clip(X / scale, -6, 6)
        for k in lin:
            b, _ = clogit(T, Z_, use, SPECS[k][1])
            out[k] = Z_[want] @ b
        del Z_
    shapes = {}
    for k in names:
        if SPECS[k][0] == 'tree':
            shapes.setdefault(SPECS[k][2:], []).append(k)
    if shapes:
        X = T.tree()
        Xm, y, Xt = X[m], T.y[m], X[want]
        start, ix = groups(T, use)

        def objective(s, _):
            p = softmax(s, start, ix)
            return p - y, np.maximum(p * (1 - p), 1e-4) * 2
        for (leaves, lr, least), ks in shapes.items():
            par = dict(objective=objective, num_leaves=leaves, learning_rate=lr, min_data_in_leaf=least,
                       feature_fraction=0.4, bagging_fraction=0.8, bagging_freq=1, lambda_l2=20, verbosity=-1, seed=1,
                       num_threads=os.cpu_count(), max_bin=127)
            most = max(SPECS[k][1] for k in ks)
            bst = lgb.train(par, lgb.Dataset(Xm, label=y, free_raw_data=True), num_boost_round=most)
            for k in ks:
                out[k] = bst.predict(Xt, num_iteration=SPECS[k][1])
    return out


def walk(T, years, names, back=None):
    """1年ごとに、それより前だけで学習して当てる。back は学習に使う年数の上限。"""
    out = {k: np.full(len(T.y), np.nan) for k in names}
    for y in years:
        a = year(y)
        test = (T.day >= a) & (T.day < year(y + 1))
        use = (T.day < a) & (T.day >= (year(y - back) if back else 0))
        for k, s in fit(T, names, use, test).items():
            out[k][test[T.idx]] = s
        say(f'{y}年を当てた（学習 {int(use.sum())}レース）')
    return {k: T.logp(np.where(np.isfinite(v), v, 0)) for k, v in out.items()}


def average(T, fs):
    return T.logp(np.mean(fs, axis=0))


def mix(T, f, use):
    """勝率 ∝ m^b × f^α。戻り値 (b, α, αの誤差, 市場だけの b)。"""
    X = np.column_stack([T.logm, f])
    (b, a), (_, sa) = clogit(T, X, use, 0)
    (b0,), _ = clogit(T, X[:, :1], use, 0)
    return float(b), float(a), float(sa), float(b0)


def boot(diff, days, n=4000, seed=1):
    """開催日ごとにまとめて引き直した、平均の誤差。"""
    u, ix = np.unique(days, return_inverse=True)
    s, c = np.bincount(ix, diff), np.bincount(ix)
    rng = np.random.default_rng(seed)
    means = []
    for _ in range(n // 200):
        pick = rng.integers(0, len(u), (200, len(u)))
        means.append(s[pick].sum(1) / c[pick].sum(1))
    se, avg = float(np.concatenate(means).std()), float(diff.mean())
    return {'平均': round(avg, 6), '誤差': round(se, 6), '下側': round(avg - Z * se, 6), 'レース': int(len(diff))}


def gain(T, f, s):
    """決めた b・α の混ぜた勝率と、市場だけの勝率の、対数尤度の差（レースごと）。"""
    p = T.logp(s['b'] * T.logm + s['alpha'] * f)
    return T.ll(p) - T.ll(T.logp(s['b0'] * T.logm)), np.exp(p)


def show(name, value):
    print(name, json.dumps(value, ensure_ascii=False), flush=True)


def check(folder):
    """データの点検。勝率の式とは関係しない。"""
    import pandas as pd
    df = F.read(folder)
    pay = pd.read_csv(os.path.join(folder, '19860105-20210731_odds.csv'), encoding='utf-8-sig', dtype=str,
                      usecols=['レースID', '単勝1_馬番', '単勝1_オッズ'])
    pay = {r: (float(n), float(o)) for r, n, o in pay.itertuples(index=False) if n == n and o == o}
    ratio = pd.Series({k: pay[k][1] for k in pay}).describe()
    print('払戻の列の値（オッズか円か）：', ratio.round(1).to_dict())
    unit = 100 if ratio['min'] >= 100 else 1
    pay = {k: (n, o / unit) for k, (n, o) in pay.items()}
    df['year'] = df.date.str[:4]
    df['inv'] = 1 / df.odds
    r = df[~df.jump].groupby('rid').agg(year=('year', 'first'), n=('num', 'size'), over=('inv', 'sum'), odds=('odds', 'count'),
                                        wins=('fin', lambda x: int((x == 1).sum())), cls=('cls', 'first'))
    r['full'] = (r.odds == r.n)
    win = df[(df.fin == 1) & ~df.jump].drop_duplicates('rid').set_index('rid')
    one = r.index[r.wins == 1]
    same = pd.Series({k: abs(win.odds[k] - pay[k][1]) < 0.051 and win.num[k] == pay[k][0] for k in one if k in pay})
    r['same'] = same
    ok = r[r.full & (r.wins == 1)]
    tab = ok.groupby('year').agg(races=('n', 'size'), heads=('n', 'mean'), over=('over', 'mean'), sd=('over', 'std'),
                                 lo=('over', 'min'), hi=('over', 'max'),
                                 pay=('same', lambda x: float(x.dropna().astype(float).mean())))
    tab['欠け'] = r.groupby('year').apply(lambda x: int((~x.full).sum()), include_groups=False)
    tab['同着など'] = r.groupby('year').apply(lambda x: int((x.wins != 1).sum()), include_groups=False)
    print(tab.round(4).to_string())
    print('逆数の合計が 1.15〜1.45 の外：', int(((ok.over < 1.15) | (ok.over > 1.45)).sum()), '/', len(ok))
    flat = df[~df.jump]
    print('馬の番号：', flat.hid.nunique(), '同じ馬が同じ日に2回：', int(flat.duplicated(['hid', 'day']).sum()),
          '同じ馬の性別が牡牝で割れる：', int((flat[flat.sex != 'セ'].groupby('hid').sex.nunique() > 1).sum()))
    span = flat.groupby('hid').day.agg(lambda x: np.diff(np.sort(x)).max() if len(x) > 1 else 0)
    print('2年を超えて間が空いた馬：', int((span > 730).sum()))
    print('クラス：', r.cls.value_counts().to_dict())
    print(pd.crosstab(r.year.astype(int) // 5 * 5, r.cls).to_string())
    two = flat[flat.two]
    print('2歳戦の年齢：', two.age.value_counts().to_dict(), ' それ以外の最小の年齢：', flat[~flat.two].age.min())


def leak(folder):
    """その日以降の結果をでたらめに書き換えても、その日の材料が変わらなければよい。"""
    rng = np.random.default_rng(3)
    df = F.read(folder, '2008-01-01', '2014-12-31')
    bad = 0
    for want in ('2010-03-01', '2012-06-01', '2014-10-01'):
        day = min(d for d in df.date.unique() if d >= want)
        part = df[df.date <= day].reset_index(drop=True)
        fake = part.copy()
        on = np.flatnonzero((fake.date == day).values)
        for k in ('fin', 'time', 'f3', 'c1', 'c2', 'c3', 'c4', 'pop', 'odds'):
            fake.loc[on, k] = fake.loc[on, k].values[rng.permutation(len(on))]
        # 対象のレースがそろうように、着順は1着が1頭・単勝は全頭ありに直す（賞金は番組で決まるので動かさない）
        prize = fake.loc[on].groupby('rid').prize.max()
        for rid, g in fake.loc[on].groupby('rid'):
            fake.loc[g.index, 'fin'] = rng.permutation(len(g)) + 1.0
            fake.loc[g.index, 'odds'] = 1 + rng.random(len(g)) * 90
            fake.loc[g.index, 'prize'] = np.where(fake.loc[g.index, 'fin'] == 1, prize[rid], 0)
        a, b = F.build(part, day), F.build(fake, day)
        rows = {(r, n): x for r, n, x in zip(np.repeat(b['rid'], b['n']), b['num'], b['X'])}
        pairs = [(x, rows[(r, n)]) for r, n, x in zip(np.repeat(a['rid'], a['n']), a['num'], a['X']) if (r, n) in rows]
        same = sum(np.array_equal(x, y, equal_nan=True) for x, y in pairs)
        say(day, len(pairs), '頭のうち材料が同じ', same)
        bad += len(pairs) - same + (len(pairs) < 100)
    sys.exit(1 if bad else 0)


def dev(t):
    years = range(2010, 2015)
    for v in ('A', 'B'):
        T = Table(t, v)
        use = T.day >= year(2010)
        fs = walk(T, years, list(SPECS))
        base = {k: float(T.ll(f)[use].mean()) for k, f in fs.items()}
        lin = max((k for k in fs if SPECS[k][0] == 'linear'), key=base.get)
        tree = max((k for k in fs if SPECS[k][0] == 'tree'), key=base.get)
        fs['平均'] = average(T, [fs[lin], fs[tree]])
        base['平均'] = float(T.ll(fs['平均'])[use].mean())
        best = max(base, key=base.get)
        f = fs[best]
        b, a, sa, b0 = mix(T, f, use)
        show('SPEC ' + v, {'spec': [lin, tree] if best == '平均' else [best], 'b': b, 'alpha': a, 'alpha_se': sa, 'b0': b0})
        show('参考 ' + v, {'fだけの良さ': base, '市場だけ': float(T.ll(T.logp(T.logm))[use].mean()),
                         '均等': float(-np.log(np.diff(T.g))[use].mean()), 'レース': int(use.sum())})
        for y in years:
            w = (T.day >= year(y)) & (T.day < year(y + 1))
            _, a, sa, _ = mix(T, f, w)
            show(f'参考 {v} {y}年', {'α': round(a, 4), '誤差': round(sa, 4), 'レース': int(w.sum())})
        del T


def look(t):
    """2013〜2014年だけで、上積みの出どころを疑う（式の選び直しには使わない）。材料の組を抜いて、どれか1つに頼っていないかを見る。"""
    cut = {'全部': (), '馬体重': F.BODY, '斤量': ('kg', 'kg_chg'), '性別・年齢': ('sex_f', 'sex_g', 'age'),
           '騎手・調教師': ('jw', 'jp', 'tw', 'tp', 'jt', 'j_same', 'j_up'),
           '指数': ('idx_last', 'idx_max3', 'idx_mean3', 'idx_max', 'idx_near'), 'Elo': ('elo', 'elo_known'),
           '賞金・クラス': ('prize', 'cls_chg', 'best_cls'), '馬番・頭数': ('num', 'num_rel', 'n', 'gate_bias')}
    for name, gone in cut.items():
        u = dict(t)
        keep = [i for i, k in enumerate(t['names']) if k not in gone or k == 'turf']
        u['names'], u['X'] = [t['names'][i] for i in keep], t['X'][:, keep]
        T = Table(u)
        use = T.day >= year(2013)
        f = walk(T, [2013, 2014], ['大きい木800'])['大きい木800']
        _, a, sa, _ = mix(T, f, use)
        show('抜いた材料：' + name, {'fだけ': round(float(T.ll(f)[use].mean()), 4), 'α': round(a, 3), '誤差': round(sa, 3)})
        if gone:
            continue
        s = {'b': 0.8155663, 'alpha': 0.2321144, 'b0': 1.0065318}
        m2 = T.logm - np.average(T.logm)
        X = np.column_stack([T.logm, m2 ** 2, m2 ** 3, f])                  # 市場の形（人気薄の過剰人気など）を先に直す
        b, se = clogit(T, X, use, 0)
        show(' 市場の形を直した上でのα', {'α': round(float(b[3]), 3), '誤差': round(float(se[3]), 3)})
        first = lambda s: float(np.mean([T.y[a:b][np.argmax(s[a:b])] for a, b, w in zip(T.g, T.g[1:], use) if w]))   # noqa: E731
        show(' 1番手の勝率', {'市場': round(first(T.logm), 4), 'f': round(first(f), 4)})
        d, p = gain(T, f, s)
        hot = np.exp(T.logm)
        for lo in (1.0, 1.1, 1.2):
            buy = use[T.idx] & (p * T.odds >= lo)
            got = (T.y * T.odds)[buy]
            show(f' 勝率×オッズ{lo}以上', {'点数': int(buy.sum()), '的中': int(T.y[buy].sum()), '市場の見込み': round(float(hot[buy].sum()), 1),
                                 '混ぜた勝率の見込み': round(float(p[buy].sum()), 1), '回収率': round(float(got.mean()), 3),
                                 '誤差': round(float(got.std() / len(got) ** 0.5), 3)})
        r = np.exp(f - T.logm)                                              # f が市場より高い馬は、実際に市場より勝つか
        for lo, hi in ((0, .25), (.25, .5), (.5, .8), (.8, 1.25), (1.25, 2), (2, 4), (4, 1e9)):
            w = use[T.idx] & (r >= lo) & (r < hi)
            show(f' f÷市場 {lo}〜{hi}', {'頭': int(w.sum()), '勝ち': int(T.y[w].sum()), '市場の見込み': round(float(hot[w].sum()), 1),
                                    'fの見込み': round(float(np.exp(f)[w].sum()), 1)})


def shuffled(t):
    T = Table(t, shuffle=7)
    names = ['ロジット100', '大きい木400']
    fs = walk(T, [2013, 2014], names)
    use = T.day >= year(2013)
    for k, f in {**fs, '平均': average(T, list(fs.values()))}.items():
        _, a, sa, _ = mix(T, f, use)
        show('かき混ぜ ' + k, {'α': a, '誤差': sa, 'f−均等': float((T.ll(f) + np.log(np.diff(T.g)))[use].mean())})


def final(t, shuffle=None):
    with open(os.path.join(HERE, 'spec.json'), encoding='utf-8') as fp:
        spec = json.load(fp)
    lo, hi = year(2018), ordinal('2021-08-01')
    years = range(2018, 2022)
    for name, v, body in (('A', 'A', True), ('A_馬体重なし', 'A', False), ('B', 'B', True)):
        T, s = Table(t, v, body, shuffle), spec[v]
        use = (T.day >= lo) & (T.day < hi)
        first = 2015 if name == 'A' else 2018              # A版だけ、間の年の α も見る（移り変わりの参考）
        f = average(T, list(walk(T, range(first, 2022), s['spec']).values()))
        d, p = gain(T, f, s)
        whole = boot(d[use], T.day[use])
        b, a, sa, b0 = mix(T, f, use)
        each = {y: boot(d[w], T.day[w]) for y in years for w in [use & (T.day >= year(y)) & (T.day < year(y + 1))]}
        good = [whole['下側'] > 0, a > 0 and a / sa >= Z, sum(e['平均'] > 0 for e in each.values()) >= 3]
        show(f'【{name}】', {'①差の下側>0': good[0], '②α': good[1], '③年': good[2], '合格': all(good)})
        show(' 決めておいた値', s)
        show(' 差（1レースあたり）', whole)
        show(' 期間だけのα', {'b': b, 'α': a, '誤差': sa, 'z': a / sa, '上限95%': a + 1.96 * sa, 'b0': b0})
        m2 = T.logm - np.average(T.logm)
        shape, err = clogit(T, np.column_stack([T.logm, m2 ** 2, m2 ** 3, f]), use, 0)
        show(' 市場の形（人気薄の過剰人気など）を直した上でのα', {'α': float(shape[3]), '誤差': float(err[3])})
        show(' 年ごとの差', each)
        show(' 良さ', {'fだけ': float(T.ll(f)[use].mean()), '市場だけ': float(T.ll(T.logp(T.logm))[use].mean()),
                     '均等': float(-np.log(np.diff(T.g))[use].mean())})
        for y in range(first, 2022):
            w = (T.day >= year(y)) & (T.day < year(y + 1))
            _, a, sa, _ = mix(T, f, w)
            show(f' α {y}年', {'α': round(a, 4), '誤差': round(sa, 4), 'レース': int(w.sum())})
        for sf in ('芝', 'ダート'):
            for g in F.GOING:
                w = use & (t['surface'] == sf) & (t['going'] == g)
                show(f' {sf}・{g}', boot(d[w], T.day[w]))
        for c in sorted(set(t['cls'])):
            w = use & (t['cls'] == c)
            if w.sum() >= 50:
                show(f' クラス {c}', boot(d[w], T.day[w]))
        buy, fair = use[T.idx] & (p * T.odds >= 1.0), np.exp(T.logm)
        show(' 勝率×確定単勝が1.0以上を単勝で買ったとしたら', {
            '点数': int(buy.sum()), '的中': int(T.y[buy].sum()), '市場の見込み': float(fair[buy].sum()),
            '回収率': float((T.y * T.odds)[buy].sum() / max(buy.sum(), 1)),
            '回収率の誤差': float((T.y * T.odds)[buy].std() / max(buy.sum(), 1) ** 0.5)})
        if name == 'A':
            for back in (1, 2, 3, 5, 10):
                g = average(T, list(walk(T, years, s['spec'], back).values()))
                _, a, sa, _ = mix(T, g, use)
                show(f' 学習{back}年分', {'fだけ': float(T.ll(g)[use].mean()), 'α': a, '誤差': sa})
        del T
    popband(t, shuffle)


def popband(t, shuffle=None):
    """決めごとの7。近3走最高（同じ芝ダ）の指数が5割以上にあるレースの、指数上位2頭のうち4〜6番人気。"""
    T = Table(t, shuffle=shuffle)
    x = T.X[:, T.names.index('idx_max3')]
    fair, n, win, exp, var, back = np.exp(T.logm), 0, 0, 0.0, 0.0, []
    for k in np.flatnonzero((T.day >= year(2012)) & (T.day < ordinal('2021-08-01'))):
        a, b = T.g[k], T.g[k + 1]
        have = np.flatnonzero(np.isfinite(x[a:b])) + a
        if len(have) < 0.5 * (b - a):
            continue
        for i in sorted(have, key=lambda i: (-x[i], t['num'][i]))[:2]:
            if 4 <= t['pop'][i] <= 6:
                n, exp, var, win = n + 1, exp + fair[i], var + fair[i] * (1 - fair[i]), win + int(T.y[i])
                back.append(T.y[i] * T.odds[i])
    z, roi = (win - exp) / var ** 0.5, float(np.mean(back))
    show('【4〜6番人気の指数上位2頭】', {'頭数': n, '勝ち': win, '見込み': exp, 'z': z, '回収率': roi,
                              '回収率の誤差': float(np.std(back) / n ** 0.5), '確かめられた': bool(z >= 2 and roi >= 1)})


def main(stage, folder):
    if stage == 'check':
        return check(folder)
    if stage == 'leak':
        return leak(folder)
    last = '2021-07-31' if stage.startswith('final') else '2014-12-31'      # それまでの段階は採点期間を読まない
    if stage == 'final' and os.path.exists(os.path.join(HERE, 'final_done.txt')):
        sys.exit('答え合わせはもう済んでいる（final_done.txt）')
    df = F.read(folder, until=last)
    say('読んだ', len(df), '頭')
    t = F.build(df)
    del df
    say('材料', len(t['n']), 'レース', t['X'].shape)
    {'shuffle': shuffled, 'look': look, 'dev': dev, 'final': final, 'final-shuffle': lambda t: final(t, 5)}[stage](t)
    say('終わり')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
