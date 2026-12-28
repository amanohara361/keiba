"""jra_laps.py（JRA公式の各馬ラップ）のテスト。OCR は Actions でだけ動くので、ここでは検算・保存・付与を見る。"""
import json

import pytest

import card
import jra_laps


# 阪神JF（2026-12-13）の上位3頭。区間ラップは0.1秒単位。
JF = {
    1: [128, 110, 118, 124, 119, 115, 107, 112],   # 1:33.3
    5: [129, 114, 118, 122, 120, 113, 105, 113],   # 1:33.4
    9: [126, 110, 119, 123, 120, 115, 108, 116],   # 1:33.7
}


def row_of(laps, umaban=None, rank=None, **override):
    sums = jra_laps._sums(laps)
    row = {'rank': rank, 'umaban': umaban, 'laps': list(laps), 'vmax_first': 670, 'vmax_last': 677}
    row.update(sums)
    row.update(override)
    return row


def official_of(rows):
    horses = []
    for rank, (umaban, laps) in enumerate(rows, start=1):
        t = sum(laps)
        horses.append({'着順': rank, '馬番': umaban, '馬名': f'馬{umaban}',
                       'タイム': f'{t // 600}:{(t % 600) // 10:02d}.{t % 10}',
                       '上り': f'{sum(laps[-3:]) / 10:.1f}'})
    return {'race_id': '202609050411', 'レース名': '阪神JF', '馬場': '芝', '距離': 1600,
            '馬場状態': '良', 'ラップ': [12.4, 10.9, 11.8, 12.3, 12.1, 11.5, 10.9, 11.4], 'horses': horses}


# ---------------------------------------------------------------- 名前・番号
def test_race_id_from_pdf():
    assert jra_laps.race_id_from_pdf('2026/lap_2026-05hanshin04_11.pdf') == '202609050411'
    assert jra_laps.race_id_from_pdf('lap_2026-05tokyo08_12.pdf') == '202605050812'
    assert jra_laps.race_id_from_pdf('lap_2026-04chukyo02_11.pdf') == '202607040211'
    assert jra_laps.race_id_from_pdf('lap_2026-05unknown04_11.pdf') is None


def test_race_id_of_run_uses_race_id_or_meeting():
    assert jra_laps.race_id_of_run({'race_id': '202609050411'}) == '202609050411'
    # netkeiba の近走には race_id が無い。日付・場名（回・場・日）・R から組み立てる。
    assert jra_laps.race_id_of_run({'date': '2026/12/13', 'meeting': '5阪神4', 'race_no': 11}) == '202609050411'
    assert jra_laps.race_id_of_run({'date': '2026/12/13', 'meeting': '船橋', 'race_no': 11}) is None


def test_list_pdfs_keeps_order_and_dedupes():
    html = ('<a href="2026/lap_2026-05hanshin06_11.pdf">x</a><a href="2026/lap_2026-05hanshin04_11.pdf">'
            '<a href="2026/lap_2026-05hanshin06_11.pdf">')
    assert jra_laps.list_pdfs(html) == ['2026/lap_2026-05hanshin06_11.pdf', '2026/lap_2026-05hanshin04_11.pdf']


@pytest.mark.parametrize('text,kind,want', [
    ('12.8', 't', 128),
    ('7.1', 'lap1', 71),
    ('7.1', 't', None),
    ('12.8', 'lap1', 128), ('1:33.3', 'mmss', 933), ('0:59.9', 'mmss', 599), ('1:00.3', 'mmss', 603),
    ('3380', 't', None),          # 「38.0」の「.」を数字と読み違えた
    ('', 't', None), ('7', 'int', 7), ('18', 'int', 18),
])
def test_to_tenths(text, kind, want):
    assert jra_laps.to_tenths(text, kind) == want


# ---------------------------------------------------------------- 検算と修正
def test_repair_clean_row_unchanged():
    laps, notes = jra_laps.repair_laps(row_of(JF[1]), total=933)
    assert laps == JF[1] and notes == []


def test_repair_fills_one_missing_lap_from_total():
    bad = list(JF[1]); bad[3] = None
    row = row_of(JF[1]); row['laps'] = bad
    laps, notes = jra_laps.repair_laps(row, total=933)
    assert laps == JF[1]
    assert any('区間4' in n for n in notes)


def test_repair_locates_misread_lap_by_partial_sums():
    bad = list(JF[5]); bad[5] = 118            # 11.3 を 11.8 と読み違えた
    row = row_of(JF[5]); row['laps'] = bad     # 部分和（前半3F・1000m・上がり）は正しく読めている
    laps, notes = jra_laps.repair_laps(row, total=934)
    assert laps == JF[5]
    assert any('区間6' in n for n in notes)


def test_repair_does_not_guess_between_laps_with_same_partial_sums():
    # 最後の2区間はどの部分和にも一緒に入るので、どちらを読み違えたか決められない → 使わない。
    bad = list(JF[5]); bad[6] = 108
    row = row_of(JF[5]); row['laps'] = bad
    laps, notes = jra_laps.repair_laps(row, total=934)
    assert laps is None


def test_repair_gives_up_when_place_is_ambiguous():
    bad = list(JF[1]); bad[6] = 110
    row = {'laps': bad, 'time': 933, 'first3': None, 't1000': None, 'last4': None, 'last3': None, 'last2': None}
    laps, notes = jra_laps.repair_laps(row, total=933)
    assert laps is None


def test_repair_replaces_misread_field_with_lap_sum():
    laps, notes = jra_laps.repair_laps(row_of(JF[9], first3=None), total=937)
    assert laps == JF[9]
    assert any('first3' in n for n in notes)


# ---------------------------------------------------------------- 保存する形
def test_build_race_with_official_fills_unread_umaban():
    order = [(1, JF[1]), (5, JF[5]), (9, JF[9])]
    rows = [row_of(JF[1], 1, 1), row_of(JF[5], None, 2), row_of(JF[9], 9, 3)]
    race = jra_laps.build_race('202609050411', rows, official_of(order))
    assert race['official_check'] == 'ok'
    assert [h['umaban'] for h in race['horses']] == [1, 5, 9]
    assert all(h['usable'] for h in race['horses'])
    assert race['horses'][0]['t1000'] == 59.9 and race['horses'][0]['last2'] == 21.9
    assert '公式の着順から補った' in race['horses'][1]['checks'][0]


def test_build_race_rejects_umaban_that_contradicts_rank():
    # 3着の馬番9を「5」と読んだ。公式では5は2着なので取り違えに気づき、着順で当て直す。
    order = [(1, JF[1]), (5, JF[5]), (9, JF[9])]
    rows = [row_of(JF[1], 1, 1), row_of(JF[5], 5, 2), row_of(JF[9], 5, 3)]
    race = jra_laps.build_race('202609050411', rows, official_of(order))
    assert [h['umaban'] for h in race['horses']] == [1, 5, 9]
    assert all(h['usable'] for h in race['horses'])


def test_build_race_marks_last3_mismatch_unusable():
    order = [(1, JF[1]), (5, JF[5])]
    off = official_of(order)
    off['horses'][1]['上り'] = '33.9'
    race = jra_laps.build_race('202609050411', [row_of(JF[1], 1, 1), row_of(JF[5], 5, 2)], off)
    assert race['horses'][0]['usable'] is True
    assert race['horses'][1]['usable'] is False


def test_build_race_without_official_fills_last_umaban():
    rows = [row_of(JF[1], 1, 1), row_of(JF[5], None, 2), row_of(JF[9], 3, 3)]
    race = jra_laps.build_race('202609050411', rows, None)
    assert race['official_check'] == 'missing'
    assert [h['umaban'] for h in race['horses']] == [1, 2, 3]
    assert all(h['usable'] for h in race['horses'])


def test_recheck_race_round_trip():
    order = [(1, JF[1]), (5, JF[5]), (9, JF[9])]
    race = jra_laps.build_race('202609050411', [row_of(JF[1], 1, 1), row_of(JF[5], 5, 2),
                                                 row_of(JF[9], 9, 3)], None)
    again = jra_laps.recheck_race(race, official_of(order))
    assert again['official_check'] == 'ok'
    assert [h['laps'] for h in again['horses']] == [h['laps'] for h in race['horses']]
    assert again['horses'][2]['name'] == '馬9'


def test_saved_races_are_consistent():
    """保存済みのファイル（取り込んだGⅠ）は、区間の合計がどの項目とも合っている。"""
    import glob
    import os
    files = glob.glob(os.path.join(jra_laps.LAP_DIR, '*.json'))
    assert files
    for path in files:
        with open(path, encoding='utf-8') as f:
            race = json.load(f)
        assert jra_laps.race_id_from_pdf(race['source']) == race['race_id']
        for h in race['horses']:
            if not h['usable']:
                continue
            t = [round(x * 10) for x in h['laps']]
            assert round(h['time'] * 10) == sum(t)
            assert round(h['last3'] * 10) == sum(t[-3:])
            first100 = race.get('first_section') == 100
            assert abs(round(h['t1000'] * 10) - jra_laps._sums(t, first100)['t1000']) <= (1 if first100 else 0)


# ---------------------------------------------------------------- 最初の区間が100m（2500m）
# 有馬記念（2026-12-27）の1着・12着。8番の1000m通過は、計算の中間が58.85で公表は58.9。
ARIMA = {
    1: ([71, 114, 119, 117, 123, 128, 128, 120, 122, 121, 123, 120, 124], 1530, 362, 608),
    8: ([70, 113, 116, 112, 115, 125, 133, 128, 126, 122, 123, 128, 141], 1552, 355, 589),
}


def arima_row(umaban):
    laps, time, first3, t1000 = ARIMA[umaban]
    return dict(row_of(laps, umaban, None), time=time, first3=first3, t1000=t1000)


@pytest.mark.parametrize('umaban', [1, 8])
def test_repair_2500m_first_section_is_100m(umaban):
    laps, notes = jra_laps.repair_laps(arima_row(umaban), total=ARIMA[umaban][1], first100=True)
    assert laps == ARIMA[umaban][0] and notes == []


def test_repair_2500m_fills_missing_first_section():
    row = arima_row(1)
    row['laps'] = [None] + row['laps'][1:]
    laps, notes = jra_laps.repair_laps(row, total=1530, first100=True)
    assert laps == ARIMA[1][0]


def test_repair_2500m_locates_misread_lap():
    row = arima_row(1)
    row['laps'] = row['laps'][:1] + [124] + row['laps'][2:]       # 11.4 を 12.4 と読み違えた
    laps, _ = jra_laps.repair_laps(row, total=1530, first100=True)
    # 区間1〜3はどれを直しても部分和が同じ。区間1は100mの範囲（6.1秒）に収まるので決められない → 使わない。
    assert laps is None
    row = arima_row(1)
    row['laps'] = row['laps'][:10] + [133] + row['laps'][11:]          # 上がり3F・4Fで場所が決まる
    laps, _ = jra_laps.repair_laps(row, total=1530, first100=True)
    assert laps == ARIMA[1][0]


def test_first_is_100m_by_distance_or_readings():
    assert jra_laps.first_is_100m([], 2500) and not jra_laps.first_is_100m([], 2400)
    assert jra_laps.first_is_100m([arima_row(1), arima_row(8)])
    assert not jra_laps.first_is_100m([row_of(JF[1]), row_of(JF[5])])
    assert not jra_laps.first_is_100m([])


def test_saved_arima_is_usable_and_summarized_as_start100():
    race = jra_laps.load_race('202606050811')
    assert race['first_section'] == 100 and sum(h['usable'] for h in race['horses']) == 16
    lap = jra_laps.summarize(race, umaban=15)
    assert lap['start100'] == 7.9 and 'start200' not in lap and lap['start_loss'] == 0.6
    assert jra_laps.summarize(race, umaban=8)['gap1000'] == 0.0


# ---------------------------------------------------------------- カードへの付与
def test_summarize_hanshin_jf_rose_salute():
    """阪神JFのローズサルーテ（13着・3番）は最初の200mが中央値より0.9秒遅いが、終いは上位。"""
    race = jra_laps.load_race('202609050411')
    lap = jra_laps.summarize(race, umaban=3)
    assert lap['start200'] == 13.7 and lap['start_loss'] == 0.9
    assert lap['gap1000'] == 1.1
    assert lap['last2_rank'] == 4 and lap['vmax_last_rank'] == 3
    assert lap['field'] == 18


def test_summarize_ties_share_rank():
    race = jra_laps.load_race('202609050411')
    # 上がり2F 21.8 は5番・8番の2頭で、どちらも1位。
    assert jra_laps.summarize(race, umaban=5)['last2_rank'] == 1
    assert jra_laps.summarize(race, umaban=8)['last2_rank'] == 1
    assert jra_laps.summarize(race, umaban=1)['last2_rank'] == 3


def test_attach_adds_lap_only_to_runs_with_data(tmp_path):
    order = [(1, JF[1]), (5, JF[5]), (9, JF[9])]
    race = jra_laps.build_race('202609050411', [row_of(JF[1], 1, 1), row_of(JF[5], 5, 2),
                                                 row_of(JF[9], 9, 3)], official_of(order))
    jra_laps.save_race(race, str(tmp_path))
    entries = [{'name': 'A', 'recent': [
        {'date': '2026/12/13', 'meeting': '5阪神4', 'race_no': 11, 'umaban': 5, 'rank': 2},
        {'race_id': '202609050310', 'umaban': 5, 'rank': 1},
    ]}]
    assert jra_laps.attach(entries, str(tmp_path)) == 1
    lap = entries[0]['recent'][0]['lap']
    assert lap['gap1000'] == 0.5 and lap['last2_rank'] == 1 and lap['field'] == 3
    assert 'lap' not in entries[0]['recent'][1]


def test_attach_falls_back_to_rank_when_umaban_missing():
    entries = [{'recent': [{'race_id': '202609050411', 'rank': 13}]}]
    assert jra_laps.attach(entries) == 1
    assert entries[0]['recent'][0]['lap']['start_loss'] == 0.9


def test_card_attach_never_raises(monkeypatch):
    monkeypatch.setattr(jra_laps, 'attach', lambda entries: (_ for _ in ()).throw(RuntimeError('x')))
    assert card.attach_jra_laps([{'recent': []}]) == 0
