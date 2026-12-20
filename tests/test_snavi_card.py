# -*- coding: utf-8 -*-
"""snavi_card（中央のレース一覧・出馬表の予備）と card.py への組み込み。"""

import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import card  # noqa: E402
import form  # noqa: E402
import snavi_card  # noqa: E402

# スポーツナビのページ（2026-12-16 の実ページの書き方を縮めたもの）。
MONTHLY = '''
<td class="hr-tableSchedule__data hr-tableSchedule__data--date" rowspan="2">
  13日（日）
  <p><a href="/keiba/race/list/26090504" data-cl-params="_cl_link:day;">5回阪神4日</a></p>
</td>
<td class="hr-tableSchedule__data hr-tableSchedule__data--date" rowspan="2">
  19日（土）
  <p><a href="/keiba/race/list/26060505" data-cl-params="_cl_link:day;">5回中山5日</a></p>
</td>
'''

LIST = '''
<a href="/keiba/race/list/26060504">中山</a><a href="/keiba/race/list/26090504">阪神</a>
<tr class="hr-tableSchedule__oddline">
  <td class="hr-tableSchedule__data hr-tableSchedule__data--date" rowspan="2">
    1R<p>10:01</p>
  </td>
  <td class="hr-tableSchedule__data" rowspan="2">
    <div class="hr-tableSchedule__dataArea">
      <a class="hr-tableSchedule__link" href="/keiba/race/index/2609050401" data-cl-params="x">
        <span class="hr-tableSchedule__title">サラ系2歳未勝利</span>
      </a>
      <div class="hr-tableSchedule__status">
        <span class="hr-tableSchedule__statusText">ダート・右 1400m 2歳未勝利 馬齢</span>
      </div>
    </div>
  </td>
</tr>
<tr class="hr-tableSchedule__evenline">
  <td class="hr-tableSchedule__data hr-tableSchedule__data--date" rowspan="2">
    11R<p>15:40</p>
  </td>
  <td class="hr-tableSchedule__data" rowspan="2">
    <div class="hr-tableSchedule__dataArea">
      <a class="hr-tableSchedule__link" href="/keiba/race/index/2609050411" data-cl-params="x">
        <span class="hr-tableSchedule__title">阪神ジュベナイルフィリーズ</span>
        <span class="hr-label hr-label--g1">GI</span>
      </a>
      <div class="hr-tableSchedule__status">
        <span class="hr-tableSchedule__statusText">芝・右・外 1600m 2歳オープン 馬齢</span>
      </div>
    </div>
  </td>
</tr>
<tr class="hr-tableSchedule__oddline">
  <td class="hr-tableSchedule__data hr-tableSchedule__data--date" rowspan="2">
    12R<p> - </p>
  </td>
  <td class="hr-tableSchedule__data" rowspan="2">
    <div class="hr-tableSchedule__dataArea">
      <a class="hr-tableSchedule__link" href="/keiba/race/index/2609050412" data-cl-params="x">
        <span class="hr-tableSchedule__title">甲東特別</span>
      </a>
      <div class="hr-tableSchedule__status">
        <span class="hr-tableSchedule__statusText">芝・右 1600m 3歳以上2勝クラス(1000万下) 定量</span>
      </div>
    </div>
  </td>
</tr>
'''

DENMA = '''
<tr class="hr-table__row" data-uma-ban="1" data-ninki="1" data-original-index="0">
  <td class="hr-table__data hr-table__data--number"><span>1</span></td>
  <td class="hr-table__data hr-table__data--number">1</td>
  <td class="hr-table__data hr-table__data--name">
    <a href="/keiba/directory/horse/2024107165/" data-cl-params="x">ジーティーマイカ</a>
    <p>牝2/黒鹿毛</p>
  </td>
  <td class="hr-table__data hr-table__data--name"><a href="/keiba/directory/jockey/01126/" data-cl-params="x">松山 弘平</a><p>55.0</p></td>
  <td class="hr-table__data hr-table__data--name"><a href="/keiba/directory/trainer/01210/" data-cl-params="x">前川 恭子</a><p>(栗東)</p></td>
  <td class="hr-table__data hr-table__data--horsePedigree">
    <p>
      父：シスキン
    </p>
    <p>
      母：<a href="/keiba/directory/horse/2014106138/">ベルカプリ</a>
    </p>
    <p>
      (母父：<a href="/keiba/directory/horse/2001103114/">ダイワメジャー</a>)
    </p>
  </td>
  <td class="hr-table__data hr-table__data--name"><p>460(+6)</p></td>
</tr>
<tr class="hr-table__row" data-uma-ban="2" data-ninki="5" data-original-index="1">
  <td class="hr-table__data hr-table__data--name">
    <a href="/keiba/directory/horse/2024104563/" data-cl-params="x">ワンダフルワールド</a>
    <p>セ3/鹿毛</p>
  </td>
  <td class="hr-table__data hr-table__data--name"><a href="/keiba/directory/jockey/01180/">斎藤 新</a><p>57.0</p></td>
  <td class="hr-table__data hr-table__data--name"><a href="/keiba/directory/trainer/01001/">某</a><p>(美浦)</p></td>
  <td class="hr-table__data hr-table__data--name"><p></p></td>
</tr>
'''


def test_月の日程から_その日の開催のページを拾う():
    assert snavi_card.day_list_ids(MONTHLY, date(2026, 12, 19)) == ['26060505']
    assert snavi_card.day_list_ids(MONTHLY, date(2026, 12, 1)) == []
    assert snavi_card.venue_list_ids(LIST) == ['26060504', '26090504']


def test_レース一覧を_cardと同じ形で読む():
    races = snavi_card.parse_list(LIST)
    first, jf, last = races
    assert first == {'race_id': '202609050401', 'venue': '阪神', 'race_no': 1, 'name': '2歳未勝利',
                     'start_time': '10:01', 'surface': 'ダート', 'distance': 1400, 'turn': '右',
                     'field_size': None, 'grade': None, 'source': 'sportsnavi'}
    assert (jf['grade'], jf['surface'], jf['distance']) == ('G1', '芝', 1600)
    assert last['start_time'] is None and last['grade'] == '2勝'
    assert card.race_class(first) == '未勝利'


def test_出馬表を_form_parse_entriesと同じ形で読む():
    entries = snavi_card.parse_denma(DENMA)
    assert entries[1] == {
        'horse_id': '2024107165', 'age': 2, 'sex': '牝', 'affiliation': '栗東',
        'name': 'ジーティーマイカ', 'weight': 460, 'weight_diff': 6, 'kinryo': 55.0,
        'jockey': '松山弘平',
        'pedigree': {'sire': 'シスキン', 'dam': 'ベルカプリ', 'broodmare_sire': 'ダイワメジャー'}}
    assert (entries[2]['sex'], entries[2]['age'], entries[2]['weight']) == ('セ', 3, None)


def test_netkeibaの一覧が読めなければ予備で読む(monkeypatch):
    def blocked(url, opener=None):
        raise form.FormError('HTTP Error 403: Forbidden')
    monkeypatch.setattr(form, '_fetch', blocked)
    races = card.fetch_race_list(date(2026, 12, 13), fallback=lambda day: snavi_card.parse_list(LIST))
    assert len(races) == 3
    with pytest.raises(card.CardError):
        card.fetch_race_list(date(2026, 12, 13))           # 予備が無ければ従来どおり


def test_netkeibaの出馬表が読めなければ予備で読む(monkeypatch):
    def blocked(race_id, opener=None):
        raise form.FormError('HTTP Error 403: Forbidden')
    monkeypatch.setattr(form, 'fetch_entries', blocked)
    monkeypatch.setattr(form, '_fetch', lambda url, opener=None: (_ for _ in ()).throw(form.FormError('403')))
    monkeypatch.setattr(card, 'attach_equipment_and_training', lambda *a, **k: {})
    out = card.build_entries('202609050411', sleep=lambda s: None,
                             entries_fallback=lambda race_id: snavi_card.parse_denma(DENMA))
    assert [e['umaban'] for e in out] == [1, 2]
    assert out[0]['horse_id'] == '2024107165'
    with pytest.raises(form.FormError):
        card.build_entries('202609050411', sleep=lambda s: None)   # 予備が無ければ従来どおり
