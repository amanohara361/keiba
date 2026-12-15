#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""期限つきの宿題を週次レビューの冒頭に出す（2026-12-15）。

「12-08 に会話で判定する」（思考の深さ xhigh の観察期間）のような期限が、CLAUDE.md・決定ログの
文章の中にしか無く、12-08 と 12-15 の週次検証で2回とも拾い損ねた。ユーザー「いい加減にしてくれ」。
覚えておく方式をやめ、`data/deadlines.json` に1行ずつ置いて、週次レビュー（.md とメール）の冒頭に
「期限切れ」「7日以内が期限」を機械で出す。

宿題を足すとき・片付けたときは data/deadlines.json を直す（片付けたら done に日付と行き先を書く）。
外部ライブラリは使わない。
"""

import json
import os
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(ROOT, 'data', 'deadlines.json')
SOON_DAYS = 7


def load(path=PATH):
    try:
        with open(path, encoding='utf-8') as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return None
    items = []
    for it in raw.get('items', []):
        try:
            due = date.fromisoformat(it['due'])
        except (KeyError, TypeError, ValueError):
            continue
        items.append({'due': due, 'what': it.get('what', ''), 'source': it.get('source', ''),
                      'done': it.get('done')})
    return items


def report_lines(today, items):
    """冒頭に出す行。何も無ければ空。読めなかったら1行で知らせる。"""
    if items is None:
        return ['■ 期限つきの宿題：data/deadlines.json が読めません（直してください）']
    open_items = sorted((i for i in items if not i['done']), key=lambda i: i['due'])
    overdue = [i for i in open_items if i['due'] < today]
    soon = [i for i in open_items if today <= i['due'] <= today + timedelta(days=SOON_DAYS)]
    lines = []
    if overdue:
        lines.append(f'■ 期限切れの宿題 {len(overdue)}件（data/deadlines.json）')
        lines += [f'  - {i["due"]}（{(today - i["due"]).days}日超過）{i["what"]}［{i["source"]}］'
                  for i in overdue]
    if soon:
        lines.append(f'■ 7日以内が期限の宿題 {len(soon)}件')
        lines += [f'  - {i["due"]} {i["what"]}［{i["source"]}］' for i in soon]
    return lines
