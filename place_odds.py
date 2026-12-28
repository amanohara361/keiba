#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中央の全レースの単勝・複勝オッズを発走前に記録し、複勝の「割安・割高」を後で測る（2026-11-29）。

## なぜこれがあるか

2026-11-29 のジャパンCで、オンブズマンが単勝は1番人気（4.8倍）なのに複勝は3〜4番人気
（2.0〜2.6倍）だった。単勝と複勝で市場の見方がずれている馬に、勝つヒントがあるのでは
という話になった（Hausch・Ziemba らが米国で示した「単勝プールから複勝の割安を拾う」型）。

ところが手元の `data_jra/` には確定の単勝オッズと、3着内の馬の複勝払戻しか無い。
発走前の**全馬の**複勝オッズが無いので、「複勝が割安だった馬」を後から選べない。
そこで、直前検算（check.yml）が起動するたびに、その日の発走前の全レースについて
JRA 公式の単勝・複勝（馬番順）を読み、`data/place_odds/YYYY-MM-DD.json` に残す。
2〜3か月たまったら `analyze` で回収率を測る。

**記録と集計だけで、印・買い目・予想メソッドには触らない。** 使うかどうかは、
集計の結果を見てから会話で決める（`docs/決定ログ.md` 2026-11-29）。

## 記録の形

    {"<race_id>": {"start": "15:40",
                   "first": {"taken_at": "...", "updated": "7時37分",
                             "horses": {"8": [4.8, 2.0, 2.8], ...}},
                   "last":  {...同じ形。発走前で最後に読んだもの...}}}

horses の値は [単勝, 複勝の下限, 複勝の上限]。取消などで数字が無いところは null。
first は最初に読めた回（朝）、last は発走前の最後の回で、起動するたびに上書きする。
発走時刻を過ぎたレースは読まない（発走後のページは確定値で、発走前の判断には使えない）。

## 使い方

    python3 place_odds.py snapshot                  # 今日の発走前の全レース
    python3 place_odds.py snapshot --date 2026-11-29 --now 2026-11-29T07:30
    python3 place_odds.py analyze                   # data/place_odds と data_jra を突き合わせる

外部ライブラリは使わない。
"""

import argparse
import glob
import json
import logging
import os
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import harville_check
import jra_official

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(ROOT, 'data', 'place_odds')
CARDS_DIR = os.path.join(ROOT, 'data', 'cards')
JRA_DIR = os.path.join(ROOT, 'data_jra')
JST = timezone(timedelta(hours=9))

# 検算のジョブは15分で打ち切られる。記録は検算のおまけなので、検算の時間を食わないよう
# 全体で3分を上限にし、超えたら残りのレースは次の回に回す。
TIME_BUDGET_SECONDS = 180

logger = logging.getLogger('place_odds')


# ----------------------------------------------------------------------
# 記録
# ----------------------------------------------------------------------

def load_card_races(day, cards_dir=CARDS_DIR):
    """その日の中央カードから [(race_id, 発走時刻 'HH:MM')] を発走順に返す。無ければ空。"""
    path = os.path.join(cards_dir, f'{day.isoformat()}.json')
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    races = data.get('races', []) if isinstance(data, dict) else data
    out = []
    for r in races:
        if not isinstance(r, dict) or r.get('org', 'jra') != 'jra':
            continue
        rid, start = str(r.get('race_id') or ''), r.get('start_time')
        if len(rid) == 12 and rid.isdigit() and start:
            out.append((rid, start))
    return sorted(out, key=lambda x: (x[1], x[0]))


def snapshot_of(parsed, taken_at):
    """jra_official.parse_win の戻り値を、記録の形に縮める。"""
    horses = {}
    for num, h in sorted(parsed['horses'].items()):
        horses[str(num)] = [h.get('win'), h.get('place_min'), h.get('place_max')]
    return {'taken_at': taken_at.isoformat(timespec='minutes'),
            'updated': parsed.get('updated'),
            'horses': horses}


def has_odds(snap):
    return any(v[0] is not None and v[1] is not None for v in snap['horses'].values())


def load_record(path):
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def snapshot(day, now, fetcher=None, cards_dir=CARDS_DIR, out_dir=OUT_DIR,
             budget=TIME_BUDGET_SECONDS, clock=time.monotonic, keep=None):
    """発走前の全レースを読み、記録を更新する。戻り値は (読めた数, 対象の数, 書いたパス or None)。

    keep に辞書を渡すと、読めたページの中身を {race_id: (発走時刻, 読んだ中身)} で入れる
    （着順別の率 `rank_probs` が、同じページを取り直さずに使うため）。
    """
    fetch = fetcher or jra_official.fetch_win
    races = load_card_races(day, cards_dir)
    path = os.path.join(out_dir, f'{day.isoformat()}.json')
    record = load_record(path)
    started_at = clock()
    targets = [(rid, st) for rid, st in races
               if datetime.combine(day, datetime.strptime(st, '%H:%M').time(), JST) > now]
    got = 0
    for i, (rid, start) in enumerate(targets):
        if clock() - started_at > budget:
            logger.warning('時間の上限（%d秒）に達したので、残り %d レースは次の回に回します',
                           budget, len(targets) - i)
            break
        try:
            parsed = fetch(rid)
        except jra_official.JraFetchError as exc:
            # 通信そのものが届かない。残りのレースも同じなので打ち切る。
            logger.warning('JRA 公式に届かないため記録を打ち切ります: %s', exc)
            break
        except jra_official.JraError as exc:
            logger.info('%s は読めませんでした（発売前など）: %s', rid, exc)
            continue
        snap = snapshot_of(parsed, now)
        if not has_odds(snap):
            continue
        entry = record.setdefault(rid, {'start': start})
        entry['start'] = start
        entry.setdefault('first', snap)
        entry['last'] = snap
        if keep is not None:
            keep[rid] = (start, parsed)
        got += 1
    if got:
        os.makedirs(out_dir, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(record, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write('\n')
        return got, len(targets), path
    return got, len(targets), None


# ----------------------------------------------------------------------
# 集計
# ----------------------------------------------------------------------

# 指標＝「単勝オッズから Harville で出した3着内の確率 × 複勝の下限オッズ」。
# 1 を超えるほど「単勝の売れ方から見て複勝が割安」。下限を使うのは、払戻が下限を
# 下回ることは無いので、割安の判定を甘くしないため。
EDGE_BINS = (0.0, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 99.0)


def top3_probabilities(win_odds):
    """{馬番: 単勝} → {馬番: Harville の3着内確率}。"""
    p = harville_check.market_probabilities(win_odds)
    out = defaultdict(float)
    for order, prob in harville_check.top3_orders(p):
        for k in order:
            out[k] += prob
    return out


def load_results(jra_dir=JRA_DIR):
    """data_jra/ から {race_id: {'finish': {馬番: 着順}, 'place_pay': {馬番: 払戻円}}}。"""
    out = {}
    for path in sorted(glob.glob(os.path.join(jra_dir, '*.json'))):
        try:
            with open(path, encoding='utf-8') as f:
                races = json.load(f)
        except (OSError, ValueError):
            continue
        for race in races if isinstance(races, list) else races.get('races', []):
            finish = {}
            for h in race.get('horses', []):
                try:
                    finish[int(h['馬番'])] = int(h['着順'])
                except (KeyError, TypeError, ValueError):
                    continue
            pays = {}
            for c in (race.get('払戻') or {}).get('複勝', []):
                try:
                    pays[int(c['combination'][0])] = int(c['yen'])
                except (KeyError, IndexError, TypeError, ValueError):
                    continue
            if finish and pays:
                out[str(race['race_id'])] = {'finish': finish, 'place_pay': pays}
    return out


def collect_rows(records, results, which='last'):
    """記録と結果を突き合わせ、馬ごとに (指標, 3着内か, 複勝の払戻円) を返す。"""
    rows = []
    for rid, entry in records.items():
        res = results.get(rid)
        snap = entry.get(which)
        if not res or not snap:
            continue
        odds = {int(k): v for k, v in snap['horses'].items()
                if v[0] is not None and v[1] is not None and int(k) in res['finish']}
        if len(odds) < 5:
            continue
        probs = top3_probabilities({k: v[0] for k, v in odds.items()})
        for num, (win, pmin, _pmax) in odds.items():
            hit = res['finish'][num] <= 3
            rows.append((probs[num] * pmin, hit, res['place_pay'].get(num, 0) if hit else 0))
    return rows


def summarize(rows, bins=EDGE_BINS):
    """指標の帯ごとに (下端, 上端, 頭数, 3着内率, 複勝回収率) を返す。"""
    out = []
    for lo, hi in zip(bins, bins[1:]):
        sel = [r for r in rows if lo <= r[0] < hi]
        if not sel:
            continue
        n = len(sel)
        out.append((lo, hi, n, sum(r[1] for r in sel) / n, sum(r[2] for r in sel) / n))
    return out


def load_all_records(out_dir=OUT_DIR):
    records = {}
    for path in sorted(glob.glob(os.path.join(out_dir, '*.json'))):
        records.update(load_record(path))
    return records


def render(records, results):
    lines = ['# 複勝の割安・割高（単勝から Harville で出した3着内確率 × 複勝の下限）', '']
    for which, label in (('last', '発走前の最後の記録'), ('first', '最初の記録（朝）')):
        rows = collect_rows(records, results, which)
        races = len({rid for rid in records if rid in results and records[rid].get(which)})
        lines.append(f'## {label}（{races}レース・{len(rows)}頭）')
        if not rows:
            lines += ['', 'まだ突き合わせられる記録がありません。', '']
            continue
        lines += ['', '| 指標 | 頭数 | 3着内率 | 複勝回収率 |', '|---|---|---|---|']
        for lo, hi, n, hit, roi in summarize(rows):
            band = f'{lo:.1f}以上' if hi > 50 else f'{lo:.1f}〜{hi:.1f}'
            lines.append(f'| {band} | {n} | {hit * 100:.1f}% | {roi:.1f}% |')
        lines.append('')
    lines.append('指標が1を超える帯の回収率が、控除率（複勝20%）を超えて100%に届くかを見る。'
                 '頭数が数百に届くまでは、帯ごとの差は誤差の範囲として読む。')
    return '\n'.join(lines)


# ----------------------------------------------------------------------

def record_rank_probs(day, now, pages):
    """読んだページから、全頭の1〜8着以内率も記録する（2026-12-28）。失敗してもオッズの記録は残す。"""
    try:
        import rank_probs
        print(f'着順別の率を {rank_probs.record(day, now, pages)} レース記録')
    except Exception:  # noqa: BLE001 - おまけの記録で、本体（オッズの記録）を止めない
        logger.exception('着順別の率を記録できませんでした（オッズの記録には影響しません）')


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    sub = parser.add_subparsers(dest='cmd', required=True)
    snap = sub.add_parser('snapshot', help='今日の発走前の全レースの単勝・複勝を記録する')
    snap.add_argument('--date', help='対象日 YYYY-MM-DD（既定は今日・JST）')
    snap.add_argument('--now', help='現在時刻の上書き YYYY-MM-DDTHH:MM（JST。動作確認用）')
    sub.add_parser('analyze', help='記録と data_jra の結果を突き合わせて回収率を出す')
    args = parser.parse_args(argv)

    if args.cmd == 'snapshot':
        now = (datetime.strptime(args.now, '%Y-%m-%dT%H:%M').replace(tzinfo=JST)
               if args.now else datetime.now(JST))
        day = date.fromisoformat(args.date) if args.date else now.date()
        pages = {}
        got, total, path = snapshot(day, now, keep=pages)
        print(f'{day} 発走前 {total} レース中 {got} レースを記録'
              + (f' → {os.path.relpath(path, ROOT)}' if path else ''))
        record_rank_probs(day, now, pages)
        return 0
    print(render(load_all_records(), load_results()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
