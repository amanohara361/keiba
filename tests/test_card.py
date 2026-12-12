import urllib.parse
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""カード作成（方針B の取得側）の検証。ネットワークには接続しない。

ここで確かめるのは「第14章の1次スクリーニングを条文どおりに実装したか」と
「ページの見た目が変わってもレースを取りこぼさないか」の2点。
実際のページ構造は Actions 側の `card.py probe` で確認する
（サンドボックスからは netkeiba に到達できない）。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import date  # noqa: E402

import card  # noqa: E402
import form as form_module  # noqa: E402


RACE_LIST = '''
<dl class="RaceList_DataList">
<dd><ul>
<li class="RaceList_DataItem">
  <a href="../race/shutuba.html?race_id=202601010601&amp;rf=race_list">
    <div class="Race_Num"><span>1</span>R</div>
    <span class="RaceList_Itemtime">09:50</span>
    <span class="ItemTitle">2歳新馬</span>
    <span class="ItemLong">芝・右 1500m</span>
    <span class="RaceList_Itemtime">12頭</span>
  </a>
</li>
<li class="RaceList_DataItem">
  <a href="../race/shutuba.html?race_id=202601010611&amp;rf=race_list">
    <span class="RaceList_Itemtime">15:25</span>
    <span class="Icon_GradeType Icon_GradeType5 Icon_GradePos01"></span>
    <span class="ItemTitle">UHB賞</span>
    <span class="ItemLong">芝・右 1200m</span>
    <span class="RaceList_Itemtime">16頭</span>
  </a>
</li>
<li class="RaceList_DataItem">
  <a href="../race/shutuba.html?race_id=202604020607&amp;rf=race_list">
    <span class="RaceList_Itemtime">15:35</span>
    <span class="Icon_GradeType Icon_GradeType3 Icon_GradePos01"></span>
    <span class="Icon_GradeType Icon_GradeType13"></span>
    <span class="ItemTitle">レパードステークス</span>
    <span class="ItemLong">ダ・左 1800m</span>
    <span class="RaceList_Itemtime">12頭</span>
  </a>
</li>
</ul></dd>
</dl>
'''


# ----------------------------------------------------------------------
# レース一覧
# ----------------------------------------------------------------------

def test_その日のレースを一覧できる():
    races = card.parse_race_list(RACE_LIST)
    assert len(races) == 3
    uhb = [r for r in races if r['race_id'] == '202601010611'][0]
    assert uhb['venue'] == '札幌'
    assert uhb['race_no'] == 11
    assert uhb['name'] == 'UHB賞'
    assert uhb['start_time'] == '15:25'
    assert uhb['surface'] == '芝'
    assert uhb['distance'] == 1200
    assert uhb['field_size'] == 16


def test_場とR番号はrace_idから引くのでHTMLに依存しない():
    """netkeiba は div の階層をよく変える。race_id との対応は変わらない。"""
    races = card.parse_race_list(
        '<li class="RaceList_DataItem"><a href="?race_id=202604020607"></a></li>')
    assert races[0]['venue'] == '新潟'
    assert races[0]['race_no'] == 7


def test_ダは表記をダートに揃える():
    races = card.parse_race_list(RACE_LIST)
    leopard = [r for r in races if r['race_id'] == '202604020607'][0]
    assert leopard['surface'] == 'ダート'
    assert leopard['grade'] == 'G3'


def test_クラス表示のアイコンだけを読む():
    """同じ塊に Icon_GradeType13（別の意味）が入る。位置で選び分ける。"""
    races = card.parse_race_list(RACE_LIST)
    leopard = [r for r in races if r['race_id'] == '202604020607'][0]
    assert leopard['grade'] == 'G3'


def test_16から18は重賞ではなくクラス():
    """浜名湖特別（2勝クラス）をG2と読み違えて素通りさせた実例がある。"""
    block = ('<li class="RaceList_DataItem"><a href="?race_id=202607020606">'
             '<span class="ItemTitle">浜名湖特別</span>'
             '<span class="Icon_GradeType Icon_GradeType17 Icon_GradePos01"></span>'
             '</a></li>')
    race = card.parse_race_list(block)[0]
    assert race['grade'] == '2勝'
    assert card.screen(race)['score'] == 0      # 重賞のような加点はしない


def test_知らないアイコン番号は重賞に化けさせない():
    block = ('<li class="RaceList_DataItem"><a href="?race_id=202607020606">'
             '<span class="Icon_GradeType Icon_GradeType99 Icon_GradePos01"></span>'
             '</a></li>')
    assert card.parse_race_list(block)[0]['grade'] is None


def test_特別戦はアイコンでしかクラスが分からない():
    """「3歳以上2勝クラス」は名前から読めるが、特別戦は名前に入らない。"""
    assert card.race_class({'name': '3歳以上2勝クラス', 'grade': None}) == '2勝'
    assert card.race_class({'name': '富良野特別', 'grade': None}) is None
    assert card.race_class({'name': '富良野特別', 'grade': '2勝'}) == '2勝'


def test_名前に条件が無い牝馬限定重賞も加点する():
    """ローズS・紫苑Sは名前に「牝」が無く、加点が一度も働いていなかった。
    出馬表の競走条件（conditions.parse_terms）を優先する。"""
    race = make_race(name='ローズS', grade='G2')
    race['conditions'] = {'female_only': True, 'weight_rule': '馬齢'}
    assert '牝馬限定重賞（第5章・第9章が働きやすい）' in card.screen(race)['reasons']
    race['conditions'] = {'female_only': False, 'weight_rule': '馬齢'}
    assert '牝馬限定重賞（第5章・第9章が働きやすい）' not in card.screen(race)['reasons']


def test_名前に条件が無いハンデ戦も加点する():
    """京成杯AH・新潟記念・オクトーバーSは名前に「ハンデ」が無い。"""
    race = make_race(name='京成杯AH', grade='G3')
    race['conditions'] = {'female_only': False, 'weight_rule': 'ハンデ'}
    assert 'ハンデ戦（第13章の高配当条件）' in card.screen(race)['reasons']
    race['conditions'] = {'female_only': False, 'weight_rule': '別定'}
    assert 'ハンデ戦（第13章の高配当条件）' not in card.screen(race)['reasons']


def test_競走条件が読めなければ名前で判定する():
    race = make_race(name='オープン特別ハンデ')
    race['conditions'] = {'female_only': None, 'weight_rule': None}
    assert 'ハンデ戦（第13章の高配当条件）' in card.screen(race)['reasons']
    race = make_race(name='府中牝馬S', grade='G2')
    race['conditions'] = None
    assert '牝馬限定重賞（第5章・第9章が働きやすい）' in card.screen(race)['reasons']


def test_同じレースを二重に数えない():
    races = card.parse_race_list(RACE_LIST + RACE_LIST)
    assert len(races) == 3


# ----------------------------------------------------------------------
# 1次スクリーニング（第14章）
# ----------------------------------------------------------------------

def make_race(name='テスト賞', grade=None, surface='芝'):
    return {'race_id': '202601010611', 'name': name, 'grade': grade,
            'surface': surface, 'venue': '札幌', 'race_no': 11}


def test_2歳新馬戦は無条件で除外する():
    result = card.screen(make_race(name='2歳新馬'))
    assert result['excluded'] is not None
    assert '新馬' in result['excluded']


def test_障害レースは無条件で除外する():
    result = card.screen(make_race(name='障害3歳以上未勝利', surface='障'))
    assert result['excluded'] is not None


def test_重賞は優先度が上がる():
    result = card.screen(make_race(grade='G3'))
    assert result['excluded'] is None
    assert result['score'] > 0


def test_ハンデ戦は優先度が上がる():
    plain = card.screen(make_race(name='オープン特別'))
    handicap = card.screen(make_race(name='オープン特別ハンデ'))
    assert handicap['score'] > plain['score']


def test_未勝利は優先度が下がる():
    result = card.screen(make_race(name='3歳未勝利'))
    assert result['score'] < 0
    assert result['excluded'] is None       # 除外ではなく優先度を下げるだけ


def test_1番人気が1倍台前半なら大きく下げる():
    """第8章「1倍台の圧倒的1番人気は見送り」と整合させる。"""
    race = make_race(grade='G3')
    strong = card.screen(race, {'favourite': 1.3, 'spread': 8.0})
    normal = card.screen(race, {'favourite': 4.2, 'spread': 8.0})
    assert strong['score'] < normal['score']
    assert any('1倍台' in r for r in strong['reasons'])


def test_上位人気が割れていれば優先度が上がる():
    race = make_race(grade='G3')
    split = card.screen(race, {'favourite': 4.2, 'spread': 2.5})
    clear = card.screen(race, {'favourite': 4.2, 'spread': 9.0})
    assert split['score'] > clear['score']


def test_候補は点数の高い順に選ぶ():
    races = [
        {**make_race(name='3歳未勝利'), 'start_time': '10:00',
         'screening': card.screen(make_race(name='3歳未勝利'))},
        {**make_race(grade='G3'), 'start_time': '15:35',
         'screening': card.screen(make_race(grade='G3'))},
        {**make_race(name='2歳新馬'), 'start_time': '09:50',
         'screening': card.screen(make_race(name='2歳新馬'))},
    ]
    chosen = card.select_candidates(races, limit=2)
    assert [r['name'] for r in chosen] == ['テスト賞', '3歳未勝利']
    # 除外されたレースは候補に入らない
    assert all(r['screening']['excluded'] is None for r in chosen)


# ----------------------------------------------------------------------
# カードの鮮度
# ----------------------------------------------------------------------

def test_夕方以降なら翌日を対象にする():
    """前夜に走らせるため。金曜21時に金曜（開催なし）のカードを作らない。"""
    from datetime import datetime
    import bets
    friday_night = datetime(2026, 8, 14, 21, 7, tzinfo=bets.JST)
    assert card.target_day(friday_night) == date(2026, 8, 15)


def test_夕方より前なら当日を対象にする():
    """予備の01:07と、朝の取り直しの両方がこの枝を通る。"""
    from datetime import datetime
    import bets
    assert card.target_day(datetime(2026, 8, 15, 1, 7, tzinfo=bets.JST)) == date(2026, 8, 15)
    assert card.target_day(datetime(2026, 8, 15, 7, 0, tzinfo=bets.JST)) == date(2026, 8, 15)


def test_作りたてのカードは作り直さない(tmp_path, monkeypatch):
    """定時実行を二重にかけても取得が二度走らないための逃げ道。"""
    from datetime import datetime, timedelta
    import bets

    monkeypatch.setattr(card, 'CARDS_DIR', str(tmp_path))
    day = date(2026, 8, 15)
    made = datetime(2026, 8, 14, 21, 30, tzinfo=bets.JST)
    card.save_card({'date': day.isoformat(),
                    'generated_at': made.isoformat(), 'races': []})

    now = made + timedelta(hours=4)
    assert card.card_age_hours(day, now=now) == pytest.approx(4.0)


def _race_with_recent(filled):
    entry = {'jockey': '騎手', 'kinryo': 57.0, 'sex': '牡',
             'recent': [{'date': '2026/11/01', 'finish': 1}] if filled else [],
             'pedigree': {'sire': 'キズナ'} if filled else {}}
    return {'candidate': True, 'odds': {'1': 2.0},
            'conditions': {'weather': '晴', 'turn': '右', 'race_terms': '定量'},
            'entries': [entry]}


def test_作り直しで近走が空になるなら前のカードを残す():
    """2026-12-12、遅れた予備の定時実行が 403 で空のカードを上書きした。"""
    old = {'races': [_race_with_recent(True)]}
    new = {'races': [_race_with_recent(False)]}
    assert card.newly_empty(old, new) == ['近走', '血統']


def test_前も空なら作り直しを止めない():
    old = {'races': [_race_with_recent(False)]}
    new = {'races': [_race_with_recent(False)]}
    assert card.newly_empty(old, new) == []
    assert card.newly_empty(None, new) == []


def test_カードが無ければ鮮度は分からない(tmp_path, monkeypatch):
    monkeypatch.setattr(card, 'CARDS_DIR', str(tmp_path))
    assert card.card_age_hours(date(2026, 8, 15)) is None


# ----------------------------------------------------------------------
# 馬ごとの事実（近走・血統）
# ----------------------------------------------------------------------

HORSE_PAGE = '''
<table class="db_h_race_results nk_tb_common">
<tr><th>日付</th><th>開催</th><th>天 気</th><th>R</th><th>レース名</th><th>頭 数</th>
    <th>枠 番</th><th>馬 番</th><th>オ ッ ズ</th><th>人 気</th><th>着 順</th><th>騎手</th>
    <th>斤 量</th><th>距離</th><th>馬 場</th><th>馬場 指数</th><th>タイム</th><th>着差</th>
    <th>上 が り 指 数</th><th>通過</th><th>ペース</th><th>上り</th><th>馬体重</th>
    <th>勝ち馬 (2着馬)</th></tr>
<tr><td>2026/07/19</td><td>2札幌2</td><td>晴</td><td>11</td><td>羊ヶ丘特別</td><td>14</td>
    <td>3</td><td>5</td><td>8.4</td><td>4</td><td>1</td><td>横山武</td>
    <td>54.0</td><td>芝1200</td><td>良</td><td></td><td>1:08.4</td><td>-0.2</td>
    <td></td><td>3-3</td><td>34.1-34.3</td><td>34.2</td><td>424(-2)</td>
    <td>(ウマニ)</td></tr>
<tr><td>2026/06/07</td><td>3東京4</td><td>雨</td><td>9</td><td>むらさき賞</td><td>18</td>
    <td>8</td><td>17</td><td>21.0</td><td>9</td><td>12</td><td>戸崎</td>
    <td>55.0</td><td>芝1400</td><td>重</td><td></td><td>1:22.9</td><td>1.4</td>
    <td></td><td>15-14</td><td>35.0-36.1</td><td>36.8</td><td>426(+2)</td>
    <td>ウマサン</td></tr>
</table>
<table class="blood_table detail">
<tr><td rowspan="16"><a href="/horse/ped/2015104123/">キズナ</a> 2010 青鹿毛</td>
    <td rowspan="8"><a href="/horse/ped/2005103228/">ディープインパクト</a> 2002</td>
    <td rowspan="4"><a href="/horse/ped/1999110099/">サンデーサイレンス</a> 1986</td></tr>
<tr><td rowspan="8"><a href="/horse/ped/1996100011/">キャットクイル</a> 1990</td></tr>
<tr><td rowspan="16"><a href="/horse/2012104555/">ウマノハハ</a> 2012 鹿毛</td>
    <td rowspan="8"><a href="/horse/ped/2003100234/">クロフネ</a> 1998</td>
    <td rowspan="4"><a href="/horse/ped/1993100022/">フレンチデピュティ</a> 1992</td></tr>
<tr><td rowspan="8"><a href="/horse/ped/2000100111/">ウマノソボ</a> 2000</td></tr>
</table>
'''


def test_近走を新しい順に読む():
    runs = form_module.parse_recent_runs(HORSE_PAGE)
    assert len(runs) == 2
    assert runs[0]['date'] == '2026/07/19'
    assert runs[0]['rank'] == 1
    assert runs[0]['jockey'] == '横山武'


def test_距離は馬場と数字に割る():
    runs = form_module.parse_recent_runs(HORSE_PAGE)
    assert runs[0]['surface'] == '芝'
    assert runs[0]['distance'] == 1200
    assert runs[1]['distance'] == 1400


def test_馬体重は増減と分けて持つ():
    runs = form_module.parse_recent_runs(HORSE_PAGE)
    assert runs[0]['weight'] == 424
    assert runs[0]['weight_diff'] == -2
    assert runs[1]['weight_diff'] == 2


def test_通過順と上がりを残す():
    """脚質（第8章「逃げ・先行馬を優先」）と不利の判定に要る。"""
    runs = form_module.parse_recent_runs(HORSE_PAGE)
    assert runs[0]['passing'] == '3-3'
    assert runs[0]['last3f'] == 34.2


def test_列の順が変わっても見出しで引く():
    """netkeiba は列を入れ替える。位置で読むと静かに間違った値が入る。"""
    swapped = HORSE_PAGE.replace(
        '<th>着 順</th><th>騎手</th>', '<th>騎手</th><th>着 順</th>').replace(
        '<td>1</td><td>横山武</td>', '<td>横山武</td><td>1</td>')
    runs = form_module.parse_recent_runs(swapped)
    assert runs[0]['rank'] == 1
    assert runs[0]['jockey'] == '横山武'


def test_見出しに空白が混ざっていても読む():
    """実物の見出しは「着 順」「オ ッ ズ」と1文字ずつ割れている。"""
    runs = form_module.parse_recent_runs(HORSE_PAGE)
    assert runs[0]['ninki'] == 4
    assert runs[0]['odds'] == 8.4
    assert runs[0]['field_size'] == 14


def test_馬場指数を馬場と取り違えない():
    """「馬 場」と「馬場 指数」は空白を詰めると紛らわしい。"""
    record = form_module.parse_going_record(HORSE_PAGE)
    assert record == {'良': [1, 0, 0, 0], '重': [0, 0, 0, 1]}


def test_近走の件数を絞れる():
    assert len(form_module.parse_recent_runs(HORSE_PAGE, limit=1)) == 1


def test_父と母父を取る():
    """第5章のダート適性・第12章の血統分析が使う。"""
    pedigree = form_module.parse_pedigree(HORSE_PAGE)
    assert pedigree['sire'] == 'キズナ'
    assert pedigree['dam'] == 'ウマノハハ'
    assert pedigree['broodmare_sire'] == 'クロフネ'


def test_血統表が無ければ空で返す():
    assert form_module.parse_pedigree('<html></html>') == {}


def test_競走成績が無ければ空で返す():
    assert form_module.parse_recent_runs('<html></html>') == []


# ----------------------------------------------------------------------
# 出馬表（馬番→horse_id・馬体重・斤量）
# ----------------------------------------------------------------------
#
# 2026-09-20にActionsのprobe entries-rawで確認した実物の形を縮めて使う
# （data/probe/last.txt、202609040611・ハンデンドレイクで実測）。
# 斤量は性齢（Barei）セルの直後の無地Txt_Cセルに入っている。

SHUTUBA_PAGE = '''
<tr class="HorseList">
<td class="Waku1 Txt_C"><span>1</span></td>
<td class="Umaban1 Txt_C">1</td>
<td class="HorseInfo">
<span class="HorseName"><a href="https://db.netkeiba.com/horse/2023106194" target="_blank" title="ハンデンドレイク">ハンデンドレイク</a></span>
</td>
<td class="Barei Txt_C">牡3</td>
<td class="Txt_C">56.0</td>
<td class="Jockey">
<a href="https://db.netkeiba.com/jockey/result/recent/01034/" target="_blank" title="酒井"> 酒井</a>
</td>
<td class="Trainer"><span class="Label3">地方</span><a href="https://db.netkeiba.com/trainer/result/recent/05625/" target="_blank" title="荒山勝">荒山勝</a></td>
<td class="Weight">

</td>
</tr>
<tr class="HorseList">
<td class="Waku2 Txt_C"><span>2</span></td>
<td class="Umaban2 Txt_C">2</td>
<td class="HorseInfo">
<span class="HorseName"><a href="https://db.netkeiba.com/horse/2022104321" target="_blank" title="ダミーウマ">ダミーウマ</a></span>
</td>
<td class="Barei Txt_C">牝4</td>
<td class="Txt_C">54.0</td>
<td class="Jockey">
<a href="https://db.netkeiba.com/jockey/result/recent/00000/" target="_blank" title="ダミー"> ダミー</a>
</td>
<td class="Trainer"><a href="https://db.netkeiba.com/trainer/result/recent/00000/" target="_blank" title="ダミー">ダミー</a></td>
<td class="Weight">
482(+2)
</td>
</tr>
'''


def test_出馬表から斤量を読む():
    """ハンデ戦は馬ごとに斤量が違い、これまで朝タスクが『未取得』としていた
    項目（2026-08-30新潟記念など）。出馬表にすでに載っているので読む。
    """
    entries = form_module.parse_entries(SHUTUBA_PAGE)
    assert entries[1]['kinryo'] == 56.0
    assert entries[2]['kinryo'] == 54.0


def test_出馬表の斤量以外の項目は従来どおり():
    entries = form_module.parse_entries(SHUTUBA_PAGE)
    assert entries[1]['horse_id'] == '2023106194'
    assert entries[1]['name'] == 'ハンデンドレイク'
    assert entries[1]['weight'] is None       # 馬体重は未発表もありうる
    assert entries[2]['weight'] == 482
    assert entries[2]['weight_diff'] == 2


def test_出馬表から所属を読む():
    """東西の遠征の判定に使う（予想メソッド 第2章・第3章、2026-10-24）。
    ラベルの無い厩舎セルは None のまま残す。"""
    entries = form_module.parse_entries(SHUTUBA_PAGE)
    assert entries[1]['affiliation'] == '地方'
    assert entries[2]['affiliation'] is None
    page = SHUTUBA_PAGE.replace('<td class="Trainer"><a',
                                '<td class="Trainer">\n<span class="Label2">栗東</span>\n<a')
    assert form_module.parse_entries(page)[2]['affiliation'] == '栗東'


def test_出馬表から騎手を読む():
    """カードに騎手が無く、朝の予想がセッションから出馬表を見に行っていた（2026-11-14）。"""
    entries = form_module.parse_entries(SHUTUBA_PAGE)
    assert entries[2]['jockey'] == 'ダミー'
    page = SHUTUBA_PAGE.replace('<a href="https://db.netkeiba.com/jockey/result/recent/00000/" target="_blank" title="ダミー"> ダミー</a>', '')
    assert form_module.parse_entries(page)[2]['jockey'] is None


def test_出馬表から性別を読む():
    """牝馬限定戦の判定と斤量の比較に使う（検証ノート 2026-10-12週・京都8R）。"""
    entries = form_module.parse_entries(SHUTUBA_PAGE)
    assert entries[1]['sex'] == '牡'
    assert entries[2]['sex'] == '牝'
    assert entries[1]['age'] == 3      # 年齢の読み取りは変わらない


def test_性齢セルが読めなければ性別はNone():
    page = SHUTUBA_PAGE.replace('<td class="Barei Txt_C">牡3</td>', '<td class="Barei Txt_C"></td>')
    entries = form_module.parse_entries(page)
    assert entries[1]['sex'] is None


def test_全頭牝馬なら牝馬限定の目印を立てる():
    assert card.all_female([{'sex': '牝'}, {'sex': '牝'}]) is True
    assert card.all_female([{'sex': '牝'}, {'sex': '牡'}]) is False
    assert card.all_female([{'sex': '牝'}, {'sex': 'セ'}]) is False


def test_性別が1頭でも不明なら牝馬限定は判定しない():
    assert card.all_female([{'sex': '牝'}, {'sex': None}]) is None
    assert card.all_female([{'sex': '牝'}, {}]) is None
    assert card.all_female([]) is None


def test_斤量セルが読めなければNone():
    page_without_kinryo = SHUTUBA_PAGE.replace('<td class="Txt_C">56.0</td>', '')
    entries = form_module.parse_entries(page_without_kinryo)
    assert entries[1]['kinryo'] is None


# ----------------------------------------------------------------------
# 馬名検索（交流重賞のJRA所属馬。地方の公式データにはhorse_idが無い）
# ----------------------------------------------------------------------
#
# 2026-08-13にActionsのprobeで確認した実物の形を縮めて使う
# （data/probe/last.txt、「ラッキーキッド」「キッド」で実測）。

SINGLE_MATCH_PAGE = '''
<title>ラッキーキッド (Lucky Kid) | 競走馬データ - netkeiba</title>
<link rel="canonical" href="https://db.netkeiba.com/horse/2023101148/" />
<meta property="og:url" content="https://db.netkeiba.com/horse/2023101148/" />
'''

LIST_PAGE = '''
<title>馬名[キッド]の競走馬検索結果｜競馬データベース - netkeiba.com</title>
<tr>
<td nowrap="nowrap"><input type="checkbox" name="horse_id[]" value="1993101014" id="chk_horse"></td>
<td class="xml txt_l w_human" nowrap="nowrap"><a href="/horse/1993101014/" title="キッド">キッド</a></td>
</tr><tr>
<td nowrap="nowrap"><input type="checkbox" name="horse_id[]" value="2021105146" id="chk_horse"></td>
<td class="bml txt_l w_human" nowrap="nowrap"><a href="/horse/2021105146/" title="キッドストン">キッドストン</a></td>
</tr><tr>
<td nowrap="nowrap"><input type="checkbox" name="horse_id[]" value="2014101426" id="chk_horse"></td>
<td class="bml txt_l w_human" nowrap="nowrap"><a href="/horse/2014101426/" title="キッド">キッド</a></td>
</tr>
'''


def test_1頭に絞れる検索はcanonicalのhorse_idを返す():
    assert form_module.parse_horse_search(SINGLE_MATCH_PAGE, 'ラッキーキッド') == '2023101148'


def test_複数該当でも馬名が完全一致する行が1つならそれを返す():
    assert form_module.parse_horse_search(LIST_PAGE, 'キッドストン') == '2021105146'


def test_同姓同名が複数いたら推測せずNoneを返す():
    # 「キッド」は1993年生と2014年生の2頭がヒットする。どちらかを勝手に選ばない。
    assert form_module.parse_horse_search(LIST_PAGE, 'キッド') is None


def test_該当なしはNoneを返す():
    assert form_module.parse_horse_search(LIST_PAGE, 'いない馬') is None


def test_search_horse_idはfetchしたページをparse_horse_searchに渡す(monkeypatch):
    calls = []

    def fake_fetch(url, opener=None):
        calls.append(url)
        return SINGLE_MATCH_PAGE, url

    monkeypatch.setattr(form_module, '_fetch_with_url', fake_fetch)
    assert form_module.search_horse_id('ラッキーキッド') == '2023101148'
    assert 'word=' in calls[0]


def test_馬名検索の検索語は既定でUTF_8でエンコードする():
    """2026-11-26：db.netkeiba.com が UTF-8 に切り替わり、EUC-JP で渡すと
    1件も当たらなくなった（兵庫ジュニアグランプリのJRA所属5頭）。"""
    url = form_module.horse_search_url('ダブルハートボンド')
    assert url.endswith('word=' + urllib.parse.quote('ダブルハートボンド'.encode('utf-8')))


def test_馬名検索の検索語はEUC_JPでもエンコードできる():
    """2026-10-06：当時は EUC-JP のサイトだった。戻ったときのための経路。"""
    url = form_module.horse_search_url('ダブルハートボンド', 'euc_jp')
    assert url.endswith('word=%A5%C0%A5%D6%A5%EB%A5%CF%A1%BC%A5%C8%A5%DC%A5%F3%A5%C9')


def test_UTF_8で当たらなければEUC_JPで引き直す(monkeypatch):
    calls = []

    def fake_fetch(url, opener=None):
        calls.append(url)
        if len(calls) == 1:
            return '<html>該当なし</html>', url
        return '<html>馬のページ</html>', 'https://db.netkeiba.com/horse/2021105700/'

    monkeypatch.setattr(form_module, '_fetch_with_url', fake_fetch)
    assert form_module.search_horse_id('ダブルハートボンド') == '2021105700'
    assert calls[0] == form_module.horse_search_url('ダブルハートボンド', 'utf-8')
    assert calls[1] == form_module.horse_search_url('ダブルハートボンド', 'euc_jp')


def test_1頭に決まって馬のページへ転送されたらそのIDを使う(monkeypatch):
    monkeypatch.setattr(form_module, '_fetch_with_url',
                        lambda url, opener=None: ('<html>馬のページ</html>',
                                                  'https://db.netkeiba.com/horse/2021105700/'))
    assert form_module.search_horse_id('ダブルハートボンド') == '2021105700'


def test_fetch_jra_recent_runsは見つからなければNoneを返す(monkeypatch):
    monkeypatch.setattr(form_module, 'search_horse_id',
                        lambda name, opener=None, **kw: None)
    assert form_module.fetch_jra_recent_runs('いない馬') is None


def test_fetch_jra_recent_runsはhorse_idの近走を返す(monkeypatch):
    monkeypatch.setattr(form_module, 'search_horse_id',
                        lambda name, opener=None, **kw: '2023101148')
    monkeypatch.setattr(form_module, '_fetch', lambda url, opener=None: HORSE_PAGE)
    runs = form_module.fetch_jra_recent_runs('ラッキーキッド')
    assert len(runs) == 2


# ----------------------------------------------------------------------
# 同姓同名の絞り込み（2026-08-27 門別11R・ペンダントの取りこぼし）
# ----------------------------------------------------------------------

_AMBIGUOUS_SEARCH = '''
<table>
<tr><td><input value="2023105447" id="chk_horse"></td>
<td><a href="/horse/2023105447/" title="ペンダント">ペンダント</a></td>
<td>牝</td><td>2023</td><td>[西]池江泰寿</td><td>オルフェーヴル</td></tr>
<tr><td><input value="1997104448" id="chk_horse"></td>
<td><a href="/horse/1997104448/" title="ペンダント">ペンダント</a></td>
<td>牝</td><td>1997</td><td>[地]桜田浩三</td><td>ティンバーカントリー</td></tr>
</table>
'''


def test_同姓同名は手がかりが無ければ従来どおり諦める():
    """推測で選ばない、という原則は変えない。"""
    assert form_module.parse_horse_search(_AMBIGUOUS_SEARCH, 'ペンダント') is None


def test_同姓同名でも父名で絞れれば特定する():
    assert form_module.parse_horse_search(
        _AMBIGUOUS_SEARCH, 'ペンダント', sire='オルフェーヴル') == '2023105447'


def test_同姓同名でも生年で絞れれば特定する():
    assert form_module.parse_horse_search(
        _AMBIGUOUS_SEARCH, 'ペンダント', birth_year=1997) == '1997104448'


def test_手がかりを渡しても複数残るなら諦める():
    """両方とも同じ父・同じ生年なら、やはり1頭に決められない。"""
    page = _AMBIGUOUS_SEARCH.replace('ティンバーカントリー', 'オルフェーヴル')
    assert form_module.parse_horse_search(
        page, 'ペンダント', sire='オルフェーヴル') is None


def test_手がかりが誰にも一致しなければ諦める():
    assert form_module.parse_horse_search(
        _AMBIGUOUS_SEARCH, 'ペンダント', sire='ディープインパクト') is None


# ----------------------------------------------------------------------
# 僅差ライバル（2026-09-27 スプリンターズS）
# ----------------------------------------------------------------------

def _run(day, race, secs, surface='芝', distance=1200, rank=1):
    m, s = divmod(secs, 60)
    return {'date': day, 'race': race, 'surface': surface, 'distance': distance,
            'rank': rank, 'time': f'{int(m)}:{s:04.1f}'}


def _rival_race(runs_by_horse, odds, surface='芝', distance=1200):
    return {
        'surface': surface, 'distance': distance,
        'odds': {'win_odds': {str(k): v for k, v in odds.items()}},
        'entries': [{'umaban': u, 'name': f'馬{u}', 'recent': runs}
                    for u, runs in runs_by_horse.items()],
    }


def test_人気馬と僅差だった人気薄を拾う():
    race = _rival_race({
        15: [_run('2026/09/06', 'セントウルS', 69.4)],
        16: [_run('2026/09/06', 'セントウルS', 69.5, rank=2)],
    }, {15: 7.0, 16: 17.2})
    got = card.close_rivals(race, date(2026, 9, 27))
    assert [(r['umaban'], r['vs_umaban'], r['gap']) for r in got] == [(16, 15, 0.1)]


def test_差が開いていたりオッズが近ければ拾わない():
    race = _rival_race({
        15: [_run('2026/09/06', 'セントウルS', 69.4)],
        16: [_run('2026/09/06', 'セントウルS', 69.7, rank=5)],   # 0.3秒差
        3: [_run('2026/09/06', 'セントウルS', 69.5, rank=2)],    # オッズ1.5倍
    }, {15: 7.0, 16: 17.2, 3: 10.5})
    assert card.close_rivals(race, date(2026, 9, 27)) == []


def test_古いレースや条件違いのレースでは比べない():
    race = _rival_race({
        15: [_run('2026/03/01', 'オーシャンS', 68.0),
             _run('2026/08/01', 'ダート戦', 70.0, surface='ダート'),
             _run('2026/08/02', '千四の重賞', 81.0, distance=1400 + 400)],
        16: [_run('2026/03/01', 'オーシャンS', 68.0, rank=2),
             _run('2026/08/01', 'ダート戦', 70.0, surface='ダート', rank=2),
             _run('2026/08/02', '千四の重賞', 81.0, distance=1400 + 400, rank=2)],
    }, {15: 7.0, 16: 17.2})
    assert card.close_rivals(race, date(2026, 9, 27)) == []


def test_相手が今回の人気上位3頭でなければ拾わない():
    race = _rival_race({
        12: [_run('2026/09/06', 'セントウルS', 69.4)],
        16: [_run('2026/09/06', 'セントウルS', 69.5, rank=2)],
    }, {1: 3.0, 2: 4.0, 3: 5.0, 12: 7.0, 16: 17.2})
    assert card.close_rivals(race, date(2026, 9, 27)) == []



def test_同じ日の同じ名前でも別の場のレースとは比べない():
    """2026-11-28 京都2歳S：中山の新馬戦と阪神の新馬戦を同じレースとして -9.5秒と出した。"""
    a = dict(_run('2026/09/26', '2歳新馬', 113.8, distance=1800), meeting='4中山8', race_no=5)
    b = dict(_run('2026/09/26', '2歳新馬', 123.3, distance=2000), meeting='4阪神8', race_no=5)
    race = _rival_race({4: [a], 9: [b]}, {9: 4.8, 4: 41.3}, distance=2000)
    assert card.close_rivals(race, date(2026, 11, 28)) == []


def test_同じ場の同じ名前でもレース番号が違えば比べない():
    a = dict(_run('2026/09/26', '2歳新馬', 69.4), meeting='4中山8', race_no=4)
    b = dict(_run('2026/09/26', '2歳新馬', 69.5, rank=2), meeting='4中山8', race_no=6)
    race = _rival_race({15: [a], 16: [b]}, {15: 7.0, 16: 17.2})
    assert card.close_rivals(race, date(2026, 9, 27)) == []


def test_同じ開催の同じレースなら拾う():
    a = dict(_run('2026/08/09', '2歳新馬', 123.6, distance=2000), meeting='2中京6', race_no=5)
    b = dict(_run('2026/08/09', '2歳新馬', 123.8, distance=2000, rank=2), meeting='2中京6', race_no=5)
    race = _rival_race({10: [a], 3: [b]}, {10: 4.2, 3: 8.4}, distance=2000)
    got = card.close_rivals(race, date(2026, 11, 28))
    assert [(r['umaban'], r['vs_umaban'], r['gap']) for r in got] == [(3, 10, 0.2)]

# ----------------------------------------------------------------------
# 装備（ブリンカー）と追い切り（第1章 手順2）
# fixtures は 2026-10-01 に probe entries-raw でシリウスS（202609040811）から採った実物。
# ----------------------------------------------------------------------

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')


def _fixture(name):
    with open(os.path.join(FIXTURES, name), encoding='utf-8') as f:
        return f.read()


def test_馬柱からブリンカーと前走を読む():
    got = form_module.parse_past_table(_fixture('nk_shutuba_past_row_202609040811.html'))
    assert got == {3: {'horse_id': '2022100154', 'blinker': True,
                       'prev_race_id': '202604030308',
                       'past_race_ids': ['202604030308', '202610020611', '202609030311',
                                         '202605020410', '202609020711']}}


def test_Bが無ければブリンカーなし():
    page = _fixture('nk_shutuba_past_row_202609040811.html').replace(
        '<span class="Mark">B</span>', '')
    assert form_module.parse_past_table(page)[3]['blinker'] is False


def test_追い切りの短評と評価を読む():
    got = form_module.parse_oikiri(_fixture('nk_oikiri_202609040811.html'))
    assert got[3] == {'critic': '追毎良化', 'rank': 'B'}
    assert got[1] == {'critic': '動き上々', 'rank': 'B'}
    assert sorted(got) == [1, 2, 3, 4, 5, 6]


def test_地方や海外の前走はJRAのrace_idとみなさない():
    assert form_module.is_jra_race_id('202609040811')
    assert not form_module.is_jra_race_id('202645100101')   # 地方（場コード45）
    assert not form_module.is_jra_race_id(None)


def test_ブリンカーの変化():
    assert card.blinker_change(True, False) == 'on'
    assert card.blinker_change(False, True) == 'off'
    assert card.blinker_change(True, True) == 'same'
    assert card.blinker_change(True, None) is None


def test_装備と追い切りを各馬に付ける(monkeypatch):
    tables = {
        '202609040811': {3: {'horse_id': 'H3', 'blinker': True, 'prev_race_id': '202604030308',
                             'past_race_ids': ['202604030308']},
                         4: {'horse_id': 'H4', 'blinker': False, 'prev_race_id': '202645100101',
                             'past_race_ids': ['202645100101']}},
        '202604030308': {7: {'horse_id': 'H3', 'blinker': False, 'prev_race_id': None}},
    }
    fetched = []

    def fake_past(race_id, opener=None):
        fetched.append(race_id)
        return tables[race_id]

    monkeypatch.setattr(form_module, 'fetch_past_table', fake_past)
    monkeypatch.setattr(form_module, 'fetch_oikiri',
                        lambda race_id, opener=None: {3: {'critic': '追毎良化', 'rank': 'B'}})
    entries = [{'umaban': 3, 'horse_id': 'H3'}, {'umaban': 4, 'horse_id': 'H4'},
               {'umaban': 5, 'horse_id': 'H5'}]
    card.attach_equipment_and_training('202609040811', entries, sleep=lambda s: None)

    assert entries[0]['blinker'] is True and entries[0]['blinker_prev'] is False
    assert entries[0]['blinker_change'] == 'on'
    assert entries[0]['oikiri'] == {'critic': '追毎良化', 'rank': 'B'}
    # 前走が地方なら前走の装備は分からない。推測で埋めない。
    assert entries[1]['blinker'] is False and entries[1]['blinker_change'] is None
    # 馬柱に居ない馬は全部 None
    assert entries[2]['blinker'] is None and entries[2]['oikiri'] is None
    assert fetched == ['202609040811', '202604030308']


def test_馬柱が取れなくても落ちない(monkeypatch):
    def boom(race_id, opener=None):
        raise form_module.FormError('403')

    monkeypatch.setattr(form_module, 'fetch_past_table', boom)
    monkeypatch.setattr(form_module, 'fetch_oikiri', boom)
    entries = [{'umaban': 1, 'horse_id': 'H1'}]
    card.attach_equipment_and_training('202609040811', entries, sleep=lambda s: None)
    assert entries[0] == {'umaban': 1, 'horse_id': 'H1', 'blinker': None,
                          'blinker_prev': None, 'blinker_change': None,
                          'blinker_last_jra': None, 'oikiri': None}


def test_前走が地方なら直近のJRA戦と比べて別の欄に置く(monkeypatch):
    """2026-10-01 シリウスSのラムジェット：前走 帝王賞（地方）はBが分からない。
    前々走のJRA戦（202605010811）ではBを着けていた。"""
    tables = {
        '202609040811': {13: {'horse_id': 'H13', 'blinker': True,
                              'prev_race_id': '202644070111',
                              'past_race_ids': ['202644070111', '202605010811',
                                                '202605010211']}},
        '202605010811': {6: {'horse_id': 'H13', 'blinker': True}},
    }
    fetched = []

    def fake_past(race_id, opener=None):
        fetched.append(race_id)
        return tables[race_id]

    monkeypatch.setattr(form_module, 'fetch_past_table', fake_past)
    monkeypatch.setattr(form_module, 'fetch_oikiri', lambda race_id, opener=None: {})
    entries = [{'umaban': 13, 'horse_id': 'H13'}]
    card.attach_equipment_and_training('202609040811', entries, sleep=lambda s: None)

    # 前走との比較の欄は空のまま（推測で埋めない）
    assert entries[0]['blinker_prev'] is None and entries[0]['blinker_change'] is None
    assert entries[0]['blinker_last_jra'] == {
        'runs_back': 2, 'race_id': '202605010811', 'blinker': True, 'change': 'same'}
    # 直近のJRA戦が見つかったらそれより古い走は取らない
    assert fetched == ['202609040811', '202605010811']


def test_前走がJRAなら直近JRA戦の欄は使わない(monkeypatch):
    tables = {
        '202609040811': {1: {'horse_id': 'H1', 'blinker': False,
                             'prev_race_id': '202604030308',
                             'past_race_ids': ['202604030308', '202605010811']}},
        '202604030308': {2: {'horse_id': 'H1', 'blinker': True}},
    }
    monkeypatch.setattr(form_module, 'fetch_past_table', lambda race_id, opener=None: tables[race_id])
    monkeypatch.setattr(form_module, 'fetch_oikiri', lambda race_id, opener=None: {})
    entries = [{'umaban': 1, 'horse_id': 'H1'}]
    card.attach_equipment_and_training('202609040811', entries, sleep=lambda s: None)
    assert entries[0]['blinker_change'] == 'off'
    assert entries[0]['blinker_last_jra'] is None


def test_馬柱の5走にJRA戦が無ければ直近JRA戦もNone(monkeypatch):
    tables = {'202609040811': {1: {'horse_id': 'H1', 'blinker': True,
                                   'prev_race_id': '202644070111',
                                   'past_race_ids': ['202644070111', '202645060511']}}}
    monkeypatch.setattr(form_module, 'fetch_past_table', lambda race_id, opener=None: tables[race_id])
    monkeypatch.setattr(form_module, 'fetch_oikiri', lambda race_id, opener=None: {})
    entries = [{'umaban': 1, 'horse_id': 'H1'}]
    card.attach_equipment_and_training('202609040811', entries, sleep=lambda s: None)
    assert entries[0]['blinker_last_jra'] is None


# 2026-10-06 時点の検索結果の形（probe card-horse-search テンカジョウ で実物確認）。
# 父名・生年の列は旧形式のテストと同じく行の中の文字列として持つ。
_NEW_FORMAT_SEARCH = """
<table><tr><th>馬名</th></tr>
    <tr>
	<td nowrap="nowrap">
	    <input type="checkbox" name="i-horse_2021102729" value="2021102729" id="i-horse_2021102729">
	</td>
	<td class="bml txt_l" nowrap="nowrap">
	    <a href="https://db.netkeiba.com/horse/2021102729/" title="テンカジョウ">テンカジョウ</a>
	</td>
	<td>牝</td><td>2021</td><td>サンダースノー</td>
    </tr>
    <tr>
	<td nowrap="nowrap">
	    <input type="checkbox" name="i-horse_2002104662" value="2002104662" id="i-horse_2002104662">
	</td>
	<td class="xml txt_l" nowrap="nowrap">
	    <a href="https://db.netkeiba.com/horse/2002104662/" title="テンカジョウ">テンカジョウ</a>
	</td>
	<td>牡</td><td>2002</td><td>別の父</td>
    </tr>
</table>
"""


def test_新しい形式の検索結果でも同名馬を父名と生年で絞る():
    assert form_module.parse_horse_search(_NEW_FORMAT_SEARCH, 'テンカジョウ') is None
    assert form_module.parse_horse_search(_NEW_FORMAT_SEARCH, 'テンカジョウ',
                                          sire='サンダースノー', birth_year=2021) == '2021102729'


def _run_row(day, name, rank, time=''):
    return (f'<tr><td>{day}</td><td>4東京1</td><td>晴</td><td>11</td><td>{name}</td><td>16</td>'
            f'<td>1</td><td>1</td><td>5.0</td><td>2</td><td>{rank}</td><td>騎手</td>'
            f'<td>57.0</td><td>芝1800</td><td>良</td><td></td><td>{time}</td><td></td>'
            f'<td></td><td></td><td></td><td></td><td>480(0)</td><td>ウマ</td></tr>')


def test_取消と除外は近走に数えず中止は残す():
    """2026-10-20：取消・除外が「前走」の位置に入ると、休み明けや前走の内容を読み違える。"""
    header = HORSE_PAGE.split('<tr><td>2026/07/19')[0]
    page = header + ''.join([
        _run_row('2026/10/04', '除外したレース', '除'),
        _run_row('2026/09/20', '取り消したレース', '取'),
        _run_row('2026/08/30', '止まったレース', '中'),
        _run_row('2026/06/01', '走ったレース', '3', '1:46.0'),
    ]) + '</table>'
    runs = form_module.parse_recent_runs(page)
    assert [r['race'] for r in runs] == ['止まったレース', '走ったレース']
    assert runs[0]['status'] == '中止' and runs[0]['rank'] == '中'
    assert 'status' not in runs[1]


def test_取消と除外を飛ばしても5走は実際に走ったレースで数える():
    header = HORSE_PAGE.split('<tr><td>2026/07/19')[0]
    rows = [_run_row('2026/10/04', '除外', '除')]
    rows += [_run_row(f'2026/0{m}/01', f'R{m}', str(m), '1:46.0') for m in range(9, 3, -1)]
    runs = form_module.parse_recent_runs(header + ''.join(rows) + '</table>')
    assert [r['race'] for r in runs] == ['R9', 'R8', 'R7', 'R6', 'R5']


# ----------------------------------------------------------------------
# 取得の再試行と main の捕捉（2026-11-08 添削 H2）
# ----------------------------------------------------------------------

class _FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.body


def _opener_failing(errors, body=b'<html>ok</html>'):
    """errors を順に投げ、尽きたら body を返す opener。"""
    calls = []

    def opener(request, timeout=None):
        calls.append(request.full_url)
        if len(calls) <= len(errors):
            raise errors[len(calls) - 1]
        return _FakeResponse(body)
    return opener, calls


def _http_error(code):
    import urllib.error
    return urllib.error.HTTPError('https://example.invalid/', code, 'x', {}, None)


def test_一時的な5xxや接続断は待って取り直す():
    import urllib.error
    opener, calls = _opener_failing([_http_error(503), urllib.error.URLError('reset')])
    slept = []
    page = form_module._fetch('https://example.invalid/', opener=opener,
                              waits=(3, 10, 20), sleep=slept.append)
    assert page == '<html>ok</html>'
    assert len(calls) == 3
    assert slept == [3, 10]


def test_4xxは待っても直らないので再試行しない():
    opener, calls = _opener_failing([_http_error(403)])
    slept = []
    with pytest.raises(form_module.FormError):
        form_module._fetch('https://example.invalid/', opener=opener,
                           waits=(3, 10, 20), sleep=slept.append)
    assert len(calls) == 1 and slept == []


def test_再試行を使い切ったらFormErrorにする():
    opener, calls = _opener_failing([_http_error(500)] * 4)
    slept = []
    with pytest.raises(form_module.FormError):
        form_module._fetch('https://example.invalid/', opener=opener,
                           waits=(3, 10, 20), sleep=slept.append)
    assert len(calls) == 4 and slept == [3, 10, 20]


def test_opener差し替え時の既定は再試行しない():
    opener, calls = _opener_failing([_http_error(503)])
    with pytest.raises(form_module.FormError):
        form_module._fetch('https://example.invalid/', opener=opener)
    assert len(calls) == 1


def test_レース一覧が取れなくてもmainはトレースバックで落ちずEXIT_ERROR(monkeypatch):
    def boom(day, **kw):
        raise form_module.FormError('レース一覧を取得できませんでした: 503')

    monkeypatch.setattr(card, 'build_card', boom)
    assert card.main(['build', '--date', '2026-11-14']) == card.EXIT_ERROR


# ----------------------------------------------------------------------
# 前走の相手のその後（2026-11-09）
# ----------------------------------------------------------------------

def test_結果ページから着順順にhorse_idとタイムを読む():
    result = form_module.parse_result_horses(_fixture('nk_result_202606040611.html'))
    top = result['horses'][:3]
    assert [h['rank'] for h in top] == [1, 2, 3]
    assert top[0] == {'rank': 1, 'umaban': top[0]['umaban'], 'name': 'メイショウゲキリン',
                      'horse_id': '2019104092', 'time': '2:16.9', 'margin': ''}
    assert top[1]['margin'] == 'ハナ' and top[2]['time'] == '2:17.2'
    # 各馬ラップ表など、同じ HorseList の行を使う別の表は読まない（重複しない）。
    ids = [h['horse_id'] for h in result['horses']]
    assert len(ids) == len(set(ids))


def test_結果ページの見出しから日付を取る():
    page = '<title>結果 | 2026年10月11日 京都8R</title>'
    assert form_module.parse_result_horses(page)['date'] == '2026/10/11'


def _prev_result():
    return {'date': '2026/10/11', 'horses': [
        {'rank': 1, 'umaban': 7, 'name': 'A', 'horse_id': 'HA', 'time': '1:52.6', 'margin': ''},
        {'rank': 2, 'umaban': 3, 'name': 'ME', 'horse_id': 'HME', 'time': '1:52.7',
         'margin': 'クビ'},
        {'rank': 3, 'umaban': 5, 'name': 'B', 'horse_id': 'HB', 'time': '1:52.7', 'margin': 'ハナ'},
        {'rank': 4, 'umaban': 9, 'name': 'C', 'horse_id': 'HC', 'time': '1:53.0', 'margin': '2'},
        {'rank': 5, 'umaban': 1, 'name': 'D', 'horse_id': 'HD', 'time': '1:53.5', 'margin': '3'},
    ]}


def _runs(*rows):
    # 競走成績は新しい順に並ぶ。
    return [{'date': d, 'race': r, 'field_size': 14, 'ninki': 2, 'rank': k} for d, r, k in rows]


def test_前走の上位の相手がその後どう走ったかを付ける(monkeypatch):
    fetched_results = []

    def fake_result(race_id, opener=None):
        fetched_results.append(race_id)
        return _prev_result()

    later = {
        'HA': _runs(('2026/11/14', '今回のレース', 1),          # 対象日当日は入れない
                    ('2026/11/01', '3勝クラス', 1),
                    ('2026/10/11', '2勝クラス', 1)),
        'HB': _runs(('2026/10/11', '2勝クラス', 3)),              # その後まだ走っていない
        'HC': _runs(('2026/10/25', '2勝クラス', 2), ('2026/10/11', '2勝クラス', 4)),
    }
    monkeypatch.setattr(form_module, 'fetch_result_horses', fake_result)
    monkeypatch.setattr(form_module, '_fetch', lambda url, opener=None: url)
    monkeypatch.setattr(form_module, 'parse_recent_runs',
                        lambda page, limit=5: later[page.rstrip('/').rsplit('/', 1)[-1]])

    entries = [{'umaban': 3, 'horse_id': 'HME'}, {'umaban': 8, 'horse_id': 'HX'}]
    past = {3: {'horse_id': 'HME', 'prev_race_id': '202608040408'},
            8: {'horse_id': 'HX', 'prev_race_id': '202644070111'}}   # 地方の前走
    card.attach_prev_opponents(entries, past, sleep=lambda s: None, day=date(2026, 11, 14))

    got = entries[0]['prev_opponents']
    assert got['self_rank'] == 2 and got['date'] == '2026/10/11'
    # 自分を除く上位3頭。4着以下に自分より上の相手が足りなければ下から補う。
    assert [o['name'] for o in got['opponents']] == ['A', 'B', 'C']
    assert [o['gap_to_self'] for o in got['opponents']] == [-0.1, 0.0, 0.3]
    a, b, c = got['opponents']
    assert a['later_runs'] == [{'date': '2026/11/01', 'race': '3勝クラス', 'field_size': 14,
                                'ninki': 2, 'rank': 1}]
    assert b['later_runs'] == []
    assert [r['rank'] for r in c['later_runs']] == [2]
    assert (got['later_starts'], got['later_wins'], got['later_top3']) == (2, 1, 2)
    # 前走より前は無い（前走が2勝クラスの初戦という作り）。
    assert all(o['earlier_runs'] == [] for o in got['opponents'])
    assert (got['earlier_starts'], got['earlier_wins']) == (0, 0)
    # 地方の前走は追わない。
    assert entries[1]['prev_opponents'] is None
    assert fetched_results == ['202608040408']


def test_相手がその後走っていなくても前走より前の実績で格を測れる(monkeypatch):
    # 2026-12-11 阪神JF：ファンタジーSの相手は12月の時点で誰も次走を走っていなかった。
    monkeypatch.setattr(form_module, 'fetch_result_horses', lambda rid, opener=None: _prev_result())
    runs = {
        'HA': _runs(('2026/10/11', '重賞', 1), ('2026/07/19', '函館2歳S(G3)', 1),
                    ('2026/06/21', '新馬', 1)),
        'HB': _runs(('2026/10/11', '重賞', 3), ('2026/08/30', '中京2歳S(G3)', 3),
                    ('2026/06/07', '新馬', 1)),
        'HC': _runs(('2026/10/11', '重賞', 4)),                 # 前走が初出走
        'HME': _runs(('2026/12/13', '今回のレース', 1), ('2026/10/11', '重賞', 2)),
    }
    monkeypatch.setattr(form_module, '_fetch', lambda url, opener=None: url)
    monkeypatch.setattr(form_module, 'parse_recent_runs',
                        lambda page, limit=5: runs[page.rstrip('/').rsplit('/', 1)[-1]])
    entries = [{'umaban': 3, 'horse_id': 'HME'}, {'umaban': 1, 'horse_id': 'HD'}]
    past = {3: {'horse_id': 'HME', 'prev_race_id': '202608040408'},
            1: {'horse_id': 'HD', 'prev_race_id': '202608040408'}}
    card.attach_prev_opponents(entries, past, sleep=lambda s: None, day=date(2026, 12, 13))
    got = entries[0]['prev_opponents']
    a, b, c = got['opponents']
    assert a['later_runs'] == [] and b['later_runs'] == []
    assert [r['race'] for r in a['earlier_runs']] == ['新馬', '函館2歳S(G3)']    # 古い順
    assert [r['rank'] for r in b['earlier_runs']] == [1, 3]
    assert c['earlier_runs'] == []
    assert (got['later_starts'], got['earlier_starts'], got['earlier_wins']) == (0, 4, 3)
    # 2頭目の馬も同じ日付の区切りで読む（集計の変数が日付の区切りを上書きしない）。
    # 相手 A・ME・B のうち、ME の「今回のレース」（対象日当日）は入らない。
    second = entries[1]['prev_opponents']
    assert [o['name'] for o in second['opponents']] == ['A', 'ME', 'B']
    assert second['later_starts'] == 0
    assert (second['earlier_starts'], second['earlier_wins']) == (4, 3)


def test_前走の結果が取れなければエラーを残して止まらない(monkeypatch):
    def boom(race_id, opener=None):
        raise form_module.FormError('503')

    monkeypatch.setattr(form_module, 'fetch_result_horses', boom)
    entries = [{'umaban': 3, 'horse_id': 'HME'}, {'umaban': 4, 'horse_id': 'HY'}]
    past = {3: {'horse_id': 'HME', 'prev_race_id': '202608040408'},
            4: {'horse_id': 'HY', 'prev_race_id': '202608040408'}}
    calls = []
    card.attach_prev_opponents(entries, past, sleep=calls.append)
    assert entries[0]['prev_opponents'] == {'race_id': '202608040408', 'error': '503'}
    assert entries[1]['prev_opponents']['error'] == '503'
    assert len(calls) == 1          # 同じ前走は1回だけ取りに行く


def test_相手の戦績が取れなければlater_runsはNoneで集計に入れない(monkeypatch):
    monkeypatch.setattr(form_module, 'fetch_result_horses', lambda rid, opener=None: _prev_result())

    def boom(url, opener=None):
        raise form_module.FormError('403')

    monkeypatch.setattr(form_module, '_fetch', boom)
    entries = [{'umaban': 3, 'horse_id': 'HME'}]
    past = {3: {'horse_id': 'HME', 'prev_race_id': '202608040408'}}
    card.attach_prev_opponents(entries, past, sleep=lambda s: None)
    got = entries[0]['prev_opponents']
    assert all(o['later_runs'] is None for o in got['opponents'])
    assert all(o['earlier_runs'] is None for o in got['opponents'])
    assert got['later_starts'] == 0 and got['earlier_starts'] == 0


def test_前走で中止なら着順に居ないので推測しない(monkeypatch):
    monkeypatch.setattr(form_module, 'fetch_result_horses', lambda rid, opener=None: _prev_result())
    entries = [{'umaban': 6, 'horse_id': 'HZ'}]
    past = {6: {'horse_id': 'HZ', 'prev_race_id': '202608040408'}}
    card.attach_prev_opponents(entries, past, sleep=lambda s: None)
    assert '見当たりません' in entries[0]['prev_opponents']['error']


# --- 逃げ候補一覧の下書き（2026-11-24） ---

def _pace_entry(umaban, passings, distance=1600, blinker_change=None, field_size=16):
    return {'umaban': umaban, 'name': f'馬{umaban}', 'blinker_change': blinker_change,
            'recent': [{'passing': p, 'field_size': field_size, 'distance': distance}
                       for p in passings]}


def test_逃げ候補は直近の位置を重く見る():
    race = {'distance': 1600, 'entries': [
        _pace_entry(1, ['8-8', '1-1', '1-1', '1-1', '1-1']),   # 昔は逃げていたが直近は中団
        _pace_entry(2, ['1-1', '2-2', '9-9', '10-10', '12-12']),  # 直近2走で前へ
    ]}
    got = card.pace_candidates(race, top=1)
    # これまでの数え方（近5走で2回以上1〜2番手）なら両方とも該当するが、順位は直近が上
    assert [r['umaban'] for r in got['top']] == [2]
    assert got['top'][0]['first_corners'] == ['1/16', '2/16', '9/16']


def test_逃げ候補の重みは3対2対1():
    entry = _pace_entry(1, ['1-1', '16-16', '16-16'])
    # (0*3 + 1*2 + 1*1) / 6
    assert card.pace_score(entry) == 0.5


def test_通過順の無い馬はunknownに分ける():
    race = {'distance': 1600, 'entries': [
        _pace_entry(1, ['3-3']),
        {'umaban': 2, 'name': '新馬', 'recent': []},
        _pace_entry(3, ['']),
    ]}
    got = card.pace_candidates(race)
    assert [r['umaban'] for r in got['top']] == [1]
    assert [r['umaban'] for r in got['unknown']] == [2, 3]


def test_距離延長とブリンカーは順位に入れず注記だけ():
    race = {'distance': 1400, 'entries': [
        _pace_entry(u, ['2-2']) for u in range(1, 6)
    ] + [
        _pace_entry(6, ['12-12'], distance=1200),
        _pace_entry(7, ['14-14'], blinker_change='on'),
        _pace_entry(8, ['13-13']),
    ]}
    got = card.pace_candidates(race)
    assert [r['umaban'] for r in got['top']] == [1, 2, 3, 4, 5]
    assert [(r['umaban'], r['notes']) for r in got['watch']] == [
        (6, ['1200からの距離延長']), (7, ['ブリンカー着用'])]
