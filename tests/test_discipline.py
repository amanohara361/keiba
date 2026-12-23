#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""検証ノートに記録された実際の損失を、規律チェックが検出できるか確かめる。

ここに並ぶケースは架空の例ではなく、2026年7〜8月に実際に起きた買い目構成ミスである。
同じ形が再発したら必ず落ちるように固定しておく。ネットワークには接続しない。
"""

import json
import os
import sys
from datetime import date, datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bet_builder  # noqa: E402
import bets  # noqa: E402
import check  # noqa: E402
import discipline  # noqa: E402
import conditions as conditions_module  # noqa: E402
import odds as odds_module  # noqa: E402
import report_html  # noqa: E402
import report_md  # noqa: E402
from bets import JST, Bet, BetSheet, BetsError, RaceBets, parse_sheet  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_html_report(tmp_path, monkeypatch):
    """HTML・Markdownレポートの書き出し先を一時ディレクトリへ逃がす。実リポジトリの docs/ を汚さない。"""
    monkeypatch.setattr(report_html, 'HTML_PATH', str(tmp_path / '_report' / 'index.html'))
    # Markdown版も同じ。以前はここが漏れていて、テストを回すたびに
    # data/checks_md/2026-08-02.md などが実リポジトリに残っていた。
    monkeypatch.setattr(report_md, 'CHECKS_MD_DIR', str(tmp_path / '_checks_md'))


@pytest.fixture(autouse=True)
def _legacy_bet_builder(monkeypatch):
    """このファイルは従来の組み立て（bet_builder.build_bets）と規律の組み合わせを検算する。

    2026-11-03 から check.py は build_policy_bets（中央は◎単複の固定形、地方は買わない）を
    呼ぶが、build_bets は参考として残り、固定形でない買い目には今も第13章の規律が掛かる。
    その経路が壊れていないことをここで確かめる。運用の買い方は tests/test_policy_bets.py。
    """
    monkeypatch.setattr(bet_builder, 'build_policy_bets', bet_builder.build_bets)


def make_race(**kwargs):
    defaults = dict(
        race_id='202601020811',
        name='テストステークス',
        start_time='15:25',
        marks=[],
        bets=[],
        confidence='B',
        subjective_hit_rate=0.20,
        # 2026-08-26：bet_builder は馬番ごとの主観勝率を Harville に通して
        # 券種ごとの的中率を出す。既定は「◎が市場よりやや強い」程度に置く。
        win_probabilities={7: 0.35, 11: 0.20, 14: 0.12},
    )
    defaults.update(kwargs)
    return RaceBets(**defaults)


def marks_of(**pairs):
    """marks_of(◎=7, ○=11) のようには書けないので順に渡す。"""
    return [{'mark': m, 'umaban': n} for m, n in pairs['items']]


def review(race, bet_odds=None, win_table=None, now=None, day=date(2026, 8, 2)):
    now = now or datetime(2026, 8, 2, 14, 30, tzinfo=JST)
    return discipline.review_race(
        race, bet_odds or [], win_table or {}, {}, now, day)


# ----------------------------------------------------------------------
# 実際に起きた損失
# ----------------------------------------------------------------------

def test_queen_stakes_mark_contradiction_is_blocked():
    """2026-08-02 クイーンS：○を外し▲を残した買い目で回収0円になった件。

    印3頭（◎7・○11・△14）がそのまま1〜3着を独占しながら、
    ○11を「期待値1.01で基準未達」として棄却し▲2（8着）を相手に残したため、
    的中組合せ 馬連7-11=1,120円 を含まず全滅した。
    """
    race = make_race(
        name='クイーンステークス',
        marks=marks_of(items=[('◎', 7), ('○', 11), ('▲', 2), ('△', 3), ('△', 14)]),
        bets=[
            Bet('馬連', [7, 2]),
            Bet('馬連', [7, 3]),
            Bet('馬連', [7, 14]),
        ],
        subjective_hit_rate=0.16,
    )

    verdict = review(race, bet_odds=[13.1, 23.1, 10.7])

    assert verdict.blocked
    codes = [f.code for f in verdict.blocks]
    assert 'mark_contradiction' in codes

    finding = next(f for f in verdict.blocks if f.code == 'mark_contradiction')
    assert '○11番' in finding.message      # 外れている上位印
    assert '▲2番' in finding.message       # 残っている下位印
    assert 'ワイド' in finding.remedy       # 第13章の解消案2


def test_tokai_stakes_lone_partner_is_warned():
    """2026-07-26 東海S：相手を○1頭に固定し、○の2着抜けで全滅した件。"""
    race = make_race(
        name='東海ステークス',
        marks=marks_of(items=[('◎', 5), ('○', 11), ('▲', 14)]),
        bets=[Bet('馬連', [5, 11])],
        subjective_hit_rate=0.30,
    )

    verdict = review(race, bet_odds=[12.0])

    codes = [f.code for f in verdict.warnings]
    assert 'lone_partner' in codes
    finding = next(f for f in verdict.warnings if f.code == 'lone_partner')
    assert '2着抜け' in finding.remedy


def test_going_based_reason_without_tag_is_warned():
    """2026-09-26 勝浦特別：「良馬場は1-0-2-11」で下げた馬の前提が重馬場で消えた件。

    馬場に依存した根拠があるのに【馬場依存】が無ければ知らせる（買い目は止めない）。
    """
    race = make_race(
        name='勝浦特別',
        marks=marks_of(items=[('◎', 7), ('○', 2), ('▲', 11)]),
        bets=[Bet('ワイド', [7, 2])],
        note='9と12は前走の勝ちが特殊条件で、良馬場は1-0-2-11。逃げ候補：毎回ハナ＝2。',
    )

    verdict = review(race, bet_odds=[5.0])

    finding = next(f for f in verdict.warnings if f.code == 'note_going_tag')
    assert '良馬場は1-0-2-11' in finding.message
    assert finding.severity == discipline.WARN
    assert 'note_going_tag' not in [f.code for f in verdict.blocks]


def test_going_tag_present_or_no_going_reason_is_not_warned():
    """タグがあれば警告しない。「重賞」など馬場成績でない語は拾わない。"""
    tagged = make_race(
        marks=marks_of(items=[('◎', 7)]),
        bets=[Bet('単勝', [7])],
        note='◎7は重馬場向き【馬場依存：重】。逃げ候補：毎回ハナ＝7。',
    )
    unrelated = make_race(
        marks=marks_of(items=[('◎', 7)]),
        bets=[Bet('単勝', [7])],
        note='◎7は重賞2勝。斤量が重い。逃げ候補：行ければ行く＝7。',
    )

    for race in (tagged, unrelated):
        codes = [f.code for f in review(race, bet_odds=[5.0]).warnings]
        assert 'note_going_tag' not in codes


def test_missing_front_runner_list_is_warned():
    """2026-09-23 ブルームカップ：勝った逃げ馬を展開図から落としていた件。"""
    race = make_race(
        name='ブルームカップ',
        marks=marks_of(items=[('◎', 10), ('○', 9)]),
        bets=[Bet('ワイド', [10, 9])],
        note='逃げ・先行型は9・6・8・1番とそれほど多くない。',
    )

    codes = [f.code for f in review(race, bet_odds=[5.0]).warnings]
    assert 'note_front_list' in codes


def test_note_checks_skip_races_without_bets():
    """見送りのレースは「見送り（買い目なし）」のまま。noteの書き方では要検討にしない。"""
    race = make_race(
        marks=marks_of(items=[('◎', 10)]),
        note='良馬場は1-0-2-11。',
    )

    codes = [f.code for f in review(race).warnings]
    assert 'note_going_tag' not in codes
    assert 'note_front_list' not in codes


def test_axis_only_bets_are_warned_as_axis_dependency():
    """2026-08-31 検証ノート「◎一極集中で全滅」6件の再発防止。

    ◎○▲△△に印を打ちながら、買い目が全て◎絡みで組まれていると、
    ◎が着外の回は○▲△が3着以内に来ても何も拾えない。
    """
    race = make_race(
        name='大府特別',
        marks=marks_of(items=[('◎', 7), ('○', 11), ('▲', 2), ('△', 3), ('△', 14)]),
        bets=[Bet('馬連', [7, 11]), Bet('ワイド', [7, 2])],
    )

    verdict = review(race, bet_odds=[5.0, 4.0])

    codes = [f.code for f in verdict.warnings]
    assert 'axis_dependency' in codes
    finding = next(f for f in verdict.warnings if f.code == 'axis_dependency')
    assert '◎以外の印馬同士' in finding.remedy


def test_axis_dependency_not_warned_when_a_non_axis_bet_exists():
    """◎抜きの買い目（○▲△同士）が1点でもあれば警告しない。"""
    race = make_race(
        name='大府特別',
        marks=marks_of(items=[('◎', 7), ('○', 11), ('▲', 2), ('△', 3), ('△', 14)]),
        bets=[Bet('馬連', [7, 11]), Bet('ワイド', [11, 2])],
    )

    verdict = review(race, bet_odds=[5.0, 4.0])

    assert 'axis_dependency' not in [f.code for f in verdict.warnings]


def test_sekigahara_marked_only_trifecta_is_warned():
    """2026-07-25 関ケ原S：印4頭の3連複ボックスが、無印馬の2着で全滅した件。"""
    race = make_race(
        name='関ケ原ステークス',
        marks=marks_of(items=[('◎', 1), ('○', 6), ('▲', 7), ('△', 9)]),
        bets=[
            Bet('3連複', [1, 6, 7]),
            Bet('3連複', [1, 6, 9]),
            Bet('3連複', [1, 7, 9]),
            Bet('3連複', [6, 7, 9]),
        ],
        subjective_hit_rate=0.25,
    )

    verdict = review(race, bet_odds=[20.0, 25.0, 30.0, 40.0])

    warned = [f for f in verdict.warnings if f.code == 'marked_only_trifecta']
    assert len(warned) == 4      # 4点とも印馬だけで組まれている
    assert '中穴' in warned[0].remedy


def test_ibis_summer_dash_win_odds_below_range_is_warned():
    """2026-08-02 アイビスSD：◎が朝4.3倍→確定3.8倍でレンジ下限を割った件。

    定刻14:30に稼働していれば200円の投資を見送れた、と検証ノートが明記している。
    """
    race = make_race(
        name='アイビスサマーダッシュ',
        marks=marks_of(items=[('◎', 16), ('○', 6)]),
        bets=[Bet('単勝', [16], stake=200)],
        subjective_hit_rate=0.29,
        confidence='A',
    )

    verdict = review(race, bet_odds=[3.8], win_table={16: (3.8, 2), 6: (2.7, 1)})

    codes = [f.code for f in verdict.warnings]
    assert 'win_odds_below_range' in codes
    # 期待値 3.8 × 0.29 = 1.10 < 1.2 なので発注も止まる
    assert verdict.blocked
    assert 'expected_value_below_minimum' in [f.code for f in verdict.blocks]


def test_morning_odds_would_have_passed_the_same_race():
    """同じアイビスSDでも、朝の4.3倍なら規律を通っていたこと。

    「オッズが動いたから止まった」という因果を固定しておく。
    """
    race = make_race(
        name='アイビスサマーダッシュ',
        marks=marks_of(items=[('◎', 16), ('○', 6)]),
        bets=[Bet('単勝', [16], stake=200)],
        subjective_hit_rate=0.29,
        confidence='A',
    )

    verdict = review(race, bet_odds=[4.3], win_table={16: (4.3, 2)})

    assert not verdict.blocked
    assert verdict.expected_value == pytest.approx(4.3 * 0.29, abs=0.01)


def test_発走までに一度も評価されなかったレースはブロックする():
    """2026-08-01：◎2鞍とも1着だが配信が発走後で購入できなかった件。

    2026-08-14〜、confidence が None（＝直前検算が一度も評価していない）
    ことを「真の見逃し」の判定条件にする。B/C の代用ではなく、明示的に
    「評価していない」状態を持たせたことで、下のテスト（評価済みで
    たまたま最後の検算が遅れて来ただけ）と区別できる。
    """
    race = make_race(name='STV賞', start_time='15:25', bets=[], confidence=None)

    verdict = review(race, bet_odds=[],
                     now=datetime(2026, 8, 2, 20, 30, tzinfo=JST))

    assert verdict.blocked
    assert 'already_started_unevaluated' in [f.code for f in verdict.blocks]


def test_評価済みで発走したレースはブロックしない():
    """直前検算が発走前に買い目を確定できていれば、後続の遅れた実行は無害。

    実例：2026-08-14 摂津盃は19:34:46（発走19:55の20分前）に確定した買い目が
    あったが、20:23の実行（発走後）は「発注を止めました」と表示していた。
    直近の検算結果が最終形であり、購入できなかったわけではない。
    """
    race = make_race(name='摂津盃', start_time='19:55', confidence='B',
                     bets=[Bet('馬連', [7, 8])])

    verdict = review(race, bet_odds=[],
                     now=datetime(2026, 8, 14, 20, 23, tzinfo=JST),
                     day=date(2026, 8, 14))

    assert not verdict.blocked
    assert 'already_started' in [f.code for f in verdict.findings]


# ----------------------------------------------------------------------
# 規律の算術
# ----------------------------------------------------------------------

def test_composite_odds_formula():
    """合成オッズ = 1 ÷ Σ(1/各オッズ)"""
    assert discipline.composite_odds([10.0, 10.0]) == pytest.approx(5.0)
    assert discipline.composite_odds([25.0, 20.0, 18.0]) == pytest.approx(6.87, abs=0.01)
    assert discipline.composite_odds([]) is None
    # 取得できなかった点は計算から除く
    assert discipline.composite_odds([10.0, None]) == pytest.approx(10.0)


def test_king_george_composite_was_actually_below_the_minimum():
    """2026-07-25 キングジョージ：推定オッズでの合成判定が甘かった件。

    推定（25/20/18倍＋単勝7.0倍）では約3.47倍で「クリア」としたが、
    確定ベースでは3.0倍を下回っていたと検証ノートが結論づけている。
    """
    estimated = discipline.composite_odds([25.0, 20.0, 18.0, 7.0])
    confirmed = discipline.composite_odds([8.3, 12.0, 10.0, 7.0])

    assert estimated > discipline.MIN_COMPOSITE_ODDS
    assert confirmed < discipline.MIN_COMPOSITE_ODDS


def test_composite_below_minimum_is_blocked():
    race = make_race(bets=[Bet('ワイド', [7, 11]), Bet('ワイド', [7, 14])])
    verdict = review(race, bet_odds=[4.5, 5.0])

    assert verdict.blocked
    assert 'composite_below_minimum' in [f.code for f in verdict.blocks]


def test_confidence_c_must_not_carry_bets():
    race = make_race(confidence='C', bets=[Bet('単勝', [1])])
    verdict = review(race, bet_odds=[5.0])

    assert 'confidence_c_has_bets' in [f.code for f in verdict.blocks]


def test_missing_odds_downgrades_to_provisional():
    """実オッズが取れなければ「暫定」として警告する（第13章 実オッズ優先の原則）。"""
    race = make_race(bets=[Bet('馬連', [1, 2])])
    verdict = review(race, bet_odds=[None])

    codes = [f.code for f in verdict.findings]
    assert 'no_odds' in codes
    assert '暫定' in next(f for f in verdict.findings if f.code == 'no_odds').remedy


def test_clean_bet_set_passes():
    # 印は◎○の2頭のみ（◎抜きの組み合わせを作れないケース）。◎○▲△△のように
    # 印が3頭以上あるのに買い目が全て◎絡み、というケースは axis_dependency
    # で別途警告する（test_axis_only_bets_are_warned_as_axis_dependency）。
    race = make_race(
        marks=marks_of(items=[('◎', 7), ('○', 11)]),
        bets=[Bet('馬連', [7, 11]), Bet('馬連', [7, 2])],
        subjective_hit_rate=0.30,
    )
    verdict = review(race, bet_odds=[11.2, 13.1])

    assert not verdict.blocked
    assert verdict.warnings == []
    assert verdict.composite == pytest.approx(6.04, abs=0.01)
    assert verdict.expected_value == pytest.approx(1.81, abs=0.01)


def test_wide_hedge_suppresses_the_lone_partner_warning():
    """相手1頭でも、第13章が指示する◎絡みのワイド保険があれば警告しない。"""
    race = make_race(
        marks=marks_of(items=[('◎', 7), ('○', 11), ('△', 14)]),
        bets=[Bet('馬連', [7, 11]), Bet('ワイド', [7, 14])],
        subjective_hit_rate=0.35,
    )
    verdict = review(race, bet_odds=[11.2, 9.0])

    assert 'lone_partner' not in [f.code for f in verdict.warnings]


# ----------------------------------------------------------------------
# オッズAPIのキー変換
# ----------------------------------------------------------------------

@pytest.mark.parametrize('numbers,bet_type,expected', [
    ([1], '単勝', '01'),
    ([1, 3, 8], '3連複', '010308'),
    ([8, 3, 1], '3連複', '010308'),     # 昇順に揃える
    ([7, 11], '馬連', '0711'),
    ([11, 7], '馬連', '0711'),
    ([3, 1], '馬単', '0301'),           # 馬単は着順が意味を持つので並べ替えない
])
def test_key_of(numbers, bet_type, expected):
    assert odds_module.key_of(numbers, bet_type) == expected


def test_scratched_horse_is_not_treated_as_odds():
    table = {'01': ['2.9', '3.1', '1'], '02': ['-3.0', '0', '0']}
    assert odds_module.odds_for(table, [1], '単勝') == 2.9
    assert odds_module.odds_for(table, [2], '単勝') is None
    assert 2 not in odds_module.win_odds_table(table)


def test_collect_fetches_each_type_once():
    race = make_race(bets=[
        Bet('馬連', [7, 11]), Bet('馬連', [7, 2]), Bet('単勝', [7]),
    ])
    calls = []

    def fake_fetch(race_id, bet_type):
        calls.append(bet_type)
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {'0711': ['11.2', '11.5', '3'], '0207': ['13.1', '13.4', '5']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:30:00', 'odds': tables.get(bet_type, {})}

    bet_odds, win_table, meta = odds_module.collect(race, fetcher=fake_fetch)

    assert sorted(calls) == ['単勝', '馬連']     # 券種ごとに1回だけ
    assert bet_odds == [11.2, 13.1, 2.9]
    assert win_table[7] == (2.9, 1)
    assert meta['status'] == 'middle'


def test_collect_survives_a_failing_type():
    race = make_race(bets=[Bet('3連複', [1, 2, 3])])

    def flaky(race_id, bet_type):
        if bet_type == '3連複':
            raise odds_module.OddsError('3連複が取れません')
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:30:00', 'odds': {'01': ['2.9', '3.0', '1']}}

    bet_odds, win_table, meta = odds_module.collect(race, fetcher=flaky)

    assert bet_odds == [None]
    assert meta['errors']
    assert win_table[1] == (2.9, 1)


# ----------------------------------------------------------------------
# データ契約
# ----------------------------------------------------------------------

def test_parse_sheet_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path))

    sheet = BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            marks=marks_of(items=[('◎', 7), ('○', 11)]),
            bets=[Bet('馬連', [7, 11], stake=100)],
        )],
        generated_at='2026-08-02T07:31:00+09:00',
        source='cowork',
    )

    path = bets.save_sheet(sheet)
    loaded = bets.load_sheet(date(2026, 8, 2))

    assert loaded.source == 'cowork'
    assert loaded.races[0].horses_for('◎') == [7]
    assert str(loaded.races[0].bets[0]) == '馬連 7-11'
    assert '馬連' in open(path, encoding='utf-8').read()


def test_missing_sheet_returns_none(tmp_path, monkeypatch):
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path))
    assert bets.load_sheet(date(2026, 8, 2)) is None


@pytest.mark.parametrize('payload,expected', [
    ({'races': []}, 'date'),
    ({'date': '2026/08/02', 'races': []}, 'YYYY-MM-DD'),
    ({'date': '2026-08-02', 'races': [{'race_id': '123'}]}, 'race_id'),
    ({'date': '2026-08-02',
      'races': [{'race_id': '202601020811', 'confidence': 'Z'}]}, '勝負度'),
    ({'date': '2026-08-02',
      'races': [{'race_id': '202601020811',
                 'bets': [{'type': '3連単', 'horses': [1, 2, 3]}]}]}, '券種'),
    ({'date': '2026-08-02',
      'races': [{'race_id': '202601020811',
                 'marks': [{'mark': '×', 'umaban': 1}]}]}, '印'),
])
def test_contract_violations_are_rejected(payload, expected):
    with pytest.raises(bets.BetsError) as excinfo:
        parse_sheet(payload)
    assert expected in str(excinfo.value)


# ----------------------------------------------------------------------
# 通し実行
# ----------------------------------------------------------------------

def test_missing_morning_sheet_alerts_and_fails(tmp_path, monkeypatch, capsys):
    """朝の買い目が無い日は、警報を出して異常終了すること。"""
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path))

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-email', '--no-save'])

    assert exit_code == check.EXIT_NEEDS_ATTENTION
    output = capsys.readouterr().out
    assert '朝の買い目が届いていません' in output
    assert '2026-08-01' in output      # 何が起きたかの説明が入っている


def test_発走後の実行は評価済みの買い目をブロックせずそのまま報告する(tmp_path, monkeypatch, capsys):
    """実例：2026-08-14 摂津盃。19:34:46（発走19:55の20分前）に確定した買い目が
    あったのに、20:23（発走後）の実行が「発注を止めました／購入できません」と
    表示していた。実際には49分前に規律をクリアした買い目が届いていた。

    直前検算は1日に複数回走る。最後の1回がたまたま発走後にずれ込んでも、
    それより前の実行で確定した買い目（＝実際に購入できたはずの記録）を
    「ブロックされた」と読める表記にしない。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    # 発走前の実行が既に買い目・勝負度を確定させて保存した状態を再現する。
    bets.save_sheet(BetSheet(
        date=date(2026, 8, 14),
        races=[make_race(
            race_id='202608145011', name='第５８回 摂津盃３歳以上登録馬',
            venue='園田', race_no=11, start_time='19:55', org='nar',
            marks=marks_of(items=[('◎', 7), ('○', 8), ('▲', 3), ('△', 5), ('△', 12)]),
            confidence='B', bets=[Bet('馬連', [7, 8])],
            subjective_hit_rate=0.3,
        )],
    ))

    # 発走済みなのでオッズは取りに行かないが、_NarDay 自体は org: nar の
    # レースがあれば常に組み立てられる（開催情報の取得）。ネットワークに
    # 出ないよう差し替える。
    import nar as nar_module
    monkeypatch.setattr(nar_module, 'race_data',
                        lambda type_=nar_module.DAILY, day=None, opener=None:
                        {'racelist': []})

    exit_code = check.main(['--date', '2026-08-14', '--now', '2026-08-14T20:23',
                            '--no-email'])

    assert exit_code == check.EXIT_OK
    output = capsys.readouterr().out
    assert '発注を止めました' not in output
    assert '購入できません' not in output
    assert '勝負度B' in output
    assert '馬連 7-8' in output   # 確定していた買い目がそのまま報告に残る

    saved_sheet = bets.load_sheet(date(2026, 8, 14))
    assert saved_sheet.races[0].confidence == 'B'
    assert [str(b) for b in saved_sheet.races[0].bets] == ['馬連 7-8']


def test_end_to_end_declines_when_a_senior_mark_has_no_odds(tmp_path, monkeypatch, capsys):
    """買い目は直前検算(bet_builder)が実オッズから組み立てる（2026-08-14〜）。

    ○11の馬連・ワイドのオッズがどちらも（一時的に）取得できない場合を再現する。
    2026-08-14の設計変更で、bet_builderは相手全員ぶんのオッズが揃わない段を
    使わない。○を欠いたどの段も不成立になるので、▲2・△14だけで買い目を
    組んでしまう（＝2026-08-02クイーンSと同じ形の矛盾）ことは無く、
    このレースはそのまま見送り（勝負度C・買い目なし）になる。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            venue='札幌', race_no=11,
            marks=marks_of(items=[('◎', 7), ('○', 11), ('▲', 2), ('△', 14)]),
            bets=[],
            subjective_hit_rate=0.16,
        )],
        generated_at='2026-08-02T07:31:00+09:00',
    ))

    def fake_fetch(race_id, bet_type):
        tables = {
            # 0711（◎-○）のオッズが馬連・ワイドどちらにも無い。
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['8.8', '9.0', '3']},
            '馬連': {'0207': ['13.1', '13.4', '5'], '0714': ['10.7', '11.0', '4']},
            'ワイド': {'0207': ['16.0', '16.4', '5'], '0714': ['16.0', '16.4', '4']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-email'])

    assert exit_code == check.EXIT_OK
    output = capsys.readouterr().out
    assert '発注を止めました' not in output
    assert '勝負度C' in output
    # 買い目が無いのに「規律をクリアしています」は誤読を招く（2026-08-15
    # ユーザー指摘）。買い目が無いときは見送りだとそのまま書く。
    assert '規律をすべてクリアしています' not in output
    assert '見送り（買い目なし）' in output

    # 書き戻された買い目ファイルを見ても、買い目は空のまま（部分的に組まれていない）
    saved_sheet = bets.load_sheet(date(2026, 8, 2))
    assert saved_sheet.races[0].confidence == 'C'
    assert saved_sheet.races[0].bets == []


def test_race_noteはbet_builderの説明で積み重ならない(tmp_path, monkeypatch, capsys):
    """実例：2026-08-15、中京5R「3歳未勝利」で同じ「見送り」文言が3回連結された。

    1日に複数回走る検算のたびに race.note へ追記していたことが原因。
    race.note は朝タスクが書いた分析メモのまま変わらないこと、
    bet_builderの説明は verdict.bet_note（毎回上書き・非永続）に出ることを
    確認する。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    original_note = '2番メイショウプレマは芝からの初ダート転向で危険な人気馬候補。'
    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='3歳未勝利',
            marks=marks_of(items=[('◎', 3), ('○', 6)]),
            bets=[], subjective_hit_rate=0.15, note=original_note,
            win_probabilities={3: 0.38, 6: 0.24},
        )],
    ))

    def fake_fetch(race_id, bet_type):
        # オッズは引けるが低すぎて規律を満たせない＝bet_builderは毎回
        # 「見送り（勝負度C）」の説明文を返す（実例と同じ形の見送り）。
        tables = {
            '単勝': {'03': ['2.9', '3.0', '1'], '06': ['4.0', '4.2', '2'],
                   '09': ['8.0', '8.4', '3'], '11': ['15.0', '15.8', '4']},
            '馬連': {'0306': ['2.0', '2.1', '1']},
            'ワイド': {'0306': ['1.5', '1.6', '1']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '10:00:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    for _ in range(2):
        exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T10:00',
                                '--no-email'])
        assert exit_code == check.EXIT_OK
    capsys.readouterr()   # 直前2回ぶんの出力は捨てる

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T10:00',
                            '--no-email'])
    assert exit_code == check.EXIT_OK

    saved_sheet = bets.load_sheet(date(2026, 8, 2))
    assert saved_sheet.races[0].note == original_note   # 積み重なっていない

    output = capsys.readouterr().out   # 3回目（最新）の出力だけを見る
    assert output.count('見送り（勝負度C）') == 1   # 説明文自体も重複しない
    assert '買い目メモ: 第13章の基準' in output


def test_end_to_end_passes_a_clean_sheet(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    # 印は◎○の2頭のみ。現状の bet_builder は◎を含まない組み合わせを
    # 一切作らないため、印が3頭以上だと axis_dependency が必ず立ってしまう
    # （下記 test_end_to_end_axis_dependency_is_visible_but_not_blocking で
    # 別途確認する）。ここでは規律オールクリアの経路だけを見たいので印を
    # 2頭に絞り、馬連の表を空にしてワイド1点（lone_partnerの対象外）が
    # 選ばれるようにする。
    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            marks=marks_of(items=[('◎', 7), ('○', 11)]),
            bets=[],
            subjective_hit_rate=0.35,
            win_probabilities={7: 0.40, 11: 0.25},
        )],
    ))

    def fake_fetch(race_id, bet_type):
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {},
            'ワイド': {'0711': ['3.3', '3.4', '1']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-email', '--no-save'])

    assert exit_code == check.EXIT_OK
    assert '規律をクリア' in capsys.readouterr().out


def test_end_to_end_axis_dependency_is_visible_but_not_blocking(tmp_path, monkeypatch, capsys):
    """印が◎○△の3頭でも、保険（○軸のワイド）の実オッズが引けなければ
    bet_builder は◎を含まない組み合わせを作れず axis_dependency が立つ
    （2026-09-02、可視化のみで採否は変えない前提の確認。2026-09-08〜は
    保険が成立すればこのWARNは立たなくなる——下記
    test_end_to_end_axis_dependency_is_resolved_when_hedge_succeeds参照）。
    EXIT_OKのまま、警告として出るだけ。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            marks=marks_of(items=[('◎', 7), ('○', 11), ('△', 14)]),
            bets=[],
            subjective_hit_rate=0.35,
        )],
    ))

    def fake_fetch(race_id, bet_type):
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {'0711': ['11.2', '11.5', '3'], '0714': ['9.5', '9.8', '4']},
            'ワイド': {},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-email', '--no-save'])

    assert exit_code == check.EXIT_OK
    out = capsys.readouterr().out
    assert '規律をクリア' not in out
    assert '買い目が全て◎絡み' in out


def test_end_to_end_axis_dependency_is_resolved_when_hedge_succeeds(tmp_path, monkeypatch, capsys):
    """印が◎○△の3頭で、○軸のワイドの実オッズが引けて規律も満たせるなら、
    bet_builderが保険として追加し axis_dependency は立たなくなる（2026-09-08）。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            marks=marks_of(items=[('◎', 7), ('○', 11), ('△', 14)]),
            bets=[],
        )],
    ))

    def fake_fetch(race_id, bet_type):
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {'0711': ['11.2', '11.5', '3'], '0714': ['9.5', '9.8', '4']},
            # ○11-△14のワイドが引けるようにする（◎軸が飛んだ場合の保険）。
            'ワイド': {'1114': ['8.0', '8.2', '1']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-email', '--no-save'])

    assert exit_code == check.EXIT_OK
    out = capsys.readouterr().out
    assert '買い目が全て◎絡み' not in out
    assert '規律をすべてクリア' in out
    assert 'ワイド 11-14' in out
    assert '保険' in out


def test_clean_check_sends_a_short_one_line_email(tmp_path, monkeypatch):
    """規律クリアの回もメールは送るが、フルレポートではなく1行サマリにすること。

    完全に無音にすると「規律クリア」と「まだ実行されていない／遅延中」の
    区別が受信側でつかない（2026-08-13、定時実行の遅延と重なって誤認させた）。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    sent = []
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send',
                        lambda self, subject, body: sent.append(subject) or True)

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            marks=marks_of(items=[('◎', 7), ('○', 11), ('△', 14)]),
            bets=[Bet('馬連', [7, 11]), Bet('ワイド', [7, 14])],
            subjective_hit_rate=0.35,
        )],
    ))

    def fake_fetch(race_id, bet_type):
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {'0711': ['11.2', '11.5', '3']},
            'ワイド': {'0714': ['9.0', '9.4', '4']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30', '--no-save'])

    assert exit_code == check.EXIT_OK
    assert sent == ['直前検算 問題なし（14:30）']


# ----------------------------------------------------------------------
# 買い目の変化を知らせる（2026-09-16のユーザー指摘）
# ----------------------------------------------------------------------

def test_買い目の変化を検出する():
    class FakeRace:
        def __init__(self, race_id, name, bets_list):
            self.race_id = race_id
            self.name = name
            self.bets = bets_list

    class FakeVerdict:
        def __init__(self, race):
            self.race = race
            self.meta = {}

    previous = {'races': [
        {'race_id': '111', 'bet_odds': [{'bet': '馬連 1-2', 'odds': 5.0}]},
        {'race_id': '222', 'bet_odds': [{'bet': 'ワイド 3-4', 'odds': 8.0}]},
    ]}
    verdicts = [
        FakeVerdict(FakeRace('111', 'レースA', [Bet('馬連', [1, 3])])),   # 変わった
        FakeVerdict(FakeRace('222', 'レースB', [Bet('ワイド', [3, 4])])),  # 変わっていない
        FakeVerdict(FakeRace('333', 'レースC', [Bet('単勝', [9])])),       # 前回の記録が無い＝対象外
    ]

    changed = check._detect_bet_changes(verdicts, previous)

    assert len(changed) == 1
    name, old, new = changed[0]
    assert name == 'レースA'
    assert old == ['馬連 1-2']
    assert new == ['馬連 1-3']


def test_前回の記録が無ければ変化なし扱い():
    assert check._detect_bet_changes([object()], None) == []
    assert check._detect_bet_changes([object()], {}) == []


def test_見送りへの変化も検出する():
    class FakeRace:
        race_id = '111'
        name = 'レースD'
        bets = []

    class FakeVerdict:
        race = FakeRace()
        meta = {}

    previous = {'races': [{'race_id': '111',
                           'bet_odds': [{'bet': '馬連 1-2', 'odds': 5.0}]}]}
    changed = check._detect_bet_changes([FakeVerdict()], previous)

    assert changed == [('レースD', ['馬連 1-2'], [])]


def test_発走済みレースは比較対象から除く():
    """review_sheetは発走済みレースをbet_odds=[]で記録し、race.betsは
    前回のまま組み直さない。ここを比較すると、race.betsが空でない限り
    「前回の記録=空」対「今回のrace.bets=中身あり」で恒久的にold!=newと
    なり、発走から何時間経っても「買い目が変わった」と誤検出し続けて
    しまう（2026-09-20、全レース発走済みのはずの回にメールが届き続けた
    件で発覚。全レースが発走済みなのに`changed`が非空になり、
    `_all_races_already_started`による沈黙が effectively 無効化されていた）。
    """
    class FakeRace:
        race_id = '111'
        name = 'レースE'
        bets = [Bet('3連複', [4, 5, 7])]  # 発走済みになる前に確定した買い目

    class FakeVerdict:
        race = FakeRace()
        meta = {'skipped': '発走済みのため取得せず'}

    # 発走済みの回はbet_odds=[]で記録される（review_sheetの仕様どおり）。
    previous = {'races': [{'race_id': '111', 'bet_odds': []}]}
    changed = check._detect_bet_changes([FakeVerdict()], previous)

    assert changed == []


def test_買い目が変わった回はquietでも通常メールで知らせる(tmp_path, monkeypatch):
    """--quiet-if-cleanが付いていても、買い目が変わったのは繰り返しではなく
    新しい情報なので黙らせない（2026-09-16、「今日買い目が変わったのに
    メールは問題なしとしか言わなかった」という指摘への対応）。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    sent = []
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send',
                        lambda self, subject, body: sent.append((subject, body)) or True)

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            marks=marks_of(items=[('◎', 7), ('○', 11), ('△', 14)]),
            bets=[Bet('馬連', [7, 11]), Bet('ワイド', [7, 14])],
            subjective_hit_rate=0.35,
        )],
    ))

    def fake_fetch(race_id, bet_type):
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {'0711': ['11.2', '11.5', '3']},
            'ワイド': {'0714': ['9.0', '9.4', '4']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})
    # 前回の検算では別の買い目だったことにする（実際にどの候補が選ばれるかに
    # 依存せず「変わった」を確実に起こすため、あり得ない組み合わせにしておく）。
    monkeypatch.setattr(
        bets, 'load_last_check',
        lambda day: {'races': [{'race_id': '202601020811',
                                'bet_odds': [{'bet': '馬連 1-2', 'odds': 5.0}]}]})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-save', '--quiet-if-clean'])

    assert exit_code == check.EXIT_OK
    assert len(sent) == 1
    subject, body = sent[0]
    assert subject == '直前検算 買い目変更あり（14:30）'
    assert '◆ 買い目が変わったレース: 1件' in body
    assert '馬連 1-2' in body   # 旧


def test_買い目が変わらなければquietのまま(tmp_path, monkeypatch):
    """前回と同じ買い目なら、quiet-if-cleanは従来どおり黙る。"""
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    sent = []
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send',
                        lambda self, subject, body: sent.append(subject) or True)

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            marks=marks_of(items=[('◎', 7), ('○', 11), ('△', 14)]),
            bets=[Bet('馬連', [7, 11]), Bet('ワイド', [7, 14])],
            subjective_hit_rate=0.35,
        )],
    ))

    def fake_fetch(race_id, bet_type):
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {'0711': ['11.2', '11.5', '3']},
            'ワイド': {'0714': ['9.0', '9.4', '4']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})
    monkeypatch.setattr(bets, 'load_last_check', lambda day: None)

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-save', '--quiet-if-clean'])

    assert exit_code == check.EXIT_OK
    assert sent == []


def test_検算記録にwin_oddsとpriced_oddsが残る(tmp_path, monkeypatch):
    """2026-09-15：data/checks/ には**買った券**のオッズ（bet_odds）しか
    残っておらず、後から「あの時なぜ別の候補が落ちたか」を再現できなかった
    （バックテスト data/review/pair_coverage_2026-09-15.md が「期待値側で
    落ちたかは要確認」で止まった原因）。

    Harville に通す市場勝率（単勝全頭）と、bet_builder が値付けした
    （採用の有無に関わらない）全券種のオッズを、検算記録に残すことを確かめる。
    基準やロジックは変えていないので、既存の他のテストの結果は変わらない。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            race_id='202601020811',
            name='クイーンステークス',
            marks=marks_of(items=[('◎', 7), ('○', 11), ('△', 14)]),
            bets=[],
        )],
    ))

    def fake_fetch(race_id, bet_type):
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {'0711': ['11.2', '11.5', '3'], '0714': ['9.5', '9.8', '4']},
            'ワイド': {'0711': ['3.3', '3.4', '1'], '0714': ['3.5', '3.6', '2'],
                     '1114': ['8.0', '8.2', '3']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-email'])
    assert exit_code == check.EXIT_OK

    saved = json.loads((tmp_path / 'checks' / '2026-08-02.json').read_text(encoding='utf-8'))
    race_record = saved[-1]['races'][0]

    # (1) Harville に通す市場勝率＝出走全頭の単勝オッズ・人気
    assert race_record['win_odds'] == {'7': 2.9, '11': 5.0, '14': 9.0, '2': 20.0}
    assert race_record['win_ninki'] == {'7': 1, '11': 2, '14': 3, '2': 4}

    # (2) 候補に挙がって採用されたか否かに関わらないワイドのオッズ
    assert race_record['priced_odds']['ワイド']['7-11'] == 3.3
    assert race_record['priced_odds']['ワイド']['7-14'] == 3.5


def test_発走済みの検算記録はwin_oddsとpriced_oddsが空(tmp_path, monkeypatch, capsys):
    """発走後は実オッズを取りに行かない（CLAUDE.md「オッズの情報源」）ので、
    win_table も bet_builder への lookup も発生しない。記録される
    win_odds・priced_odds が空のままであることを確かめる
    （2026-08-14摂津盃の実例と同じ形。試験対象は追加した2キーのみ）。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 14),
        races=[make_race(
            race_id='202608145011', name='第５８回 摂津盃３歳以上登録馬',
            venue='園田', race_no=11, start_time='19:55', org='nar',
            marks=marks_of(items=[('◎', 7), ('○', 8), ('▲', 3), ('△', 5), ('△', 12)]),
            confidence='B', bets=[Bet('馬連', [7, 8])],
            subjective_hit_rate=0.3,
        )],
    ))

    import nar as nar_module
    monkeypatch.setattr(nar_module, 'race_data',
                        lambda type_=nar_module.DAILY, day=None, opener=None:
                        {'racelist': []})

    exit_code = check.main(['--date', '2026-08-14', '--now', '2026-08-14T20:23',
                            '--no-email'])
    assert exit_code == check.EXIT_OK

    saved = json.loads((tmp_path / 'checks' / '2026-08-14.json').read_text(encoding='utf-8'))
    race_record = saved[-1]['races'][0]
    assert race_record['win_odds'] == {}
    assert race_record['win_ninki'] == {}
    assert race_record['priced_odds'] == {}


def test_quiet_if_clean_suppresses_only_the_clean_email(tmp_path, monkeypatch, capsys):
    """`--quiet-if-clean`は「問題なし」のときだけメールを黙らせること。

    data/bets/へのpushで即座に検算を走らせるトリガー（2026-09-05）は1日に
    何度も、深夜まで連続して起きうる。定時実行と違い、そのたびに「問題なし」
    メールを送ると同じ内容が積み重なるだけになる（2026-09-09、同日中に
    「戸塚記念」の問題なしメールが5通届いた実例で発覚）。push起因の実行にだけ
    このフラグを付けて黙らせる。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    sent = []
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send',
                        lambda self, subject, body: sent.append(subject) or True)

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            marks=marks_of(items=[('◎', 7), ('○', 11), ('△', 14)]),
            bets=[Bet('馬連', [7, 11]), Bet('ワイド', [7, 14])],
            subjective_hit_rate=0.35,
        )],
    ))

    def fake_fetch(race_id, bet_type):
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {'0711': ['11.2', '11.5', '3']},
            'ワイド': {'0714': ['9.0', '9.4', '4']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-save', '--quiet-if-clean'])

    assert exit_code == check.EXIT_OK
    assert sent == []   # メールは送らないが、
    assert '問題なし' in capsys.readouterr().out   # 実行ログには残す


def test_quiet_if_clean_still_sends_the_blocked_email(tmp_path, monkeypatch):
    """`--quiet-if-clean`があっても、発注を止めた回は必ずメールすること。

    黙らせてよいのは「問題なし」の繰り返しだけで、要確認の事象を
    push起因という理由だけで握りつぶしてはいけない。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    sent = []
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send',
                        lambda self, subject, body: sent.append(subject) or True)

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            venue='札幌', race_no=11,
            start_time='14:00',   # 検算時刻(14:30)より前＝発走済み
            marks=marks_of(items=[('◎', 7), ('○', 11), ('▲', 2), ('△', 14)]),
            bets=[], confidence=None,   # 一度も評価されないまま発走した想定
            subjective_hit_rate=0.16,
        )],
    ))

    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-save', '--quiet-if-clean'])

    assert exit_code == check.EXIT_NEEDS_ATTENTION
    assert sent == ['【要確認】直前検算で発注を止めた買い目があります']


def test_quiet_when_every_race_has_already_started(tmp_path, monkeypatch, capsys):
    """対象日の全レースが発走済みなら、`--quiet-if-clean`が無くても黙ること。

    定時実行（schedule）はGitHub Actions側の都合で数時間単位に遅れることが
    ある（このファイルの元になったcheck.ymlのコメント参照）。2026-09-09、
    本来14:07/16:07/18:37/19:37 JSTに散らばるはずの4回の定時実行が軒並み
    大幅に遅れ、21:17〜23:47 JSTに固まって「問題なし」が4通届いた。その
    時点で対象レースは全て発走済みで、今日はもう何もできることが無かった。
    こういう「もう手遅れ」な回にまで問題なしメールを送る必要は無い。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    sent = []
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send',
                        lambda self, subject, body: sent.append(subject) or True)

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            venue='札幌', race_no=11,
            start_time='14:00',   # 検算時刻(23:47)よりずっと前＝発走済み
            marks=marks_of(items=[('◎', 7), ('○', 11), ('▲', 2), ('△', 14)]),
            confidence='B', bets=[Bet('馬連', [7, 11])],   # 発走前に確定済み
            subjective_hit_rate=0.35,
        )],
    ))

    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    # --quiet-if-clean は付けない（scheduleを想定）。
    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T23:47',
                            '--no-save'])

    assert exit_code == check.EXIT_OK
    assert sent == []   # メールは送らないが、
    assert '問題なし' in capsys.readouterr().out   # 実行ログには残す


def test_still_sends_the_clean_email_when_a_race_is_still_upcoming(tmp_path, monkeypatch):
    """1鞍でもまだ発走前なら、これまでどおり「問題なし」メールを送ること。

    黙らせてよいのは「今日はもう何もできない」回だけ。まだ確認する意味が
    ある回まで巻き込んで黙らせると、2026-08-13の教訓（遅延と規律クリアの
    区別が付かなくなる）が再発する。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    sent = []
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send',
                        lambda self, subject, body: sent.append(subject) or True)

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[
            make_race(
                race_id='202601020801', name='発走済みレース',
                venue='札幌', race_no=1,
                start_time='14:00',   # 検算時刻(14:30)より前＝発走済み
                marks=marks_of(items=[('◎', 7), ('○', 11), ('▲', 2), ('△', 14)]),
                confidence='B', bets=[Bet('馬連', [7, 11])],
                subjective_hit_rate=0.35,
            ),
            make_race(
                race_id='202601020811', name='クイーンステークス',
                venue='札幌', race_no=11,
                start_time='15:25',   # 検算時刻(14:30)より後＝まだこれから
                marks=marks_of(items=[('◎', 7), ('○', 11), ('△', 14)]),
                bets=[Bet('馬連', [7, 11]), Bet('ワイド', [7, 14])],
                subjective_hit_rate=0.35,
            ),
        ],
    ))

    def fake_fetch(race_id, bet_type):
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {'0711': ['11.2', '11.5', '3']},
            'ワイド': {'0714': ['9.0', '9.4', '4']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-save'])

    assert exit_code == check.EXIT_OK
    assert sent == ['直前検算 問題なし（14:30）']


def test_blocked_check_still_sends_an_email(tmp_path, monkeypatch):
    """発注を止めた回は、これまでどおり必ずメールすること。

    2026-08-14の設計変更（bet_builderが相手全員分のオッズを要求する）で、
    check.py の通常経路が到達しうるBLOCKは実質的に「発走済み」だけになった
    （合成オッズ・期待値・印の矛盾は、bet_builderの出力に対しては構造的に
    違反しなくなったため）。2026-08-01に配信が発走後まで遅れ◎2鞍を
    購入できなかった事象の再発検知として、このBLOCKこそ最初に守るべきもの。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))

    sent = []
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send',
                        lambda self, subject, body: sent.append(subject) or True)

    bets.save_sheet(BetSheet(
        date=date(2026, 8, 2),
        races=[make_race(
            name='クイーンステークス',
            venue='札幌', race_no=11,
            start_time='14:00',   # 検算時刻(14:30)より前＝発走済み
            marks=marks_of(items=[('◎', 7), ('○', 11), ('▲', 2), ('△', 14)]),
            bets=[], confidence=None,   # 一度も評価されないまま発走した想定
            subjective_hit_rate=0.16,
        )],
    ))

    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30', '--no-save'])

    assert exit_code == check.EXIT_NEEDS_ATTENTION
    assert sent == ['【要確認】直前検算で発注を止めた買い目があります']


def test_deliver_logs_failure(caplog, monkeypatch):
    """メール送信の成否が必ずログに残ること。

    実行ログに出ないと、SMTPが落ちても気づけない。
    """
    class Broken:
        def is_configured(self): return True
        def send(self, subject, body): return False

    with caplog.at_level('ERROR'):
        assert check.deliver(Broken(), '件名', '本文') is False
    assert 'メール送信に失敗' in caplog.text


def test_deliver_reports_missing_credentials(caplog):
    class Unconfigured:
        def is_configured(self): return False
        def send(self, subject, body): return True

    with caplog.at_level('ERROR'):
        assert check.deliver(Unconfigured(), '件名', '本文') is False
    assert 'GitHub Secrets' in caplog.text


# ----------------------------------------------------------------------
# 終了コードの意味
# ----------------------------------------------------------------------

def test_missing_sheet_is_not_a_failure_when_the_alert_was_delivered(tmp_path, monkeypatch):
    """買い目が無い日を「ジョブの失敗」にしないこと。

    毎回赤くなると赤に慣れてしまい、本当の障害が同じ色に埋もれる。
    検知して知らせられたなら、このジョブは役目を果たしている。
    """
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path))
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send', lambda self, subject, body: True)

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-save'])

    assert exit_code == check.EXIT_NEEDS_ATTENTION


def test_missing_sheet_is_a_failure_when_the_alert_could_not_be_sent(tmp_path, monkeypatch):
    """知らせられなかったときだけ赤くすること。"""
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path))
    monkeypatch.setattr(check.Mailer, 'is_configured', lambda self: True)
    monkeypatch.setattr(check.Mailer, 'send', lambda self, subject, body: False)

    exit_code = check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                            '--no-save'])

    assert exit_code == check.EXIT_ERROR


# ----------------------------------------------------------------------
# 手動作成ツール（Claudeが動かないときの代替経路）
# ----------------------------------------------------------------------

def test_make_bets_output_is_valid_for_the_checker(tmp_path, monkeypatch):
    """make_bets.py が作ったJSONを check.py がそのまま読めること。

    アプリが固まった日でも、この経路だけで検算まで繋がる必要がある。
    """
    import make_bets

    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path))

    sheet = BetSheet(
        date=date(2026, 8, 8),
        races=[RaceBets(
            race_id='202601020811', name='クイーンステークス', start_time='15:25',
            marks=[{'mark': '◎', 'umaban': 7}, {'mark': '○', 'umaban': 11}],
            bets=[Bet('馬連', [7, 11], 100)],
            confidence='B', subjective_hit_rate=0.35,
            venue='札幌', race_no=11,
        )],
        generated_at=bets.now_jst().isoformat(),
        source='manual',
    )
    bets.save_sheet(sheet)

    loaded = bets.load_sheet(date(2026, 8, 8))
    assert loaded.source == 'manual'          # 朝タスク作成分と区別できる
    assert loaded.races[0].subjective_hit_rate == 0.35
    assert make_bets.VENUES['01'] == '札幌'


@pytest.mark.parametrize('line,expected_type,expected_horses', [
    ('馬連 7-11 100', '馬連', [7, 11]),
    ('3連複 1-3-8', '3連複', [1, 3, 8]),
    ('３連複 1-3-8', '3連複', [1, 3, 8]),   # 全角の3も受ける
    ('単勝 16 200', '単勝', [16]),
])
def test_make_bets_parses_bet_lines(line, expected_type, expected_horses, monkeypatch):
    import make_bets

    supplied = iter([line, ''])
    monkeypatch.setattr('builtins.input', lambda _: next(supplied))

    entries = make_bets.ask_bets()
    assert entries[0].type == expected_type
    assert entries[0].horses == expected_horses


def test_make_bets_parses_marks(monkeypatch):
    import make_bets

    monkeypatch.setattr('builtins.input', lambda _: '◎7 ○11 ▲2 △3 △14')
    marks = make_bets.ask_marks()

    assert [m['mark'] for m in marks] == ['◎', '○', '▲', '△', '△']
    assert [m['umaban'] for m in marks] == [7, 11, 2, 3, 14]


@pytest.mark.parametrize('raw,expected', [
    ('0.16', 0.16),
    ('16%', 0.16),
    ('35', 0.35),      # 1より大きければ百分率とみなす
])
def test_make_bets_accepts_hit_rate_in_either_form(raw, expected, monkeypatch):
    import make_bets

    monkeypatch.setattr('builtins.input', lambda _: raw)
    assert make_bets.ask_rate() == pytest.approx(expected)


# ----------------------------------------------------------------------
# まとめて貼り付ける経路
# ----------------------------------------------------------------------

PASTED = """202601020811 クイーンステークス 15:25 B 35%
◎7 ○11 ▲2 △3 △14
馬連 7-11 100
ワイド 7-14 100

202604020207 アイビスサマーダッシュ 15:45 A 29%
◎16 ○6
単勝 16 200
"""


def test_parse_text_reads_multiple_races():
    import make_bets

    races = make_bets.parse_text(PASTED)

    assert len(races) == 2
    first, second = races
    assert first.name == 'クイーンステークス'
    assert first.venue == '札幌' and first.race_no == 11
    assert first.start_time == '15:25'
    assert first.confidence == 'B'
    assert first.subjective_hit_rate == 0.35
    assert first.horses_for('◎') == [7]
    assert [str(b) for b in first.bets] == ['馬連 7-11', 'ワイド 7-14']
    assert second.bets[0].stake == 200


@pytest.mark.parametrize('header', [
    '202601020811 クイーンステークス 15:25 B 35%',
    '15:25 202601020811 B 35% クイーンステークス',   # 並び順は自由
    'クイーンステークス 35% B 202601020811 15:25',
    '202601020811 クイーンステークス 15:25 B 0.35',  # 小数でも可
])
def test_header_fields_are_recognised_in_any_order(header):
    import make_bets

    parsed = make_bets.parse_header(header)

    assert parsed['race_id'] == '202601020811'
    assert parsed['start_time'] == '15:25'
    assert parsed['confidence'] == 'B'
    assert parsed['subjective_hit_rate'] == pytest.approx(0.35)
    assert parsed['name'] == 'クイーンステークス'


def test_header_defaults_to_confidence_b():
    import make_bets
    parsed = make_bets.parse_header('202601020811 テスト 15:25 20%')
    assert parsed['confidence'] == 'B'


def test_stake_defaults_to_100():
    import make_bets
    assert make_bets.parse_bet_line('馬連 7-11').stake == 100
    assert make_bets.parse_bet_line('馬連 7-11 300円').stake == 300


@pytest.mark.parametrize('text,expected', [
    ('クイーンステークス 15:25 B 35%', 'race_id'),          # race_id が無い
    ('202601020811 クイーンステークス B 35%', '発走時刻'),   # 発走時刻が無い
])
def test_bad_header_is_rejected_with_a_reason(text, expected):
    import make_bets
    with pytest.raises(BetsError) as excinfo:
        make_bets.parse_header(text)
    assert expected in str(excinfo.value)


def test_unreadable_line_reports_which_race(monkeypatch):
    import make_bets
    bad = '202601020811 テスト 15:25 B 20%\n◎7\nよくわからない行\n'
    with pytest.raises(BetsError) as excinfo:
        make_bets.parse_text(bad)
    assert '1件目のレース' in str(excinfo.value)
    assert 'よくわからない行' in str(excinfo.value)


def test_pasted_sheet_survives_a_round_trip(tmp_path, monkeypatch):
    """貼り付けたものが check.py の読める JSON になること。"""
    import make_bets

    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path))
    races = make_bets.parse_text(PASTED)
    bets.save_sheet(BetSheet(date=date(2026, 8, 8), races=races, source='manual'))

    loaded = bets.load_sheet(date(2026, 8, 8))
    assert [r.name for r in loaded.races] == ['クイーンステークス', 'アイビスサマーダッシュ']
    assert loaded.races[1].subjective_hit_rate == 0.29


# ----------------------------------------------------------------------
# 馬場状態（朝の予想ログが「直前タスクで要確認」と名指しする項目）
# ----------------------------------------------------------------------

RACE_DATA_HEAVY = """
<div class="RaceData01">
  <span>15:25発走</span> / <span>ダ右1700m</span> / 天候:雨 / 馬場:重
</div>
"""

RACE_DATA_MORNING = """
<div class="RaceData01">
  <span>15:25発走</span> / <span>ダ右1700m</span>
</div>
"""


def test_conditions_are_parsed_on_race_day():
    parsed = conditions_module.parse(RACE_DATA_HEAVY)
    assert parsed['going'] == '重'
    assert parsed['weather'] == '雨'
    assert parsed['surface'] == 'ダート'
    assert parsed['distance'] == 1700


def test_conditions_are_empty_before_they_are_published():
    """朝は馬場状態が出ていないので None のままになること。"""
    parsed = conditions_module.parse(RACE_DATA_MORNING)
    assert parsed['going'] is None
    assert parsed['distance'] == 1700     # コースは朝でも分かる


@pytest.mark.parametrize('going,heavy', [
    ('良', False), ('稍重', True), ('重', True), ('不良', True),
])
def test_is_heavy(going, heavy):
    assert conditions_module.is_heavy({'going': going}) is heavy


def test_heavy_going_is_warned_but_not_judged():
    """馬場が渋っていたら知らせる。ただしどの馬を上げ下げするかは判断しない。"""
    race = make_race(name='エルムステークス', bets=[Bet('馬連', [2, 11])],
                     marks=marks_of(items=[('◎', 2), ('○', 11)]))
    verdict = discipline.review_race(
        race, [35.2], {}, {}, datetime(2026, 8, 8, 14, 10, tzinfo=JST),
        date(2026, 8, 8),
        {'going': '重', 'weather': '雨', 'surface': 'ダート', 'distance': 1700})

    finding = next(f for f in verdict.warnings if f.code == 'heavy_going')
    assert '馬場が「重」です' in finding.message
    assert '第5章' in finding.remedy and '第10章' in finding.remedy
    # 知らせるだけで発注は止めない（判断は人がする）
    assert not verdict.blocked


def test_good_going_is_reported_without_a_warning():
    race = make_race(bets=[Bet('馬連', [2, 11])])
    verdict = discipline.review_race(
        race, [35.2], {}, {}, datetime(2026, 8, 8, 14, 10, tzinfo=JST),
        date(2026, 8, 8), {'going': '良', 'surface': 'ダート', 'distance': 1700})

    assert 'heavy_going' not in [f.code for f in verdict.warnings]
    assert verdict.conditions['going'] == '良'


def test_check_continues_when_conditions_cannot_be_fetched(tmp_path, monkeypatch):
    """馬場が取れなくても検算は続くこと。"""
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))
    bets.save_sheet(BetSheet(
        date=date(2026, 8, 8),
        races=[make_race(bets=[Bet('馬連', [2, 11])], subjective_hit_rate=0.30)],
    ))

    def broken(race_id, **kwargs):
        raise conditions_module.ConditionsError('取得できません')

    monkeypatch.setattr(conditions_module, 'fetch', broken)
    monkeypatch.setattr(odds_module, 'fetch', lambda rid, bt: {
        'status': 'middle', 'reason': None, 'official_datetime': '14:10:00',
        'odds': {'0211': ['35.2', '36.0', '9'], '02': ['16.4', '17.0', '7']}})

    assert check.main(['--date', '2026-08-08', '--now', '2026-08-08T14:10',
                       '--no-email', '--no-save']) == check.EXIT_OK


# ----------------------------------------------------------------------
# 各馬の馬場状態別の実績（第12章の分析シート項目）
# ----------------------------------------------------------------------

HORSE_RESULTS = """
<table class="db_h_race_results">
  <tr><th>日付</th><th>開催</th><th>レース名</th><th>距離</th><th>馬場</th><th>着順</th></tr>
  <tr><td>2026/07/12</td><td>函館</td><td>マリンS</td><td>ダ1700</td><td>良</td><td>2</td></tr>
  <tr><td>2026/06/14</td><td>函館</td><td>大沼S</td><td>ダ1700</td><td>稍重</td><td>2</td></tr>
  <tr><td>2026/05/03</td><td>東京</td><td>オープン</td><td>ダ1600</td><td>良</td><td>6</td></tr>
  <tr><td>2026/03/01</td><td>中山</td><td>オープン</td><td>ダ1800</td><td>重</td><td>1</td></tr>
  <tr><td>2026/01/20</td><td>中京</td><td>オープン</td><td>ダ1800</td><td>良</td><td>7</td></tr>
  <tr><td>2025/12/01</td><td>阪神</td><td>オープン</td><td>ダ1800</td><td>良</td><td>中止</td></tr>
</table>
"""

SHUTUBA_ROWS = """
<table class="Shutuba_Table">
  <tr class="HorseList">
    <td class="Waku1">1</td>
    <td class="Umaban Umaban1">2</td>
    <td class="HorseInfo"><a href="https://db.netkeiba.com/horse/2021104321/">レヴォントゥレット</a></td>
    <td class="Weight">486<small>(+4)</small></td>
  </tr>
  <tr class="HorseList">
    <td class="Waku6">6</td>
    <td class="Umaban Umaban11">11</td>
    <td class="HorseInfo"><a href="https://db.netkeiba.com/horse/2020103111/">ペリエール</a></td>
    <td class="Weight">512<small>(-2)</small></td>
  </tr>
</table>
"""


def test_going_record_is_tallied_per_track_condition():
    import form
    record = form.parse_going_record(HORSE_RESULTS)

    assert record['良'] == [0, 1, 0, 2]      # 2着1回・6着・7着。中止は数えない
    assert record['稍重'] == [0, 1, 0, 0]
    assert record['重'] == [1, 0, 0, 0]
    assert '不良' not in record              # 出走が無い馬場は入らない


def test_entries_map_umaban_to_horse_id_and_weight():
    import form
    entries = form.parse_entries(SHUTUBA_ROWS)

    assert entries[2]['horse_id'] == '2021104321'
    assert entries[2]['name'] == 'レヴォントゥレット'
    assert entries[2]['weight'] == 486
    assert entries[2]['weight_diff'] == 4
    assert entries[11]['weight_diff'] == -2


def test_summarise_puts_todays_going_first():
    import form
    record = form.parse_going_record(HORSE_RESULTS)

    assert form.summarise(record, '重').startswith('重[1-0-0-0]')
    assert form.summarise(record, '不良').startswith('不良は出走なし')


@pytest.mark.parametrize('going,expected', [
    ('重', True), ('稍重', True), ('不良', False),
])
def test_has_experience(going, expected):
    import form
    record = form.parse_going_record(HORSE_RESULTS)
    assert form.has_experience(record, going) is expected


def test_missing_going_experience_is_warned_for_senior_marks():
    """馬場が渋ったとき、◎○にその馬場の実績が無ければ知らせる。"""
    import form
    record = form.parse_going_record(HORSE_RESULTS)
    race = make_race(name='エルムステークス',
                     marks=marks_of(items=[('◎', 2), ('○', 11)]),
                     bets=[Bet('馬連', [2, 11])])

    verdict = discipline.review_race(
        race, [35.2], {}, {}, datetime(2026, 8, 8, 14, 10, tzinfo=JST),
        date(2026, 8, 8), {'going': '不良', 'surface': 'ダート'},
        {2: {'name': 'レヴォントゥレット', 'record': record},
         11: {'name': 'ペリエール', 'record': record}})

    warned = [f for f in verdict.warnings if f.code == 'no_going_experience']
    assert len(warned) == 2
    assert '「不良」での出走がありません' in warned[0].message
    assert '第6章' in warned[0].remedy
    # 知らせるだけで発注は止めない
    assert not verdict.blocked


def test_no_warning_when_the_horse_has_run_on_that_going():
    import form
    record = form.parse_going_record(HORSE_RESULTS)
    race = make_race(marks=marks_of(items=[('◎', 2)]), bets=[Bet('馬連', [2, 11])])

    verdict = discipline.review_race(
        race, [35.2], {}, {}, datetime(2026, 8, 8, 14, 10, tzinfo=JST),
        date(2026, 8, 8), {'going': '重'},
        {2: {'name': 'レヴォントゥレット', 'record': record}})

    assert 'no_going_experience' not in [f.code for f in verdict.warnings]


def test_form_is_not_fetched_on_good_going(tmp_path, monkeypatch):
    """良馬場なら各馬の戦績は引かない（不要なアクセスをしない）。"""
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / 'checks'))
    bets.save_sheet(BetSheet(
        date=date(2026, 8, 8),
        races=[make_race(marks=marks_of(items=[('◎', 2)]),
                         bets=[Bet('馬連', [2, 11])], subjective_hit_rate=0.30)],
    ))

    called = []
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'surface': 'ダート'})
    monkeypatch.setattr(odds_module, 'fetch', lambda rid, bt: {
        'status': 'middle', 'reason': None, 'official_datetime': '14:10:00',
        'odds': {'0211': ['35.2', '36.0', '9'], '02': ['16.4', '17.0', '7']}})
    monkeypatch.setattr('form.collect', lambda rid, nums: called.append(rid) or {})

    check.main(['--date', '2026-08-08', '--now', '2026-08-08T14:10',
                '--no-email', '--no-save'])

    assert called == []


# ----------------------------------------------------------------------
# 馬場状態の読み取り（2026-08-08 に札幌だけ読めなかった件）
# ----------------------------------------------------------------------

@pytest.mark.parametrize('text,expected', [
    ('15:25発走 / ダ右1700m / 天候:曇 / 馬場:良', '良'),
    ('15:35発走 / 芝左外1800m / 天候:晴 / 芝:稍重', '稍重'),
    ('ダート : 重 天候 : 雨', '重'),
    ('馬場状態:不良', '不良'),          # 「馬場状態」でも拾う
    ('馬場 重', '重'),                  # 区切りが無くても拾う
    ('15:25発走 / ダ右1700m / 天候:曇', None),   # 未発表なら None
])
def test_find_going_handles_variations(text, expected):
    assert conditions_module.find_going(text) == expected


def test_furyo_is_not_misread_as_ryo():
    """「不良」を「良」と読み違えないこと。"""
    assert conditions_module.find_going('馬場:不良') == '不良'
    assert conditions_module.find_going('ダート:不良 天候:雨') == '不良'


def test_falls_back_to_db_page_when_shutuba_has_no_going():
    """出馬表で馬場が読めなければ db.netkeiba.com に当たること。

    2026-08-08、札幌は天候だけ読めて馬場が読めなかった。
    """
    shutuba = '<div class="RaceData01">15:25発走 / ダ右1700m / 天候:曇</div>'
    db_page = '<div class="data_intro">ダ右1700m / 天候 : 曇 / ダート : 稍重</div>'
    fetched = []

    def fake_get(url, timeout=30, opener=None):
        fetched.append(url)
        return db_page if 'db.netkeiba.com' in url else shutuba

    original = conditions_module._get
    try:
        conditions_module._get = fake_get
        result = conditions_module.fetch('202601010511')
    finally:
        conditions_module._get = original

    assert len(fetched) == 2                    # 予備にも当たった
    assert result['going'] == '稍重'             # 予備から補えた
    assert result['surface'] == 'ダート'         # 先に取れていた項目は残る
    assert result['distance'] == 1700


def test_does_not_hit_the_fallback_when_the_going_is_already_known():
    shutuba = '<div class="RaceData01">15:35発走 / 芝左外1800m / 天候:晴 / 馬場:良</div>'
    fetched = []

    def fake_get(url, timeout=30, opener=None):
        fetched.append(url)
        return shutuba

    original = conditions_module._get
    try:
        conditions_module._get = fake_get
        result = conditions_module.fetch('202604020507')
    finally:
        conditions_module._get = original

    assert len(fetched) == 1                    # 余計なアクセスをしない
    assert result['going'] == '良'


def test_keeps_what_it_has_when_the_fallback_also_fails():
    shutuba = '<div class="RaceData01">15:25発走 / ダ右1700m / 天候:曇</div>'

    def fake_get(url, timeout=30, opener=None):
        if 'db.netkeiba.com' in url:
            raise conditions_module.ConditionsError('予備も駄目')
        return shutuba

    original = conditions_module._get
    try:
        conditions_module._get = fake_get
        result = conditions_module.fetch('202601010511')
    finally:
        conditions_module._get = original

    assert result['going'] is None
    assert result['weather'] == '曇'             # 取れているぶんは返す
    assert result['distance'] == 1700


def test_going_record_reads_netkeiba_abbreviations():
    """netkeiba の実物は「稍」「不」と略記する（2026-09-27 ピューロマジックの函館SS）。"""
    import form
    page = HORSE_RESULTS.replace('<td>稍重</td>', '<td>稍</td>').replace(
        '<td>中止</td>', '<td>3</td>').replace(
        '<td>2025/12/01</td><td>阪神</td><td>オープン</td><td>ダ1800</td><td>良</td>',
        '<td>2025/12/01</td><td>阪神</td><td>オープン</td><td>ダ1800</td><td>不</td>')
    record = form.parse_going_record(page)
    assert record['稍重'] == [0, 1, 0, 0]
    assert record['不良'] == [0, 0, 1, 0]


def _run_with_partner(tmp_path, monkeypatch, sub):
    monkeypatch.setattr(bets, 'BETS_DIR', str(tmp_path / sub / 'bets'))
    monkeypatch.setattr(bets, 'CHECKS_DIR', str(tmp_path / sub / 'checks'))
    race = make_race(race_id='202601020811', name='クイーンステークス',
                     marks=marks_of(items=[('◎', 7), ('○', 11), ('△', 14)]), bets=[])
    race.partners = [{'umaban': 2, 'reason': 'テスト'}]
    bets.save_sheet(BetSheet(date=date(2026, 8, 2), races=[race]))

    def fake_fetch(race_id, bet_type):
        tables = {
            '単勝': {'07': ['2.9', '3.0', '1'], '11': ['5.0', '5.2', '2'],
                   '14': ['9.0', '9.4', '3'], '02': ['20.0', '21.0', '4']},
            '馬連': {'0711': ['11.2', '11.5', '3'], '0714': ['9.5', '9.8', '4'],
                   '0207': ['60.0', '61.0', '9']},
            'ワイド': {'0711': ['3.3', '3.4', '1'], '0714': ['3.5', '3.6', '2'],
                     '1114': ['8.0', '8.2', '3'], '0207': ['15.0', '15.5', '8']},
        }
        return {'status': 'middle', 'reason': None,
                'official_datetime': '14:28:00', 'odds': tables.get(bet_type, {})}

    monkeypatch.setattr(odds_module, 'fetch', fake_fetch)
    monkeypatch.setattr(conditions_module, 'fetch',
                        lambda rid, **kw: {'going': '良', 'weather': '晴',
                                          'surface': '芝', 'distance': 1800})
    assert check.main(['--date', '2026-08-02', '--now', '2026-08-02T14:30',
                       '--no-email']) == check.EXIT_OK
    saved = json.loads((tmp_path / sub / 'checks' / '2026-08-02.json').read_text(encoding='utf-8'))
    sheet = bets.load_sheet(date(2026, 8, 2))
    return saved[-1]['races'][0], [str(b) for b in sheet.races[0].bets], sheet.races[0].confidence


def test_本命と中穴候補の組も値付けして記録するが買い目は変えない(tmp_path, monkeypatch):
    """2026-10-04：◎×partners の組は bet_builder の候補にならず、オッズが記録に
    残らなかった。記録用に値付けだけ足す。買い目（bets・勝負度）は値付けを足す前と同じ。"""
    with monkeypatch.context() as m:
        m.setattr(check, '_price_axis_partner_pairs', lambda race, lookup: None)
        before_record, before_bets, before_conf = _run_with_partner(tmp_path, m, 'before')
    record, after_bets, after_conf = _run_with_partner(tmp_path, monkeypatch, 'after')

    assert record['priced_odds']['ワイド']['2-7'] == 15.0
    assert record['priced_odds']['馬連']['2-7'] == 60.0
    assert (after_bets, after_conf) == (before_bets, before_conf)


# ---- noteの見送り表現と買い目の矛盾（2026-10-20）---------------------------

def test_note_says_skip_but_bets_exist_is_warned():
    """鎌倉記念・ミズナラ盃：noteは「見送り寄り」なのに、勝負度Bで買い目が出ていた。"""
    race = make_race(
        marks=marks_of(items=[('◎', 7), ('○', 11)]),
        bets=[Bet('ワイド', [7, 11])],
        note='逃げ候補一覧は…。混戦気味(5,9,10の3頭拮抗)なので見送り寄り。',
    )
    findings = [f for f in review(race, bet_odds=[5.0]).warnings if f.code == 'note_says_skip']
    assert len(findings) == 1
    assert '見送り寄り' in findings[0].message and '勝負度B' in findings[0].message


def test_note_skip_about_horses_is_not_a_race_skip():
    """馬を外す意味の「見送り」（減点方式・見送り候補）はレースの見送りではない。"""
    race = make_race(
        marks=marks_of(items=[('◎', 7), ('○', 11)]),
        bets=[Bet('ワイド', [7, 11])],
        note='見送り候補: 1,2,3,11は経験浅い。13は近走が案外のため見送り。',
    )
    codes = [f.code for f in review(race, bet_odds=[5.0]).warnings]
    assert 'note_says_skip' not in codes


def test_note_says_skip_is_quiet_when_no_bets():
    """見送り寄りと書いて実際に買い目なしなら矛盾しない。"""
    race = make_race(
        marks=marks_of(items=[('◎', 7)]),
        note='なので見送り寄り。',
    )
    codes = [f.code for f in review(race).warnings]
    assert 'note_says_skip' not in codes


def test_verdict_dict_keeps_bet_note():
    """bet_builder の説明文を data/checks に残す。後から『なぜ見送りか』を再現しなくて済むように。"""
    race = make_race(marks=marks_of(items=[('◎', 7)]))
    verdict = review(race)
    verdict.bet_note = '第13章の基準を満たす案が組めませんでした。見送り（勝負度C）。'
    assert verdict.to_dict()['bet_note'] == verdict.bet_note
    verdict.bet_note = None
    assert verdict.to_dict()['bet_note'] is None


# ----------------------------------------------------------------------
# 一部の点だけ実オッズが取れない（2026-11-08 添削 H1・11-09 ユーザー判断で WARN のまま区別）
# ----------------------------------------------------------------------

def test_一部の点だけオッズが取れなければ全く取れない場合と分けて警告する():
    race = make_race(bets=[Bet('馬連', [7, 11]), Bet('馬連', [7, 14]), Bet('ワイド', [7, 2])],
                     subjective_hit_rate=0.30)
    verdict = review(race, bet_odds=[11.2, None, 6.0])

    codes = [f.code for f in verdict.findings]
    assert 'partial_odds' in codes and 'no_odds' not in codes
    finding = next(f for f in verdict.findings if f.code == 'partial_odds')
    assert finding.severity == discipline.WARN
    assert '3点中1点' in finding.message and '馬連 7-14' in finding.message
    assert '暫定' in finding.remedy
    # 判定の重さは変えない（BLOCK にはしない）。
    assert 'partial_odds' not in [f.code for f in verdict.blocks]


def test_全く取れないときはpartialを出さずno_oddsだけ():
    race = make_race(bets=[Bet('馬連', [7, 11]), Bet('馬連', [7, 14])])
    codes = [f.code for f in review(race, bet_odds=[None, None]).findings]
    assert 'no_odds' in codes and 'partial_odds' not in codes


def test_全部取れていればpartialは出ない():
    race = make_race(bets=[Bet('馬連', [7, 11]), Bet('馬連', [7, 14])])
    codes = [f.code for f in review(race, bet_odds=[11.2, 13.1]).findings]
    assert 'partial_odds' not in codes


def test_馬場別成績は芝ダを分けて数える():
    import form
    got = form.parse_going_by_surface(HORSE_RESULTS)
    total = {}
    for record in got.values():
        for going, counts in record.items():
            total[going] = [a + b for a, b in zip(total.get(going, [0] * 4), counts)]
    assert total == form.parse_going_record(HORSE_RESULTS)
    assert set(form.tally_by_surface([('芝', '重', 1), ('ダ1800', '重', 7), (None, '重', 1)])) == {'芝', 'ダート'}


@pytest.mark.parametrize('surface,warned', [('芝', 1), ('ダート', 0)])
def test_ダートの重の実績で芝の重を経験ありにしない(surface, warned):
    race = make_race(marks=marks_of(items=[('◎', 2)]), bets=[])
    forms = {2: {'name': 'テスト', 'record': {'重': [1, 0, 0, 0]},
                 'by_surface': {'ダート': {'重': [1, 0, 0, 0]}}}}
    found = discipline.check_going_experience(race, {'going': '重', 'surface': surface}, forms)
    assert len(found) == warned
