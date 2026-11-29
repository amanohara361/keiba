#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""発走前の単勝・複勝の記録と、複勝の割安の集計（place_odds.py）。ネットワークには接続しない。"""

import json
import os
import sys
from datetime import date, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import jra_official  # noqa: E402
import place_odds  # noqa: E402

DAY = date(2026, 11, 29)


def at(hhmm):
    h, m = map(int, hhmm.split(':'))
    return datetime(2026, 11, 29, h, m, tzinfo=place_odds.JST)


def write_card(tmp_path, races):
    cards = tmp_path / 'cards'
    cards.mkdir()
    (cards / '2026-11-29.json').write_text(
        json.dumps({'races': races}, ensure_ascii=False), encoding='utf-8')
    return str(cards)


def parsed(win8, place8, updated='7時37分'):
    return {'updated': updated, 'start': '15時40分', 'horses': {
        8: {'win': win8, 'place_min': place8[0], 'place_max': place8[1]},
        9: {'win': 5.2, 'place_min': 1.6, 'place_max': 2.1},
        3: {'win': None, 'place_min': None, 'place_max': None},   # 取消
    }}


CARD = [
    {'race_id': '202605050801', 'start_time': '09:55'},
    {'race_id': '202605050812', 'start_time': '15:40'},
    {'race_id': '202605050811', 'start_time': '15:00'},
]


def test_発走前のレースだけを読み_最初と最後を残す(tmp_path):
    cards, out = write_card(tmp_path, CARD), str(tmp_path / 'out')
    calls = []

    def fetch(rid):
        calls.append(rid)
        return parsed(4.8, (2.0, 2.8))

    got, total, path = place_odds.snapshot(DAY, at('10:07'), fetcher=fetch,
                                           cards_dir=cards, out_dir=out)
    assert (got, total) == (2, 2)
    assert calls == ['202605050811', '202605050812']      # 1R は発走済み・発走順に読む
    rec = json.loads(open(path, encoding='utf-8').read())
    jc = rec['202605050812']
    assert jc['start'] == '15:40'
    assert jc['first']['horses']['8'] == [4.8, 2.0, 2.8]
    assert jc['first']['horses']['3'] == [None, None, None]
    assert jc['first']['taken_at'] == '2026-11-29T10:07+09:00'

    # 次の回：first はそのまま、last だけ新しくなる
    place_odds.snapshot(DAY, at('14:07'), fetcher=lambda rid: parsed(4.6, (1.9, 2.5), '14時05分'),
                        cards_dir=cards, out_dir=out)
    jc = json.loads(open(path, encoding='utf-8').read())['202605050812']
    assert jc['first']['horses']['8'] == [4.8, 2.0, 2.8]
    assert jc['last']['horses']['8'] == [4.6, 1.9, 2.5]
    assert jc['last']['updated'] == '14時05分'


def test_届かないときは打ち切り_発売前のレースは飛ばす(tmp_path):
    cards, out = write_card(tmp_path, CARD), str(tmp_path / 'out')

    def down(rid):
        raise jra_official.JraFetchError('timeout')

    assert place_odds.snapshot(DAY, at('07:30'), fetcher=down, cards_dir=cards, out_dir=out) \
        == (0, 3, None)

    def menu_missing(rid):
        if rid.endswith('01'):
            raise jra_official.JraError('メニューにありません')
        return parsed(4.8, (2.0, 2.8))

    got, total, _ = place_odds.snapshot(DAY, at('07:30'), fetcher=menu_missing,
                                        cards_dir=cards, out_dir=out)
    assert (got, total) == (2, 3)


def test_時間の上限で残りを次の回に回す(tmp_path):
    cards, out = write_card(tmp_path, CARD), str(tmp_path / 'out')
    ticks = iter([0, 0, 500, 500])
    got, total, _ = place_odds.snapshot(DAY, at('07:30'), fetcher=lambda rid: parsed(4.8, (2.0, 2.8)),
                                        cards_dir=cards, out_dir=out, budget=180,
                                        clock=lambda: next(ticks))
    assert (got, total) == (1, 3)


def test_カードが無ければ何もしない(tmp_path):
    assert place_odds.snapshot(DAY, at('07:30'), fetcher=lambda rid: 1/0,
                               cards_dir=str(tmp_path), out_dir=str(tmp_path / 'o')) == (0, 0, None)


def test_Harvilleの3着内確率は合計3():
    probs = place_odds.top3_probabilities({1: 2.0, 2: 4.0, 3: 8.0, 4: 16.0, 5: 32.0})
    assert abs(sum(probs.values()) - 3.0) < 1e-9
    assert probs[1] > probs[2] > probs[5]


def test_記録と結果を突き合わせて帯ごとに回収率を出す():
    horses = {str(k): [o, p, p + 0.5] for k, o, p in
              [(1, 2.0, 1.1), (2, 4.0, 1.5), (3, 8.0, 2.5), (4, 16.0, 4.0), (5, 32.0, 6.0)]}
    records = {'R': {'start': '15:40', 'last': {'horses': horses}},
               'X': {'start': '15:40', 'last': {'horses': horses}}}   # 結果が無いレースは数えない
    results = {'R': {'finish': {1: 2, 2: 1, 3: 5, 4: 3, 5: 4},
                     'place_pay': {2: 160, 1: 110, 4: 420}}}
    rows = place_odds.collect_rows(records, results)
    assert len(rows) == 5
    by_hit = sorted((r[1], r[2]) for r in rows)
    assert by_hit == [(False, 0), (False, 0), (True, 110), (True, 160), (True, 420)]
    table = place_odds.summarize(rows)
    assert sum(n for _, _, n, _, _ in table) == 5
    text = place_odds.render(records, results)
    assert '発走前の最後の記録（1レース・5頭）' in text
    assert 'まだ突き合わせられる記録がありません' in text      # first は記録なし


def test_data_jraの払戻を読む(tmp_path):
    race = {'race_id': '202605050812', 'horses': [
        {'馬番': 9, '着順': 1}, {'馬番': 8, '着順': 2}, {'馬番': 3, '着順': '取消'}],
        '払戻': {'複勝': [{'combination': [9], 'yen': 170}, {'combination': [8], 'yen': 200}]}}
    (tmp_path / '20261129_東京.json').write_text(json.dumps([race], ensure_ascii=False),
                                               encoding='utf-8')
    got = place_odds.load_results(str(tmp_path))
    assert got['202605050812'] == {'finish': {9: 1, 8: 2}, 'place_pay': {9: 170, 8: 200}}
