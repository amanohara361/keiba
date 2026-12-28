#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check.py の検算結果をHTMLに描き出す report_html.py の単体テスト。

メール（テキスト）はここでは変えない。ここで確かめるのは、GitHub Pages に
置く1枚絵が「印・買い目・BLOCK理由」を取りこぼさずに出せているかだけ。
"""

import json
import os
import sys
from datetime import date, datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bets  # noqa: E402
import discipline  # noqa: E402
import nar_card  # noqa: E402
import report_html  # noqa: E402
from bets import JST, Bet, BetSheet, RaceBets  # noqa: E402


def make_race(**kwargs):
    defaults = dict(
        race_id='202601020811',
        name='テストステークス',
        start_time='15:25',
        marks=[],
        bets=[],
        confidence='B',
        subjective_hit_rate=0.20,
    )
    defaults.update(kwargs)
    return RaceBets(**defaults)


def review(race, bet_odds=None, win_table=None, meta=None, conditions=None,
          forms=None, now=None, day=date(2026, 8, 12)):
    now = now or datetime(2026, 8, 12, 14, 30, tzinfo=JST)
    return discipline.review_race(
        race, bet_odds or [], win_table or {}, meta or {}, now, day,
        conditions, forms)


class FakeSheet:
    def __init__(self, races, day=date(2026, 8, 12), source='cloud-nar', generated_at=None):
        self.races = races
        self.date = day
        self.source = source
        self.generated_at = generated_at


def test_blocked_race_shows_block_pill_and_reasons():
    race = make_race(
        name='くろゆり賞', venue='笠松', race_no=11, org='nar',
        marks=[{'mark': '◎', 'umaban': 8}, {'mark': '○', 'umaban': 6}],
        bets=[Bet('ワイド', [8, 6])],
        subjective_hit_rate=0.30,
    )
    verdict = review(race, bet_odds=[1.5], conditions={'surface': 'ダート', 'distance': 1580})

    out = report_html.render(FakeSheet([race]), [verdict],
                             datetime(2026, 8, 12, 15, 23, tzinfo=JST))

    assert '見送り（BLOCK）' in out
    assert 'くろゆり賞' in out
    assert '笠松11R' in out
    assert '1.5倍' in out
    assert 'BLOCK' in out


def test_clean_race_shows_pass_pill_and_no_findings():
    race = make_race(
        name='クリーンS',
        marks=[{'mark': '◎', 'umaban': 7}],
        bets=[Bet('単勝', [7])],
        subjective_hit_rate=0.5,
    )
    verdict = review(race, bet_odds=[6.0], conditions={'surface': '芝', 'distance': 1800})

    out = report_html.render(FakeSheet([race]), [verdict],
                             datetime(2026, 8, 12, 10, 0, tzinfo=JST))

    assert 'pill-good' in out
    assert '規律をすべてクリア' in out


def test_confidence_c_race_shows_no_bets_placeholder():
    race = make_race(name='見送りレース', confidence='C',
                     marks=[{'mark': '◎', 'umaban': 3}], bets=[])
    verdict = review(race)

    out = report_html.render(FakeSheet([race]), [verdict],
                             datetime(2026, 8, 12, 10, 0, tzinfo=JST))

    assert '買い目なし' in out
    assert 'pill-neutral' in out
    # 買い目が無いのに「規律をクリア」は誤読を招く（check.py と同じ修正）。
    assert '規律をすべてクリア' not in out
    assert '見送り（買い目なし）' in out


def test_bet_noteはメモとは別枠で毎回上書きの説明として出る():
    """bet_builderの説明文（verdict.bet_note）はrace.noteとは別に表示する。

    2026-08-15、bet_builderの説明文をrace.noteに追記していたため、
    検算を繰り返すたびに同じ文言が積み重なる不具合があった。race.note
    （朝タスクの分析メモ）は触らず、bet_noteは検算のたびに新しい内容で
    上書きされる別枠として出す。
    """
    race = make_race(name='見送りレース', confidence='C',
                     marks=[{'mark': '◎', 'umaban': 3}], bets=[],
                     note='2番は危険な人気馬候補。')
    verdict = review(race)
    verdict.bet_note = '第13章の基準を満たす買い目を組めませんでした。見送り（勝負度C）。'

    out = report_html.render(FakeSheet([race]), [verdict],
                             datetime(2026, 8, 12, 10, 0, tzinfo=JST))

    assert '買い目メモ' in out
    assert '第13章の基準を満たす買い目を組めませんでした' in out
    assert '2番は危険な人気馬候補。' in out   # race.note（朝タスクのメモ）も別枠で残る


def test_bet_noteが無ければ買い目メモ欄は出ない():
    race = make_race(name='見送りレース', confidence='C',
                     marks=[{'mark': '◎', 'umaban': 3}], bets=[])
    verdict = review(race)

    out = report_html.render(FakeSheet([race]), [verdict],
                             datetime(2026, 8, 12, 10, 0, tzinfo=JST))

    assert '買い目メモ' not in out


def test_missing_odds_shows_provisional_note_not_a_crash():
    race = make_race(
        marks=[{'mark': '◎', 'umaban': 1}],
        bets=[Bet('馬連', [1, 2])],
        subjective_hit_rate=0.3,
    )
    verdict = review(race, bet_odds=[None], meta={'status': 'yoso'})

    out = report_html.render(FakeSheet([race]), [verdict],
                             datetime(2026, 8, 12, 9, 0, tzinfo=JST))

    assert '予想オッズ（発売前）' in out
    assert 'オッズ取得できず' in out


def test_nar_horse_names_are_looked_up_from_the_local_card(tmp_path, monkeypatch):
    monkeypatch.setattr(nar_card, 'CARDS_DIR', str(tmp_path))
    card = {
        'date': '2026-08-12',
        'races': [{
            'race_id': '202608124711',
            'entries': [
                {'umaban': 8, 'name': 'マルヨハルキ'},
                {'umaban': 6, 'name': 'キャッシュブリッツ'},
            ],
        }],
    }
    with open(nar_card.card_path(date(2026, 8, 12)), 'w', encoding='utf-8') as f:
        json.dump(card, f, ensure_ascii=False)

    race = make_race(
        race_id='202608124711', org='nar', venue='笠松', race_no=11,
        marks=[{'mark': '◎', 'umaban': 8}, {'mark': '○', 'umaban': 6}],
    )
    verdict = review(race, day=date(2026, 8, 12))

    out = report_html.render(FakeSheet([race], day=date(2026, 8, 12)), [verdict],
                             datetime(2026, 8, 12, 9, 0, tzinfo=JST))

    assert 'マルヨハルキ' in out
    assert 'キャッシュブリッツ' in out


def test_jra_horse_names_are_looked_up_from_the_local_card(tmp_path, monkeypatch):
    import card as card_module
    monkeypatch.setattr(card_module, 'CARDS_DIR', str(tmp_path))
    card = {
        'date': '2026-08-12',
        'races': [
            {'race_id': '202605040811', 'entries': [
                {'umaban': 3, 'name': 'レーベンスティール'},
                {'umaban': 9, 'name': 'シャンパンカラー'},
            ]},
            {'race_id': '202605040801'},          # 対象外のレースには出走表が無い
        ],
    }
    (tmp_path / '2026-08-12.json').write_text(json.dumps(card, ensure_ascii=False), encoding='utf-8')

    race = make_race(race_id='202605040811', venue='東京', race_no=11,
                     marks=[{'mark': '◎', 'umaban': 3}, {'mark': '○', 'umaban': 9},
                            {'mark': '▲', 'umaban': 12}])
    verdict = review(race, day=date(2026, 8, 12))

    out = report_html.render(FakeSheet([race], day=date(2026, 8, 12)), [verdict],
                             datetime(2026, 8, 12, 9, 0, tzinfo=JST))

    assert 'レーベンスティール' in out
    assert 'シャンパンカラー' in out
    assert '12番' in out                          # カードに無い馬は番号だけで落ちない


def test_missing_sheet_page_names_the_expected_file():
    out = report_html.render_missing(date(2026, 8, 12), datetime(2026, 8, 12, 10, 7, tzinfo=JST))
    assert '2026-08-12.json' in out
    assert '朝の買い目が届いていません' in out


def test_save_writes_to_html_path(tmp_path, monkeypatch):
    target = tmp_path / 'nested' / 'index.html'
    monkeypatch.setattr(report_html, 'HTML_PATH', str(target))

    path = report_html.save('<html></html>')

    assert path == str(target)
    assert target.read_text(encoding='utf-8') == '<html></html>'


@pytest.mark.parametrize('text', ['<script>alert(1)</script>', 'A & B "quoted"'])
def test_race_note_is_escaped(text):
    race = make_race(marks=[{'mark': '◎', 'umaban': 1}], note=text)
    verdict = review(race)

    out = report_html.render(FakeSheet([race]), [verdict],
                             datetime(2026, 8, 12, 10, 0, tzinfo=JST))

    assert '<script>' not in out
    assert html_escaped(text) in out


def html_escaped(text):
    import html
    return html.escape(text)


# ----------------------------------------------------------------------
# 過去の見返し（render_history）
# ----------------------------------------------------------------------

def test_render_history_uses_the_last_of_several_checks_that_day(tmp_path, monkeypatch):
    """1日に複数回検算した日は、直近（最後）の判定を見せること。"""
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    race = make_race(
        name='見返しテストS',
        marks=[{'mark': '◎', 'umaban': 1}],
        bets=[Bet('単勝', [1])],
        subjective_hit_rate=0.4,
    )
    bets.save_sheet(BetSheet(date=date(2026, 8, 12), races=[race], source='cloud-nar'))

    # 1回目（朝・発売前）: BLOCKなし判定
    bets.save_check_result(date(2026, 8, 12), {
        'checked_at': '2026-08-12T09:12:00+09:00',
        'races': [{'race_id': race.race_id, 'blocked': False,
                   'composite_odds': None, 'expected_value': None,
                   'bet_odds': [{'bet': '単勝 1', 'odds': None}],
                   'findings': [], 'conditions': {}, 'odds_meta': {}}],
    })
    # 2回目（直前・実オッズ）: BLOCK判定
    bets.save_check_result(date(2026, 8, 12), {
        'checked_at': '2026-08-12T15:23:00+09:00',
        'races': [{'race_id': race.race_id, 'blocked': True,
                   'composite_odds': 1.5, 'expected_value': 0.6,
                   'bet_odds': [{'bet': '単勝 1', 'odds': 1.5}],
                   'findings': [{'severity': 'BLOCK', 'code': 'x',
                                 'message': '期待値未達', 'remedy': ''}],
                   'conditions': {}, 'odds_meta': {}}],
    })

    out = report_html.render_history(date(2026, 8, 12))

    assert '見送り（BLOCK）' in out
    assert '期待値未達' in out
    assert '1.5倍' in out


def test_render_history_without_any_check_still_shows_marks(tmp_path, monkeypatch):
    """買い目はあるが検算がまだ無い日でも、印だけは表示すること（クラッシュしない）。"""
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    race = make_race(name='未検算レース', marks=[{'mark': '◎', 'umaban': 5}])
    bets.save_sheet(BetSheet(date=date(2026, 8, 12), races=[race]))

    out = report_html.render_history(date(2026, 8, 12))

    assert '未検算レース' in out
    assert '5番' in out


def test_render_history_with_no_bets_file_shows_no_record(tmp_path, monkeypatch):
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    out = report_html.render_history(date(2026, 8, 12))

    assert '記録が見つかりません' in out


def test_render_history_発走後の検算が最後でも発走前のオッズで買い目を出す(tmp_path, monkeypatch):
    """2026-11-22 マイルCS：発走後の検算（odds_meta.skipped）で買い目の表が空になっていた。"""
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    race = make_race(
        name='発走済みテストS',
        marks=[{'mark': '◎', 'umaban': 5}],
        bets=[Bet('単勝', [5]), Bet('複勝', [5])],
    )
    bets.save_sheet(BetSheet(date=date(2026, 8, 12), races=[race], source='cloud'))
    bets.save_check_result(date(2026, 8, 12), {
        'checked_at': '2026-08-12T15:28:00+09:00',
        'races': [{'race_id': race.race_id, 'blocked': False,
                   'composite_odds': None, 'expected_value': None,
                   'bet_odds': [{'bet': '単勝 5', 'odds': 7.4}, {'bet': '複勝 5', 'odds': 2.9}],
                   'findings': [], 'conditions': {'going': '良'},
                   'odds_meta': {'status': 'middle'}}],
    })
    bets.save_check_result(date(2026, 8, 12), {
        'checked_at': '2026-08-12T15:53:00+09:00',
        'races': [{'race_id': race.race_id, 'blocked': False,
                   'composite_odds': None, 'expected_value': None,
                   'bet_odds': [], 'findings': [], 'conditions': {},
                   'odds_meta': {'skipped': '発走済みのため取得せず'}}],
    })

    out = report_html.render_history(date(2026, 8, 12))

    assert '7.4倍' in out and '2.9倍' in out
    assert '発走済み（発走前の最後の検算 15:28 のオッズ）' in out
    assert '馬場 良' in out


def test_load_prestart_snapshotsは発走後の検算を飛ばす(tmp_path, monkeypatch):
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))
    day = date(2026, 8, 12)
    assert bets.load_prestart_snapshots(day) == {}

    bets.save_check_result(day, {'checked_at': '2026-08-12T15:00:00+09:00',
                                 'races': [{'race_id': 'A', 'odds_meta': {'status': 'middle'}}]})
    bets.save_check_result(day, {'checked_at': '2026-08-12T15:28:00+09:00',
                                 'races': [{'race_id': 'A', 'odds_meta': {'status': 'middle'}}]})
    bets.save_check_result(day, {'checked_at': '2026-08-12T15:53:00+09:00',
                                 'races': [{'race_id': 'A', 'odds_meta': {'skipped': '発走済み'}}]})

    snap = bets.load_prestart_snapshots(day)
    assert snap['A']['checked_at'] == '2026-08-12T15:28:00+09:00'


# ----------------------------------------------------------------------
# 遅れて起きた前日分の検算が、当日のページを上書きしない（2026-12-10）
# ----------------------------------------------------------------------

def _page_for(day):
    return report_html.render_missing(day, datetime(2026, 12, 10, 10, 4, tzinfo=JST))


def test_shown_day_reads_the_date_of_the_page(tmp_path):
    target = tmp_path / 'index.html'
    target.write_text(_page_for(date(2026, 12, 10)), encoding='utf-8')

    assert report_html.shown_day(str(target)) == date(2026, 12, 10)


def test_shown_day_is_none_without_a_page(tmp_path):
    assert report_html.shown_day(str(tmp_path / 'none.html')) is None


def test_save_latest_keeps_a_newer_page(tmp_path):
    target = tmp_path / 'index.html'
    newer = _page_for(date(2026, 12, 10))
    target.write_text(newer, encoding='utf-8')

    assert report_html.save_latest(_page_for(date(2026, 12, 9)), date(2026, 12, 9), str(target)) is None
    assert target.read_text(encoding='utf-8') == newer


@pytest.mark.parametrize('day', [date(2026, 12, 10), date(2026, 12, 11)])
def test_save_latest_overwrites_the_same_or_older_day(tmp_path, day):
    target = tmp_path / 'index.html'
    target.write_text(_page_for(date(2026, 12, 10)), encoding='utf-8')
    page = _page_for(day)

    assert report_html.save_latest(page, day, str(target)) == str(target)
    assert target.read_text(encoding='utf-8') == page


def test_save_latest_writes_when_no_page_yet(tmp_path):
    target = tmp_path / 'docs' / 'index.html'
    page = _page_for(date(2026, 12, 9))

    assert report_html.save_latest(page, date(2026, 12, 9), str(target)) == str(target)
    assert target.read_text(encoding='utf-8') == page


# ----------------------------------------------------------------------
# 買うもの・オッズの推移・日ごとのページ（2026-12-28）
# ----------------------------------------------------------------------

DAY = date(2026, 8, 12)


def _saved(race, at, odds, bet='単勝 1', findings=(), skipped=False):
    return {'checked_at': f'2026-08-12T{at}:00+09:00', 'races': [{
        'race_id': race.race_id, 'blocked': any(f['severity'] == 'BLOCK' for f in findings),
        'composite_odds': None, 'expected_value': None,
        'bet_odds': [] if skipped or not bet else [{'bet': bet, 'odds': odds}],
        'win_odds': {} if skipped else {'1': odds, '2': 8.8}, 'findings': list(findings), 'conditions': {},
        'odds_meta': {'skipped': '発走済み'} if skipped else {'status': 'jra_official'}}]}


def _history_page(tmp_path, monkeypatch, race, entries):
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))
    bets.save_sheet(BetSheet(date=DAY, races=[race]))
    for entry in entries:
        bets.save_check_result(DAY, entry)
    return report_html.render_history(DAY)


def _buy(page):
    return page.split('<section class="buy">')[1].split('</section>')[0]


def _race(**kw):
    return make_race(marks=[{'mark': '◎', 'umaban': 1}, {'mark': '○', 'umaban': 2}], **kw)


def test_買うものに合計と検算時刻と最新のオッズが出る(tmp_path, monkeypatch):
    race = _race(bets=[Bet('単勝', [1])])
    page = _history_page(tmp_path, monkeypatch, race, [_saved(race, '13:08', 4.4), _saved(race, '15:29', 4.0)])
    buy = _buy(page)
    assert '4.0倍' in buy and '合計 100円' in buy and '15:29 の検算' in buy
    assert '4.4' not in buy
    assert '変わりました' not in buy
    trail = page.split('オッズの推移（検算 2回）')[1]
    assert trail.index('15:29') < trail.index('13:08') and '8.8' in trail


def test_発走前に止めたレースは発走後も見送りのまま合計に入れない(tmp_path, monkeypatch):
    race = _race(bets=[Bet('単勝', [1])])
    block = {'severity': 'BLOCK', 'code': 'x', 'message': '期待値未達', 'remedy': ''}
    page = _history_page(tmp_path, monkeypatch, race,
                         [_saved(race, '15:00', 1.5, findings=[block]), _saved(race, '16:00', None, skipped=True)])
    assert '見送り：期待値未達' in _buy(page) and '合計 0円' in _buy(page)
    assert '見送り（BLOCK）' in page


@pytest.mark.parametrize('now_bets', [[Bet('単勝', [2])], []])
def test_買い目が変わったら前の買い目も出す(tmp_path, monkeypatch, now_bets):
    race = _race(bets=now_bets)
    page = _history_page(tmp_path, monkeypatch, race, [
        _saved(race, '12:08', 4.4), _saved(race, '13:08', 8.8, bet='単勝 2' if now_bets else None),
        _saved(race, '16:00', None, skipped=True)])
    assert '13:08 の検算で買い目が変わりました（前：単勝 1）' in _buy(page)
    assert ('買い目がなくなりました' in _buy(page)) == (not now_bets)


def test_印だけの日は買うレースなし(tmp_path, monkeypatch):
    race = _race(bets=[])
    page = _history_page(tmp_path, monkeypatch, race, [_saved(race, '13:08', 4.4, bet=None)])
    assert '買うレースはありません' in _buy(page)


def test_save_dayは日ごとのページと日付の一覧を書く(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(report_html, 'HTML_PATH', str(tmp_path / 'index.html'))
    for day in (date(2026, 12, 10), date(2026, 12, 9)):
        path = report_html.save_day(_page_for(day), day)
    page = open(path, encoding='utf-8').read()
    assert 'src="../check_page.js" data-root=".."' in page
    assert report_html.shown_day(path) == date(2026, 12, 9)
    assert json.loads((tmp_path / 'history' / 'days.json').read_text()) == ['2026-12-09', '2026-12-10']
