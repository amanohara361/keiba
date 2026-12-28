#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""土日以外の中央開催（祝日・正月・振替）でも、オッズと結果の記録を残す。

## なぜこれがあるか（2026-12-27 ユーザー承認「記録も直して」）

`data/place_odds/`（発走前の単勝・複勝）は `check.yml` の中で記録している。`check.yml` が動くのは
土日と、買い目に中央のレースがある日だけなので、予想を頼まれなかった平日開催は何も残らない。
結果（`data_jra/`）は `bias.yml` の平日の便が拾うはずだったが、GitHub の schedule が日付をまたいで
遅れると「今日」＝翌日のカードを探して空振りする（2026-11-30 の結果が抜けた原因。起動は 14 時間半後の 12-01 12:05）。

## 何をするか（`weekday_record.yml` が呼ぶ `run`）

1. 平日（月〜金）の朝に起き、JRA 公式の開催選択を1回読む。その日の開催が無ければ、そこで終わる。
2. 開催があり、カードがまだ無ければ `card.yml` を対象日指定で起こし、できるのを待つ。
3. 決まった時刻まで眠り、`place_odds.snapshot` で全レースの単勝・複勝を記録して push する。
   待ちが長くなる分は、次の自分に引き継ぐ（1つのジョブは6時間まで）。

**印・買い目・メールには触らない。** 書くのは `data/place_odds/` と、同じオッズ表から計算する `data/rank_probs/` だけ（カードは `card.yml` が書く）。
買い目があって `check.yml` も記録している日は、直近の記録が新しければ読み直さない。

`bias-days` は、`bias.yml` の定時の便が「今日」に加えて、結果がまだ無い直近の開催日を拾うためのもの。

標準ライブラリだけで動く。
"""

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone

import follow
import place_odds

ROOT = os.path.dirname(os.path.abspath(__file__))
CARDS_DIR = os.path.join(ROOT, 'data', 'cards')
JRA_DIR = os.path.join(ROOT, 'data_jra')
ODDS_DIR = os.path.join(ROOT, 'data', 'place_odds')
JST = timezone(timedelta(hours=9))

WORKFLOW = 'weekday_record.yml'
CARD_WORKFLOW = 'card.yml'

# 記録する時刻（JST）。土日の記録（朝の予想の push 直後 07:20 ごろ・直前検算の 10:07〜15:07）にそろえる。
# 毎時 :07 に走る地方の検算と push がぶつからないよう、5分ずらす。
RECORD_TIMES = ('07:25', '10:12', '12:12', '13:12', '14:12', '15:12')
NEXT_DAY_HOUR = 21        # この時刻以降に起きたら、翌日の開催を見る（土日のカード作成 21:07 と同じ）
FRESH_MINUTES = 20        # これ以内に誰かが記録していれば読み直さない
RELAY_MINUTES = 290       # 1つのジョブが待つ上限。超える分は次の自分に引き継ぐ
CARD_WAIT_MINUTES = 40    # card.yml を1回待つ長さ（ふだんは10〜20分）
CARD_POLL_SECONDS = 60
LOOKBACK_DAYS = 7         # 結果の抜けをさかのぼる日数


# ----------------------------------------------------------------------
# 対象日とカード
# ----------------------------------------------------------------------

def target_day(now):
    return now.date() + timedelta(days=1) if now.hour >= NEXT_DAY_HOUR else now.date()


def is_weekday(day):
    """月〜金。土日は既存の定時（時計・朝の予想）が全部見ているので、ここでは扱わない。"""
    return day.weekday() < 5


def meeting_days():
    """JRA 公式の開催選択に載っている日 {YYYYMMDD}。載るのは今週の開催だけ。1ページ。"""
    import jra_card
    return set(jra_card.parse_menu(jra_card._post(jra_card.MENU_CNAME)))


def has_card(day, cards_dir=CARDS_DIR):
    """使えるカードがあるか。前日18時より前に作った暫定カード（docs/朝タスク手順.md 3）は無い扱い。"""
    if not place_odds.load_card_races(day, cards_dir):
        return False
    with open(os.path.join(cards_dir, f'{day.isoformat()}.json'), encoding='utf-8') as f:
        made = json.load(f).get('generated_at')
    try:
        made = datetime.fromisoformat(made)
    except (TypeError, ValueError):
        return False
    if made.tzinfo is None:
        made = made.replace(tzinfo=JST)
    evening = datetime(day.year, day.month, day.day, 18, tzinfo=JST) - timedelta(days=1)
    return made >= evening


# ----------------------------------------------------------------------
# 記録
# ----------------------------------------------------------------------

def last_record_at(day, out_dir=ODDS_DIR):
    """最後に記録した時刻。無ければ None。"""
    record = place_odds.load_record(os.path.join(out_dir, f'{day.isoformat()}.json'))
    taken = [datetime.fromisoformat(e['last']['taken_at']) for e in record.values() if e.get('last')]
    return max(taken) if taken else None


def remaining_times(day, now, last=None):
    """これから記録する時刻。過ぎた時刻の分がまだ記録されていなければ、いま1回記録してから残りを回る。"""
    times = [follow._post_time(day, t) for t in RECORD_TIMES]
    left = [t for t in times if t > now]
    passed = [t for t in times if t <= now]
    slack = timedelta(minutes=FRESH_MINUTES)
    if left and passed and (last is None or last < passed[-1] - slack):
        left.insert(0, now)
    return left


def _git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True)


def _branch():
    return os.environ.get('GITHUB_REF_NAME') or 'main'


def sync():
    """最新の main にそろえる。失敗しても手元の版で続ける。

    手元の変更を捨てるので、Actions の使い捨ての作業場所でだけ動く（人の作業場所では何もしない）。
    """
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return
    if _git('fetch', '-q', 'origin', _branch()).returncode == 0:
        _git('reset', '-q', '--hard', f'origin/{_branch()}')
    else:
        print('main を取り込めませんでした。手元の版で続けます', file=sys.stderr)


def push_record(day):
    """data/place_odds/ と data/rank_probs/ だけをコミットして push する。ほかの便とぶつかったら、その場でやり直す。"""
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return True
    _git('add', 'data/place_odds/', 'data/rank_probs/')
    if _git('diff', '--staged', '--quiet').returncode == 0:
        return True
    _git('commit', '-q', '-m', f'平日開催のオッズを記録: {day.isoformat()}')
    for _ in range(5):
        if _git('pull', '-q', '--rebase', 'origin', _branch()).returncode != 0:
            _git('rebase', '--abort')
        elif _git('push', '-q', 'origin', f'HEAD:{_branch()}').returncode == 0:
            return True
        time.sleep(5)
    print('::warning::記録を push できませんでした（次の回で取り直します）')
    return False


def _snapshot(day):
    """place_odds.py を別のプロセスで回す。長く眠るジョブなので、朝に読んだ JRA のリンクの控えを
    使い回さず、その時点の main のコードで読むため。"""
    subprocess.run([sys.executable, os.path.join(ROOT, 'place_odds.py'), 'snapshot',
                    '--date', day.isoformat()], cwd=ROOT, check=False)


def record_once(day, now, *, snapshot=_snapshot, pusher=push_record, out_dir=ODDS_DIR):
    """1回ぶんの記録。push まで済めば True。直前に check.yml が記録していれば読み直さずに True。"""
    before = last_record_at(day, out_dir)
    if before is not None and now - before < timedelta(minutes=FRESH_MINUTES):
        print(f'{before:%H:%M} の記録があるので読み直しません', flush=True)
        return True
    snapshot(day)
    after = last_record_at(day, out_dir)
    if after is None or after == before:
        print(f'::warning::{now:%H:%M} は1レースも読めませんでした', flush=True)
        return False
    return pusher(day)


def run(day, now, *, meetings=meeting_days, card_ready=has_card, dispatcher=follow.dispatch,
        recorder=record_once, last_record=last_record_at, syncer=sync, sleep=time.sleep, clock=None,
        relay_minutes=RELAY_MINUTES):
    """終了コードを返す。開催が無い日は何もせず 0。開催があるのに1回も記録できなければ 1。"""
    clock = clock or (lambda: datetime.now(JST))
    if not is_weekday(day):
        print(f'{day} は土日なので何もしません（土日の定時が記録する）')
        return 0
    if not remaining_times(day, now):
        print(f'{day} の記録の時刻は過ぎています')
        return 0
    deadline = now + timedelta(minutes=relay_minutes)

    ready = card_ready(day)
    if not ready:
        try:
            days = meetings()
        except Exception as exc:  # 予備の便がもう一度見るので、ここでは落とさない
            print(f'::warning::JRA 公式の開催選択を読めませんでした: {exc}')
            return 0
        if day.strftime('%Y%m%d') not in days:
            print(f'{day} は中央の開催がありません。何もしません')
            return 0
        print(f'{day} は中央の開催日です。カードを作ります', flush=True)
        for _ in range(2):   # 順番待ちの間に別の便に押し出されることがあるので、もう1回だけ起こす
            dispatcher(CARD_WORKFLOW, {'date': day.isoformat()})
            limit = clock() + timedelta(minutes=CARD_WAIT_MINUTES)
            while not ready and clock() < limit:
                sleep(CARD_POLL_SECONDS)
                syncer()
                ready = card_ready(day)
            if ready:
                break
        if not ready:
            print(f'::error::{day} のカードができませんでした（card.yml の実行記録を確かめる）')
            return 1

    tried = done = 0
    for t in remaining_times(day, clock(), last_record(day)):
        if t > deadline:
            wait = (deadline - clock()).total_seconds()
            if wait > 0:
                print(f'{deadline:%H:%M} まで待って、次の自分に引き継ぎます', flush=True)
                sleep(wait)
            return 0 if dispatcher(WORKFLOW, {'date': day.isoformat()}) else 1
        wait = (t - clock()).total_seconds()
        if wait > 0:
            print(f'{t:%H:%M} まで待ちます（{wait / 60:.0f}分）', flush=True)
            sleep(wait)
        syncer()
        tried += 1
        done += bool(recorder(day, clock()))
    print(f'{day} の記録を終わります（{tried}回中{done}回）')
    return 0 if done or not tried else 1


# ----------------------------------------------------------------------
# 結果の抜け
# ----------------------------------------------------------------------

def bias_days(today, cards_dir=CARDS_DIR, jra_dir=JRA_DIR, back=LOOKBACK_DAYS):
    """結果を取りに行く日（古い順）。今日は中央のカードがあれば必ず入れ、
    直近 back 日は、カードにある場の結果ファイルが1つでも無い日だけ入れる。"""
    out = []
    for n in range(back, -1, -1):
        day = today - timedelta(days=n)
        path = os.path.join(cards_dir, f'{day.isoformat()}.json')
        if not os.path.exists(path):
            continue
        if n == 0:
            out.append(day)
            continue
        with open(path, encoding='utf-8') as f:
            venues = {r.get('venue') for r in json.load(f).get('races', []) if r.get('venue')}
        have = {os.path.basename(p)[9:-5]
                for p in glob.glob(os.path.join(jra_dir, f'{day:%Y%m%d}_*.json'))}
        if venues - have:
            out.append(day)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description='土日以外の中央開催のオッズと結果の記録')
    sub = parser.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run', help='開催日なら、決まった時刻に単勝・複勝を記録する')
    r.add_argument('--date', help='対象日 YYYY-MM-DD（既定は今日。21時以降は翌日）')
    b = sub.add_parser('bias-days', help='結果を取りに行く日を YYYYMMDD で並べる（bias.yml 用）')
    b.add_argument('--today', help='今日の上書き YYYY-MM-DD（動作確認用）')
    args = parser.parse_args(argv)
    now = datetime.now(JST)
    if args.cmd == 'bias-days':
        today = date.fromisoformat(args.today) if args.today else now.date()
        print(' '.join(f'{d:%Y%m%d}' for d in bias_days(today)))
        return 0
    return run(date.fromisoformat(args.date) if args.date else target_day(now), now)


if __name__ == '__main__':
    sys.exit(main())
