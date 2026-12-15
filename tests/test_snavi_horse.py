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
    return snavi_horse.LocalIndex(before, cards_dir=str(cards), results_dir=str(results))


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
