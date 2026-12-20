#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""朝タスク用の抜粋版が、原本 予想メソッド.md の規則を取りこぼしていないか。

朝タスク（印を打つセッション）は原本を読まず、抜粋版だけを読む。原本を改訂しても、
抜粋版へ写し忘れると改訂は黙って効かない。

抜粋版は原本の第7章・第13章（買い目）と第6章（夏競馬。要点だけ載せ、6〜8月と北海道開催は原本を読む）を除いた写しで、章番号は原本と同じ。
原本の対象章にある太字句（規則の要点）が、抜粋版にも同じ文字列であることを確かめる。
抜粋版に意図して載せない太字句は NOT_COPIED に挙げる。
"""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIGINAL = os.path.join(ROOT, '予想メソッド.md')
EXCERPT = os.path.join(ROOT, 'docs', '予想メソッド_朝タスク抜粋版.md')

# 抜粋版に写さない章（原本の章番号）
EXCLUDED_CHAPTERS = {6, 7, 13}


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


# 抜粋版に意図して載せない太字句（原本の章番号, 句）。買い目や取得手段の話で、朝の印には使わない。
NOT_COPIED = {
    (8, '払い戻し率が高い'),
    (8, '思考の集中と資金の持ち'),
    (14, '第1層：一次情報源＝NAR公式データダウンロード（無料）'),
    (14, '第2層：最終確認先＝各主催者およびNAR公式サイトの発表'),
    (14, '第12章の分析シートのテンプレート項目がほぼ機械的に埋まる'),
}


def bold_phrases(text):
    chapter = None
    for line in text.split('\n'):
        m = re.match(r'##\s*(\d+)\.', line)
        if m:
            chapter = int(m.group(1))
            continue
        if chapter is None or chapter in EXCLUDED_CHAPTERS:
            continue
        for bold in re.findall(r'\*\*(.+?)\*\*', line):
            yield chapter, bold


def test_原本の規則が抜粋版に写されている():
    excerpt = read(EXCERPT)
    phrases = list(bold_phrases(read(ORIGINAL)))
    assert len(phrases) >= 50, '原本から太字句をほとんど拾えていない（見出しの形が変わった？）'
    missing = [f'原本第{ch}章: {p}' for ch, p in phrases
               if p not in excerpt and (ch, p) not in NOT_COPIED]
    assert not missing, '抜粋版に写されていない原本の規則:\n' + '\n'.join(missing)


def test_抜粋版に載せない句の一覧が古くなっていない():
    phrases = set(bold_phrases(read(ORIGINAL)))
    stale = [f'{ch}: {p}' for ch, p in NOT_COPIED if (ch, p) not in phrases]
    assert not stale, 'NOT_COPIED にある句が原本から消えている（一覧から外す）:\n' + '\n'.join(stale)


def test_オッズ帯を本命の選び方の基準として載せていない():
    """原本の単勝のオッズ帯は単勝を買う目安で、◎の選び方の基準ではない。"""
    headings = [l for l in read(EXCERPT).split('\n') if l.startswith('#')]
    assert not [h for h in headings if '◎候補評価' in h]
