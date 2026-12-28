#!/usr/bin/env python3
"""毎朝の修理キック（全般）が最初に読む一覧。直すものを出すだけで、直しはしない。

「おかしい」と知らせるメールで止まらず、原因を調べて直すところまで回すための入口（docs/修理キック全般手順.md）。
見るもの:
  run   main での GitHub Actions の失敗。同じワークフローが後で成功していれば「回復」とし、直す対象にしない
  laps  data/jra_laps/ にある、使えない行（読み取りの不具合の疑い）
  nar   今日の地方カードが無い
調べた結果「直せない・直さなくてよい」と決めたものは data/repair_known.json に理由つきで書く（毎朝同じものを調べ直さない）。

使い方:
  python repair_scan.py [--hours 26]     # JSON を出す。直すものがあれば終了コード1、点検できない所があれば2
"""
import argparse
import datetime
import glob
import json
import os
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
KNOWN = os.path.join(ROOT, 'data', 'repair_known.json')
LAP_DIR = os.path.join(ROOT, 'data', 'jra_laps')
RUNS = 'repos/amanohara361/keiba/actions/runs?branch=main&per_page=100&page={page}&created=%3E%3D{since}'
FAILED = ('failure', 'timed_out', 'startup_failure')
IGNORED = ('pages build and deployment',)      # GitHub が自動で回すもので、予想には使わない


def load_known(path=KNOWN):
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as f:
        return json.load(f).get('items') or {}


def _api(path):
    """gh で読む。Routine では gh が使えないことがあるので、公開リポジトリとして直接も試す。"""
    try:
        res = subprocess.run(['gh', 'api', path], capture_output=True, text=True, timeout=60)
        if res.returncode == 0:
            return json.loads(res.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    req = urllib.request.Request('https://api.github.com/' + path, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=60) as response:
        return json.load(response)


def fetch_runs(since, api=_api):
    runs = []
    for page in range(1, 11):
        got = api(RUNS.format(page=page, since=since.strftime('%Y-%m-%dT%H:%M:%SZ')))['workflow_runs']
        runs += got
        if len(got) < 100:
            return runs
    raise RuntimeError('実行記録が1000件を超え、全部は読めていない')


def failed_runs(runs):
    """失敗した実行を (直す対象, 回復済み) に分ける。同じ原因の連続失敗は、ワークフローごとに最新の1件にまとめる。"""
    latest, recovered = {}, []
    for run in sorted(runs, key=lambda r: r['created_at'], reverse=True):
        name = run['name']
        if name in IGNORED or run.get('conclusion') not in FAILED + ('success',):
            continue
        ok = run['conclusion'] == 'success'
        item = {'key': f"run:{run['id']}", 'what': f"{name} が失敗", 'at': run['created_at'], 'url': run['html_url']}
        if name not in latest:
            latest[name] = None if ok else dict(item, failures=1)
        elif not ok:
            if latest[name] is None:
                recovered.append(item)
            else:
                latest[name]['failures'] += 1
    return [v for v in latest.values() if v], recovered


def bad_laps(lap_dir=LAP_DIR):
    out = []
    for path in sorted(glob.glob(os.path.join(lap_dir, '*.json'))):
        with open(path, encoding='utf-8') as f:
            race = json.load(f)
        bad = [h for h in race['horses'] if not h.get('usable')]
        if bad:
            out.append({'key': f"laps:{race['race_id']}", 'url': race.get('source'),
                        'what': f"{race.get('race') or race['race_id']} の各馬ラップ {len(race['horses'])}頭中{len(bad)}頭が使えない",
                        'reasons': sorted({c for h in bad for c in h.get('checks') or ['読めない']})})
    return out


def nar_missing(day):
    import nar_card
    state, detail = nar_card.gate(day)
    if state != nar_card.GATE_MISSING:
        return []
    return [{'key': f'nar:{day.isoformat()}', 'what': f'{day.isoformat()} の地方カードが無い（{detail}）'}]


def scan(now, hours, known=None, api=_api):
    known = load_known() if known is None else known
    todo, recovered, errors = [], [], []
    jst = now.astimezone(datetime.timezone(datetime.timedelta(hours=9)))
    checks = {
        'run': lambda: failed_runs(fetch_runs(now - datetime.timedelta(hours=hours), api)),
        'laps': lambda: (bad_laps(), []),
        'nar': lambda: (nar_missing(jst.date()), []),
    }
    for name, check in checks.items():
        try:                                   # 1つ点検できなくても、ほかの点検は続ける
            found, healed = check()
        except Exception as exc:
            errors.append(f'{name}: 点検できない（{type(exc).__name__}: {exc}）')
            continue
        todo += [i for i in found if i['key'] not in known]
        recovered += healed
    return {'verdict': 'REPAIR' if todo else 'UNKNOWN' if errors else 'OK',
            'todo': todo, 'recovered': recovered, 'errors': errors}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--hours', type=float, default=26, help='何時間前までの実行記録を見るか')
    args = ap.parse_args(argv)
    report = scan(datetime.datetime.now(datetime.timezone.utc), args.hours)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return {'OK': 0, 'REPAIR': 1, 'UNKNOWN': 2}[report['verdict']]


if __name__ == '__main__':
    sys.exit(main())
