#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""カードの事実を1レース1表にまとめて出す（2026-12-15 ユーザー承認「進めていいよ」）。

朝の印付けのサブエージェントは、追い切りの段階・乗り替わり・斤量の増減・今日の馬場の成績・
逃げ候補を、カードの JSON から手で拾って note に写していた。写す途中で落ちる
（週次検証 12-14週：オリオンS5・師走S3・中日新聞杯10 の追い切りB・乗り替わり、
中日新聞杯は談話が14頭分あったのに「comments なし」と書いた）。
ユーザー指摘「メソッドが分厚くなりすぎて、把握しきれてないんじゃないの？」。

ここで機械が表にし、メインのセッションがサブエージェントにそのまま渡す。
サブエージェントは事実を写さず、表を見て判断（印・勝率・切る理由）だけを書く。
**判断はしない。** 並べるだけ。外部ライブラリは使わない。中央のカードだけ（地方は形が違う）。

使い方:
    python facts_sheet.py 2026-12-20                 # 候補レース全部
    python facts_sheet.py 2026-12-20 --venue 中山     # 開催場ごと（サブエージェント1つ分）
    python facts_sheet.py 2026-12-20 202606050811    # レースを指定
"""

import argparse
import json
import os
import sys
from datetime import date

import bet_rebuild
import kaiko
import unlucky
import unmarked_check as uc

ROOT = os.path.dirname(os.path.abspath(__file__))
CARDS_DIR = os.path.join(ROOT, 'data', 'cards')
LEADER_TOP = 3
GOINGS = ['良', '稍重', '重', '不良']


def load_card(day, cards_dir=CARDS_DIR):
    path = os.path.join(cards_dir, f'{day.isoformat()}.json')
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _rec(rec):
    return '-'.join(str(x) for x in rec) if rec else '—'


def going_text(entry, going, surface=None):
    """今日の馬場が分かればその成績、分からなければ4つ全部。今回と同じ芝ダの成績だけを出す。"""
    gr, split = uc.going_record_for(entry, surface)
    g = uc._full_going(going) if going else None
    if entry.get('going_record_partial'):
        # スポーツナビ由来は直近の数走しか数えていない（12-19・20 は1頭平均1.5走）。「経験なし」と読ませない。
        return (f'{g} {_rec(gr.get(g)) if gr.get(g) else "不明"}（一部の走りだけ・通算は不明）' if g
                else '一部の走りだけ（通算は不明）')
    # 芝ダ別が無い古いカードは、混ざっていることが分かるように書く。
    head = f'{"ダート" if surface == "ダ" else surface}の' if split else ''
    tail = '' if split or not gr else '（芝ダ込み）'
    if g:
        return f'{head}{g} {_rec(gr.get(g)) if gr.get(g) else "経験なし"}{tail}'
    text = ' '.join(f'{k} {_rec(gr.get(k))}' for k in GOINGS if gr.get(k))
    return f'{head}{text}{tail}' if text else ''


def kinryo_text(entry):
    now = _num(entry.get('kinryo'))
    recent = entry.get('recent') or []
    prev = _num(recent[0].get('kinryo')) if recent else None
    if now is None:
        return '—'
    if prev is None:
        return f'{now:g}'
    d = now - prev
    return f'{now:g}（前走{prev:g}、{d:+g}）' if d else f'{now:g}（前走と同じ）'


def jockey_text(entry):
    now = entry.get('jockey') or '—'
    recent = entry.get('recent') or []
    prev = recent[0].get('jockey') if recent else None
    if prev and now != '—' and uc._jockey_name(prev) != uc._jockey_name(now):
        return f'{now}（乗り替わり：前走{prev}）'
    return now


def oikiri_text(entry):
    o = entry.get('oikiri') or {}
    if not o.get('rank'):
        return '記録なし'
    return f'{o["rank"]}（{o.get("critic") or ""}）'


def last3f_ranks(card_race, surface):
    best = {e.get('umaban'): uc.best_last3f(e, surface) for e in card_race.get('entries') or []}
    vals = [v for v in best.values() if v is not None]
    return {k: (v, 1 + sum(1 for x in vals if x < v)) for k, v in best.items() if v is not None}


def blinker_text(entry):
    ch = entry.get('blinker_change')
    if ch == 'on':
        return 'ブリンカー今回から着用'
    if ch == 'off':
        return 'ブリンカー今回は外す'
    return 'ブリンカー着用継続' if entry.get('blinker') else ''


def comments_count(card_race):
    c = card_race.get('comments')
    if isinstance(c, dict):
        return len(c.get('by_umaban') or {})
    n = sum(1 for e in card_race.get('entries') or [] if e.get('comments') or e.get('comment'))
    return n


def leader_lines(card_race):
    pc = card_race.get('pace_candidates') or {}
    top = pc.get('top') or []
    out = []
    for i, t in enumerate(top[:LEADER_TOP], 1):
        corners = '・'.join(t.get('first_corners') or [])
        notes = '、'.join(t.get('notes') or [])
        out.append(f'  {i}. {t.get("umaban")} {t.get("name", "")}（直近の初角 {corners}）'
                   + (f' {notes}' if notes else ''))
    return out


def race_sheet(card_race, odds=None):
    """1レース分の表（文字列）。odds は {馬番: 単勝}（人気の並べ替えに使うだけ）。"""
    today = uc.today_conditions(card_race)
    surface = uc._surface_key(today.get('surface'))
    going = today.get('going')
    ranks = last3f_ranks(card_race, surface) if surface else {}
    lines = [f'【カードの事実（機械・facts_sheet.py）】{card_race.get("venue", "")}'
             f'{card_race.get("race_no", "")}R {card_race.get("name", "")} '
             f'{today.get("surface") or ""}{today.get("distance") or ""} 馬場 {going or "未発表"}']
    lines.append(f'逃げ候補の上位{LEADER_TOP}頭（pace_candidates。実際の逃げ馬が上位3頭に入ったのは12-02〜12-13で15/23）:')
    lines += leader_lines(card_race) or ['  （カードに無い）']
    n_comments = comments_count(card_race)
    lines.append(f'談話（comments）：{n_comments}頭分' if n_comments else '談話（comments）：カードに無い')
    entries = sorted(card_race.get('entries') or [], key=lambda e: e.get('umaban') or 0)
    odds = odds or {}
    for e in entries:
        u = e.get('umaban')
        parts = [f'{u} {e.get("name", "")}']
        if odds.get(u):
            parts.append(f'単勝{odds[u]:g}')
        parts.append(f'斤量{kinryo_text(e)}')
        parts.append(f'騎手 {jockey_text(e)}')
        parts.append(f'追い切り{oikiri_text(e)}')
        g = going_text(e, going, today.get('surface'))
        if g:
            parts.append(f'馬場 {g}')
        if u in ranks:
            v, r = ranks[u]
            parts.append(f'近5走の最速上がり{v:.1f}（出走馬{r}位）')
        b = blinker_text(e)
        if b:
            parts.append(b)
        lines.append('- ' + '｜'.join(parts))
    notes = kaiko.sheet_lines(card_race)
    if notes:
        lines.append('重賞の回顧（kaiko.py。新しい順・古いものも全部。使い方は docs/朝タスク手順.md「重賞の回顧」）:')
        lines += notes
    losses = unlucky.sheet_lines(card_race)
    if losses:
        lines.append('前走が「不利の重なった負け」の馬（unlucky.py。数字だけで拾ったもの・未検証。'
                     '使い方は docs/朝タスク手順.md「不利の重なった負け」）:')
        lines += losses
    return '\n'.join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description='カードの事実を1レース1表にまとめる')
    ap.add_argument('date', help='YYYY-MM-DD')
    ap.add_argument('race_ids', nargs='*')
    ap.add_argument('--venue', help='開催場（中山・阪神など）')
    args = ap.parse_args(argv)
    day = date.fromisoformat(args.date)
    try:
        card = load_card(day)
    except (OSError, ValueError) as exc:
        print(f'カードが読めません：{exc}', file=sys.stderr)
        return 1
    ref = bet_rebuild.load_reference_odds(day)
    races = card.get('races', [])
    if args.race_ids:
        races = [r for r in races if str(r.get('race_id')) in set(args.race_ids)]
    else:
        races = [r for r in races if r.get('candidate')]
    if args.venue:
        races = [r for r in races if r.get('venue') == args.venue]
    if not races:
        print('対象レースがありません', file=sys.stderr)
        return 1
    losses = unlucky.index()
    for r in races:
        odds = (ref.get(str(r.get('race_id'))) or {}).get('win_odds')
        kaiko.attach(r, day.isoformat())
        unlucky.attach(r, day.isoformat(), losses)
        print(race_sheet(r, odds))
        print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
