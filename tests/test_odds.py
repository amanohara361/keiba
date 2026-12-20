#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""odds.py（中央のオッズ取得）を確かめる。ネットワークには接続しない。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import odds  # noqa: E402
from bets import Bet, RaceBets  # noqa: E402


def _fetcher(tables):
    def fetch(race_id, bet_type):
        return {'status': 'middle', 'reason': None, 'official_datetime': '14:00:00',
                'odds': tables.get(bet_type, {})}
    return fetch


def test_fetch_tablesは券種ごとの表と単勝をまとめて返す():
    fetch = _fetcher({
        '単勝': {'07': ['2.9', '3.0', '1']},
        '馬連': {'0711': ['11.2', '11.5', '3']},
        'ワイド': {'0714': ['9.0', '9.4', '4']},
    })
    tables, meta = odds.fetch_tables('202601020811', ['馬連', 'ワイド'], fetch)
    assert set(tables) == {'単勝', '馬連', 'ワイド'}
    assert odds.odds_for(tables['馬連'], [7, 11], '馬連') == 11.2
    assert meta['status'] == 'middle'
    assert meta['errors'] == []


def test_fetch_tablesは任意の組み合わせを問い合わせられる():
    """買い目（race.bets）を先に決めなくても、券種の表さえあれば照会できる。

    bet_builder が候補の組み合わせを試すのに使う経路。
    """
    fetch = _fetcher({
        '単勝': {},
        '馬連': {'0209': ['15.0', '15.4', '6']},
    })
    tables, _ = odds.fetch_tables('202601020811', ['馬連'], fetch)
    assert odds.odds_for(tables['馬連'], [9, 2], '馬連') == 15.0
    assert odds.odds_for(tables['馬連'], [2, 3], '馬連') is None


def test_collectは従来通りraceのbetsに絞って返す():
    race = RaceBets(
        race_id='202601020811', name='テスト', start_time='15:25',
        marks=[], bets=[Bet('馬連', [7, 11])], subjective_hit_rate=0.3)
    fetch = _fetcher({
        '単勝': {'07': ['2.9', '3.0', '1']},
        '馬連': {'0711': ['11.2', '11.5', '3']},
    })
    bet_odds, win_table, meta = odds.collect(race, fetcher=fetch)
    assert bet_odds == [11.2]
    assert win_table[7] == (2.9, 1)
    assert meta['status'] == 'middle'


# ----------------------------------------------------------------------
# 単勝・複勝は JRA 公式が正本、netkeiba は予備（2026-11-28）
# 12:07 の検算で netkeiba の要求が全券種 HTTP 400 になり、中央6レースが全部見送りになった。
# ----------------------------------------------------------------------

import pytest  # noqa: E402

import jra_official  # noqa: E402

_FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')


def _musashino():
    """2026-11-14 に取った武蔵野S（202605050311）の JRA 公式・単勝複勝ページ。"""
    with open(os.path.join(_FIX, 'jra_odds_tanpuku_202605050311.html'), 'rb') as f:
        return jra_official.parse_win(f.read().decode('shift_jis', errors='replace'))


def _fetch_400(race_id, bet_type):
    raise odds.OddsError(f'{race_id} の{bet_type}オッズを取得できませんでした: HTTP Error 400: Bad Request')


def _recording(tables):
    calls = []
    inner = _fetcher(tables)

    def fetch(race_id, bet_type):
        calls.append(bet_type)
        return inner(race_id, bet_type)
    return fetch, calls


def test_JRA公式の単勝複勝をnetkeibaと同じ形の表にする():
    parsed = _musashino()
    tables = odds.tables_from_jra_official(parsed)
    win = odds.win_odds_table(tables['単勝'])
    assert len(win) == 16
    assert win[1][0] == 17.1
    # 人気は単勝オッズの低い順。1番人気はいちばん低いオッズの馬
    lowest = min(h['win'] for h in parsed['horses'].values())
    assert [n for n, (o, k) in win.items() if k == 1] == [
        n for n, h in parsed['horses'].items() if h['win'] == lowest]
    # 複勝は下限を使う（netkeiba の表と同じ）
    assert odds.odds_for(tables['複勝'], [1], '複勝') == 4.8


def test_取消の馬は買い目から外れる():
    tables = odds.tables_from_jra_official({'horses': {
        1: {'win': 3.0, 'place_min': 1.2, 'place_max': 1.5},
        2: {'win': None, 'win_text': '取消', 'place_min': None, 'place_max': None},
        3: {'win': 3.0, 'place_min': 1.3, 'place_max': 1.6},
    }})
    win = odds.win_odds_table(tables['単勝'])
    assert set(win) == {1, 3}
    assert win[1][1] == win[3][1] == 1          # 同じオッズは同じ人気
    assert odds.odds_for(tables['単勝'], [2], '単勝') is None
    assert odds.odds_for(tables['複勝'], [2], '複勝') is None


def test_単勝複勝はJRA公式を先に読みnetkeibaは叩かない():
    fetch, calls = _recording({'単勝': {'01': ['99.9', '', '1']}, '馬連': {'0102': ['5.0', '', '1']}})
    tables, meta = odds.fetch_tables('202605050311', ['複勝', '馬連'], fetch,
                                     official=lambda race_id: _musashino())
    assert calls == ['馬連']                     # 単勝・複勝は netkeiba に聞かない
    assert odds.win_odds_table(tables['単勝'])[1][0] == 17.1   # JRA 公式の値
    assert odds.odds_for(tables['馬連'], [1, 2], '馬連') == 5.0
    assert meta['status'] == 'jra_official'
    assert meta['official_datetime'] == '10時38分'
    assert meta['per_type']['馬連']['status'] == 'middle'
    assert meta['errors'] == []


def test_netkeibaが400でも単勝複勝は取れる():
    """11-28 12:07 の再現。馬連・ワイド・3連複は空になるが、固定形の買い目は出せる。"""
    tables, meta = odds.fetch_tables('202605050311', ['複勝', '馬連', 'ワイド', '3連複'],
                                     _fetch_400, official=lambda race_id: _musashino())
    assert set(tables) == {'単勝', '複勝'}
    assert meta['status'] == 'jra_official'
    assert any('HTTP Error 400' in e for e in meta['errors'])


def test_JRA公式が取れなければnetkeibaで取り直す():
    def broken(race_id):
        raise jra_official.JraError('開催がオッズのメニューにありません')
    fetch, calls = _recording({'単勝': {'07': ['2.9', '', '1']}, '複勝': {'07': ['1.3', '1.6', '1']}})
    tables, meta = odds.fetch_tables('202601020811', ['複勝'], fetch, official=broken)
    assert sorted(calls) == ['単勝', '複勝']
    assert meta['status'] == 'middle'
    assert odds.odds_for(tables['複勝'], [7], '複勝') == 1.3
    assert any('netkeiba で取り直します' in e for e in meta['errors'])


def test_JRA公式が空の表ならnetkeibaで取り直す():
    fetch, calls = _recording({'単勝': {'07': ['2.9', '', '1']}})
    tables, meta = odds.fetch_tables('202601020811', [], fetch,
                                     official=lambda race_id: {'horses': {}})
    assert calls == ['単勝']
    assert meta['status'] == 'middle'


def test_両方取れなければ理由を残して検算は続ける():
    def broken(race_id):
        raise jra_official.JraError('開催がオッズのメニューにありません')
    tables, meta = odds.fetch_tables('202605050311', ['複勝'], _fetch_400, official=broken)
    assert tables == {}
    assert len(meta['errors']) == 3              # JRA 公式1件＋netkeiba の単勝・複勝


def test_JRA公式に届かなければその実行の残りでは叩かない(monkeypatch):
    calls = []

    def unreachable(race_id, opener=None):
        calls.append(race_id)
        raise jra_official.JraFetchError('timed out')
    monkeypatch.setattr(jra_official, 'fetch_win', unreachable)
    fetch = _fetcher({'単勝': {'07': ['2.9', '', '1']}})
    for race_id in ('202605050708', '202605050710', '202605050711'):
        _, meta = odds.fetch_tables(race_id, [], fetch, official=odds._jra_official_fetch)
        assert meta['status'] == 'middle'
    assert calls == ['202605050708']


def test_差し替えたfetcherでは既定で本物のJRA公式を叩かない(monkeypatch):
    def boom(race_id):
        raise AssertionError('テストが本物の JRA 公式を叩こうとした')
    monkeypatch.setattr(odds, '_jra_official_fetch', boom)
    tables, _ = odds.fetch_tables('202605050311', ['複勝'], _fetch_400)
    assert tables == {}


def test_本物のfetchを渡されたときは既定でJRA公式を使う(monkeypatch):
    """check.py は `fetcher or odds.fetch` で本物の fetch を渡してくる。それでも JRA 公式が正本になること。"""
    monkeypatch.setattr(odds, 'fetch', _fetch_400)
    monkeypatch.setattr(odds, '_jra_official_fetch', lambda race_id: _musashino())
    tables, meta = odds.fetch_tables('202605050311', ['複勝'], odds.fetch)
    assert meta['status'] == 'jra_official'
    assert len(tables['単勝']) == 16


# ----------------------------------------------------------------------
# 3番手はスポーツナビの中間オッズ（2026-12-12〜）
# JRA 公式がセッションから 403、netkeiba も 400 のとき、単勝・複勝が取れなくなる。
# ----------------------------------------------------------------------

import snavi_odds  # noqa: E402


def _jf():
    """2026-12-12 23:40 に取ったスポーツナビの阪神JF（202609050411）単勝・複勝。"""
    with open(os.path.join(_FIX, 'snavi_odds_tfw_2609050411.html'), encoding='utf-8') as f:
        return snavi_odds.parse(f.read())


def test_スポーツナビの中間オッズを読む():
    got = _jf()
    assert got['status'] == '中間オッズ'
    assert got['updated'] == '2026-12-12T23:40:18'
    assert len(got['horses']) == 18
    first = got['horses'][1]
    assert first['name'] == 'ジーティーマイカ'
    assert (first['win'], first['place_min'], first['place_max']) == (2.5, 1.6, 2.0)
    assert got['horses'][9]['win'] == 3.4


def test_スポーツナビのrace_idは先頭の20を落とす():
    assert snavi_odds.short_id('202609050411') == '2609050411'
    assert snavi_odds.short_id('2609050411') == '2609050411'
    with pytest.raises(snavi_odds.SnaviError):
        snavi_odds.short_id('2026')


def test_JRA公式もnetkeibaも取れなければスポーツナビで取る():
    def broken(race_id):
        raise jra_official.JraFetchError('HTTP Error 403: Forbidden')
    tables, meta = odds.fetch_tables('202609050411', ['複勝', '馬連'], _fetch_400,
                                     official=broken, backup=lambda race_id: _jf())
    assert set(tables) == {'単勝', '複勝'}
    assert odds.win_odds_table(tables['単勝'])[1] == (2.5, 1)     # 人気は単勝の低い順
    assert odds.odds_for(tables['複勝'], [1], '複勝') == 1.6
    assert meta['status'] == 'snavi'
    assert meta['official_datetime'] == '2026-12-12T23:40:18'
    assert odds.STATUS_LABELS[meta['status']] == '発売中の途中経過（スポーツナビ）'


def test_netkeibaで取れていればスポーツナビは叩かない():
    def boom(race_id):
        raise AssertionError('netkeiba で取れているのにスポーツナビを叩いた')
    fetch, _ = _recording({'単勝': {'07': ['2.9', '', '1']}, '複勝': {'07': ['1.3', '1.6', '1']}})
    _, meta = odds.fetch_tables('202601020811', ['複勝'], fetch, official=None, backup=boom)
    assert meta['status'] == 'middle'


def test_差し替えたfetcherでは既定で本物のスポーツナビを叩かない(monkeypatch):
    def boom(race_id):
        raise AssertionError('テストが本物のスポーツナビを叩こうとした')
    monkeypatch.setattr(odds, '_snavi_fetch', boom)
    monkeypatch.setattr(odds, '_jra_official_fetch', boom)
    tables, _ = odds.fetch_tables('202605050311', ['複勝'], _fetch_400)
    assert tables == {}


def test_本物のfetchなら既定でスポーツナビまで降りる(monkeypatch):
    def broken(race_id):
        raise jra_official.JraFetchError('HTTP Error 403: Forbidden')
    monkeypatch.setattr(odds, 'fetch', _fetch_400)
    monkeypatch.setattr(odds, '_jra_official_fetch', broken)
    monkeypatch.setattr(odds, '_snavi_fetch', lambda race_id: _jf())
    tables, meta = odds.fetch_tables('202609050411', ['複勝'], odds.fetch)
    assert meta['status'] == 'snavi' and len(tables['単勝']) == 18
    assert any('スポーツナビ' not in e for e in meta['errors'])   # 上流2つの失敗は残る


def _pairs_from_fixture(race_id, bet_type):
    names = {'馬連': 'umaren', 'ワイド': 'wide', '馬単': 'umatan', '3連複': 'fuku3'}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures',
                        f'jra_odds_{names[bet_type]}_202606050511.html')
    with open(path, encoding='utf-8') as f:
        return jra_official.parse_pairs(f.read(), bet_type)


def test_馬連ワイド馬単3連複もJRA公式を先に読みnetkeibaは叩かない():
    fetch, calls = _recording({'単勝': {'01': ['99.9', '', '1']}})
    tables, meta = odds.fetch_tables('202606050511', ['馬連', 'ワイド', '馬単', '3連複'], fetch,
                                     official=lambda race_id: _musashino(),
                                     official_pairs=_pairs_from_fixture)
    assert calls == []
    assert odds.odds_for(tables['馬連'], [2, 1], '馬連') == 28.0
    assert odds.odds_for(tables['ワイド'], [1, 2], 'ワイド') == 9.5          # netkeiba と同じく下限
    assert tables['ワイド']['0102'][1] == '10.6'
    assert odds.odds_for(tables['馬単'], [12, 2], '馬単') == 12.9           # 着順はそのまま
    assert odds.odds_for(tables['馬単'], [2, 12], '馬単') == 14.9
    assert odds.odds_for(tables['3連複'], [4, 2, 1], '3連複') == 91.6
    assert tables['馬単']['1202'][2] == '1'                                 # 人気はオッズの低い順
    for bet_type in ('馬連', 'ワイド', '馬単', '3連複'):
        assert meta['per_type'][bet_type]['status'] == 'jra_official'
    assert meta['errors'] == []


def test_組み合わせの券種がJRA公式で取れなければnetkeibaで取り直す():
    def broken(race_id, bet_type):
        raise jra_official.JraError('リンクがありません')
    fetch, calls = _recording({'馬連': {'0102': ['5.0', '', '1']}})
    tables, meta = odds.fetch_tables('202606050511', ['馬連'], fetch,
                                     official=lambda race_id: _musashino(), official_pairs=broken)
    assert calls == ['馬連']
    assert odds.odds_for(tables['馬連'], [1, 2], '馬連') == 5.0
    assert meta['per_type']['馬連']['status'] == 'middle'
    assert any('馬連を JRA 公式から取得できませんでした' in e for e in meta['errors'])


def test_取消の組み合わせは買い目から外れる():
    table = odds.table_from_jra_pairs({'odds': {(1, 2): '取消', (1, 3): '5.0'}}, '馬連')
    assert odds.odds_for(table, [1, 2], '馬連') is None
    assert odds.odds_for(table, [1, 3], '馬連') == 5.0
