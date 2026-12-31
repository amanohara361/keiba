#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""不利の重なった負け：中央の平地**全レース**から、僅差で負けた馬の「うまくいかなかったこと」を機械で拾う（2026-12-31〜）。

    python unlucky.py record              # まだ付けていない開催日に付ける（週次レビューの前に Actions が回す）
    python unlucky.py show 2027-01-09     # その日の候補レースで、前走に印がある馬
    python unlucky.py horse 馬名           # 1頭の記録
    python unlucky.py report              # 次走の集計（週次レビューに載るものと同じ）

重賞の回顧（kaiko.py）は印を付けた馬と3着以内の馬が中心で、推していない馬の負けはほとんど残らない（ユーザー指摘）。
ここは談話を使わず、結果の数字だけで全レースの負けた馬を同じ条件で調べる。**印・勝率・買い目は動かさない。**

対象は4着以下で勝ち馬と1.0秒以内の馬。次の5つの問いに、それぞれ1回だけ答える（同じ事実を2回数えない）。
  位置      … 前後の位置が、その日の流れか前後の偏りに合わなかった
  4角       … 4角で3頭以上の並びのいちばん外（または、その日の偏りで損な側）を通った
  枠        … その日に損な側の枠だった
  後手      … いつも前に行く馬が後ろになった。**出遅れの疑いであって、出遅れとは言い切れない**
  上がり    … 上がり3Fが1〜2位なのに負けた（不利ではなく、脚は使えていた証拠）
2つ以上当てはまった馬に印を付ける。前が詰まった・接触したかは、数字からは分からない（重賞の回顧で談話から拾う）。

**付けた値は後から書き直さない。** 平均や偏りの物差しはそのレースの日までの結果だけで作り、付いた時点の値を残す。
半年後の答え合わせに、後の結果が混ざらないようにするため。条件を変えるときは RULE を上げ、変えた日から数え直す。

外部ライブラリは使わない。
"""

import argparse
import bisect
import collections
import json
import math
import os
import sys
from datetime import datetime, timedelta

import kaiko

ROOT = os.path.dirname(os.path.abspath(__file__))
UNLUCKY_DIR = os.path.join(ROOT, 'data', 'unlucky')

RULE = 1
FIRST = '20260726'          # data_jra の最初の日
SINCE = '20270101'          # ここから先の負けだけで答え合わせをする（追跡台帳）
MAX_GAP = 1.0               # 勝ち馬との差（秒）
MIN_HITS = 2                # いくつ重なったら印を付けるか
WIDE = 3                    # 4角で何頭以上の並びの大外を「外を回った」とみるか
AGARI = 2                   # 上がりの順位
USUAL_RUNS, USUAL_FRONT, NOW_BACK = 3, .35, .6     # 近3走の最初のコーナーの位置（前から何割か）と、今回の位置
QUESTIONS = ('位置', '4角', '枠', '後手', '上がり')
BANDS = (5, 10, 20, 50)     # 次走の単勝でそろえる帯の境目
PASS_RATIO, PASS_Z = 1.25, 1.5
TITLE = '不利の重なった負け'


# ----------------------------------------------------------------------
# 印を付ける
# ----------------------------------------------------------------------
def _early(race, horse):
    """最初のコーナーの位置（0＝先頭、1＝最後方）。"""
    p = kaiko._int(str(horse.get('通過') or '').split('-')[0])
    return (p - .5) / (race.get('頭数') or len(race['horses'])) if p else None


def questions(race, horse, pace, bias, agari, past):
    """{問い: [中身の短い文]}。past はその馬のこのレースより前の [(レース, 結果の行), ...]（古い順）。"""
    out = collections.defaultdict(list)
    side, tempo = kaiko.pace_side(race, horse), pace.get('tempo')
    if tempo == '遅い' and side == '後ろ':
        out['位置'].append('遅い流れを後ろで受けた')
    if tempo == '速い' and side == '前':
        out['位置'].append('速い流れを前で受けた')
    against = kaiko._against(race, horse, bias)[0]
    where = {'前有利': ('位置', '前有利の日に後ろ'), '後ろ有利': ('位置', '後ろ有利の日に前'),
             '内有利': ('4角', '内有利の日に4角の外'), '外有利': ('4角', '外有利の日に4角の最内'),
             '内枠有利': ('枠', '内枠有利の日に外枠'), '外枠有利': ('枠', '外枠有利の日に内枠')}
    for word in against:
        q, text = where[word]
        out[q].append(text)
    lane = horse.get('_lane4')
    if lane and lane[1] >= WIDE and lane[0] == lane[1]:
        out['4角'].append(f'4角で{lane[1]}頭の並びの大外')
    usual = [x for x in (_early(r, h) for r, h in past[-USUAL_RUNS:]) if x is not None]
    now = _early(race, horse)
    if usual and now is not None and sum(usual) / len(usual) <= USUAL_FRONT and now >= NOW_BACK:
        first = str(horse.get('通過')).split('-')[0]
        out['後手'].append(f'いつもは前なのに最初のコーナー{first}番手（出遅れの疑い）')
    rank = agari.get(kaiko._int(horse.get('馬番')))
    if rank and rank <= AGARI:
        out['上がり'].append(f'上がり{rank}位')
    return {q: out[q] for q in QUESTIONS if q in out}


def race_rows(race, pool, shift, runs, sheet=None):
    """1レースの、4着以下・1.0秒以内の全頭。印が付かなかった馬も残す（答え合わせで比べる相手になる）。"""
    winner = next((h for h in race['horses'] if kaiko._int(h.get('着順')) == 1), None)
    if not winner:
        return []
    pace, bias, agari = kaiko.pace_of(race, pool, shift), kaiko.day_bias(race, pool), kaiko._agari_ranks(race)
    marks = {m['umaban']: m['mark'] for m in (sheet or {}).get('marks') or []}
    marks = {**{p['umaban']: '相手候補' for p in (sheet or {}).get('partners') or []}, **marks}
    out = []
    for h in race['horses']:
        rank, gap, u = kaiko._int(h.get('着順')), kaiko._gap(h, winner), kaiko._int(h.get('馬番'))
        if not rank or rank <= 3 or gap is None or gap > MAX_GAP or not kaiko._num(h.get('単勝')):
            continue
        past = [(r, x) for r, x, _ in runs[kaiko.horse_key(h['馬名'])] if r['日付'] < race['日付']]
        row = {'umaban': u, 'name': h['馬名'], 'rank': rank, 'gap': gap, 'ninki': kaiko._int(h.get('人気')),
               'odds': kaiko._num(h['単勝']), 'hits': questions(race, h, pace, bias, agari, past)}
        if marks.get(u):
            row['mark'] = marks[u]
        out.append(row)
    return out


def flagged(row):
    return len(row.get('hits') or {}) >= MIN_HITS


def _path(day, folder=None):
    return os.path.join(folder or UNLUCKY_DIR, f'{day}.json')


def load_days(folder=None):
    folder = folder or UNLUCKY_DIR
    names = sorted(n for n in os.listdir(folder) if n[:8].isdigit()) if os.path.isdir(folder) else []
    return [d for d in (kaiko._load(os.path.join(folder, n)) for n in names) if d]


def _done(folder=None):
    return {r['race_id'] for d in load_days(folder) for r in d['races']}


def missing_days(races, folder=None, until='99999999'):
    """結果はあるのに、まだ付けていないレースがある開催日。"""
    done = _done(folder)
    return sorted({r['日付'] for r in races if str(r['race_id']) not in done and FIRST <= r['日付'] <= until})


def record(now=None, folder=None, load=kaiko.load_jra, sheet_of=None):
    """まだ付けていないレースに付ける。返り値は書いた日の並び。当日の分は結果がそろわないので翌日以降に回す。"""
    now = now or datetime.now(kaiko.JST)
    sheet_of = sheet_of or (lambda race_id, day: kaiko.card_and_bets(race_id, day, 'jra')[1])
    done, wrote = _done(folder), []
    yesterday = (now - timedelta(days=1)).strftime('%Y%m%d')
    for day in missing_days(load(), folder, yesterday):
        # 物差し（平均・偏り・人気との差）は、その日までの結果だけで作り直す。後の日の結果は混ぜない。
        pool = kaiko.add_residuals([r for r in load() if r['日付'] <= day])
        shift, runs = kaiko.going_shift(pool), kaiko._next_runs(pool)
        old = kaiko._load(_path(day, folder)) or {'date': day, 'races': []}
        for race in (r for r in pool if r['日付'] == day and str(r['race_id']) not in done):
            old['races'].append({
                'race_id': str(race['race_id']), 'venue': race['競馬場'], 'race_no': race['R'], 'name': race['レース名'],
                'surface': race['馬場'], 'distance': race['距離'], 'going': race.get('馬場状態'),
                'field_size': race['頭数'], 'rule': RULE, 'written_at': now.isoformat(timespec='seconds'),
                'horses': race_rows(race, pool, shift, runs, sheet_of(str(race['race_id']), day))})
        old['races'].sort(key=lambda r: r['race_id'])
        _save(old, folder)
        wrote.append(day)
    return wrote


def _save(day, folder=None):
    """1頭1行。差分とファイルの大きさを抑える。"""
    os.makedirs(folder or UNLUCKY_DIR, exist_ok=True)
    dump = lambda x: json.dumps(x, ensure_ascii=False)
    races = []
    for r in day['races']:
        head = dump({k: v for k, v in r.items() if k != 'horses'})[:-1]
        rows = ',\n   '.join(dump(h) for h in r['horses'])
        races.append(f'  {head}, "horses": [' + (f'\n   {rows}]' if rows else ']') + '}')
    with open(_path(day['date'], folder), 'w', encoding='utf-8') as f:
        f.write(f'{{"date": {dump(day["date"])}, "races": [\n' + ',\n'.join(races) + '\n]}\n')


# ----------------------------------------------------------------------
# 次走のカードに付ける（card.py・facts_sheet.py・blind_marks.py から）
# ----------------------------------------------------------------------
def index(days=None):
    """{馬名: [(日付, レース, 行), ...]}（古い順。印の付いた行だけ）"""
    out = collections.defaultdict(list)
    for d in load_days() if days is None else days:
        for race in d['races']:
            for row in race['horses']:
                if flagged(row):
                    out[kaiko.horse_key(row['name'])].append((d['date'], race, row))
    return out


def attach(card_race, day, idx=None):
    """**前走**に印がある馬だけ entries[].unlucky を付ける（2走以上前の印は付けない。次走で答え合わせをするため）。"""
    idx, day, count = index() if idx is None else idx, kaiko._digits(day), 0
    for entry in card_race.get('entries') or []:
        entry.pop('unlucky', None)
        got = [x for x in idx.get(kaiko.horse_key(entry.get('name')), []) if x[0] < day]
        runs = [r for r in kaiko.entry_runs(entry) if r['date'] < day]
        # 印の後に別のレース（地方・海外も）を走っていたら前走ではない。近走が読めなかった馬は付けない。
        if not got or not runs or runs[0]['date'] != got[-1][0]:
            continue
        d, race, row = got[-1]
        entry['unlucky'] = {
            'date': d, 'race_id': race['race_id'], 'rank': row['rank'], 'gap': row['gap'], 'ninki': row['ninki'],
            'condition': f"{race['venue']}{race['race_no']}R {race['surface']}{race['distance']}{race['going'] or ''}",
            'hits': row['hits']}
        count += 1
    return count


def line_of(v):
    d = v['date']
    return (f"{int(d[4:6])}/{int(d[6:])} {v['condition']} {v['rank']}着・{v['gap']}秒差（{v['ninki']}人気）："
            + '／'.join(f"{q}＝{'・'.join(t)}" for q, t in v['hits'].items()))


def sheet_lines(card_race):
    """事実の表に並べる。前走に印がある馬だけ、1頭1行。無ければ空。"""
    return [f"- {e.get('umaban')} {e.get('name')}：{line_of(e['unlucky'])}"
            for e in sorted(card_race.get('entries') or [], key=lambda e: e.get('umaban') or 0) if e.get('unlucky')]


# ----------------------------------------------------------------------
# 答え合わせ：次走は市場の見込みより走ったか
# ----------------------------------------------------------------------
def next_rows(races, days=None):
    """付けた馬（印の有無とも）の次走（中央の平地）。次走の日より前に付けていない分は late（参考）とする。"""
    runs, out = kaiko._next_runs(races), []
    for d in load_days() if days is None else days:
        for race in d['races']:
            for row in race['horses']:
                nxt = next((x for x in runs[kaiko.horse_key(row['name'])] if x[0]['日付'] > d['date']), None)
                if not nxt:
                    continue
                r, h, p = nxt
                out.append({'date': d['date'], 'race': race, 'row': row, 'flag': flagged(row),
                            'late': kaiko._digits(race['written_at'])[:8] >= r['日付'], 'next': r['日付'], 'name': row['name'],
                            'next_race': f"{r['競馬場']}{r['R']}R", 'rank': kaiko._int(h['着順']), 'p': p,
                            'odds': kaiko._num(h['単勝']), 'ninki': kaiko._int(h.get('人気'))})
    return out


def score(hit, control):
    """勝ち・市場の見込みと、単勝の帯をそろえた「印の無い負け馬」から見た見込み。z は後者との差（比べる相手の偶然も入れる）。"""
    if not hit:
        return None
    band = lambda x: bisect.bisect_right(BANDS, x['odds'])
    win, exp, var = (collections.Counter() for _ in range(3))
    for x in control:
        win[band(x)] += x['rank'] == 1
        exp[band(x)] += x['p']
        var[band(x)] += x['p'] * (1 - x['p'])
    share = collections.Counter()
    for x in hit:
        share[band(x)] += x['p']
    w, e = sum(x['rank'] == 1 for x in hit), sum(x['p'] for x in hit)
    sd = math.sqrt(sum(x['p'] * (1 - x['p']) for x in hit))
    out = {'n': len(hit), 'win': w, 'exp': e, 'ratio': w / e, 'sd': sd / e, 'top3': sum(x['rank'] <= 3 for x in hit),
           'return': sum(x['odds'] for x in hit if x['rank'] == 1) / len(hit), 'peer': None, 'z': None}
    if all(exp[b] for b in share):
        peer = sum(s * win[b] / exp[b] for b, s in share.items())
        spread = math.sqrt(sd ** 2 + sum(s ** 2 * var[b] / exp[b] ** 2 for b, s in share.items()))
        out.update(peer=peer, z=(w - peer) / spread)
    return out


def _row(label, s):
    if not s:
        return f'| {label} | 0 | — | — | — | — |'
    peer = f"{s['peer']:.1f}（{s['win'] / s['peer']:.2f}倍・z{s['z']:+.1f}）" if s['peer'] else '—'
    return (f"| {label} | {s['n']} | {s['win']}／{s['exp']:.1f} | {s['ratio']:.2f}倍 ±{s['sd']:.2f} | {peer} | "
            f"{100 * s['return']:.0f}% |")


def _groups(rows):
    """[(見出し, 印のある側の馬)]。印の有無・重なりの数・問いごと・推したか・芝ダと馬場。"""
    hit = [x for x in rows if x['flag']]
    trouble = lambda x: [q for q in x['row']['hits'] if q != '上がり']
    out = [('**印あり（2つ以上）**', hit), ('印なし（比べる相手）', [x for x in rows if not x['flag']])]
    out += [('重なり2つ', [x for x in hit if len(x['row']['hits']) == 2]),
            ('重なり3つ以上', [x for x in hit if len(x['row']['hits']) >= 3]),
            ('不利だけの重なり（上がりなし）', [x for x in hit if '上がり' not in x['row']['hits']]),
            ('不利＋上がり', [x for x in hit if '上がり' in x['row']['hits']]),
            ('（参考）上がりだけ・印なし', [x for x in rows if not x['flag'] and '上がり' in x['row']['hits'] and not trouble(x)])]
    out += [(f'印あり・{q}を含む', [x for x in hit if q in x['row']['hits']]) for q in QUESTIONS]
    out += [('印あり・推していなかった馬', [x for x in hit if not x['row'].get('mark')]),
            ('印あり・印か相手候補だった馬', [x for x in hit if x['row'].get('mark')])]
    out += [(f"印あり・{'ダート' if s == 'ダ' else s}{g}", [x for x in hit if (x['race']['surface'], x['race']['going']) == (s, g)])
            for s in ('芝', 'ダ') for g in kaiko.GOINGS]
    return out


def table(rows):
    control = [x for x in rows if not x['flag']]
    out = ['| 負けた馬の中身 | 次走の頭数 | 勝ち／市場の見込み | 比 | 帯をそろえた印なしの馬からの見込み | 単勝回収率 |',
           '|---|---|---|---|---|---|']
    return out + [_row(label, score(xs, control if '印なし' not in label else [])) for label, xs in _groups(rows)]


def judge(rows):
    """追跡台帳の判定の条件に当てはめた言葉。判定の日以外は途中経過として読む。"""
    s = score([x for x in rows if x['flag']], [x for x in rows if not x['flag']])
    if not s or s['z'] is None:
        return 'まだ数えられない'
    if s['ratio'] < 1:
        return '1.0倍未満（この形なら、表示をやめる）'
    if s['ratio'] >= PASS_RATIO and s['z'] >= PASS_Z:
        return '合格の形（1.25倍以上かつ z1.5以上）'
    return 'どちらでもない（記録を続ける）'


def review_lines(end, races=None, days=None):
    """週次レビューに載せる節。end は集計の終わり（date）。"""
    until, start = end.strftime('%Y%m%d'), (end - timedelta(days=6)).strftime('%Y%m%d')
    races = [r for r in (kaiko._jra_races() if races is None else races) if r['日付'] <= until]
    days = [d for d in (load_days() if days is None else days) if d['date'] <= until]
    out = [f'## {TITLE}（中央の平地全レース・機械）', '',
           '`unlucky.py` の出力。4着以下・勝ち馬と1.0秒以内で、うまくいかなかったことが2つ以上重なった馬に印を付ける。'
           '印・勝率・買い目には使わない。条件は追跡台帳。', '']
    done = {r['race_id'] for d in days for r in d['races']}
    late = sorted({r['日付'] for r in races if str(r['race_id']) not in done and r['日付'] >= FIRST})
    if late:
        out += [f"⚠ まだ付けていない開催日 {len(late)}日：{'、'.join(late)}（`python unlucky.py record`）", '']
    week = [(r, h) for d in days if d['date'] >= start for r in d['races'] for h in r['horses'] if flagged(h)]
    if week:
        cells = collections.Counter(f"{'ダート' if r['surface'] == 'ダ' else r['surface']}{r['going'] or '不明'}" for r, _ in week)
        out += [f"今週印を付けた馬：{len(week)}頭（うち推していなかった馬 {sum(not h.get('mark') for _, h in week)}頭。"
                + '・'.join(f'{k}{v}' for k, v in cells.most_common()) + '）', '']
    rows = next_rows(races, days)
    back = sorted((x for x in rows if x['flag'] and start <= x['next'] <= until), key=lambda x: (x['rank'] or 99, x['odds']))
    if back:
        name = lambda x: (f"{x['name']} {x['next_race']} {x['row']['ninki']}→{x['ninki']}人気・{x['odds']:g}倍・{x['rank']}着")
        out += [f"今週走った印の馬 {len(back)}頭（前走の人気→今回の人気・確定単勝・着順）：" + '、'.join(name(x) for x in back[:12])
                + (f"、ほか{len(back) - 12}頭（すべて{back[12]['rank']}着以下）" if len(back) > 12 else ''), '']
    live = [x for x in rows if x['date'] >= SINCE and not x['late']]
    if live:
        out += [f'次走の成績（{SINCE[:4]}年1月以降の負けで、次走より前に付けた分だけ）：', ''] + table(live)
        out += ['', f'いまの数字の形：{judge(live)}。判定は 2027-06-29 に1回と 2027-12-28 にもう1回だけ。途中の数字では決めない。', '']
    else:
        out += [f'（{SINCE[:4]}年1月以降の負けの次走は、まだ無い）', '']
    old = [x for x in rows if x['date'] < SINCE]
    s = score([x for x in old if x['flag']], [x for x in old if not x['flag']])
    if s:
        out += [f"参考：条件を見つけた期間（〜2026-12-27）は {s['n']}頭で {s['win']}勝／見込み{s['exp']:.1f}"
                f"（{s['ratio']:.2f}倍 ±{s['sd']:.2f}）。答え合わせには数えない。", '']
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description='不利の重なった負けを全レースから機械で拾う')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('record')
    p = sub.add_parser('show')
    p.add_argument('day')
    p.add_argument('--venue')
    p = sub.add_parser('horse')
    p.add_argument('name')
    p = sub.add_parser('report')
    p.add_argument('--end', default=None)
    a = ap.parse_args(argv)
    if a.cmd == 'record':
        got = record()
        print(f'印を付けた開催日：{len(got)}日 {got}')
    elif a.cmd == 'show':
        d = kaiko._digits(a.day)
        card = kaiko._load(os.path.join(ROOT, 'data', 'cards', f'{d[:4]}-{d[4:6]}-{d[6:]}.json'))
        if not card:
            print('カードが無い', file=sys.stderr)
            return 1
        idx = index()
        for r in card['races']:
            if (a.venue and r.get('venue') != a.venue) or not attach(r, d, idx):
                continue
            print(f"【{TITLE}】{r['venue']}{r['race_no']}R {r['name']}\n" + '\n'.join(sheet_lines(r)) + '\n')
    elif a.cmd == 'horse':
        for d in load_days():
            for r in d['races']:
                for h in r['horses']:
                    if kaiko.horse_key(h['name']) == kaiko.horse_key(a.name):
                        v = {**h, 'date': d['date'], 'condition': f"{r['venue']}{r['race_no']}R {r['surface']}{r['distance']}{r['going'] or ''}"}
                        print(('★' if flagged(h) else '　') + line_of(v))
    elif a.cmd == 'report':
        end = datetime.strptime(a.end, '%Y-%m-%d').date() if a.end else datetime.now(kaiko.JST).date()
        print('\n'.join(review_lines(end)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
