#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中央の朝の見送り（skip_reason）が主観の判断でないかの点検（2026-12-29 ユーザー「見送りはやめるべき」）。

11-03〜12-28 の中央で、見送った29Rの◎は 9勝／見込み8.0、買った78Rは 14勝／18.0。見送りは効いていなかった。
理由はどれも「混戦」「市場より上に置く根拠が無い」などの主観で、固定形（毎レース◎の単勝＋複勝）の前提と食い違う。

文章の決まりだけでは戻ってしまうので、`make_bets.py --show` で止める。中央で見送ってよいのは、
カードの欠落などで◎を決められないときだけで、理由を「客観：」で始める。地方は対象外。

買い目を出す側（bet_builder.skip_reason）は変えない。書いてあれば今までどおり止まる。
"""

from datetime import date

import discipline

SINCE = date(2026, 12, 30)
PREFIX = '客観：'


def check_race(race, day):
    """直すべき書き方があれば、その説明。無ければ None。"""
    if day < SINCE or (race.org or 'jra') != 'jra':
        return None
    if race.skip_reason:
        if race.skip_reason.startswith(PREFIX) and race.skip_reason[len(PREFIX):].strip():
            return None
        return f'主観の見送りは中央ではしない（skip_reason「{race.skip_reason}」を消す）'
    match = discipline.NOTE_SKIP_RE.search(race.note or '')
    if match:
        return f'note の「{match.group(0)}」で買い目が止まる（書き方を直す）'
    return None
