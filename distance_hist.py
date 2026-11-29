#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中央の全レースの出走馬について、そのレースより前の近5走の距離を集める（2026-11-29）。

## なぜこれがあるか

2026-11-29 に、予想メソッド第2章の「距離延長ローテ-5」を外した。前走より延長した人気馬は、
単勝オッズから見込めるより、むしろよく走っていたため（`docs/決定ログ.md` 2026-11-29）。
ただし「近5走で一番長い距離を超える＝初めての距離」は、カードに近走が入っている
選ばれたレース（1,068レース中218）からしか数えられず、1〜3番人気が54頭しかいなかった。
判断に要る数（3着内なら約160頭、勝ちなら約740頭）には、今の集まり方だと何年もかかる。

そこで `data_jra/` に結果がある**全レース**について、db.netkeiba のレース結果から出走馬の
horse_id を拾い、各馬の競走成績ページから、そのレースより前の近5走の距離を残す。
こうすると、初めての距離の人気馬は月に80頭ほど増える見込み。

**記録と集計だけで、印・買い目・予想メソッドには触らない。**

## 記録の形（data/distance_hist/YYYY-MM-DD.json）

    {"<race_id>": {"distance": 2400, "surface": "芝",
                   "horses": {"8": {"horse_id": "2021190002",
                                    "prev": [[2000, "芝"], [2050, "芝"], ...]}}}}

prev はそのレースより前の走り（新しい順・最大5走）。取消・除外は数えない。海外・地方も含む。
新馬など前走の無い馬は prev が空。

## 使い方

    python3 distance_hist.py collect                    # まだ集めていない日を古い順に（時間の上限まで）
    python3 distance_hist.py collect --date 2026-11-29  # その日だけ
    python3 distance_hist.py analyze                    # data_jra の結果と突き合わせる

外部ライブラリは使わない。
"""

import argparse
import glob
import json
import math
import os
import re
import sys
import time
from collections import defaultdict

import jra_bias
import place_odds
import trends

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(ROOT, 'data', 'distance_hist')
JRA_DIR = os.path.join(ROOT, 'data_jra')
RACE_URL = trends.RACE_URL
HORSE_RESULT_URL = trends.HORSE_RESULT_URL
RECENT = 5

# Actions のジョブは60分で打ち切る。書き出しとコミットの時間を残して50分で止め、続きは次の回。
TIME_BUDGET_SECONDS = 50 * 60

SURFACE = {'芝': '芝', 'ダ': 'ダ', '障': '障'}


# ----------------------------------------------------------------------
# 読み取り
# ----------------------------------------------------------------------

def parse_race_horses(page):
    """db.netkeiba のレース結果ページから {馬番: horse_id}。取消・除外の馬も含む。"""
    table = jra_bias.find_result_table(page)
    if not table:
        return {}
    trs = re.findall(r'<tr[^>]*>(.*?)</tr>', table, re.S)
    if len(trs) < 2:
        return {}
    header = [jra_bias.strip_tags(c) for c in re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', trs[0], re.S)]
    index = jra_bias.col_index(header)
    if '馬番' not in index:
        return {}
    out = {}
    for tr in trs[1:]:
        horse = re.search(r'/horse/(\w{10})/', tr)
        cells = [jra_bias.strip_tags(c) for c in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
        if not horse or len(cells) <= index['馬番']:
            continue
        num = cells[index['馬番']].strip()
        if num.isdigit():
            out[int(num)] = horse.group(1)
    return out


def parse_career(page):
    """馬の競走成績ページから、新しい順に [(race_id, 'YYYY/MM/DD', 距離, 芝ダ障)]。

    取消・除外（走っていない）と、距離が読めない行は入れない。列は見出しで引く。
    """
    table = re.search(r'<table[^>]*class="[^"]*db_h_race_results[^"]*"[^>]*>(.*?)</table>', page, re.S)
    if not table:
        return []
    trs = re.findall(r'<tr[^>]*>(.*?)</tr>', table.group(1), re.S)
    if len(trs) < 2:
        return []
    header = [re.sub(r'\s+', '', jra_bias.strip_tags(c))
              for c in re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', trs[0], re.S)]
    try:
        col_date, col_dist, col_rank = header.index('日付'), header.index('距離'), header.index('着順')
    except ValueError:
        return []
    runs = []
    for tr in trs[1:]:
        rid = re.search(r'/race/(\w{12})/', tr)
        cells = [jra_bias.strip_tags(c).strip() for c in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
        if not rid or len(cells) <= max(col_date, col_dist, col_rank):
            continue
        if cells[col_rank] in ('取', '取消', '除', '除外'):
            continue
        dist = re.match(r'(芝|ダ|障)\s*(\d{3,4})', cells[col_dist])
        date = re.match(r'\d{4}/\d{2}/\d{2}', cells[col_date])
        if dist and date:
            runs.append((rid.group(1), date.group(), int(dist.group(2)), SURFACE[dist.group(1)]))
    return runs


def previous_runs(career, race_id, race_date, limit=RECENT):
    """career（新しい順）から、race_id より前の走りを最大 limit 本 [[距離, 芝ダ障]] で返す。

    成績表に対象レースの行があればその次の行から、まだ載っていなければ日付が前の行から取る。
    """
    rows = None
    for i, run in enumerate(career):
        if run[0] == race_id:
            rows = career[i + 1:]
            break
    if rows is None:
        rows = [r for r in career if r[1] < race_date]
    return [[r[2], r[3]] for r in rows[:limit]]


# ----------------------------------------------------------------------
# 収集
# ----------------------------------------------------------------------

def jra_races_by_date(jra_dir=JRA_DIR):
    """data_jra/ から {'YYYY-MM-DD': [レース, ...]}。"""
    out = defaultdict(list)
    for path in sorted(glob.glob(os.path.join(jra_dir, '*.json'))):
        try:
            with open(path, encoding='utf-8') as f:
                races = json.load(f)
        except (OSError, ValueError):
            continue
        for race in races if isinstance(races, list) else []:
            d = str(race.get('日付') or '')
            if len(d) == 8:
                out[f'{d[:4]}-{d[4:6]}-{d[6:]}'].append(race)
    return out


def load(path):
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, record):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(record, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write('\n')


def collect_day(day, races, get, out_dir=OUT_DIR, deadline=None, clock=time.monotonic):
    """1日分を集める。済んだレースは飛ばす（途中で止めても次に続きから）。

    戻り値は (新しく記録したレース数, その日の残りレース数)。
    """
    path = os.path.join(out_dir, f'{day}.json')
    record = load(path)
    race_date = day.replace('-', '/')
    added = 0
    todo = [r for r in races if str(r['race_id']) not in record]
    for i, race in enumerate(todo):
        if deadline is not None and clock() > deadline:
            if added:
                save(path, record)
            return added, len(todo) - i
        rid = str(race['race_id'])
        try:
            horses = parse_race_horses(get(RACE_URL.format(race_id=rid)))
        except OSError as exc:
            print(f'  {rid} のレース結果を読めませんでした（次の回に回す）: {exc}', flush=True)
            continue
        if not horses:
            print(f'  {rid} のレース結果に出走馬がありません（db 未更新の可能性。次の回に回す）', flush=True)
            continue
        entry = {'distance': race.get('距離'), 'surface': race.get('馬場'), 'horses': {}}
        ok = True
        for num, horse_id in sorted(horses.items()):
            try:
                career = parse_career(get(HORSE_RESULT_URL.format(horse_id=horse_id)))
            except OSError as exc:
                print(f'  {horse_id} の競走成績を読めませんでした（{rid} は次の回に回す）: {exc}', flush=True)
                ok = False
                break
            entry['horses'][str(num)] = {'horse_id': horse_id,
                                         'prev': previous_runs(career, rid, race_date)}
        if ok:
            record[rid] = entry
            added += 1
    if added:
        save(path, record)
    return added, 0


def pending_days(by_date, out_dir=OUT_DIR):
    """まだ全レースを集め終えていない日（古い順）。"""
    days = []
    for day, races in sorted(by_date.items()):
        done = load(os.path.join(out_dir, f'{day}.json'))
        if any(str(r['race_id']) not in done for r in races):
            days.append(day)
    return days


def collect(days=None, budget=TIME_BUDGET_SECONDS, get=None, jra_dir=JRA_DIR, out_dir=OUT_DIR,
            clock=time.monotonic):
    by_date = jra_races_by_date(jra_dir)
    get = get or trends.Fetcher().get
    deadline = clock() + budget
    targets = days or pending_days(by_date, out_dir)
    total = 0
    for day in targets:
        races = by_date.get(day, [])
        if not races:
            print(f'{day}: data_jra に結果がありません', flush=True)
            continue
        added, left = collect_day(day, races, get, out_dir, deadline, clock)
        total += added
        print(f'{day}: {added} レースを記録' + (f'（残り {left} レースは次の回）' if left else ''), flush=True)
        if left:
            break
    return total


# ----------------------------------------------------------------------
# 集計
# ----------------------------------------------------------------------

def load_results(jra_dir=JRA_DIR):
    """data_jra/ から {race_id: (単勝, 着順, 単勝払戻, 複勝払戻)}。"""
    out = {}
    for races in jra_races_by_date(jra_dir).values():
        for race in races:
            odds, finish = {}, {}
            for h in race.get('horses', []):
                try:
                    num = int(h['馬番'])
                    odds[num] = float(h['単勝'])
                    finish[num] = int(h['着順'])
                except (KeyError, TypeError, ValueError):
                    continue
            pays = race.get('払戻') or {}
            win = {c['combination'][0]: c['yen'] for c in pays.get('単勝', []) if c.get('combination')}
            place = {c['combination'][0]: c['yen'] for c in pays.get('複勝', []) if c.get('combination')}
            odds = {k: v for k, v in odds.items() if k in finish}
            if len(odds) >= 5:
                out[str(race['race_id'])] = (odds, finish, win, place)
    return out


def load_all(out_dir=OUT_DIR):
    record = {}
    for path in sorted(glob.glob(os.path.join(out_dir, '*.json'))):
        record.update(load(path))
    return record


def category(distance, prev):
    """'新馬'（前走なし）／'初距離'（近5走の最長を超える）／'経験内'。"""
    if not prev:
        return '前走なし'
    return '初距離' if distance > max(d for d, _ in prev) else '経験内'


def band(pop):
    return '1〜3番人気' if pop <= 3 else ('4〜6番人気' if pop <= 6 else '7番人気〜')


def tally(record, results):
    """{(区分, 人気帯): [頭数, 勝ちの期待, 勝ち, 3着内の期待, 3着内, 単勝払戻, 複勝払戻, 勝ちの分散, 3着内の分散]}。"""
    out = defaultdict(lambda: [0.0] * 9)
    for rid, entry in record.items():
        if rid not in results or not entry.get('distance'):
            continue
        odds, finish, win_pay, place_pay = results[rid]
        total = sum(1 / v for v in odds.values())
        p_win = {k: (1 / v) / total for k, v in odds.items()}
        p_top3 = place_odds.top3_probabilities(odds)
        pops = {k: i + 1 for i, k in enumerate(sorted(odds, key=lambda k: odds[k]))}
        for num_text, horse in entry['horses'].items():
            num = int(num_text)
            if num not in odds:
                continue
            cat = category(entry['distance'], horse['prev'])
            won, top3 = finish[num] == 1, finish[num] <= 3
            pw, p3 = p_win[num], min(p_top3[num], 1.0)
            for key in ((cat, band(pops[num])), (cat, '全体')):
                a = out[key]
                a[0] += 1
                a[1] += pw
                a[2] += won
                a[3] += p3
                a[4] += top3
                a[5] += win_pay.get(num, 0) if won else 0
                a[6] += place_pay.get(num, 0) if top3 else 0
                a[7] += pw * (1 - pw)
                a[8] += p3 * (1 - p3)
    return out


def ratio_with_interval(actual, expected, variance):
    """実際÷期待と、その95%区間（正規近似）。"""
    if expected <= 0:
        return None, None, None
    half = 1.96 * math.sqrt(variance)
    return actual / expected, max(actual - half, 0) / expected, (actual + half) / expected


def render(record, results):
    rows = tally(record, results)
    races = sum(1 for rid in record if rid in results)
    lines = [f'# 初めての距離の成績（{races}レース。単勝オッズから見込める数との比）', '',
             '| 区分 | 人気 | 頭数 | 勝ち 実際÷期待（95%区間） | 3着内 実際÷期待（95%区間） | 単勝回収率 | 複勝回収率 |',
             '|---|---|---|---|---|---|---|']
    for cat in ('初距離', '経験内', '前走なし'):
        for b in ('1〜3番人気', '4〜6番人気', '7番人気〜', '全体'):
            a = rows.get((cat, b))
            if not a or not a[0]:
                continue
            n = int(a[0])
            w = ratio_with_interval(a[2], a[1], a[7])
            t = ratio_with_interval(a[4], a[3], a[8])
            lines.append(f'| {cat} | {b} | {n} | {w[0]:.2f}（{w[1]:.2f}〜{w[2]:.2f}） | '
                         f'{t[0]:.2f}（{t[1]:.2f}〜{t[2]:.2f}） | {a[5] / n:.1f}% | {a[6] / n:.1f}% |')
    lines += ['', '「初距離」と「経験内」を同じ人気帯で比べる。人気馬は単勝オッズからの3着内の見込みが'
              '高めに出るので、絶対値ではなく両者の差で読む。判断の目安は、1〜3番人気の初距離が'
              '3着内で約160頭、勝ちで約740頭（`docs/決定ログ.md` 2026-11-29）。']
    return '\n'.join(lines)


# ----------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    sub = parser.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('collect', help='まだ集めていない日を古い順に集める')
    c.add_argument('--date', action='append', help='その日だけ（YYYY-MM-DD。複数可）')
    c.add_argument('--minutes', type=float, default=TIME_BUDGET_SECONDS / 60, help='時間の上限（分）')
    sub.add_parser('analyze', help='data_jra の結果と突き合わせる')
    args = parser.parse_args(argv)
    if args.cmd == 'collect':
        n = collect(days=args.date, budget=args.minutes * 60)
        print(f'合計 {n} レースを記録')
        return 0
    print(render(load_all(), load_results()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
