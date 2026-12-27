# -*- coding: utf-8 -*-
"""snavi_horse（中央所属馬の近走の代わりの取り先）と、nar_card の取り先の並び。"""

import json
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import form  # noqa: E402
import nar_card  # noqa: E402
import snavi_horse  # noqa: E402


# スポーツナビの馬のページ（2026-12-16 の実ページの書き方を縮めたもの）。
HORSE_PAGE = '''
<h2 class="hr-profile__name">
  <ruby class="sn-profile__ruby">
    テストブリーズ
  </ruby>
</h2>
<dl><div class="hr-profile__item">
  <dt class="hr-profile__title">生年月日</dt>
  <dd class="hr-profile__text">2024年4月9日</dd>
</div></dl>
<div id="horseprofile_blood" class="hr-horsePedigree target_modules">
  <div class="hr-horsePedigree__gen1st">
    <div class="hr-horsePedigree__gen1st hr-horsePedigree__gen1st--sire">
      ホットロッドチャーリー
    </div>
</div></div>
<h2>出走レース</h2>
<table class="hr-table"><thead><tr><th>日付</th></tr></thead>
<tbody>
  <tr class="hr-table__row">
    <td class="hr-table__data hr-table__data--date">2026/11/29</td>
    <td class="hr-table__data hr-table__data--race">
      <a href="/keiba/race/index/2605050809" data-cl-params="x">カトレ</a>
      <p>東京 ダ1600m 16頭</p></td>
    <td class="hr-table__data hr-table__data--number">4</td>
    <td class="hr-table__data hr-table__data--number">8</td>
    <td class="hr-table__data hr-table__data--name"><a href="/keiba/directory/jockey/05339/">C.ルメール</a><p>(57.0)</p></td>
    <td class="hr-table__data hr-table__data--odds">
      1<p>(1.5)</p>
    </td>
    <td class="hr-table__data hr-table__data--weight">480(0)</td>
    <td class="hr-table__data hr-table__data--time">1:37.1<p>(+0.2)</p></td>
    <td class="hr-table__data hr-table__data--order">03-03<p>36.6</p></td>
  </tr>
  <tr class="hr-table__row">
    <td class="hr-table__data hr-table__data--date">2026/10/20</td>
    <td class="hr-table__data hr-table__data--race">
      <a href="/keiba/race/index/2605040101" data-cl-params="x">未勝利</a>
      <p>東京 ダ1600m 16頭</p></td>
    <td class="hr-table__data hr-table__data--number">取消</td>
    <td class="hr-table__data hr-table__data--number">3</td>
    <td class="hr-table__data hr-table__data--name"><a href="#">C.ルメール</a><p>(56.0)</p></td>
    <td class="hr-table__data hr-table__data--odds"></td>
    <td class="hr-table__data hr-table__data--weight"></td>
    <td class="hr-table__data hr-table__data--time"></td>
    <td class="hr-table__data hr-table__data--order"></td>
  </tr>
  <tr class="hr-table__row">
    <td class="hr-table__data hr-table__data--date">2026/06/06</td>
    <td class="hr-table__data hr-table__data--race">
      <a href="/keiba/race/index/2605030105" data-cl-params="x">新馬</a>
      <p>東京 芝1600m 9頭</p></td>
    <td class="hr-table__data hr-table__data--number hr-denma__first">1</td>
    <td class="hr-table__data hr-table__data--number">1</td>
    <td class="hr-table__data hr-table__data--name"><a href="#">幸 英明</a><p>(55.0)</p></td>
    <td class="hr-table__data hr-table__data--odds">
      3<p>(6.5)</p>
    </td>
    <td class="hr-table__data hr-table__data--weight">472</td>
    <td class="hr-table__data hr-table__data--time">1:34.4<p>(-0.1)</p></td>
    <td class="hr-table__data hr-table__data--order">01-01<p>33.7</p></td>
  </tr>
</tbody></table>
'''

RESULT_PAGE = '''
<a href="https://sports.yahoo.co.jp/keiba/directory/horse/2024106085/" data-cl-params="x">ノシェリー</a>
<a href="https://sports.yahoo.co.jp/keiba/directory/horse/2024106106/" data-cl-params="x">テストブリーズ</a>
'''


def _race(race_id, names, going='良'):
    return {
        'race_id': race_id, 'R': int(race_id[-2:]), 'レース名': 'カトレアS', '馬場': 'ダ', '距離': 1600,
        '馬場状態': going, '頭数': len(names), '前半3F': 35.2, '後半3F': 36.7, '競馬場': '東京',
        'horses': [{'着順': i + 1, '枠番': '1', '馬番': i + 1, '馬名': n, '斤量': '57', '騎手': 'ルメール',
                    'タイム': f'1:37.{i}', '通過': '3-3', '上り': '36.6', '単勝': '1.5', '人気': str(i + 1),
                    '馬体重': '480(0)'} for i, n in enumerate(names)],
    }


@pytest.fixture
def dirs(tmp_path):
    cards = tmp_path / 'cards'
    results = tmp_path / 'data_jra'
    cards.mkdir()
    results.mkdir()
    (results / '20261129_東京.json').write_text(json.dumps(
        [_race('202605050809', ['ノシェリー', 'テストブリーズ'])], ensure_ascii=False), encoding='utf-8')
    # 対象日以降のファイルは読まない（作り直しで中身が変わらないように）。
    (results / '20261220_東京.json').write_text(json.dumps(
        [_race('202605060101', ['テストブリーズ'])], ensure_ascii=False), encoding='utf-8')
    return cards, results


def _index(dirs, before=date(2026, 12, 16)):
    cards, results = dirs
    return snavi_horse.LocalIndex(before, cards_dir=str(cards), results_dir=str(results),
                                  trends_dir=str(cards.parent / 'trends'))


class FakeOpener:
    def __init__(self, pages):
        self.pages = pages
        self.urls = []

    def __call__(self, request, timeout=None):
        url = request.full_url
        self.urls.append(url)
        for key, page in self.pages.items():
            if key in url:
                return _Response(page)
        raise OSError('not found')


class _Response:
    def __init__(self, text):
        self.text = text

    def read(self):
        return self.text.encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_出走レースを_netkeibaの競走成績と同じキーで読む():
    runs = snavi_horse.parse_runs(HORSE_PAGE)
    # 取消は走っていないので数えない（form.parse_recent_runs と同じ）。
    assert [r['date'] for r in runs] == ['2026/11/29', '2026/06/06']
    first, debut = runs
    assert first['race_id'] == '202605050809' and first['race_no'] == 9
    assert (first['meeting'], first['surface'], first['distance'], first['field_size']) == ('東京', 'ダート', 1600, 16)
    assert (first['rank'], first['umaban'], first['ninki'], first['odds']) == (4, 8, 1, 1.5)
    assert (first['jockey'], first['kinryo']) == ('C.ルメール', 57.0)
    assert (first['weight'], first['weight_diff']) == (480, 0)
    assert (first['time'], first['margin'], first['passing'], first['last3f']) == ('1:37.1', '0.2', '3-3', 36.6)
    # 1着の着順のセルには色分けの class が足される。それでも読む（2026-12-16 に取りこぼした形）。
    assert debut['rank'] == 1 and debut['margin'] == '-0.1'
    assert debut['jockey'] == '幸英明'
    assert debut['weight'] == 472 and 'weight_diff' not in debut


def test_父と生年を読む():
    profile = snavi_horse.parse_profile(HORSE_PAGE)
    assert profile == {'name': 'テストブリーズ', 'sire': 'ホットロッドチャーリー', 'birth_year': 2024}


def test_手元のデータで馬を特定してスポーツナビから取り_data_jraで馬場を補う(dirs):
    opener = FakeOpener({'race/result/2605050809': RESULT_PAGE, 'horse/2024106106/': HORSE_PAGE})
    runs = snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), sire='ホットロッドチャーリー',
                                         birth_year=2024, opener=opener)
    assert len(runs) == 2
    assert runs[0]['race'] == 'カトレアS'          # 4文字で切れた名前を data_jra の正式名に
    assert runs[0]['going'] == '良'
    assert runs[0]['pace'] == '35.2-36.7'
    assert 'going' not in runs[1]                  # data_jra に無いレースは欄ごと載せない
    # 名前検索はしない。結果ページ → 馬のページの2回だけ。
    assert len(opener.urls) == 2


def test_中央のカードにhorse_idがあれば結果ページを引かない(dirs):
    cards, _ = dirs
    (cards / '2026-11-29.json').write_text(json.dumps({'races': [{'entries': [
        {'name': 'テストブリーズ', 'horse_id': '2024106106', 'recent': []}]}]}, ensure_ascii=False),
        encoding='utf-8')
    opener = FakeOpener({'horse/2024106106/': HORSE_PAGE})
    runs = snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), opener=opener)
    assert len(runs) == 2 and len(opener.urls) == 1


def test_父か生年が出馬表と合わなければ推測で当てない(dirs):
    opener = FakeOpener({'race/result/': RESULT_PAGE, 'horse/2024106106/': HORSE_PAGE})
    assert snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), sire='オルフェーヴル',
                                         opener=opener) is None
    assert snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), birth_year=2023,
                                         opener=opener) is None


def _two_horses(cards):
    (cards / '2026-11-29.json').write_text(json.dumps({'races': [{'entries': [
        {'name': 'テストブリーズ', 'horse_id': '2024106106',
         'prev_opponents': {'opponents': [{'name': 'テストブリーズ', 'horse_id': '2019100000'}]}}]}]},
        ensure_ascii=False), encoding='utf-8')


def test_同じ名前の馬が2頭いれば_父と生年が合う1頭に絞る(dirs):
    cards, _ = dirs
    _two_horses(cards)
    old = HORSE_PAGE.replace('2024年4月9日', '2019年3月1日')
    opener = FakeOpener({'horse/2024106106/': HORSE_PAGE, 'horse/2019100000/': old})
    runs = snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), birth_year=2024, opener=opener)
    assert runs and runs[0]['date'] == '2026/11/29'


def test_同じ名前の馬が2頭いて手がかりで絞れなければ当てない(dirs):
    cards, _ = dirs
    _two_horses(cards)
    opener = FakeOpener({'horse/': HORSE_PAGE})
    assert snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), opener=opener) is None


def test_前走の相手として載った馬も_horse_idで引ける(dirs):
    cards, _ = dirs
    (cards / '2026-11-29.json').write_text(json.dumps({'races': [{'entries': [
        {'name': '別の馬', 'horse_id': '2023100000', 'prev_opponents': {'opponents': [
            {'name': 'テストブリーズ', 'horse_id': '2024106106'}]}}]}]}, ensure_ascii=False),
        encoding='utf-8')
    index = _index(dirs)
    assert index.horse_ids('テストブリーズ') == {'2024106106'}


def _only_winner_column(dirs, winner, meeting='5東京8', card='2026-12-06'):
    cards, results = dirs
    (results / '20261129_東京.json').unlink()
    run = {'date': '2026/11/29', 'meeting': meeting, 'race_no': 9, 'winner': winner}
    (cards / f'{card}.json').write_text(json.dumps(
        {'races': [{'entries': [{'name': '別の馬', 'horse_id': '2024100001', 'recent': [run]}]}]},
        ensure_ascii=False), encoding='utf-8')


@pytest.mark.parametrize('winner', ['テストブリーズ', '(テストブリーズ)'])
def test_カードの勝ち馬の欄にしか名前が無くても_結果ページから特定する(dirs, winner):
    """2026-12-23 名古屋大賞典のワンダーディーン・ロンギングフォユー。"""
    _only_winner_column(dirs, winner)
    opener = FakeOpener({'race/result/2605050809': RESULT_PAGE, 'horse/2024106106': HORSE_PAGE})
    assert snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), opener=opener)
    assert len(opener.urls) == 2


def test_勝ち馬の欄でも_父や生年が合わなければ当てない(dirs):
    _only_winner_column(dirs, 'テストブリーズ')
    opener = FakeOpener({'race/result/2605050809': RESULT_PAGE, 'horse/2024106106': HORSE_PAGE})
    assert snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), sire='オルフェーヴル',
                                         opener=opener) is None


@pytest.mark.parametrize('kw', [{'winner': 'テストブリーズ', 'meeting': '大井'},
                                {'winner': 'メイショウテストブリーズ'},
                                {'winner': 'テストブリーズ', 'card': '2026-12-20'}])
def test_勝ち馬の欄が地方_別の馬_対象日以降なら使わない(dirs, kw):
    _only_winner_column(dirs, **kw)
    with pytest.raises(snavi_horse.NotFoundLocally):
        snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), opener=FakeOpener({}))


@pytest.mark.parametrize('day,found', [('20251207', True), ('20261220', False)])
def test_過去の重賞の蓄積にある_horse_idを使う(dirs, day, found):
    """2026-12-23 名古屋大賞典のナルカミ。対象日以降のレースは使わない。"""
    cards, results = dirs
    (results / '20261129_東京.json').unlink()
    trends = cards.parent / 'trends'
    trends.mkdir()
    (trends / '202507050211.json').write_text(json.dumps(
        {'date': day, 'runners': [{'name': 'テストブリーズ', 'horse_id': '2024106106'}]},
        ensure_ascii=False), encoding='utf-8')
    opener = FakeOpener({'horse/2024106106': HORSE_PAGE})
    if found:
        assert snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), opener=opener)
    else:
        with pytest.raises(snavi_horse.NotFoundLocally):
            snavi_horse.fetch_recent_runs('テストブリーズ', _index(dirs), opener=opener)


def test_手元に手がかりが無ければ_NotFoundLocally(dirs):
    with pytest.raises(snavi_horse.NotFoundLocally):
        snavi_horse.fetch_recent_runs('いない馬', _index(dirs), opener=FakeOpener({}))
    with pytest.raises(snavi_horse.NotFoundLocally):
        snavi_horse.local_recent_runs('いない馬', _index(dirs))


def test_手元だけで組むときは_カードの近走と_data_jraを合わせる(dirs):
    cards, _ = dirs
    (cards / '2026-10-10.json').write_text(json.dumps({'races': [{'entries': [
        {'name': 'テストブリーズ', 'horse_id': '2024106106', 'error': None,
         'recent': [{'date': '2026/09/20', 'rank': 1, 'meeting': '4中山6'}]}]}]}, ensure_ascii=False),
        encoding='utf-8')
    runs = snavi_horse.local_recent_runs('テストブリーズ', _index(dirs))
    # 12-20 は対象日（12-16）より後なので入らない。
    assert [(r['date'], r['source']) for r in runs] == [('2026/11/29', 'data_jra'), ('2026/09/20', 'card')]
    latest = runs[0]
    assert (latest['rank'], latest['surface'], latest['going'], latest['jockey']) == (2, 'ダート', '良', 'ルメール')
    assert latest['margin'] == '0.1'               # 勝ち馬（1:37.0）との差


# ----------------------------------------------------------------------
# nar_card：取り先の並び
# ----------------------------------------------------------------------

def _entry():
    return {'name': 'テスト馬', 'belongs_jra': True, 'age': 2, 'sire': 'ホットロッドチャーリー',
            'recent_runs': [], 'last_run': {'note': '中央（JRA）所属。近走は別途あたること'}}


def _fail(name, **kw):
    raise form.FormError('403')


def test_上の取り先が取れれば下は試さない():
    calls = []

    def first(name, **kw):
        calls.append('sportsnavi')
        return [{'date': '2026/11/29', 'rank': 4}]

    entry = _entry()
    nar_card._annotate_jra_horse(entry, [('sportsnavi', first), ('netkeiba', _fail)],
                                 lambda s: None, date(2026, 12, 16))
    assert calls == ['sportsnavi']
    assert entry['jra_lookup'] == 'ok' and entry['jra_source'] == 'sportsnavi'
    assert 'スポーツナビ' in entry['last_run']['note']
    assert 'jra_partial' not in entry


def test_スポーツナビもnetkeibaも届かなければ手元のデータで_抜けの印を付ける():
    entry = _entry()
    nar_card._annotate_jra_horse(
        entry, [('sportsnavi', _fail), ('netkeiba', _fail),
                ('local', lambda name, **kw: [{'date': '2026/11/29', 'rank': 4}])],
        lambda s: None, date(2026, 12, 16))
    assert entry['jra_lookup'] == 'ok' and entry['jra_source'] == 'local'
    assert entry['jra_partial'] is True
    assert '要確認' in entry['last_run']['note']


def test_どれも取れず_1つでも絞れないと答えたら_unresolved():
    entry = _entry()
    nar_card._annotate_jra_horse(entry, [('sportsnavi', lambda name, **kw: None), ('netkeiba', _fail)],
                                 lambda s: None, date(2026, 12, 16))
    assert entry['jra_lookup'] == 'unresolved'


def test_どれも取れなければ_error_と理由を残す():
    entry = _entry()

    def not_found(name, **kw):
        raise snavi_horse.NotFoundLocally('いない')

    tries = []

    def counted(name, **kw):
        tries.append(1)
        raise snavi_horse.NotFoundLocally('いない')

    nar_card._annotate_jra_horse(entry, [('sportsnavi', counted), ('netkeiba', _fail),
                                         ('local', not_found)],
                                 lambda s: None, date(2026, 12, 16))
    assert entry['jra_lookup'] == 'error'
    assert 'netkeiba: 403' in entry['jra_lookup_error']
    assert len(tries) == 1        # 手元に手がかりが無いのは取り直さない


# ----------------------------------------------------------------------
# 中央のカードの予備（2026-12-16〜）
# ----------------------------------------------------------------------

PED_PAGE = HORSE_PAGE.replace('''    <div class="hr-horsePedigree__gen1st hr-horsePedigree__gen1st--sire">
      ホットロッドチャーリー
    </div>
</div></div>''', '''    <div class="hr-horsePedigree__gen1st hr-horsePedigree__gen1st--sire">
      ホットロッドチャーリー
    </div>
    <div class="hr-horsePedigree__gen1st hr-horsePedigree__gen1st--dam">
      <a href="/keiba/directory/horse/2012104168/">オメガハートソング</a>
    </div>
  </div>
  <div class="hr-horsePedigree__genSecond">
    <div class="hr-horsePedigree__genSecond hr-horsePedigree__genSecond--sire">Oxbow</div>
    <div class="hr-horsePedigree__genSecond hr-horsePedigree__genSecond--dam">Indian Miss</div>
    <div class="hr-horsePedigree__genSecond hr-horsePedigree__genSecond--sire">
      <a href="/keiba/directory/horse/2000101517/">ゼンノロブロイ</a>
    </div>
    <div class="hr-horsePedigree__genSecond hr-horsePedigree__genSecond--dam">オメガアイランド</div>
</div></div>''')


def test_血統表から父_母_母父を読む():
    assert snavi_horse.parse_pedigree(PED_PAGE) == {
        'sire': 'ホットロッドチャーリー', 'dam': 'オメガハートソング', 'broodmare_sire': 'ゼンノロブロイ'}


def test_カードの予備は対象日より前の走りだけで組み_馬場別は分かる分だけ数える(dirs):
    opener = FakeOpener({'horse/2024106106/': PED_PAGE})
    got = snavi_horse.card_fallback('2024106106', date(2026, 11, 29), _index(dirs, date(2026, 12, 16)),
                                    opener=opener)
    # 11-29 当日の走りは入れない（当日のカードに当日の結果が混ざらないように）。
    assert [r['date'] for r in got['recent']] == ['2026/06/06']
    assert got['going_record'] == {}            # 6/6 は data_jra に無く、馬場が分からない
    assert got['pedigree']['broodmare_sire'] == 'ゼンノロブロイ'

    got = snavi_horse.card_fallback('2024106106', date(2026, 12, 16), _index(dirs), opener=opener)
    assert got['going_record'] == {'良': [0, 0, 0, 1]}   # 11-29 カトレアS 4着（良）


def test_netkeibaが続けて落ちたら_その回は叩かず予備で埋める(monkeypatch):
    import card
    import form as form_module

    entries = {n: {'horse_id': f'20241000{n:02d}', 'name': f'馬{n}'} for n in range(1, 6)}
    monkeypatch.setattr(form_module, 'fetch_entries', lambda race_id, opener=None: entries)
    netkeiba_calls = []

    def blocked(url, opener=None):
        netkeiba_calls.append(url)
        raise form_module.FormError('HTTP Error 403: Forbidden')
    monkeypatch.setattr(form_module, '_fetch', blocked)
    monkeypatch.setattr(card, 'attach_equipment_and_training', lambda *a, **k: {})
    used = []

    def fallback(horse_id):
        used.append(horse_id)
        return {'recent': [{'date': '2026/11/29', 'rank': 1}], 'going_record': {},
                'pedigree': {'sire': 'X'}}

    out = card.build_entries('202606050811', sleep=lambda s: None, fallback=fallback)
    assert len(netkeiba_calls) == card.NetkeibaBreaker.LIMIT    # 4頭目からは netkeiba に行かない
    assert len(used) == 5
    assert all(e['error'] is None and e['source'] == 'sportsnavi' for e in out)
    assert all(e['going_record_partial'] for e in out)
    assert '403' in out[0]['netkeiba_error']


def test_予備も取れなければ従来どおり_errorを残す(monkeypatch):
    import card
    import form as form_module

    monkeypatch.setattr(form_module, 'fetch_entries',
                        lambda race_id, opener=None: {1: {'horse_id': '2024100001', 'name': '馬1'}})
    monkeypatch.setattr(form_module, '_fetch',
                        lambda url, opener=None: (_ for _ in ()).throw(form_module.FormError('403')))
    monkeypatch.setattr(card, 'attach_equipment_and_training', lambda *a, **k: {})

    def broken(horse_id):
        raise form_module.FormError('スポーツナビにも届かない')

    out = card.build_entries('202606050811', sleep=lambda s: None, fallback=broken)
    assert out[0]['error'] == '403' and out[0]['recent'] == []
    assert 'source' not in out[0]


def test_予備で0走なら_取れたことにしない(monkeypatch):
    """スポーツナビは地方の走りを載せない。地方からの転入馬が新馬に見えてしまう（12-13 ベストグリーン）。"""
    import card
    import form as form_module

    monkeypatch.setattr(form_module, 'fetch_entries',
                        lambda race_id, opener=None: {1: {'horse_id': '2024100001', 'name': '馬1'}})
    monkeypatch.setattr(form_module, '_fetch',
                        lambda url, opener=None: (_ for _ in ()).throw(form_module.FormError('403')))
    monkeypatch.setattr(card, 'attach_equipment_and_training', lambda *a, **k: {})
    out = card.build_entries('202606050811', sleep=lambda s: None,
                             fallback=lambda horse_id: {'recent': [], 'going_record': {},
                                                        'pedigree': {'sire': 'X'}})
    assert out[0]['error'] and '要確認' in out[0]['error']
    assert out[0]['pedigree'] == {'sire': 'X'}     # 血統は残す


# ---- 中央から地方へ移った馬（2026-12-27 中島記念のテイエムサンレーヴ） ----

JRA_RUN = {'race_id': '202608040509', 'distance': 1800, 'rank': 3}
DAY_1227 = date(2026, 12, 27)


def _transfer(**kw):
    return dict({'name': 'テイエムサンレーヴ', 'sire': 'X', 'age': 3, 'belongs_jra': False,
                 'record_all': {'starts': 5}, 'recent_runs': [{'date': '20261108'}],
                 'last_run': {'finish': 1, 'distance': 1400}}, **kw)


def _not_here(name, **kw):
    raise snavi_horse.NotFoundLocally('いません')


def _must_not_run(name, **kw):
    raise AssertionError('呼んではいけない取り先')


def test_中央から移った馬に中央の近走が付き_地方の前走は残る():
    entry = _transfer()
    nar_card._annotate_transfer(
        entry, [('sportsnavi', lambda name, **kw: [JRA_RUN]), ('netkeiba', _must_not_run)],
        lambda s: None, DAY_1227)
    assert entry['jra_recent_runs'] == [JRA_RUN] and entry['transfer_lookup'] == 'ok'
    assert entry['last_run']['finish'] == 1 and '中央の出走歴あり' in entry['last_run']['note']
    assert 'jra_lookup' not in entry       # 「error なら◎を打たない」の対象にしない


def test_移籍馬に_netkeiba_の馬名検索は使わず_手がかりが無ければ待たない():
    entry, waits = _transfer(), []
    nar_card._annotate_transfer(
        entry, [('sportsnavi', _not_here), ('netkeiba', _must_not_run), ('local', _not_here)],
        waits.append, DAY_1227)
    assert entry['transfer_lookup'] == 'not_found' and waits == []
    assert 'jra_recent_runs' not in entry


def test_移籍馬で父や生年が合わない同名馬なら_手元のデータにも進まない():
    entry = _transfer()
    nar_card._annotate_transfer(
        entry, [('sportsnavi', lambda name, **kw: None), ('local', _must_not_run)],
        lambda s: None, DAY_1227)
    assert entry['transfer_lookup'] == 'unresolved' and 'jra_recent_runs' not in entry


def test_全走が見えている馬と_中央の走りが無い馬には足さない():
    full = _transfer(record_all={'starts': 1})
    nar_card._annotate_transfer(full, [('sportsnavi', _must_not_run)], lambda s: None, DAY_1227)
    assert 'transfer_lookup' not in full
    nar_only = _transfer()
    nar_card._annotate_transfer(
        nar_only, [('sportsnavi', lambda name, **kw: [{'race_id': '202655110811'}])],
        lambda s: None, DAY_1227)
    assert nar_only['transfer_lookup'] == 'ok' and 'jra_recent_runs' not in nar_only


def test_移籍馬でスポーツナビに届かなければ手元のデータを使い印を付ける():
    entry = _transfer(recent_runs=[], last_run={'note': '出走記録なし'})
    nar_card._annotate_transfer(
        entry, [('sportsnavi', _fail), ('local', lambda name, **kw: [JRA_RUN])],
        lambda s: None, DAY_1227)
    assert entry['jra_source'] == 'local' and entry['jra_partial'] is True
    assert '中央の出走歴あり' in entry['last_run']['note']
