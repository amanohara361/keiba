#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""出走馬の近5走の距離の収集と、初めての距離の集計（distance_hist.py）。ネットワークには接続しない。"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import distance_hist  # noqa: E402

FIX = os.path.join(ROOT, 'tests', 'fixtures')


def read(name):
    with open(os.path.join(FIX, name), encoding='utf-8') as f:
        return f.read()


def test_レース結果から馬番とhorse_idを読む():
    horses = distance_hist.parse_race_horses(read('db_race_table_202505041111.html'))   # 2025 天皇賞(秋)
    assert len(horses) == 14
    assert horses[7] == '2022105519'          # マスカレードボール


def test_競走成績を新しい順に読み_対象レースより前の近5走を返す():
    career = distance_hist.parse_career(read('db_horse_result_2022105519.html'))
    assert career[0] == ('2026A0010105', '2026/07/25', 2390, '芝')    # キングジョージ（海外も入る）
    assert ('202505050812', '2025/11/30', 2400, '芝') in career        # 2025 ジャパンC
    # 2025 天皇賞(秋)の前は 東京優駿2400・皐月賞2000・共同通信杯1800・ホープフルS2000・アイビーS1800
    prev = distance_hist.previous_runs(career, '202505041111', '2025/11/02')
    assert prev == [[2400, '芝'], [2000, '芝'], [1800, '芝'], [2000, '芝'], [1800, '芝']]
    # 成績表にまだ載っていないレースは、日付が前の走りから取る
    assert distance_hist.previous_runs(career, '209999999999', '2025/11/02') == prev
    # デビュー前のレースなら前走なし
    assert distance_hist.previous_runs(career, '209999999999', '2024/01/01') == []


def test_区分():
    assert distance_hist.category(2400, []) == '前走なし'
    assert distance_hist.category(2400, [[2000, '芝'], [2050, '芝']]) == '初距離'
    assert distance_hist.category(2400, [[2000, '芝'], [2400, '芝']]) == '経験内'


def _write_jra(tmp_path, races):
    d = tmp_path / 'jra'
    d.mkdir()
    (d / '20261129_東京.json').write_text(json.dumps(races, ensure_ascii=False), encoding='utf-8')
    return str(d)


def _race(rid, n=6):
    return {'race_id': rid, '日付': '20261129', '距離': 2400, '馬場': '芝',
            'horses': [{'馬番': i, '着順': i, '単勝': str(2.0 * i)} for i in range(1, n + 1)],
            '払戻': {'単勝': [{'combination': [1], 'yen': 200}],
                     '複勝': [{'combination': [k], 'yen': 110 * k} for k in (1, 2, 3)]}}


def test_日ごとに集め_途中で止めても続きから(tmp_path):
    jra = _write_jra(tmp_path, [_race('202605050811'), _race('202605050812')])
    out = str(tmp_path / 'out')
    horse_page = read('db_horse_result_2022105519.html')
    race_page = read('db_race_table_202505041111.html')
    calls = []

    def get(url):
        calls.append(url)
        return race_page if '/race/' in url else horse_page

    # 時間の上限：1レース目を読んだところで締め切り
    ticks = iter([0] + [0] * 1 + [10 ** 6] * 100)
    n = distance_hist.collect(budget=100, get=get, jra_dir=jra, out_dir=out, clock=lambda: next(ticks))
    assert n == 1
    rec = json.loads(open(os.path.join(out, '2026-11-29.json'), encoding='utf-8').read())
    assert list(rec) == ['202605050811']
    e = rec['202605050811']
    assert e['distance'] == 2400 and len(e['horses']) == 14
    assert e['horses']['7']['horse_id'] == '2022105519'
    assert e['horses']['7']['prev'][0] == [2390, '芝']     # 2026-11-29 の前走はキングジョージ
    assert distance_hist.pending_days(distance_hist.jra_races_by_date(jra), out) == ['2026-11-29']

    # 次の回：残りの1レースだけ読む
    calls.clear()
    n = distance_hist.collect(budget=100, get=get, jra_dir=jra, out_dir=out)
    assert n == 1
    assert sum('/race/' in u for u in calls) == 1
    assert distance_hist.pending_days(distance_hist.jra_races_by_date(jra), out) == []


def test_読めないレースは記録せず次の回に回す(tmp_path):
    jra = _write_jra(tmp_path, [_race('202605050812')])
    out = str(tmp_path / 'out')

    def broken(url):
        if '/horse/' in url:
            raise OSError('400')
        return read('db_race_table_202505041111.html')

    assert distance_hist.collect(get=broken, jra_dir=jra, out_dir=out) == 0
    assert not os.path.exists(os.path.join(out, '2026-11-29.json'))


def test_集計は人気帯ごとに実際と期待を比べる(tmp_path):
    jra = _write_jra(tmp_path, [_race('R1')])
    record = {'R1': {'distance': 2400, 'surface': '芝', 'horses': {
        '1': {'horse_id': 'a', 'prev': [[2000, '芝']]},          # 1番人気・初距離・1着
        '2': {'horse_id': 'b', 'prev': [[2400, '芝']]},          # 2番人気・経験内・2着
        '3': {'horse_id': 'c', 'prev': []},                      # 新馬扱い
    }}}
    results = distance_hist.load_results(jra)
    rows = distance_hist.tally(record, results)
    assert rows[('初距離', '1〜3番人気')][0] == 1 and rows[('初距離', '1〜3番人気')][2] == 1
    assert rows[('初距離', '1〜3番人気')][5] == 200        # 単勝払戻
    assert rows[('経験内', '1〜3番人気')][4] == 1          # 3着内
    assert rows[('前走なし', '全体')][0] == 1
    text = distance_hist.render(record, results)
    assert '| 初距離 | 1〜3番人気 | 1 |' in text
