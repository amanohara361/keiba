#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""過去の検算ページ（docs/history/）を、保存済みの記録から作り直すツール。

日ごとのページは検算のたびに check.py が書く。これは、見た目を変えたときの作り直しと、
昔の日のページ作りに使う。data/bets/ と data/checks/ を読むだけで、記録は書き換えない。

  python view_bets.py --date 2026-08-12            docs/history/2026-08-12.html に書く
  python view_bets.py --all                        記録のある日をすべて作り直す
  python view_bets.py --date 2026-08-12 --out x.html  出力先を指定する

その日の検算が複数回走っていた場合、**最後の検算**の判定を表示する。
"""

import argparse
import os
import re
import sys
from datetime import date

import bets
import report_html


def main(argv=None):
    parser = argparse.ArgumentParser(description='過去の買い目・検算結果をHTMLで見返す')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--date', help='対象日 (YYYY-MM-DD)')
    group.add_argument('--all', action='store_true', help='data/bets/ にあるすべての日')
    parser.add_argument('--out', help='出力先（--date のとき）。省略時は docs/history/YYYY-MM-DD.html')
    args = parser.parse_args(argv)

    if args.all:
        days = [date.fromisoformat(name[:-5]) for name in sorted(os.listdir(bets.BETS_DIR))
                if re.fullmatch(r'\d{4}-\d{2}-\d{2}\.json', name)]
    else:
        days = [date.fromisoformat(args.date)]
    for day in days:
        page = report_html.render_history(day)
        path = report_html.save(page, args.out) if args.out else report_html.save_day(page, day)
        print(f'書き出しました: {path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
