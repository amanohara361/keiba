#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""検算ページに出す結果（着順・払戻・買い目の当たり外れ）を集める。

docs/history/results/YYYY-MM-DD.json だけを書く。ページ（report_html.py）はこれを
check_page.js で読んで重ねる。検算が書くファイルに触らないので、検算と同時に動いても
push がぶつからず、後の検算がページを描き直しても結果は消えない。

- 対象は SINCE 以降（ユーザー「前の日付までさかのぼらなくていい」2026-12-31）。
- 発走から WAIT_MINUTES 分たったレースだけを読む。一度取れたレースは取り直さない。
- 中央は data_jra/（bias.yml の蓄積）にあればそれを使い、無ければ race.netkeiba の結果ページを
  1レース1ページ読む。地方は公式CSV（当日は当日ファイル、過ぎた日は月次）を1回の実行で1度だけ読む。
- data/results/（週次レビューの確定結果）には書かない。成績の正本はそちら。

  python day_results.py            直近の日で、まだ結果の無いレースを埋める
  python day_results.py --date 2026-12-31
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import date, datetime, timedelta

import bets
import jra_bias
import nar
import results

logger = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(ROOT, 'docs', 'history', 'results')
SINCE = date(2026, 12, 31)
DAYS_BACK = 3        # 夜の便が抜けても、翌日以降の便が拾う
WAIT_MINUTES = 15    # 確定前に読まない（jra_bias.do_live と同じ）
REFUNDED = {'取消', '除外'}   # 買い目に入っていれば返還される


def load(day, out_dir=None):
    try:
        with open(os.path.join(out_dir or OUT_DIR, f'{day.isoformat()}.json'), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def due(sheet, done, now):
    """結果を取りに行くレース。発走時刻が無いレースは、日付が変わってから。"""
    out = []
    for race in sheet.races:
        if race.race_id in done:
            continue
        try:
            hh, mm = (int(x) for x in race.start_time.split(':'))
        except (AttributeError, ValueError):
            hh, mm = 23, 59
        post = datetime(sheet.date.year, sheet.date.month, sheet.date.day, hh, mm, tzinfo=bets.JST)
        if now >= post + timedelta(minutes=WAIT_MINUTES):
            out.append(race)
    return out


def from_data_jra(race_id, day, data_dir=None):
    """bias.yml が貯めた結果。無い・払戻がまだ無いときは None。"""
    folder = data_dir or jra_bias.DATA
    prefix = day.strftime('%Y%m%d') + '_'
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.startswith(prefix):
            continue
        with open(os.path.join(folder, name), encoding='utf-8') as f:
            for rc in json.load(f):
                if rc.get('race_id') == race_id and rc.get('払戻'):
                    return {'race_id': race_id, 'non_finishers': [], 'payouts': rc['払戻'],
                            'finishing_order': [{'rank': h['着順'], 'umaban': h['馬番'], 'name': h['馬名'],
                                                 'ninki': int(h['人気']) if str(h.get('人気')).isdigit() else None}
                                                for h in rc['horses']]}
    return None


def fetch_jra(race, day):
    # 買い目があるレースは、取消・除外の返還を見分けるため結果ページを読む（蓄積には着順の付いた馬しか無い）
    stored = from_data_jra(race.race_id, day)
    if stored and not race.bets:
        return stored
    try:
        return results.fetch_nk(race.race_id) or stored
    except Exception:
        if stored:
            return stored
        raise
    finally:
        time.sleep(1.5)   # サーバへの配慮


class NarSource:
    """公式CSVは全レース入りなので、1回の実行で1度だけ取る。単勝オッズ（約100MB）は取らない。"""

    def __init__(self):
        self.files = {}

    def __call__(self, race, day):
        # 月次ファイルの更新は毎日午前2時頃で、当日の結果は当日ファイルにしか無い（nar_csv.use_remote と同じ）
        today = day == nar.today_jst()

        def once(_kind, month):
            key = 'today' if today else (month.year, month.month)
            if key not in self.files:
                self.files[key] = nar.race_data(nar.DAILY) if today else nar.race_data(nar.MONTHLY, month)
            return self.files[key]
        return nar.results_for(race.race_id, fetcher=once, odds_fetcher=lambda month: {})


def summarize(race, result, blocked=False):
    """画面に出す形にする。blocked は発走前の最後の検算で止めたレース（買っていない）。"""
    out = {'cancelled': bool(result.get('cancelled')),
           'ranks': {str(h['umaban']): h['rank'] for h in result['finishing_order']},
           'out': {str(h['umaban']): h['status'] for h in result.get('non_finishers') or []},
           'top': [{'rank': h['rank'], 'umaban': h['umaban'], 'name': h.get('name') or '',
                    'mark': race.mark_of(h['umaban']) or '', 'ninki': h.get('ninki')}
                   for h in result['finishing_order'] if h['rank'] <= 3],
           'payouts': [] if result.get('cancelled') else [
               [kind, ('→' if kind in results.ORDERED_TYPES else '-').join(map(str, p['combination'])), p['yen']]
               for kind, rows in result['payouts'].items() for p in rows],
           'bets': []}
    if blocked:
        return out
    settled = results.settle(race, result)['bets']
    for bet, line in zip(race.bets, settled):
        refund = out['cancelled'] or any(out['out'].get(str(h)) in REFUNDED for h in bet.horses)
        out['bets'].append({'bet': line['bet'], 'stake': bet.stake,
                            'back': bet.stake if refund else line['payout'],
                            'label': '返還' if refund else '的中' if line['hit'] else '外れ'})
    return out


def update(day, now, jra=fetch_jra, nar_source=None, out_dir=None):
    """その日の結果を埋める。足した件数と、取れなかった件数を返す。"""
    sheet = bets.load_sheet(day)
    if sheet is None:
        return 0, 0
    done = load(day, out_dir)
    snaps = bets.load_prestart_snapshots(day)
    added = failed = 0
    for race in due(sheet, done, now):
        try:
            result = (nar_source or NarSource())(race, day) if race.org == 'nar' else jra(race, day)
        except Exception as exc:  # noqa: BLE001 - 1レースの失敗で残りを止めない
            logger.warning('%s %s: 結果を取れませんでした: %s', race.race_id, race.name, exc)
            failed += 1
            continue
        if not result or not (result['payouts'] or result.get('cancelled')):
            print(f'{race.race_id} {race.name}: まだ確定していません')
            continue
        done[race.race_id] = summarize(race, result, bool((snaps.get(race.race_id) or {}).get('blocked')))
        added += 1
        print(f'{race.race_id} {race.name}: 結果を記録')
    if added:
        folder = out_dir or OUT_DIR
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f'{day.isoformat()}.json'), 'w', encoding='utf-8') as f:
            json.dump(done, f, ensure_ascii=False, indent=1)
            f.write('\n')
    return added, failed


def main(argv=None):
    parser = argparse.ArgumentParser(description='検算ページに出す結果を集める')
    parser.add_argument('--date', help='対象日 (YYYY-MM-DD)。既定は直近の数日。')
    args = parser.parse_args(argv)
    now = datetime.now(bets.JST)
    days = ([date.fromisoformat(args.date)] if args.date
            else [d for d in (now.date() - timedelta(days=i) for i in range(DAYS_BACK)) if d >= SINCE])
    source = NarSource()
    added = failed = 0
    for day in days:
        a, f = update(day, now, nar_source=source)
        added, failed = added + a, failed + f
    print(f'結果を足したレース {added}件・取れなかったレース {failed}件')
    return 1 if failed else 0


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    sys.exit(main())
