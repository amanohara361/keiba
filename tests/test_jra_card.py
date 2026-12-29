# -*- coding: utf-8 -*-
"""jra_card（中央のカードの1番目の取り先：JRA 公式）と card.py の取り先の順番。

fixtures は 2026-12-16 に JRA 公式から取った実ページを縮めたもの
（12-13 中山のレース選択、阪神JF の出馬表、ロードプレジールの馬のページ）。
"""

import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import card  # noqa: E402
import form  # noqa: E402
import jra_card  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), 'fixtures')


def read(name):
    with open(os.path.join(FIX, name), encoding='utf-8') as f:
        return f.read()


@pytest.fixture(autouse=True)
def clean():
    jra_card.reset()
    yield
    jra_card.reset()


def test_開催選択から日ごとの開催場を拾う():
    days = jra_card.parse_menu(read('jra_shutuba_menu_20261216.html'))
    assert sorted(days) == ['20261212', '20261213']
    assert days['20261213'][0] == 'pw01drl10062026050420261213/31'
    assert len(days['20261213']) == 3


def test_レース選択を_cardと同じ形で読む():
    races = jra_card.parse_venue(read('jra_shutuba_venue_nakayama_20261213.html'))
    assert len(races) == 12
    by_no = {r['race_no']: r for r in races}
    assert by_no[11] == {'race_id': '202606050411', 'venue': '中山', 'race_no': 11,
                         'name': 'カペラステークス', 'start_time': '15:20', 'surface': 'ダート',
                         'distance': 1200, 'turn': None, 'field_size': 16, 'grade': 'G3',
                         'source': 'jra'}
    assert by_no[10]['grade'] == 'L'                          # リステッド（icon_grade_s_listed）
    assert (by_no[4]['surface'], card.race_class(by_no[4])) == ('障', '未勝利')
    assert by_no[5]['name'] == 'メイクデビュー中山' and by_no[5]['grade'] == '新馬'
    assert card.screen(by_no[5])['excluded'] and card.screen(by_no[4])['excluded']
    assert by_no[9]['grade'] == '2勝' and by_no[1]['grade'] is None
    assert jra_card._RACE_CNAMES['202606050411'].startswith('pw01dde1006202605041120261213/')


def test_出馬表の競走条件():
    cond = jra_card.parse_shutuba(read('jra_shutuba_202609050411.html'))['conditions']
    assert cond['female_only'] is True and cond['weight_rule'] == '馬齢'
    assert (cond['surface'], cond['distance'], cond['turn'], cond['loop']) == ('芝', 1600, '右', '外')
    assert cond['going'] is None and cond['rail'] is None


def test_出馬表の各馬と近4走():
    entries = jra_card.parse_shutuba(read('jra_shutuba_202609050411.html'))['entries']
    first = entries[1]
    assert first == {
        'horse_id': '2024107165', 'age': 2, 'sex': '牝', 'affiliation': '栗東',
        'name': 'ジーティーマイカ', 'weight': 460, 'weight_diff': 6, 'kinryo': 55.0,
        'jockey': '松山弘平', 'blinker': False,
        'pedigree': {'sire': 'シスキン', 'dam': 'ベルカプリ', 'broodmare_sire': 'ダイワメジャー'}}
    assert entries[8]['blinker'] is True
    past = jra_card._PAST['2024107165']
    assert past[0] == {
        'date': '2026/08/30', 'source': 'jra', 'race_id': '202607030407', 'race_no': 7,
        'meeting': '3中京4', 'race': '中京2歳S', 'rank': 1, 'field_size': 9, 'umaban': 9,
        'ninki': 1, 'jockey': '松山弘平', 'kinryo': 55.0, 'distance': 1400, 'surface': '芝',
        'time': '1:19.7', 'going': '良', 'weight': 454, 'passing': '6-6', 'last3f': 33.0,
        'winner': 'シスキンブルーム', 'margin': '-0.3'}   # 勝った馬の着差は netkeiba と同じくマイナス
    assert jra_card._HORSE_CNAMES['2024107165'] == 'pw01dud002024107165/47'


def test_馬名の前にマル外_マル地の印があっても落とさない():
    # 2026-12-26 阪神7R：マル外・マル地の3頭（1番人気を含む）がカードから落ちていた
    html = read('jra_shutuba_202609050411.html').replace(
        'class="name"><a href="/JRADB/accessU.html?CNAME=pw01dud002024107165/47">',
        'class="name"><span class="horse_icon"><img src="/JRADB/img/kigo/maru-gai.png" alt="マルガイ"></span>'
        '<a href="/JRADB/accessU.html?CNAME=pw01dud002024107165/47">')
    assert 'maru-gai' in html
    entries = jra_card.parse_shutuba(html)['entries']
    assert entries[1]['name'] == 'ジーティーマイカ'
    assert len(entries) == len(jra_card.parse_shutuba(read('jra_shutuba_202609050411.html'))['entries'])


def test_馬のページ_障害も地方も数え_取消は数えない():
    parsed = jra_card.parse_horse(read('jra_horse_2018102576.html'))
    assert parsed['pedigree']['broodmare_dam']
    runs = [r for r in parsed['runs'] if r['date'] < '2026/12/13']
    jump = [r for r in runs if r['surface'] == '障']
    # 「芝ダ2970」が3走と、芝だけを走る「芝3000」（中京）「芝2860」（小倉）。平地の芝3000（古都S・万葉S）は芝のまま
    assert [r['distance'] for r in jump] == [2970, 3000, 2860, 2970, 2970] and jump[0]['going'] == '良'
    assert [r['race'] for r in runs if r['surface'] == '芝' and r['distance'] == 3000] == ['古都S', '万葉S', '古都S']
    # 12-13 の netkeiba のカードと同じ度数（障害の5走を入れて一致する）
    assert jra_card.going_record(runs) == {'良': [4, 3, 1, 20], '不良': [0, 1, 1, 0],
                                           '稍重': [0, 0, 0, 3], '重': [0, 0, 1, 0]}


@pytest.mark.parametrize('course,distance,race,race_id,want', [
    ('芝', 3250, '新潟ジャンプ', '202604020709', '障'),
    ('芝', 3000, '障害3歳上未勝利', '202607020309', '障'),
    ('芝', 3570, 'イルミネーション', '202606050108', '障'),     # 名前が途中で切れても、平地に無い距離で分かる
    ('芝ダ', 2970, '障害3歳上未勝利', '202609050304', '障'),
    ('芝', 3200, '天皇賞(春)', '202608030411', '芝'),
    ('芝', 3600, 'ステイヤーズS', '202606050111', '芝'),
    ('芝', 4000, 'カドラン賞', None, '芝'),                    # 海外の平地
    ('芝', 1200, 'QE2世JS', None, '芝'),                       # 英のクイーンエリザベス2世ジュビリーS
    ('ダ', 1400, 'YJSF名2', '202507050510', 'ダート'),
])
def test_芝だけを走る障害を平地の芝と分ける(course, distance, race, race_id, want):
    run = {'race': race, **({'race_id': race_id} if race_id else {})}
    assert jra_card._run_surface(course, distance, run) == want


def test_card_horse_出馬表の近走で通過順を足し_対象日以降は落とす(monkeypatch):
    monkeypatch.setitem(jra_card._HORSE_CNAMES, '2018102576', 'pw01dud002018102576/00')
    monkeypatch.setitem(jra_card._PAST, '2018102576', [
        {'date': '2026/10/18', 'passing': '3-3', 'last3f': 36.1, 'margin': '1.2', 'umaban': 5}])
    monkeypatch.setattr(jra_card, '_post', lambda *a, **k: read('jra_horse_2018102576.html'))
    got = jra_card.card_horse('2018102576', date(2026, 12, 13))
    assert len(got['recent']) == 5
    assert all(r['date'] < '2026/12/13' for r in got['recent'])
    latest = got['recent'][0]
    assert latest['date'] == '2026/10/18' and latest['passing'] == '3-3' and latest['margin'] == '1.2'
    assert got['pedigree']['sire']


def test_出馬表はレース選択でcnameを拾ってから():
    with pytest.raises(form.FormError):
        jra_card.fetch_entries('202606050411')


# ----------------------------------------------------------------------
# card.py の取り先の順番：JRA公式 → スポーツナビ → netkeiba
# ----------------------------------------------------------------------

def _no_netkeiba(monkeypatch):
    calls = []

    def blocked(*a, **k):
        calls.append(a)
        raise form.FormError('403')
    monkeypatch.setattr(form, '_fetch', blocked)
    monkeypatch.setattr(form, 'fetch_entries', blocked)
    monkeypatch.setattr(form, 'fetch_past_table', blocked)
    monkeypatch.setattr(form, 'fetch_oikiri', blocked)
    return calls


def test_一覧は先の取り先で読めればnetkeibaに行かない(monkeypatch):
    calls = _no_netkeiba(monkeypatch)
    races = card.fetch_race_list(date(2026, 12, 13), first=[('jra', lambda day: [{'race_id': 'x'}])])
    assert races == [{'race_id': 'x'}] and calls == []
    got = card.fetch_race_list(date(2026, 12, 13), first=[
        ('jra', lambda day: (_ for _ in ()).throw(form.FormError('menu'))),
        ('sportsnavi', lambda day: [{'race_id': 'y'}])])
    assert got == [{'race_id': 'y'}] and calls == []


def test_出馬表と近走はJRA公式が先_ブリンカーも残る(monkeypatch):
    calls = _no_netkeiba(monkeypatch)
    entries = jra_card.parse_shutuba(read('jra_shutuba_202609050411.html'))['entries']
    horse = {'recent': [{'date': '2026/08/30', 'rank': 1}], 'going_record': {'良': [1, 0, 0, 0]},
             'pedigree': {'sire': 'シスキン', 'dam': 'ベルカプリ', 'broodmare_sire': 'ダイワメジャー',
                          'broodmare_dam': 'ボランス'}}
    sportsnavi = []
    out = card.build_entries('202609050411', sleep=lambda s: None,
                             entries_first=[('jra', lambda rid: entries)],
                             horse_first=[('jra', lambda hid: horse),
                                          ('sportsnavi', lambda hid: sportsnavi.append(hid))])
    assert [e['umaban'] for e in out] == [1, 8]
    assert all(e['source'] == 'jra' and e['error'] is None for e in out)
    assert out[0]['pedigree']['broodmare_dam'] == 'ボランス'
    assert [e['blinker'] for e in out] == [False, True]   # netkeiba の馬柱が読めなくても残る
    assert sportsnavi == []
    # netkeiba に行ったのは、netkeiba にしか無い馬柱（前走の装備）と追い切りだけ
    assert len(calls) == 2


def test_JRA公式の馬のページが駄目ならスポーツナビ_netkeibaは最後(monkeypatch):
    _no_netkeiba(monkeypatch)
    entries = {1: {'horse_id': '2024107165', 'name': 'A', 'pedigree': {'sire': 'シスキン'}}}
    order = []

    def jra(hid):
        order.append('jra')
        raise form.FormError('JRA公式 500')

    def snavi(hid):
        order.append('sportsnavi')
        return {'recent': [{'date': '2026/08/30'}], 'going_record': {}, 'pedigree': {'sire': 'シスキン'}}
    out = card.build_entries('202609050411', sleep=lambda s: None,
                             entries_first=[('jra', lambda rid: entries)],
                             horse_first=[('jra', jra), ('sportsnavi', snavi)])
    assert order == ['jra', 'sportsnavi']
    assert out[0]['source'] == 'sportsnavi' and out[0]['going_record_partial'] is True
    assert out[0]['jra_error'] == 'JRA公式 500' and 'netkeiba_error' not in out[0]


def test_どこからも取れなければ血統だけは出馬表のものを残す(monkeypatch):
    _no_netkeiba(monkeypatch)
    entries = {1: {'horse_id': '2024107165', 'name': 'A', 'pedigree': {'sire': 'シスキン'}}}
    fail = lambda hid: (_ for _ in ()).throw(form.FormError('x'))   # noqa: E731
    out = card.build_entries('202609050411', sleep=lambda s: None,
                             entries_first=[('jra', lambda rid: entries)],
                             horse_first=[('jra', fail)])
    assert out[0]['error'] == '403' and out[0]['recent'] == []
    assert out[0]['pedigree'] == {'sire': 'シスキン'}


def test_前走の相手の戦績も続けて落ちれば叩くのをやめる(monkeypatch):
    calls = []

    def blocked(url, opener=None):
        calls.append(url)
        raise form.FormError('403')
    monkeypatch.setattr(form, '_fetch', blocked)
    monkeypatch.setattr(form, 'fetch_result_horses', lambda race_id, opener=None: {
        'date': '2026/11/01',
        'horses': [{'horse_id': f'20200000{i:02d}', 'name': f'H{i}', 'rank': i, 'time': '1:10.0'}
                   for i in range(1, 12)]})
    entries = [{'umaban': u, 'horse_id': f'20200000{u:02d}'} for u in range(1, 11)]
    past = {u: {'horse_id': f'20200000{u:02d}', 'prev_race_id': f'2026050401{u:02d}'} for u in range(1, 11)}
    breaker = card.NetkeibaBreaker()
    card.attach_prev_opponents(entries, past, sleep=lambda s: None, day=date(2026, 12, 13),
                               breaker=breaker)
    assert breaker.tripped and len(calls) == card.NetkeibaBreaker.LIMIT


def test_単勝の概況はJRA公式が先_無ければnetkeiba(monkeypatch):
    import jra_official
    import odds as odds_module
    with open(os.path.join(FIX, 'jra_odds_tanpuku_202605050311.html'), encoding='shift_jis', errors='replace') as f:
        parsed = jra_official.parse_win(f.read())
    netkeiba = []
    monkeypatch.setattr(odds_module, 'fetch', lambda *a, **k: netkeiba.append(a) or {
        'status': 'yoso', 'official_datetime': None, 'odds': {'01': ['2.0', '', '1'], '02': ['5.0', '', '2']}})
    view = card.odds_view('202605050311', official=lambda rid: parsed)
    assert view['status'] == 'jra_official' and netkeiba == []
    best = min(h['win'] for h in parsed['horses'].values() if h['win'] is not None)
    assert view['favourite'] == best and view['ninki'][min(view['win_odds'], key=view['win_odds'].get)] == 1

    def not_on_sale(rid):
        raise jra_official.JraError('オッズのメニューにこのレースがありません（発売前）')
    view = card.odds_view('202605050311', official=not_on_sale)
    assert view['status'] == 'yoso' and len(netkeiba) == 1


def test_走る前の日の開催選択とレース選択も拾う():
    """金曜の card.yml が見るのは走る前の日（drl00・dde01）。2026-12-20 朝の実物（中京）。

    drl10・dde10 だけを拾っていたため、12-19・20 のカードは全レースがスポーツナビに回っていた。
    """
    days = jra_card.parse_menu(read('jra_shutuba_menu_20261220.html'))
    assert sorted(days) == ['20261219', '20261220']
    assert days['20261220'][0] == 'pw01drl00062026050620261220/D7'
    assert len(days['20261220']) == 3
    races = jra_card.parse_venue(read('jra_shutuba_venue_chukyo_20261220.html'))
    assert len(races) == 12
    by_no = {r['race_no']: r for r in races}
    assert by_no[11]['race_id'] == '202607040611' and by_no[11]['name'] == 'コールドムーンS'
    assert (by_no[11]['surface'], by_no[11]['distance'], by_no[11]['field_size']) == ('ダート', 1400, 16)
    assert by_no[11]['start_time'] == '15:11'      # 時刻が変わったレース（<td class="time on"><strong>）
    assert by_no[1]['start_time'] == '09:40'
    assert jra_card._RACE_CNAMES['202607040611'].startswith('pw01dde0107202604061120261220/')
