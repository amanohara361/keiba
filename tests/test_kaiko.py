# -*- coding: utf-8 -*-
"""重賞の回顧（kaiko.py）。"""
import glob
import json
import os
from datetime import date

import pytest

import blind_marks
import jra_bias
import kaiko
import review
import unmarked_check


def horse(rank, num, passing, ninki=1, odds='5.0', n=10, name=None):
    last = int(passing.split('-')[-1])
    return {'着順': str(rank), '馬番': str(num), '馬名': name or f'ウマ{num}', '通過': passing, '人気': str(ninki),
            '単勝': odds, 'タイム': '1:34.0', '_leg': jra_bias.leg_style(last, n)}


def race(rid='1', first=35.0, last=35.0, going='良', day='20260906', venue='東京', horses=(), surface='芝', n=10):
    return {'race_id': rid, '競馬場': venue, '日付': day, 'R': 11, '馬場': surface, '距離': 1600, '馬場状態': going,
            '頭数': n, '上がり3F': last, 'ラップ': [first / 3] * 3 + [12.0] * 2 + [last / 3] * 3,
            'コーナー': {}, 'horses': list(horses)}


# ---------------- 結果の読み取り ----------------
def test_コーナーの並びは括弧の中を内側から数える():
    assert kaiko.lanes('5,(3,*8,1)-2=(4,6)') == {
        5: (1, 1), 3: (1, 3), 8: (2, 3), 1: (3, 3), 2: (1, 1), 4: (1, 2), 6: (2, 2)}


def test_最初が100mの距離は600mの位置を区間の半分で出す():
    r = race()
    r.update({'距離': 2500, 'ラップ': [7.0, 11.0, 12.0, 12.0] + [12.0] * 9})
    assert kaiko.first600(r) == 36.0
    r.update({'ラップ': [], '距離': 1200, '勝ちタイム': 70.0, '上がり3F': 35.0})
    assert kaiko.first600(r) == 35.0


def test_流れは同じ場と距離の平均との差で決める():
    pool = [race(str(i)) for i in range(2, 8)]
    assert kaiko.pace_of(race(first=34.0), pool)['tempo'] == '速い'
    assert kaiko.pace_of(race(first=36.0), pool)['tempo'] == '遅い'
    assert kaiko.pace_of(race(first=35.3), pool)['tempo'] == '平均'
    assert kaiko.pace_of(race(first=34.0), pool[:4])['tempo'] is None       # 5鞍に足りない


def test_道悪で上がりがかかる分は速い流れと呼ばない():
    pool = [race(f'g{i}') for i in range(25)] + [race(f'w{i}', last=36.0, going='重') for i in range(25)]
    wet = race('x', last=36.0, going='重')
    assert kaiko.pace_of(wet, pool, shift={})['gap'] == -0.5
    assert abs(kaiko.pace_of(wet, pool)['gap']) < 0.1


def test_つぶれた先行馬は前で受けたとみなす():
    r = race()
    assert kaiko.pace_side(r, horse(10, 1, '2-2-7-10')) == '前'
    assert kaiko.pace_side(r, horse(1, 1, '9-9-9-9')) == '後ろ'
    assert kaiko.pace_side(r, horse(1, 1, '9-7-3-2')) is None               # 後ろから動いて前へ
    fast = {'tempo': '速い', 'gap': -2.0}
    assert kaiko.machine_items(r, horse(10, 1, '2-2-7-10'), fast, {'verdict': []})['ペース']['v'] == '向かなかった'


def test_その日のバイアスは自分のレースと違う馬場状態を入れない():
    def bent(rid, going='良'):
        hs = [horse(k, k, f'{k}-{k}', ninki=11 - k, odds=str(30 - k)) for k in range(1, 11)]
        return race(rid, going=going, horses=hs)
    usual = [race(f'u{i}', day='20260801', horses=[horse(11 - k if i % 2 else k, k, f'{k}-{k}', ninki=k, odds=str(k + 1))
                                                   for k in range(1, 11)]) for i in range(20)]
    me = bent('me')
    races = kaiko.add_residuals([me] + [bent(str(i)) for i in range(3)] + [bent('wet', '重')] + usual)
    assert kaiko.day_bias(me, races) == {'races': 3, 'verdict': ['判断保留'], 'z': {}}
    races = kaiko.add_residuals(races + [bent('4')])
    got = kaiko.day_bias(me, races)
    assert got['races'] == 4 and '前有利' in got['verdict']


def test_逆らった好走は好走した馬だけに付く():
    r, slow = race(), {'tempo': '遅い', 'gap': 1.0}
    assert kaiko.flags_of(r, horse(2, 1, '9-9'), slow, {'verdict': []}) == ['展開に逆らった好走：遅い流れを後ろから']
    assert kaiko.flags_of(r, horse(8, 1, '9-9'), slow, {'verdict': []}) == []
    assert kaiko.flags_of(r, horse(2, 1, '9-9'), slow, {'verdict': ['前有利']})[1].startswith('バイアスに逆らった好走')


def test_地方の格付けは英字の略称を拾わない():
    assert kaiko.nar_grade('感動のＯＧＩ賞') is None
    assert kaiko.nar_grade('第２８回 ジャパンダートクラシックJpnＩ３歳選定馬重賞') == 'Jpn1'
    assert kaiko.nar_grade('第７２回 東京大賞典ＧＩ３上選定馬重賞') == 'G1'
    assert kaiko.nar_name('第２８回 ジャパンダートクラシックJpnＩ３歳選定馬重賞') == 'ジャパンダートクラシック'


# ---------------- 確かさと照合 ----------------
def test_確かさは根拠の種類だけで決まる():
    def got(*bases):
        return kaiko.clarity_of({'item': '馬場'}, {'馬場': {'ev': [{'basis': b} for b in bases]}})
    assert [got('談話', '記録'), got('裁決'), got('談話'), got('記録', '推測'), got('推測'), got()] == \
        ['はっきり', 'はっきり', 'たぶん', 'たぶん', '不明', '不明']


@pytest.mark.parametrize('cond, today, want', [
    ({'going': ['重', '不良']}, {'going': '良'}, '消えている'),
    ({'going': ['重', '不良']}, {'going': '重'}, '残っている'),
    ({'going': ['重', '不良']}, {}, '当日確認'),
    ({'dist_from': 2400}, {'distance': 2000}, '消えている'),
    ({'dist_from': 2400}, {'distance': 2400}, '残っている'),
    ({'dist_to': 1600}, {'distance': 1800}, '消えている'),
    ({'surface': 'ダ'}, {'surface': '芝'}, '消えている'),
    ({'turn': '左'}, {'turn': '左'}, '残っている'),
    ({'venue': ['中山']}, {'venue': '東京'}, '消えている'),
    ({'draw': '内'}, {'umaban': 1, 'field_size': 12}, '残っている'),
    ({'draw': '内'}, {'umaban': 12, 'field_size': 12}, '消えている'),
    ({'draw': '内'}, {'field_size': 12}, '当日確認'),
    ({'layoff': 120}, {'days_since': 30}, '消えている'),
    ({'layoff': 120}, {'days_since': 130}, '残っている'),
    ({'jockey': '武豊'}, {'jockey': '武 豊'[:1] + '豊'}, '残っている'),
    ({'jockey': '武豊'}, {'jockey': 'ルメール'}, '消えている'),
    ({'field_from': 16}, {'field_size': 10}, '消えている'),
    ({'kinryo_from': 59}, {'kinryo': '57.0'}, '消えている'),
    ({'kinryo_from': 59}, {}, '当日確認'),
    ({'once': True}, {}, '消えている'),
    ({'habit': True}, {}, '残っている'),
    ({'ability': True}, {}, '残っている'),
    ({'weight': True}, {}, '当日確認'),
    ({'pace': '速い'}, {}, '当日確認'),
    ({'draw': '内', 'going': ['重']}, {'umaban': 1, 'field_size': 12, 'going': '良'}, '消えている'),
])
def test_理由が今回も当てはまるか(cond, today, want):
    assert kaiko.status_of(cond, today, '20260901') == want


def test_遠征明けは次に国内を走れば消える():
    cond = {'after_oversea': True}
    assert kaiko.status_of(cond, {'last_oversea': '20260822'}, '20261007') == '消えている'
    assert kaiko.status_of(cond, {'last_oversea': '20261101'}, '20261007') == '残っている'   # また海外へ行った


# ---------------- カードへの付与 ----------------
def record(day='20261007', rank=9, conds=({'after_oversea': True},), name='フィンガー', written='2026-10-13T17:00:00+09:00'):
    return {'race_id': day + '4411', 'org': 'nar', 'date': day, 'venue': '大井', 'name': 'テスト', 'grade': 'Jpn1',
            'surface': 'ダ', 'distance': 2000, 'going': '良', 'field_size': 16, 'written_at': written,
            'pace': {}, 'bias': {}, 'race_note': '', 'sources': [{'id': 'A', 'title': 't', 'url': 'https://x'}],
            'horses': [{'umaban': 6, 'name': name, 'mark': '○', 'facts': {'rank': rank, 'ninki': 5},
                        'items': {'臨戦': {'v': '割引材料あり', 'ev': [{'basis': '談話', 'text': '話', 'src': 'A'}]}},
                        'causes': [{'item': '臨戦', 'dir': '-', 'text': '遠征明け', 'cond': c} for c in conds],
                        'summary': 'まとめ', 'morning': '朝に分かっていた'}]}


def card_race(last='2026/10/07'):
    return {'race_id': '1', 'race_no': 9, 'venue': '大井', 'surface': 'ダート', 'distance': 2000, 'field_size': 15,
            'entries': [{'umaban': 6, 'name': 'フィンガー', 'recent_runs': [{'date': last, 'venue': '大井', 'finish': 9}]},
                        {'umaban': 7, 'name': 'ホカノウマ'}]}


def test_同じ日とそれより後の回顧は付けない():
    r = card_race()
    assert kaiko.attach(r, '2026-10-07', [record()]) == 0
    assert kaiko.attach(r, '2026-12-29', [record()]) == 1
    assert 'kaiko' in r['entries'][0] and 'kaiko' not in r['entries'][1]


def test_負けた理由が全部消えた馬と一部だけ消えた馬を分ける():
    r = card_race()
    kaiko.attach(r, '2026-12-29', [record()])
    assert '理由は今回消えている' in kaiko.reason_gone(r['entries'][0])
    assert '◀' in kaiko.sheet_lines(r)[0]
    kaiko.attach(r, '2026-12-29', [record(conds=({'after_oversea': True}, {'pace': '速い'}))])
    assert kaiko.reason_gone(r['entries'][0]) is None
    assert '◁' in kaiko.sheet_lines(r)[0] and '当日確認' in kaiko.sheet_lines(r)[0]


def test_回顧の後に別の負けがあれば印を付けない():
    r = card_race(last='2026/11/20')
    kaiko.attach(r, '2026-12-29', [record()])
    assert kaiko.reason_gone(r['entries'][0]) is None


def test_好走の回顧には負けの印を付けない():
    r = card_race()
    kaiko.attach(r, '2026-12-29', [record(rank=2)])
    assert kaiko.reason_gone(r['entries'][0]) is None
    assert '割引だった点' in '\n'.join(kaiko.sheet_lines(r))


def test_事実の表と好転材料に回顧が出る():
    r = card_race()
    kaiko.attach(r, '2026-12-29', [record()])
    got = unmarked_check.upturn_materials(r['entries'][0], r)
    assert any('回顧' in str(x) for x in got)
    assert 'kaiko' in blind_marks.ENTRY_KEYS


# ---------------- 点検 ----------------
def test_不利の推測と不利なしと芝の砂は通さない():
    rec = record()
    rec['surface'] = '芝'
    h = rec['horses'][0]
    h['items'].update({'不利': {'v': 'あり', 'ev': [{'basis': '推測', 'text': '詰まったかも'}]},
                       '砂': {'v': '嫌がった', 'ev': [{'basis': '記録', 'text': 'x'}]}})
    h['summary'] = '不利なしで完敗'
    text = '\n'.join(kaiko.check_record(rec))
    assert '不利を推測で書かない' in text and '砂は書かない' in text and '不利なし' in text
    assert kaiko.check_record(record()) == []


def test_保存してある回顧がすべて点検を通る():
    records = kaiko.load_records()
    assert len(records) >= 77
    assert [(r['race_id'], kaiko.check_record(r)) for r in records if kaiko.check_record(r)] == []


def test_公開するので長い引用を通さない():
    rec = record()
    rec['horses'][0]['summary'] = '「' + 'あ' * 16 + '」'
    assert any('長い引用' in x for x in kaiko.check_record(rec))


# ---------------- 不利の種類と度合い ----------------
@pytest.mark.parametrize('tag, facts, want', [
    ('出遅れ', {'start_loss': 0.5, 'early_shift': 0.0}, '大'),                 # 各馬ラップがあれば秒で決める
    ('出遅れ', {'start_loss': 0.1, 'early_shift': 0.6}, '小'),
    (['出遅れ', '発走'], {'early_shift': 0.31}, '大'),
    (['接触・挟まれ', '発走'], {'early_shift': 0.1}, '小'),
    ('出遅れ', {}, '不明'),
    (['出遅れ', '軽い'], {}, '小'),
    (['接触・挟まれ', '道中'], {'passing': '8-8-9-12'}, '大'),
    (['接触・挟まれ', '道中'], {'passing': '8-8-9-10'}, '不明'),               # 下がっていないことは「軽い」の証拠にしない
    (['進路なし', '直線'], {'passing': '3-9'}, '不明'),                        # 直線のことはコーナーの順位では分からない
    (['進路なし', '直線', '減速'], {}, '大'),
    ('外を回った', {'lane4': '4角は5頭の並びの内から4頭目'}, '大'),
    ('外を回った', {'lane4': '4角は3頭の並びの内から3頭目'}, '小'),
    ('外を回った', {}, '不明'),
])
def test_度合いは数字と書かれた事実から機械が決める(tag, facts, want):
    assert kaiko.size_of(kaiko.read_tag(tag), facts) == want


def test_最初のコーナーの位置をいつもと比べる():
    past = [{'passing': '2-2', 'field': 10}, {'passing': '4-4', 'field': 10}, {'passing': None, 'field': None}]
    assert kaiko.early_shift('9-9', 10, past) == 0.6
    assert kaiko.early_shift('9-9', 10, []) is None


def test_不利には種類のタグが要り決まりに無い言葉は通さない():
    rec = record()
    ev = [{'basis': '談話', 'text': '詰まった', 'src': 'A'}]
    rec['horses'][0]['items']['不利'] = {'v': 'あり', 'ev': ev}
    assert any('種類のタグが無い' in x for x in kaiko.check_record(rec))
    rec['horses'][0]['items']['不利']['tags'] = [{'kind': '進路なし', 'place': '直線'}]
    assert kaiko.check_record(rec) == []
    r = card_race()
    kaiko.attach(r, '2026-12-29', [rec])
    assert '不利の種類：進路なし（直線）・度合い不明' in '\n'.join(kaiko.sheet_lines(r))
    rec['horses'][0]['items']['不利']['tags'] = [{'kind': '大出遅れ'}]
    assert any('決まりに無い' in x for x in kaiko.check_record(rec))
    rec['horses'][0]['items']['臨戦']['tags'] = [{'kind': '出遅れ'}]
    assert any('臨戦 にタグは書けない' in x for x in kaiko.check_record(rec))


# ---------------- 数える ----------------
def test_次走より後に書いた回顧は別に数える():
    nxt = race('n', day='20261101', surface='ダ', horses=[horse(1, 1, '1-1', odds='2.0', name='フィンガー'),
                                                            horse(2, 2, '2-2', odds='2.0')])
    assert kaiko.followup([record()], [nxt]) == {(False, '負けた理由が消えている'): [(True, 0.5)]}
    late = record(written='2026-12-31T00:00:00+09:00')
    assert list(kaiko.followup([late], [nxt])) == [(True, '負けた理由が消えている')]


def test_根拠に使った頭数を数える():
    sheets = [{'races': [{'note': '【ラップ】', 'win_reasons': [{'umaban': 1, 'reason': '【回顧】遠征明け'}, {'umaban': 1, 'reason': '【回顧】別'}],
                          'partners': [{'umaban': 2, 'reason': '【ラップ】出遅れ'}], 'unmarked': []}]}]
    got = kaiko.usage(sheets)
    assert (got['【回顧】'], got['【ラップ】'], got['【ラップ】note']) == (1, 1, 1)


def test_逆らった好走の次走は決めた日より後だけ数える():
    a = race('a', day='20261220', horses=[horse(1, 1, '1-1', name='エ', odds='2.0')])
    b = race('b', day='20270110', horses=[horse(1, 1, '1-1', name='エ', odds='2.0')])
    c = race('c', day='20270210', horses=[horse(1, 1, '1-1', name='エ', odds='2.0')])
    assert len(kaiko.against_next([a, b, c])['好走ぜんぶ']) == 1


def test_今週書く重賞と前の週までの書き漏れを分ける(monkeypatch):
    rows = [('20270105', '202706010211', 'jra', '中山金杯', 'G3'), ('20270117', '202706010611', 'jra', '京成杯', 'G3')]
    monkeypatch.setattr(kaiko, 'todo', lambda *a, until='9', **k: [x for x in rows if x[0] <= until])
    end = date(2027, 1, 11)
    text = '\n'.join(kaiko.review_lines(end))
    assert '今週書く回顧 1レース' in text and '中山金杯' in text and '⚠' not in text
    assert review.kaiko_late_lines(end) == []
    end = date(2027, 3, 29)                       # 何週たっても書き漏れは消えない
    assert '書かれていない回顧 2レース' in '\n'.join(kaiko.review_lines(end))
    assert '書き漏れ 2レース' in review.kaiko_late_lines(end)[0]


def test_回顧の節が作れなくても週次レビューは止めない(monkeypatch):
    def boom(end):
        raise RuntimeError('x')
    monkeypatch.setattr(kaiko, 'review_lines', boom)
    assert review.kaiko_report(date(2027, 1, 11)) is None


def test_中央の結果ページのコーナーの並びを読む():
    here = os.path.dirname(__file__)
    html = open(glob.glob(os.path.join(here, 'fixture_nkresult_*.html'))[0], encoding='utf-8').read()
    got = jra_bias.parse_nk_result(html, '202606040902')
    assert got['コーナー'] and set(got['コーナー']) <= {'1', '2', '3', '4'}
