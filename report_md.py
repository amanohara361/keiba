#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check.py の検算結果を、日付ごとのMarkdownファイルとして書き出す。

docs/index.html（GitHub Pages）は「最新1回分」しか見られない設計だが、
GitHub上でリポジトリのファイルをそのまま見て回ったときに、data/bets/や
data/checks/の生JSONがコードとして表示されて読みにくい、という指摘を受けて
追加した（2026-08-29）。data/review/のweekly reviewと同じ発想で、日付ごとに
1ファイル残せば、過去分もGitHub上でそのまま読める。

report_html.py と同じ RaceVerdict から数字を取るだけで、判断には関与しない
（第13章の判断はしない、という check.py 全体の方針をそのまま引き継ぐ）。
"""

import os

import bet_builder
import conditions as conditions_module
import discipline
import rank_probs
import report_html

CHECKS_MD_DIR = os.path.join('data', 'checks_md')


def _status_label(verdict):
    if verdict.blocked:
        return '見送り（BLOCK）'
    if not verdict.race.bets:
        return '印のみ（買い目なし）'
    if verdict.warnings:
        return '要検討'
    return 'クリア'


def _rank_table(verdict, name_of):
    """全頭の勝率・連対率・複勝率（機械の計算。rank_probs）。出せないレースは空。"""
    rows = rank_probs.shown_rows(verdict)
    if not rows:
        return []
    lines = [f'着順別の率：{rank_probs.NOTE}', '', '| 印 | 馬番 | 馬名 | 勝率 | 連対率 | 複勝率 |', '|---|---|---|---|---|---|']
    for umaban, win, second, place in rows:
        lines.append(f'| {verdict.race.mark_of(umaban) or ""} | {umaban} | {name_of(umaban) or ""} '
                     f'| {win:.1%} | {second:.1%} | {place:.1%} |')
    return lines + ['']


def _race_section(verdict, card_names, prestart=None):
    race = verdict.race
    name_of = report_html._horse_name(verdict, card_names)
    shown_odds, odds_label, cond = report_html.bets_view(verdict, prestart)

    meta_bits = []
    if race.venue and race.race_no:
        meta_bits.append(f'{race.venue}{race.race_no}R')
    if cond.get('surface') and cond.get('distance'):
        meta_bits.append(f"{cond['surface']}{cond['distance']}m")
    if race.start_time:
        meta_bits.append(f'発走 {race.start_time}')
    meta_line = ' / '.join(meta_bits)

    lines = [f'## {race.name}', '']
    if meta_line:
        lines.append(f'{meta_line}')
    lines.append(f'状態: **{_status_label(verdict)}** / 勝負度: {race.confidence or "未評価"}')
    if race.subjective_hit_rate is not None:
        lines.append(f'主観的中率: {race.subjective_hit_rate:.0%}')
    if cond.get('going'):
        heavy = '（要注意）' if conditions_module.is_heavy(cond) else ''
        lines.append(f'馬場: {cond["going"]}{heavy}')
    lines.append('')

    marks = []
    for m in race.marks:
        nm = name_of(m['umaban'])
        marks.append(f'{m["mark"]}{m["umaban"]}{nm or ""}')
    if marks:
        lines.append('印: ' + ' '.join(marks))
        lines.append('')
    if race.win_probabilities:
        probs = sorted(race.win_probabilities.items(), key=lambda kv: -kv[1])
        lines.append('朝の勝率: ' + ' '.join(
            f"{race.mark_of(u) or ''}{u}:{p:.0%}" for u, p in probs))
        lines.append('')
        win_odds = {n: v[0] for n, v in (verdict.win_table or {}).items() if v and v[0]}
        blend = bet_builder.blend_line(
            race, win_odds, discipline.weight_withdrawals(race, verdict.entries))
        if blend:
            lines.append(blend)
            lines.append('')
    lines.extend(_rank_table(verdict, name_of))

    if race.bets:
        lines.append('| 券種 | 組み合わせ | 実オッズ | 金額 |')
        lines.append('|---|---|---|---|')
        for bet, odds_value in zip(race.bets, shown_odds):
            shown = f'{odds_value:.1f}倍' if odds_value else 'オッズ取得できず'
            lines.append(f'| {bet.type} | {bet.combination} | {shown} | {bet.stake}円 |')
        lines.append('')
        if odds_label is None:
            ev = verdict.expected_value
            ev_text = f'{ev:.2f}' if ev is not None else '-'
            lines.append(
                f'合成オッズ {verdict.composite:.2f}倍（基準{discipline.MIN_COMPOSITE_ODDS}倍）'
                f' / 期待値 {ev_text}（基準{discipline.MIN_EXPECTED_VALUE}）'
            )
        else:
            lines.append(odds_label)
        lines.append('')
    else:
        lines.append('買い目なし（勝負度Cまたは印のみ）')
        lines.append('')

    for f in verdict.blocks:
        lines.append(f'- **BLOCK** — {f.message}' + (f'（{f.remedy}）' if f.remedy else ''))
    for f in verdict.warnings:
        lines.append(f'- **WARN** — {f.message}' + (f'（{f.remedy}）' if f.remedy else ''))
    if not verdict.blocked and not verdict.warnings:
        if race.bets:
            lines.append('- 第13章の規律をすべてクリアしています')
        else:
            lines.append('- 見送り（買い目なし。規律クリアではない）')

    if getattr(verdict, 'bet_note', None):
        lines.append('')
        lines.append(f'買い目メモ: {verdict.bet_note}')
    if race.note:
        lines.append('')
        lines.append(f'メモ: {race.note}')

    lines.append('')
    return '\n'.join(lines)


def render(sheet, verdicts, now, prestart=None):
    day = sheet.date
    card_names = report_html._horse_names(sheet)

    blocked = [v for v in verdicts if v.blocked]
    orderable = [v for v in verdicts if v.race.bets and not v.blocked]

    lines = [
        f'# {day.isoformat()} 検算結果', '',
        f'対象 {len(verdicts)}レース / 購入 {len(orderable)}件 / {len(blocked)}件 BLOCK'
        f' / 検算時刻 {now:%H:%M} JST（買い目作成 {sheet.generated_at or "-"}）',
        '', '本検算は買い目設計の規律のみを見ています。印の判断には関与しません。', '',
    ]
    for v in verdicts:
        lines.append(_race_section(v, card_names, prestart))
    return '\n'.join(lines)


def render_missing(day, now):
    return (
        f'# {day.isoformat()} 検算結果\n\n'
        f'**朝の買い目が届いていません**（`data/bets/{day.isoformat()}.json` が見つかりません）\n\n'
        f'確認時刻 {now:%H:%M} JST\n'
    )


def path_for(day):
    return os.path.join(CHECKS_MD_DIR, f'{day.isoformat()}.md')


def save(md_text, path):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(md_text)
    return path
