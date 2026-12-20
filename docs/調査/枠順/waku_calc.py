"""枠（馬番）の有利不利を、人気をそろえて data_jra/ から集計する。

基準：全レース（芝/ダ別、頭数帯別）の「人気順位ごとの3着内率・勝率」を期待値とし、
コース（場×芝ダ×距離）ごとに 内（馬番<=頭数/2）・外（それ以外）の実績/期待（A/E）を出す。
A/E が 1 を超えれば、人気から見込まれるより走っている。
z = (実績-期待)/sqrt(Σp(1-p))。
"""
import json, glob, math, collections, sys, os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

rows = []
for f in sorted(glob.glob(os.path.join(ROOT, 'data_jra', '*.json'))):
    for r in json.load(open(f)):
        if r.get('馬場') not in ('芝', 'ダ'):
            continue
        hs = [h for h in r['horses'] if isinstance(h.get('着順'), int) and str(h.get('人気', '')).isdigit()]
        n = len(hs)
        if n < 8:
            continue
        for h in hs:
            rows.append(dict(
                rid=r['race_id'], date=r['日付'], place=r['競馬場'], surf=r['馬場'], dist=r['距離'],
                going=r['馬場状態'], n=n, ban=int(h['馬番']), waku=int(h['枠番']),
                pop=int(h['人気']), fin=h['着順'], race=r.get('レース名', '')))

def nb(n):
    return '8-11' if n <= 11 else ('12-14' if n <= 14 else '15-18')

# 基準：芝ダ×頭数帯×人気
base = collections.defaultdict(lambda: [0, 0, 0])
for x in rows:
    k = (x['surf'], nb(x['n']), min(x['pop'], 12))
    b = base[k]; b[0] += 1; b[1] += x['fin'] <= 3; b[2] += x['fin'] == 1
for x in rows:
    b = base[(x['surf'], nb(x['n']), min(x['pop'], 12))]
    x['ep3'] = b[1] / b[0]; x['ep1'] = b[2] / b[0]

def side(x):
    return 'in' if x['ban'] <= x['n'] / 2 else 'out'

def agg(xs):
    a3 = sum(x['fin'] <= 3 for x in xs); e3 = sum(x['ep3'] for x in xs)
    v3 = sum(x['ep3'] * (1 - x['ep3']) for x in xs)
    a1 = sum(x['fin'] == 1 for x in xs); e1 = sum(x['ep1'] for x in xs)
    return dict(n=len(xs), a3=a3, e3=e3, ae3=a3 / e3 if e3 else 0,
                z3=(a3 - e3) / math.sqrt(v3) if v3 else 0, a1=a1, e1=e1,
                ae1=a1 / e1 if e1 else 0, r3=a3 / len(xs) if xs else 0,
                pop=sum(x['pop'] for x in xs) / len(xs) if xs else 0)

def course_table(min_races=10, keyf=lambda x: (x['place'], x['surf'], x['dist'])):
    by = collections.defaultdict(list)
    for x in rows:
        by[keyf(x)].append(x)
    out = []
    for k, xs in by.items():
        races = len({x['rid'] for x in xs})
        if races < min_races:
            continue
        i = agg([x for x in xs if side(x) == 'in']); o = agg([x for x in xs if side(x) == 'out'])
        out.append((k, races, i, o))
    return out

if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'course'
    print('全体', len(rows), '頭', len({x["rid"] for x in rows}), 'レース')
    for s in ('芝', 'ダ'):
        xs = [x for x in rows if x['surf'] == s]
        i = agg([x for x in xs if side(x) == 'in']); o = agg([x for x in xs if side(x) == 'out'])
        print(f"{s} 全体: 内 A/E={i['ae3']:.2f}(n={i['n']},z={i['z3']:+.1f}) 外 A/E={o['ae3']:.2f}(n={o['n']},z={o['z3']:+.1f})")
    if mode == 'course':
        minr = int(sys.argv[2]) if len(sys.argv) > 2 else 10
        print('場 芝ダ 距離 | R数 | 内: 頭数 3着内/期待 A/E z 平均人気 | 外: 同 | 内A/E÷外A/E')
        for k, races, i, o in sorted(course_table(minr), key=lambda t: -abs(t[2]['z3'] - t[3]['z3'])):
            print(f"{k[0]}{k[1]}{k[2]} | {races} | 内 {i['n']} {i['a3']}/{i['e3']:.1f} {i['ae3']:.2f} {i['z3']:+.1f} p{i['pop']:.1f} 勝{i['a1']}/{i['e1']:.1f}"
                  f" | 外 {o['n']} {o['a3']}/{o['e3']:.1f} {o['ae3']:.2f} {o['z3']:+.1f} p{o['pop']:.1f} 勝{o['a1']}/{o['e1']:.1f} | {i['ae3']/o['ae3'] if o['ae3'] else 0:.2f}")
    elif mode == 'waku':
        # 指定コースの枠番別
        place, surf, dist = sys.argv[2], sys.argv[3], int(sys.argv[4])
        xs = [x for x in rows if x['place'] == place and x['surf'] == surf and x['dist'] == dist]
        print(place, surf, dist, len({x['rid'] for x in xs}), 'R', sorted({x['date'] for x in xs}))
        for w in range(1, 9):
            a = agg([x for x in xs if x['waku'] == w])
            if a['n']:
                print(f"{w}枠 n={a['n']} 3着内 {a['a3']}/{a['e3']:.1f} A/E={a['ae3']:.2f} z={a['z3']:+.1f} 勝{a['a1']}/{a['e1']:.1f} 平均人気{a['pop']:.1f}")
        for lab, f in (('前1/3', lambda x: x['ban'] <= x['n'] / 3), ('中', lambda x: x['n'] / 3 < x['ban'] <= 2 * x['n'] / 3), ('後1/3', lambda x: x['ban'] > 2 * x['n'] / 3)):
            a = agg([x for x in xs if f(x)])
            print(f"{lab} n={a['n']} 3着内 {a['a3']}/{a['e3']:.1f} A/E={a['ae3']:.2f} z={a['z3']:+.1f}")
        for g in sorted({str(x['going']) for x in xs}):
            ys = [x for x in xs if str(x['going']) == g]
            i = agg([x for x in ys if side(x) == 'in']); o = agg([x for x in ys if side(x) == 'out'])
            print(f" {g}: R{len({x['rid'] for x in ys})} 内A/E {i['ae3']:.2f} 外A/E {o['ae3']:.2f}")


# ---------------------------------------------------------------
# JRA公式の重賞結果（2016〜2026。docs/調査/枠順/jra_fetch.py → jra_parse.py で取得し、data/trends/graded_rows_2016_2026.json に保存済み）
# 使い方: python3 waku_calc.py graded [race|course] [最小回数]
def graded(mode='race', minr=10):
    G = json.load(open(os.path.join(ROOT, 'data', 'trends', 'graded_rows_2016_2026.json')))
    G = [x for x in G if not x['race'].startswith('J・')]
    ren = {'産経大阪杯': '大阪杯', '重賞ターコイズS': 'ターコイズS', '新設重賞葵S': '葵S', '重賞葵S': '葵S'}
    for x in G:
        x['race'] = ren.get(x['race'], x['race'])
        x['inout'] = x['inout'].replace('&rarr;', '')
    bb = collections.defaultdict(lambda: [0, 0, 0])
    for x in G:
        k = (x['surf'], nb(x['n']), min(x['pop'], 12))
        b = bb[k]; b[0] += 1; b[1] += x['fin'] <= 3; b[2] += x['fin'] == 1
    for x in G:
        b = bb[(x['surf'], nb(x['n']), min(x['pop'], 12))]
        x['ep3'] = b[1] / b[0]; x['ep1'] = b[2] / b[0]
    if mode == 'race':
        keyf = lambda x: (x['race'], x['place'], x['surf'], x['dist'], x['inout'])
    else:
        keyf = lambda x: (x['place'], x['surf'], x['dist'], x['inout'])
    by = collections.defaultdict(list)
    for x in G:
        by[keyf(x)].append(x)
    res = []
    for k, xs in by.items():
        races = sorted({x['rid'] for x in xs})
        if len(races) < minr:
            continue
        i = agg([x for x in xs if side(x) == 'in']); o = agg([x for x in xs if side(x) == 'out'])
        q1 = agg([x for x in xs if x['ban'] <= x['n'] / 4]); q4 = agg([x for x in xs if x['ban'] > 3 * x['n'] / 4])
        # 前後半の安定性
        yrs = sorted({x['year'] for x in xs}); mid = yrs[len(yrs) // 2]
        e = [x for x in xs if x['year'] < mid]; l = [x for x in xs if x['year'] >= mid]
        def d(z):
            a = agg([x for x in z if side(x) == 'in']); b = agg([x for x in z if side(x) == 'out'])
            return a['ae3'] / b['ae3'] if b['ae3'] else float('nan')
        # 内外の差のz（独立近似）
        vi = sum(x['ep3'] * (1 - x['ep3']) for x in xs if side(x) == 'in')
        vo = sum(x['ep3'] * (1 - x['ep3']) for x in xs if side(x) == 'out')
        zd = ((i['a3'] - i['e3']) / i['n'] - (o['a3'] - o['e3']) / o['n']) / math.sqrt(vi / i['n'] ** 2 + vo / o['n'] ** 2)
        res.append((k, len(races), min(x['year'] for x in xs), max(x['year'] for x in xs), i, o, q1, q4, zd, d(e), d(l)))
    print('キー | 回数 | 年 | 内: 頭数 3着内/期待 A/E 平均人気 | 外: 同 | 内÷外 | 差z | 前半 内÷外 / 後半 | 馬番前1/4 A/E / 後1/4 A/E')
    for k, nr, y0, y1, i, o, q1, q4, zd, de, dl in sorted(res, key=lambda t: -abs(t[8])):
        print(f"{'・'.join(map(str, k))} | {nr} | {y0}-{y1} | 内 {i['n']} {i['a3']}/{i['e3']:.1f} {i['ae3']:.2f} p{i['pop']:.1f} | 外 {o['n']} {o['a3']}/{o['e3']:.1f} {o['ae3']:.2f} p{o['pop']:.1f} | {i['ae3']/o['ae3'] if o['ae3'] else 0:.2f} | {zd:+.1f} | {de:.2f}/{dl:.2f} | {q1['ae3']:.2f}/{q4['ae3']:.2f}")

if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1] == 'graded':
    graded(sys.argv[2] if len(sys.argv) > 2 else 'race', int(sys.argv[3]) if len(sys.argv) > 3 else 10)


# 第2章の一律ルール（芝の外枠＝16頭以上で馬番13以降／ダートの内枠）を人気補正で確かめる
def rule_check():
    G = json.load(open(os.path.join(ROOT, 'data', 'trends', 'graded_rows_2016_2026.json')))
    G = [x for x in G if not x['race'].startswith('J・')]
    bb = collections.defaultdict(lambda: [0, 0, 0])
    for x in G:
        b = bb[(x['surf'], nb(x['n']), min(x['pop'], 12))]; b[0] += 1; b[1] += x['fin'] <= 3; b[2] += x['fin'] == 1
    for x in G:
        b = bb[(x['surf'], nb(x['n']), min(x['pop'], 12))]; x['ep3'] = b[1] / b[0]; x['ep1'] = b[2] / b[0]
    for lab, data in (('data_jra 2026下期 全クラス', rows), ('JRA公式 重賞2016-2026', G)):
        print('==', lab)
        for s in ('芝', 'ダ'):
            xs = [x for x in data if x['surf'] == s and x['n'] >= 16]
            for nm, f in (('馬番1-4', lambda x: x['ban'] <= 4), ('馬番5-8', lambda x: 5 <= x['ban'] <= 8),
                          ('馬番9-12', lambda x: 9 <= x['ban'] <= 12), ('馬番13以降', lambda x: x['ban'] >= 13),
                          ('1枠', lambda x: x['waku'] == 1), ('1-2枠', lambda x: x['waku'] <= 2), ('7-8枠', lambda x: x['waku'] >= 7)):
                a = agg([x for x in xs if f(x)])
                print(f"  {s} 16頭以上 {nm}: n={a['n']} 3着内 {a['a3']}/{a['e3']:.1f} A/E={a['ae3']:.2f} z={a['z3']:+.1f} 勝 {a['a1']}/{a['e1']:.1f} 平均人気{a['pop']:.1f}")
            xs = [x for x in data if x['surf'] == s]
            for nm, f in (('前1/4', lambda x: x['ban'] <= x['n'] / 4), ('後1/4', lambda x: x['ban'] > 3 * x['n'] / 4)):
                a = agg([x for x in xs if f(x)])
                print(f"  {s} 全頭数 {nm}: n={a['n']} A/E={a['ae3']:.2f} z={a['z3']:+.1f}")

if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1] == 'rule':
    rule_check()


# 個別の確認: python3 waku_calc.py gq 場 芝ダ 距離 [レース名|-] [年from] [年to]
def load_graded():
    G = json.load(open(os.path.join(ROOT, 'data', 'trends', 'graded_rows_2016_2026.json')))
    G = [x for x in G if not x['race'].startswith('J・')]
    ren = {'産経大阪杯': '大阪杯', '重賞ターコイズS': 'ターコイズS', '新設重賞葵S': '葵S', '重賞葵S': '葵S'}
    bb = collections.defaultdict(lambda: [0, 0, 0])
    for x in G:
        x['race'] = ren.get(x['race'], x['race'])
        b = bb[(x['surf'], nb(x['n']), min(x['pop'], 12))]; b[0] += 1; b[1] += x['fin'] <= 3; b[2] += x['fin'] == 1
    for x in G:
        b = bb[(x['surf'], nb(x['n']), min(x['pop'], 12))]; x['ep3'] = b[1] / b[0]; x['ep1'] = b[2] / b[0]
    return G

def gq(place, surf, dist, race='-', y0=2000, y1=2100):
    G = load_graded()
    xs = [x for x in G if x['place'] == place and x['surf'] == surf and x['dist'] == int(dist)
          and (race == '-' or x['race'] == race) and int(y0) <= x['year'] <= int(y1)]
    i = agg([x for x in xs if side(x) == 'in']); o = agg([x for x in xs if side(x) == 'out'])
    vi = sum(x['ep3'] * (1 - x['ep3']) for x in xs if side(x) == 'in'); vo = sum(x['ep3'] * (1 - x['ep3']) for x in xs if side(x) == 'out')
    zd = ((i['a3'] - i['e3']) / i['n'] - (o['a3'] - o['e3']) / o['n']) / math.sqrt(vi / i['n'] ** 2 + vo / o['n'] ** 2) if xs else 0
    print(f"{place}{surf}{dist} {race} {y0}-{y1}: {len({x['rid'] for x in xs})}R {len(xs)}頭 | 内 {i['a3']}/{i['e3']:.1f} A/E {i['ae3']:.2f} p{i['pop']:.1f} 生{i['r3']*100:.0f}% | 外 {o['a3']}/{o['e3']:.1f} A/E {o['ae3']:.2f} p{o['pop']:.1f} 生{o['r3']*100:.0f}% | 差z {zd:+.1f} | 勝 内{i['a1']}/{i['e1']:.1f} 外{o['a1']}/{o['e1']:.1f} | 内レース{sorted({x['race'] for x in xs})[:8]}")

def jq(place, surf, dist, d0='0', d1='99999999'):
    xs = [x for x in rows if x['place'] == place and x['surf'] == surf and x['dist'] == int(dist) and d0 <= x['date'] <= d1]
    i = agg([x for x in xs if side(x) == 'in']); o = agg([x for x in xs if side(x) == 'out'])
    vi = sum(x['ep3'] * (1 - x['ep3']) for x in xs if side(x) == 'in'); vo = sum(x['ep3'] * (1 - x['ep3']) for x in xs if side(x) == 'out')
    zd = ((i['a3'] - i['e3']) / i['n'] - (o['a3'] - o['e3']) / o['n']) / math.sqrt(vi / i['n'] ** 2 + vo / o['n'] ** 2) if xs else 0
    print(f"data_jra {place}{surf}{dist} {d0}-{d1}: {len({x['rid'] for x in xs})}R {len(xs)}頭 | 内 {i['a3']}/{i['e3']:.1f} A/E {i['ae3']:.2f} p{i['pop']:.1f} 生{i['r3']*100:.0f}% | 外 {o['a3']}/{o['e3']:.1f} A/E {o['ae3']:.2f} p{o['pop']:.1f} 生{o['r3']*100:.0f}% | 差z {zd:+.1f}")

if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1] in ('gq', 'jq'):
    (gq if sys.argv[1] == 'gq' else jq)(*sys.argv[2:])
