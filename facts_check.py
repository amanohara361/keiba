#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""事実の表（facts_sheet.py）の大事な行を、◎の理由で扱ったかを確かめる（2026-12-22）。

12-16 から事実の表をサブエージェントに渡しているが、12-21週の深掘りでは乗り替わりの書き漏れが中央7Rで11件あった
（外れた◎2頭を含む：クリスマスローズS5、ディセンバーS15）。手順は「表を正とし note に写さない」とだけ言い、
表の行を判断に使ったかを確かめる所が無かった。

見るのは4種類：乗り替わり／今日の馬場の経験なし／斤量の増減2kg以上／ブリンカーの付け外し。
◎の win_reasons・fact_checks のどちらかで触れていれば「扱った」とする。
勝率を動かさない事実は fact_checks に理由を1行書く（win_reasons に入れると材料の集計が汚れるため分ける）。
欠けると make_bets.py --show が止める。**◎だけを見る**：買うのは◎の単複だけで、印の馬と partners 全部に当てると
1日40〜50件になり読まれない（12-12〜12-20 で確認。◎だけなら1Rに1件ほど）。
**触れたかだけを見る。中身が正しいか、当たるようになるかは分からない。** 中央だけ（facts_sheet と同じ）。
"""

import re
from datetime import date

import facts_sheet
import unmarked_check as uc

OK = 'ok'
BLOCK = 'block'
SINCE = date(2026, 12, 23)   # これより前の買い目ファイルは点検しない

KINRYO_LINE = 2.0
MIN_REASON = 5   # fact_checks の「済み」だけの記入を通さない

_GOING = r'(?:稍重|稍|不良|道悪|馬場|良|重(?!賞))'
_FIRST = r'(?:経験なし|経験が?無|経験がな|未経験|初めて|初の|走ったことが)'
_GOING_FIRST = re.compile(f'{_GOING}.{{0,12}}{_FIRST}|{_FIRST}.{{0,8}}{_GOING}|初(?:道悪|稍重|重馬場|不良)')


def key_facts(entry, card_race):
    """[(種類, 表の文), ...]。扱ったかを確かめる事実だけ。"""
    out = []
    jockey = facts_sheet.jockey_text(entry)
    if '乗り替わり' in jockey:
        out.append(('乗り替わり', f'騎手 {jockey}'))
    today = uc.today_conditions(card_race)
    going, surface = today.get('going'), today.get('surface')
    if going and entry.get('going_record') and '経験なし' in facts_sheet.going_text(entry, going, surface):
        out.append(('馬場', f'今日の{uc._full_going(going)}は経験なし'))
    now = facts_sheet._num(entry.get('kinryo'))
    recent = entry.get('recent') or []
    prev = facts_sheet._num(recent[0].get('kinryo')) if recent else None
    if now is not None and prev is not None and abs(now - prev) >= KINRYO_LINE:
        out.append(('斤量', f'斤量{facts_sheet.kinryo_text(entry)}'))
    if entry.get('blinker_change') in ('on', 'off'):
        out.append(('ブリンカー', facts_sheet.blinker_text(entry)))
    return out


def _mentions(kind, entry, text):
    if kind == '乗り替わり':
        name = uc._jockey_name(entry.get('jockey')) or ''
        return any(k in text for k in ('乗り替', '鞍上', '騎手', '手戻り')) or (
            len(name) >= 2 and name[:3] in text)
    if kind == '馬場':
        return bool(_GOING_FIRST.search(text))
    if kind == '斤量':
        return '斤量' in text or 'kg' in text
    return 'ブリンカー' in text


def check_race(race, card_race, day):
    """[(馬番, 種類, 知らせる文, OK/BLOCK), ...]。◎だけ。"""
    if day < SINCE or card_race is None or (race.org or 'jra') != 'jra':
        return []
    entries = {e.get('umaban'): e for e in card_race.get('entries') or []}
    out = []
    for num in [m['umaban'] for m in race.marks if m['mark'] == '◎']:
        entry = entries.get(num)
        if entry is None:
            continue
        texts = [w.get('reason') or '' for w in race.win_reasons if w.get('umaban') == num]
        acked = {f['fact'] for f in race.fact_checks
                 if f['umaban'] == num and len(f['reason'].strip()) >= MIN_REASON}
        for kind, text in key_facts(entry, card_race):
            if kind in acked or any(_mentions(kind, entry, t) for t in texts):
                out.append((num, kind, f'{text} → 理由で触れている', OK))
            else:
                out.append((num, kind, f'{text} → win_reasons にも fact_checks にも無い。'
                                       '勝率を見直すか、動かさない理由を fact_checks に書いてください', BLOCK))
    return out


def has_problem(results):
    return any(r[3] == BLOCK for r in results)
