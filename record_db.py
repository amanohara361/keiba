#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""検算とオッズの記録を、クラウドのデータベース（Cloudflare D1）にも写す。

## なぜこれがあるか（新システム移行の段階2。docs/決定ログ.md 2026-12-28）

検算とオッズの記録は1日に何度も書くのに git の commit で保存しているので、push の衝突や
順番待ちが起きる。置き場をデータベースへ移すため、まず git と並走させて中身の一致を確かめる。

## 何をするか

- `sync`   … git にある記録（`data/checks/`・`data/place_odds/`・`data/morning_odds/`）を DB に写す。
             何度走らせても同じ結果になるので、1回失敗しても次の回が埋める。
- `verify` … DB から読み戻し、git と1行ずつ比べる。食い違えば終了コード1。

**git の記録・検算・買い目・メールには触らない。** 検算が終わった後に別のワークフロー
（`record_db.yml`）で動くので、ここが転んでも検算は変わらない。

## DB の1行

    kind       … check / place_odds / morning_odds
    day        … 対象日 YYYY-MM-DD
    at         … その値を取った時刻（checked_at / taken_at / fetched_at）
    race_id    … レース。検算の回そのものの行だけは空文字で、payload にその回のレースの並びが入る
    payload    … 中身（JSON）

`data/place_odds/` は git では最初と最後の2回分しか残らないが、DB には読むたびの値がすべて残る。

GitHub Actions の中だけで動く（身分証を GitHub から受け取るため）。外部ライブラリは使わない。
"""

import argparse
import glob
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
JST = timezone(timedelta(hours=9))

# 受け口（record_db/）の URL。空のあいだは何もしない。合言葉ではないので公開されてよい。
DB_URL = 'https://keiba-record-db.amanohara.workers.dev'
AUDIENCE = 'keiba-record-db'
UA = 'keiba-record-db'

MAX_BYTES = 400_000      # 1回に送る量。D1 の1変数の上限 2MB より十分小さく
TOKEN_SECONDS = 180      # 身分証は数分で切れるので、これより古ければ取り直す
TIMEOUT = 30
RETRIES = 3


class DbError(Exception):
    """DB に届かない・断られた。"""


# ----------------------------------------------------------------------
# git の記録 → 行
# ----------------------------------------------------------------------

def _row(kind, day, at, race_id, payload):
    return {'kind': kind, 'day': day, 'at': at, 'race_id': race_id, 'payload': payload}


def check_rows(day, history):
    for entry in history:
        head = {k: v for k, v in entry.items() if k != 'races'}
        head['race_ids'] = [r['race_id'] for r in entry['races']]
        yield _row('check', day, entry['checked_at'], '', head)
        for race in entry['races']:
            yield _row('check', day, entry['checked_at'], race['race_id'], race)


def place_odds_rows(day, record):
    for race_id, entry in record.items():
        for which in ('first', 'last'):
            snap = entry.get(which)
            if snap:
                yield _row('place_odds', day, snap['taken_at'], race_id,
                           {'start': entry.get('start'), **snap})


def morning_odds_rows(day, data):
    for race_id, race in data['races'].items():
        yield _row('morning_odds', day, data['fetched_at'], race_id, race)


SOURCES = {
    'check': ('checks', check_rows),
    'place_odds': ('place_odds', place_odds_rows),
    'morning_odds': ('morning_odds', morning_odds_rows),
}


def load_rows(kind, day, root=ROOT):
    """その日の git の記録を {(at, race_id): 行} で返す。ファイルが無ければ空。"""
    folder, to_rows = SOURCES[kind]
    path = os.path.join(root, 'data', folder, f'{day}.json')
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    return {(r['at'], r['race_id']): r for r in to_rows(day, data)}


def recorded_days(since, root=ROOT):
    """since 以降で、どれかの記録がある日。"""
    days = set()
    for folder, _ in SOURCES.values():
        for path in glob.glob(os.path.join(root, 'data', folder, '*.json')):
            days.add(os.path.basename(path)[:-len('.json')])
    return sorted(d for d in days if d >= since)


# ----------------------------------------------------------------------
# DB とのやりとり
# ----------------------------------------------------------------------

def github_token():
    """GitHub が実行ごとに発行する身分証（OIDC）。permissions の id-token: write が要る。"""
    try:
        url = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']
        secret = os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']
    except KeyError as exc:
        raise DbError('身分証を受け取れません（GitHub Actions の id-token: write が必要です）') from exc
    req = urllib.request.Request(f'{url}&audience={urllib.parse.quote(AUDIENCE)}',
                                 headers={'Authorization': f'Bearer {secret}'})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
        return json.load(res)['value']


class Client:
    def __init__(self, url, get_token=github_token, sleep=time.sleep):
        self.url = url.rstrip('/') + '/rows'
        self.get_token = get_token
        self.sleep = sleep
        self._token = None
        self._token_at = 0.0

    def _auth(self):
        if self._token is None or time.monotonic() - self._token_at > TOKEN_SECONDS:
            self._token = self.get_token()
            self._token_at = time.monotonic()
        return f'Bearer {self._token}'

    def _call(self, url, body=None):
        for attempt in range(1, RETRIES + 1):
            try:
                req = urllib.request.Request(url, data=body, headers={
                    'Authorization': self._auth(), 'User-Agent': UA,
                    'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
                    return json.load(res)
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode('utf-8', 'replace')[:300]
                error = DbError(f'HTTP {exc.code}: {detail}')
                if exc.code < 500 and exc.code != 429:
                    raise error from exc
            except (OSError, ValueError) as exc:
                error = DbError(f'届きません: {exc}')
            if attempt < RETRIES:
                self.sleep(5 * attempt)
        raise error

    def write(self, rows):
        """行を書き、実際に増えた・直った行数を返す。"""
        changed = 0
        for body in batches(rows):
            changed += self._call(self.url, body)['changed']
        return changed

    def read(self, kind, day):
        """その日の行を {(at, race_id): 中身} で返す。"""
        out, after = {}, ('', '')
        while True:
            query = urllib.parse.urlencode({'kind': kind, 'day': day,
                                            'after_at': after[0], 'after_race': after[1]})
            page = self._call(f'{self.url}?{query}')
            for r in page['rows']:
                after = (r['at'], r['race_id'])
                out[after] = json.loads(r['payload'])
            if not page['more']:
                return out


def batches(rows, max_bytes=MAX_BYTES):
    """行を、送る JSON（bytes）のかたまりに分ける。"""
    chunk, size = [], 0
    for row in rows:
        text = json.dumps({**row, 'payload': json.dumps(row['payload'], ensure_ascii=False,
                                                        separators=(',', ':'))},
                          ensure_ascii=False).encode('utf-8')
        if chunk and size + len(text) > max_bytes:
            yield b'[' + b','.join(chunk) + b']'
            chunk, size = [], 0
        chunk.append(text)
        size += len(text) + 1
    if chunk:
        yield b'[' + b','.join(chunk) + b']'


# ----------------------------------------------------------------------
# 写す・比べる
# ----------------------------------------------------------------------

def sync(client, days, root=ROOT):
    for day in days:
        for kind in SOURCES:
            rows = load_rows(kind, day, root)
            if rows:
                changed = client.write(rows.values())
                print(f'{day} {kind}: git {len(rows)}行 → DB で増えた・直った {changed}行')


def compare(kind, git, db):
    """食い違いの説明を並べて返す。一致していれば空。"""
    problems = []
    for key, row in git.items():
        if key not in db:
            problems.append(f'DB に無い: {key[0]} {key[1] or "（回の見出し）"}')
        elif db[key] != row['payload']:
            problems.append(f'中身が違う: {key[0]} {key[1] or "（回の見出し）"}')
    # オッズの git 側は上書きされるので、途中の回や取り直す前の値が DB にだけ残るのは正常。
    if kind == 'check':
        problems += [f'git に無い: {k[0]} {k[1] or "（回の見出し）"}' for k in db if k not in git]
    return problems


def verify(client, days, root=ROOT):
    """全部一致なら True。"""
    total, bad, extra = 0, 0, 0
    for day in days:
        for kind in SOURCES:
            git = load_rows(kind, day, root)
            db = client.read(kind, day)
            problems = compare(kind, git, db)
            total += len(git)
            bad += len(problems)
            if kind != 'check':
                extra += sum(1 for k in db if k not in git)
            for p in problems[:5]:
                print(f'  ✗ {day} {kind} {p}')
            if len(problems) > 5:
                print(f'  ✗ {day} {kind} ほか {len(problems) - 5}件')
    print(f'照合 {len(days)}日 {total}行：食い違い {bad}件'
          f'（DB にだけ残っている途中のオッズ {extra}行）')
    return bad == 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='検算とオッズの記録を DB に写し、git と比べる')
    parser.add_argument('cmd', choices=('sync', 'verify'))
    span = parser.add_mutually_exclusive_group()
    span.add_argument('--days', type=int, default=2, help='今日（JST）を含む直近の日数（既定2）')
    span.add_argument('--since', type=date.fromisoformat, help='この日以降の記録すべて YYYY-MM-DD')
    args = parser.parse_args(argv)

    url = os.environ.get('RECORD_DB_URL') or DB_URL
    if not url:
        print('DB の受け口の URL が未設定なので、何もしません（record_db/README.md）')
        return 0
    since = args.since or datetime.now(JST).date() - timedelta(days=args.days - 1)
    days = recorded_days(since.isoformat())
    if not days:
        print(f'{since} 以降の記録はありません')
        return 0
    try:
        client = Client(url)
        if args.cmd == 'sync':
            sync(client, days)
            return 0
        return 0 if verify(client, days) else 1
    except DbError as exc:
        print(f'エラー: DB {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
