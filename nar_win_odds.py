#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""地方の確定単勝を、公式から消える前に1か月1ファイルで保存する（2026-12-30 ユーザー「保存するようにしよう」）。

NAR 公式の月次オッズは約8か月しか残らない。結果のCSVは2010年分でも取れるが、オッズは後から復元できない。
材料がオッズに入っているかを大きな件数で測り直すために残す。

- `data/nar_win_odds/YYYYMM.csv.gz`（競馬場・年月日・R・馬番・確定単勝。約60KB）。帯広も含む。
- 週次レビュー（review.yml）から毎週動く。終わった月のうち、まだ無い月だけを取る（ふだんは月1回・1ファイル）。
  1回失敗しても、翌週また同じ月を取りに行く。
- 月の途中までのファイルや空のファイルは保存しない。ある月は上書きしない。

使い方: python nar_win_odds.py
"""

import csv
import gzip
import io
import os
import sys
import time
from datetime import date, timedelta

import nar

ODDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'nar_win_odds')
HEADER = ['競馬場', '年月日', 'R', '馬番', '確定単勝']
MONTHS_BACK = 7        # 公式に残るのは約8か月。それより前は取りに行かない
SETTLE_DAYS = 2        # 月が替わってから、月次ファイルの更新（毎日午前2時頃）を待つ日数
TAIL_DAYS = 5          # 月末からこの日数以内のレースが無ければ、途中のファイルとみなす
MIN_ROWS = 3000        # 実績は1か月 9,600〜14,100頭
WAIT = 3


def path_of(month, odds_dir=None):
    return os.path.join(odds_dir or ODDS_DIR, f'{month:%Y%m}.csv.gz')


def last_day(month):
    return (month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def missing_months(today, odds_dir=None):
    """終わった月のうち、まだ保存していない月（古い順）。"""
    out, month = [], today.replace(day=1)
    for _ in range(MONTHS_BACK):
        month = (month - timedelta(days=1)).replace(day=1)
        if today > last_day(month) + timedelta(days=SETTLE_DAYS) and not os.path.exists(path_of(month, odds_dir)):
            out.append(month)
    return out[::-1]


def problem(table, month):
    """保存してはいけない中身なら、その理由。"""
    days = [key[1] for key in table if key[1].startswith(f'{month:%Y%m}')]
    if len(days) < MIN_ROWS:
        return f'{len(days)}頭しか無い'
    if max(days) < f'{last_day(month) - timedelta(days=TAIL_DAYS):%Y%m%d}':
        return f'{max(days)} までしか無い'
    return None


def write(table, path):
    text = io.StringIO()
    out = csv.writer(text, lineterminator='\n')
    out.writerow(HEADER)
    for key, odds in sorted(table.items()):
        out.writerow([*key, odds])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        with gzip.GzipFile(filename='', fileobj=f, mode='wb', mtime=0) as gz:
            gz.write(text.getvalue().encode('utf-8'))
    os.replace(tmp, path)


def load(month, odds_dir=None):
    """{(競馬場, 年月日, R, 馬番): 確定単勝}。nar.parse_win_odds と同じ形。"""
    with gzip.open(path_of(month, odds_dir), 'rt', encoding='utf-8') as f:
        return {(r['競馬場'], r['年月日'], int(r['R']), int(r['馬番'])): float(r['確定単勝'])
                for r in csv.DictReader(f)}


def save_missing(today, fetch=None, odds_dir=None, wait=WAIT):
    """無い月を取って保存する。戻り値は (保存した月, 失敗の説明)。"""
    fetch = fetch or nar.monthly_win_odds
    saved, failed = [], []
    for i, month in enumerate(missing_months(today, odds_dir)):
        if i:
            time.sleep(wait)
        try:
            table = fetch(month)
        except nar.NarError as exc:
            failed.append(f'{month:%Y-%m}：取れない（{exc}）')
            continue
        reason = problem(table, month)
        if reason:
            failed.append(f'{month:%Y-%m}：{reason}ので保存しない')
            continue
        write(table, path_of(month, odds_dir))
        saved.append(f'{month:%Y-%m}')
    return saved, failed


def main():
    saved, failed = save_missing(nar.today_jst())
    print(f'地方の確定単勝：保存 {"・".join(saved) or "なし"}')
    for text in failed:
        print(f'::warning::地方の確定単勝 {text}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
