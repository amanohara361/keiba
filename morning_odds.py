#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""朝の予想が見た単勝オッズを残す（2026-12-14〜、立て直し案の案5）。

朝の予想は「手元にあるうちで一番新しいオッズ」で市場推定勝率を出す（docs/朝タスク手順.md、2026-11-21〜）。
その値はこれまで note に時刻を書くだけで、数字は残っていなかった。そのため週次レビューで
「朝の主観が市場より上げた馬」を数えると、朝の後にオッズが下がった（人気が落ちた）だけの馬が
上げた馬に混じっていた（決定ログ 2026-12-14）。

使い方（朝の予想の最初に1回）:
    python morning_odds.py            # 今日（JST）の中央カードの全レース
    python morning_odds.py 2026-12-20

data/cards/YYYY-MM-DD.json のレースごとに JRA 公式の単勝を読み、
data/morning_odds/YYYY-MM-DD.json に {race_id: {source, updated, win_odds}} で書く。
取れなかったレースは書かない（週次レビューは前夜のカードの値で埋める。bet_rebuild.load_reference_odds）。
読んだ値は表にして出すので、朝の予想はこの値で市場推定勝率を出す。
**買い目・印には何も書かない。** data/bets と一緒にコミットする。
"""

import argparse
import json
import os
import sys
from datetime import date

import bets
import jra_official

ROOT = os.path.dirname(os.path.abspath(__file__))
CARDS_DIR = os.path.join(ROOT, 'data', 'cards')
OUT_DIR = os.path.join(ROOT, 'data', 'morning_odds')


def card_race_ids(day, cards_dir=CARDS_DIR):
    path = os.path.join(cards_dir, f'{day.isoformat()}.json')
    with open(path, encoding='utf-8') as f:
        card = json.load(f)
    races = card.get('races', []) if isinstance(card, dict) else card
    return [str(r['race_id']) for r in races if isinstance(r, dict) and r.get('race_id')]


def collect(race_ids, fetch=None):
    """{race_id: {source, updated, win_odds}} と、取れなかったレースの {race_id: 理由}。"""
    fetch = fetch or jra_official.fetch_win_once
    got, failed = {}, {}
    for race_id in race_ids:
        try:
            parsed = fetch(race_id)
        except jra_official.JraError as exc:
            failed[race_id] = str(exc)
            continue
        win = {str(n): h['win'] for n, h in sorted(parsed['horses'].items()) if h.get('win')}
        if not win:
            failed[race_id] = '単勝オッズがまだ出ていない'
            continue
        got[race_id] = {'source': 'jra_official', 'updated': parsed.get('updated'), 'win_odds': win}
    return got, failed


def write(day, races, fetched_at, out_dir=OUT_DIR):
    """同じ日にもう一度走らせたら、新しく取れたレースだけ上書きする（取れなかった分は前の値を残す）。"""
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f'{day.isoformat()}.json')
    data = {'date': day.isoformat(), 'fetched_at': fetched_at, 'races': {}}
    if os.path.exists(path):
        try:
            with open(path, encoding='utf-8') as f:
                data['races'] = json.load(f).get('races', {})
        except (OSError, ValueError):
            pass
    data['races'].update(races)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write('\n')
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description='朝の予想が見た単勝オッズ（JRA 公式）を残す')
    parser.add_argument('date', nargs='?', help='YYYY-MM-DD（既定は今日 JST）')
    args = parser.parse_args(argv)
    now = bets.now_jst()
    day = date.fromisoformat(args.date) if args.date else now.date()
    try:
        race_ids = card_race_ids(day)
    except (OSError, ValueError, KeyError) as exc:
        print(f'エラー: {day} の中央カードが読めません（{exc}）', file=sys.stderr)
        return 1

    got, failed = collect(race_ids)
    path = write(day, got, now.isoformat(timespec='seconds'))
    print(f'{day} 朝に見た単勝（JRA 公式）: {len(got)}/{len(race_ids)}レース → {os.path.relpath(path, ROOT)}')
    for race_id, r in got.items():
        odds = ' '.join(f'{n}:{v:g}' for n, v in r['win_odds'].items())
        print(f'{race_id} {r["updated"] or "時刻不明"}  {odds}')
    for race_id, reason in failed.items():
        print(f'{race_id} 取れず（カードの前夜の値を使う）: {reason}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
