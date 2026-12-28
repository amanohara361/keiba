#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全頭の1〜8着以内率（rank_probs.py）と、その採点（rank_check.py）。ネットワークには接続しない。"""

import json
import math
import os
import random
import re
import sys
from datetime import date, datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bets  # noqa: E402
import check  # noqa: E402
import place_odds  # noqa: E402
import rank_check  # noqa: E402
import rank_probs  # noqa: E402
import report_html  # noqa: E402
import report_md  # noqa: E402

DAY = date(2026, 9, 26)


def at(hhmm):
    h, m = map(int, hhmm.split(':'))
    return datetime(2026, 9, 26, h, m, tzinfo=place_odds.JST)


def fake_results(races=60, seed=1, start=date(2026, 8, 1)):
    """強さどおりに決まりやすい架空の結果。馬は使い回すので過去走もたまる。"""
    rng = random.Random(seed)
    horses = {f'ウマ{i}': rng.gauss(0, 1) for i in range(60)}
    out = []
    for n in range(races):
        day = start.toordinal() + n // 3
        size = rng.choice([7, 10, 16])
        field = rng.sample(sorted(horses), size)
        run = sorted(field, key=lambda h: -(horses[h] + rng.gauss(0, 1)))
        power = {h: math.exp(horses[h]) for h in field}
        total = sum(power.values())
        out.append({
            'race_id': f'2026{n:08d}', 'day': day, 'surface': '芝' if n % 2 else 'ダ', 'going': '良',
            'distance': 1600.0, 'field_size': size,
            'horses': [{'name': h, 'umaban': u, 'rank': run.index(h) + 1, 'odds': 0.8 * total / power[h],
                        'kinryo': 57.0, 'jockey': f'騎手{u}', 'time': 95.0 + run.index(h) * 0.1}
                       for u, h in enumerate(field, 1)]})
    return out


@pytest.fixture(scope='module')
def model():
    return rank_probs.train(rank_probs.training_rows(fake_results(), []))


# ----------------------------------------------------------------------
# 部品
# ----------------------------------------------------------------------

@pytest.mark.parametrize('field, want', [
    (7, [1, 2, 3, 4, 5, 6, 7]),
    (9, [1, 2, 3, 4, 5, 6, 7, 8, 8]),
    (13, [1, 2, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8]),
    (16, [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8]),
    (17, [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 8]),
    (18, [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 7, 8, 8, 8]),
])
def test_waku_follows_jra_rule(field, want):
    assert [rank_probs.waku_of(u, field) for u in range(1, field + 1)] == want


def test_waku_matches_real_results():
    """実際の結果の枠番と一致する（取消の無いレース）。"""
    path = os.path.join(rank_probs.JRA_DIR, '20261227_中山.json')
    with open(path, encoding='utf-8') as f:
        races = json.load(f)
    checked = 0
    for r in races:
        numbers = [h['馬番'] for h in r['horses']]
        if max(numbers) != len(numbers):
            continue
        for h in r['horses']:
            assert rank_probs.waku_of(h['馬番'], len(numbers)) == int(h['枠番'])
            checked += 1
    assert checked > 100


def test_jockey_names_are_unified_without_mixing_people():
    names = rank_probs.JockeyNames(['横山 武史', '横山 和生', 'C.ルメール', 'C.デムーロ', 'M.デムーロ',
                                    '鮫島 克駿', '鮫島 良太', '原 優介', '原田 和真', '小林 美駒', '小林 脩斗'])
    assert names.canonical('横山武') == '横山武史'
    assert names.canonical('☆横山和') == '横山和生'
    assert names.canonical('ルメー') == names.canonical('Ｃ．ル') == 'ルメール'
    assert names.canonical('Ｃデム') == 'Cデムーロ'
    assert names.canonical('Ｍ．デム') == 'Mデムーロ'
    assert names.canonical('鮫島駿') == '鮫島克駿'
    assert names.canonical('原') == '原優介'
    assert names.canonical('小林') == '小林'          # 2人いて決められない


def test_reconcile_gives_consistent_rates():
    """合計が k になり、k が増えて下がらない。並びの逆転と合計のずれを両方わざと入れる。"""
    rng = random.Random(3)
    table = [[min(max(rng.random() * 0.3 + 0.1 * k, 0.01), 0.99) for k in range(1, 9)] for _ in range(14)]
    table[0][3], table[0][4] = 0.6, 0.3
    fixed = rank_probs.reconcile(table)
    for k in range(8):
        assert sum(row[k] for row in fixed) == pytest.approx(k + 1, abs=1e-6)
    for row in fixed:
        assert all(a <= b + 1e-6 for a, b in zip(row, row[1:]))
        assert all(0 < p < 1 for p in row)


def test_fit_logistic_recovers_known_slope():
    rng = random.Random(5)
    xs = [rng.gauss(2, 3) for _ in range(6000)]
    ys = [float(rng.random() < 1 / (1 + math.exp(-(0.5 + 0.8 * (x - 2) / 3)))) for x in xs]
    got = rank_probs.fit_logistic([xs], ys, [0.0] * len(xs), [0.0])
    assert got['coef'][0] == pytest.approx(0.5, abs=0.1)
    assert got['coef'][1] == pytest.approx(0.8, abs=0.1)


# ----------------------------------------------------------------------
# 後から分かった情報を使わない
# ----------------------------------------------------------------------

def test_training_rows_do_not_see_the_future():
    """その日以降の結果を変えても、その日までの材料は変わらない。"""
    results = fake_results(races=30)
    before = rank_probs.training_rows(results, [])
    cut = results[20]['day']
    changed = [dict(r, horses=[dict(h, rank=len(r['horses']) + 1 - h['rank'], odds=5.0) for h in r['horses']])
               if r['day'] >= cut else r for r in results]
    after = rank_probs.training_rows(changed, [])
    same = [i for i, r in enumerate(results) if r['day'] <= cut]
    assert len(same) > 20
    for i in same:
        assert before[i][1] == after[i][1]


def test_history_uses_card_only_after_it_exists():
    card = {'races': [{'entries': [{'name': 'ウマX', 'recent': [
        {'date': '2026/09/01', 'rank': 1, 'field_size': 10, 'odds': 3.0, 'margin': '-0.3',
         'surface': 'ダート', 'distance': 1200}]}]}]}
    race = {'day': DAY.toordinal(), 'surface': 'ダ', 'distance': 1400.0, 'field_size': 5,
            'horses': [{'name': n, 'umaban': i, 'kinryo': 57, 'jockey': None, 'odds': 5.0}
                       for i, n in enumerate(['ウマX', 'a', 'b', 'c', 'd'], 1)]}
    late = rank_probs.history_until(DAY.toordinal(), [], [(DAY.toordinal() + 1, card)])
    assert late.features(race)[0][-1] == 1.0            # まだ見えない＝過去走なし
    known = rank_probs.history_until(DAY.toordinal(), [], [(DAY.toordinal(), card)])
    row = known.features(race)[0]
    assert row[-1] == 0.0
    raw = known._raw(race['horses'][0], race)
    assert raw['last_margin'] == 0.0                    # 勝った走りの着差は0にそろえる
    assert raw['surface_same'] == 1.0
    assert raw['distance_change'] == 2.0


# ----------------------------------------------------------------------
# 率
# ----------------------------------------------------------------------

@pytest.mark.parametrize('version', rank_probs.VERSIONS)
@pytest.mark.parametrize('size', [5, 8, 9, 16])
def test_predict_is_consistent_for_any_field_size(model, version, size):
    race = {'day': DAY.toordinal(), 'surface': '芝', 'distance': 1600.0, 'field_size': size,
            'horses': [{'name': f'ウマ{u}', 'umaban': u, 'odds': 2.0 + u, 'kinryo': 57.0, 'jockey': f'騎手{u}'}
                       for u in range(1, size + 1)]}
    hist = rank_probs.history_until(DAY.toordinal(), fake_results(), [])
    rates = rank_probs.predict(race, hist, model, version)
    assert set(rates) == set(range(1, size + 1))
    for k in range(1, 9):
        assert sum(r[k - 1] for r in rates.values()) == pytest.approx(min(k, size), abs=1e-5)
    for row in rates.values():
        assert len(row) == 8 and all(a <= b + 1e-6 for a, b in zip(row, row[1:]))
    if version == 'with_odds':
        assert rates[1][2] > rates[size][2]              # 人気馬の方が高い


# ----------------------------------------------------------------------
# 記録
# ----------------------------------------------------------------------

@pytest.fixture
def dirs(tmp_path, model):
    cards, jra, out, odds = (tmp_path / n for n in ('cards', 'jra', 'out', 'odds'))
    for d in (cards, jra, out, odds):
        d.mkdir()
    races = [{'race_id': f'2026060408{n:02d}', 'start_time': '15:40', 'surface': s, 'distance': 1600}
             for n, s in ((11, '芝'), (12, 'ダート'), (5, '障害'))]
    (cards / f'{DAY.isoformat()}.json').write_text(json.dumps({'races': races}), encoding='utf-8')
    recorder = rank_probs.Recorder(DAY, model=model, cards_dir=str(cards), jra_dir=str(jra))
    return {'cards': str(cards), 'jra': str(jra), 'out': str(out), 'odds': str(odds), 'recorder': recorder}


def page(shift=0.0, scratched=()):
    return {'updated': '9時00分', 'horses': {
        u: {'name': f'ウマ{u}', 'win': None if u in scratched else 2.0 * u + shift, 'place_min': 1.1,
            'place_max': 1.5, 'kinryo': 57.0, 'jockey': '戸崎 圭太'} for u in range(1, 11)}}


def test_snapshot_page_is_reused_and_recorded(dirs):
    calls, pages = [], {}

    def fetch(rid):
        calls.append(rid)
        return page()

    place_odds.snapshot(DAY, at('07:20'), fetcher=fetch, cards_dir=dirs['cards'], out_dir=dirs['odds'], keep=pages)
    assert len(calls) == 3                                # 着順別の率のための取得は増えない
    assert rank_probs.record(DAY, at('07:20'), pages, dirs['out'], dirs['recorder']) == 2   # 障害は出さない
    assert rank_probs.record(DAY, at('14:07'), {k: (s, page(5, scratched=(3,))) for k, (s, _) in pages.items()},
                             dirs['out'], dirs['recorder']) == 2
    book = rank_probs.load_day(DAY, dirs['out'])
    entry = book['202606040811']
    assert set(book) == {'202606040811', '202606040812'}
    assert entry['start'] == '15:40'
    assert entry['first']['taken_at'].startswith('2026-09-26T07:20')
    assert entry['last']['taken_at'].startswith('2026-09-26T14:07')
    assert set(entry['first']['with_odds']) == {str(u) for u in range(1, 11)}
    assert '3' not in entry['last']['with_odds']          # 取消の馬は外れ、残りで合計がそろう
    assert sum(r[2] for r in entry['last']['no_odds'].values()) == pytest.approx(3, abs=1e-2)
    assert entry['last']['model'] == dirs['recorder'].model['trained_through']
    text = open(rank_probs.path_for(DAY, dirs['out']), encoding='utf-8').read()
    assert re.search(r'"1": \[0\.\d+, ', text)            # 1頭1行


def test_failure_does_not_break_odds_record(monkeypatch, caplog):
    monkeypatch.setattr(rank_probs, 'record', lambda *a: 1 / 0)
    place_odds.record_rank_probs(DAY, at('07:20'), {})
    assert '着順別の率を記録できませんでした' in caplog.text


def test_missing_model_records_nothing(dirs):
    dirs['recorder'].model = None
    assert rank_probs.record(DAY, at('07:20'), {'202606040811': ('15:40', page())}, dirs['out'],
                             dirs['recorder']) == 0
    assert os.listdir(dirs['out']) == []


def test_committed_model_is_usable():
    """リポジトリに置いた係数が、今のコードの材料の並びと合っている。"""
    model = rank_probs.load_model()
    assert model is not None
    for version in rank_probs.VERSIONS:
        width = len(rank_probs.COLUMNS) + (rank_probs.MARKET_COLUMNS if version == 'with_odds' else 0)
        for k in range(1, 9):
            assert len(model[version][str(k)]['coef']) == width + 1


# ----------------------------------------------------------------------
# 表示
# ----------------------------------------------------------------------

def verdict_for(recorder=None, out=None, live=True):
    race = bets.RaceBets('202606040811', 'テストS', '15:40', [{'mark': '◎', 'umaban': 2}, {'mark': '○', 'umaban': 1}],
                         [], win_probabilities={'2': 0.3})
    v = report_html._SavedVerdict(race, {})
    v.bet_note = None
    if live:
        horses = page()['horses']
        v.entries = horses
        v.win_table = {u: (h['win'], u) for u, h in horses.items()}
    rank_probs.attach(DAY, [v], recorder=recorder, out_dir=out)
    return v


def test_only_three_rates_are_shown(dirs):
    v = verdict_for(dirs['recorder'], dirs['out'])
    row = v.rank_rates[2]
    line = [x for x in check.format_verdict(v) if '複勝率' in x]
    assert line == [f"  機械の勝率/連対率/複勝率: ◎2 {row[0]:.0%}/{row[1]:.0%}/{row[2]:.0%}、"
                    + '○1 ' + '/'.join(f'{p:.0%}' for p in v.rank_rates[1][:3])]
    assert '◎2' in check.format_clean_summary([v], at('14:07'))
    md = '\n'.join(report_md._rank_table(v, lambda u: f'ウマ{u}'))
    page_html = report_html._race_block(v, {})
    for text in (md, page_html):
        assert f'{row[2]:.1%}' in text and '買い目には使っていない' in text
        assert '4着' not in text and f'{row[7]:.1%}' not in text


def test_started_race_shows_last_record(dirs):
    rank_probs.record(DAY, at('07:20'), {'202606040811': ('15:40', page())}, dirs['out'], dirs['recorder'])
    saved = rank_probs.load_day(DAY, dirs['out'])['202606040811']['last']['with_odds']['2']
    assert verdict_for(out=dirs['out'], live=False).rank_rates[2] == saved


def test_nothing_is_shown_without_rates(dirs):
    v = verdict_for(out=dirs['out'], live=False)
    assert v.rank_rates == {}
    assert rank_probs.mail_line(v) is None
    assert '複勝率' not in check.format_clean_summary([v], at('14:07'))
    assert '全頭の勝率' not in report_html._race_block(v, {})


# ----------------------------------------------------------------------
# 採点
# ----------------------------------------------------------------------

def test_scoring_by_hand():
    finish = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5}
    assert rank_check.order_score({1: 5, 2: 4, 3: 3, 4: 2, 5: 1}, finish) == (1.0, 3.0, pytest.approx(1.0))
    assert rank_check.order_score({1: 1, 2: 2, 3: 3, 4: 4, 5: 5}, finish) == (0.0, 1.0, pytest.approx(-1.0))
    assert rank_check.order_score({4: 9, 1: 8, 2: 7}, finish) == (0.0, 2.0, None)     # 印のように一部だけ
    p = {1: 0.9, 2: 0.8, 3: 0.7, 4: 0.4, 5: 0.2}
    want = -sum(math.log(x) for x in (0.9, 0.8, 0.7, 0.6, 0.8)) / 5
    assert rank_check.place_loss(p, finish) == pytest.approx(want)


def test_place_from_wins_sums_to_three_and_flattens_favourites():
    wins = {1: 0.5, 2: 0.2, 3: 0.1, 4: 0.1, 5: 0.06, 6: 0.04}
    got = rank_check.place_from_wins(wins)
    assert sum(got.values()) == pytest.approx(3, abs=0.02)
    assert got[1] < place_odds.top3_probabilities({u: 1 / p for u, p in wins.items()})[1]


def test_fill_wins_keeps_stated_values():
    got = rank_check.fill_wins({1: 0.4, 2: 0.3, 3: 0.2, 4: 0.1}, {2: 0.5})
    assert got[2] == pytest.approx(0.5)
    assert got[1] / got[3] == pytest.approx(2)
    assert sum(got.values()) == pytest.approx(1)


def make_items(model, n=12):
    results = fake_results()
    rows = rank_probs.training_rows(results, [])
    items = []
    for race, feats in rows[-n:]:
        rates = {v: rank_probs.predict(race, rank_check._Fixed(feats), model, v) for v in rank_probs.VERSIONS}
        item = rank_check.make_item(race, rates, {h['umaban']: h['odds'] for h in race['horses']})
        item['marks'] = {1: 100, 2: 90, 3: 80}
        item['wins'] = item['market']
        items.append(item)
    return items


def test_report_separates_surface_and_going(model):
    items = make_items(model)
    items[0]['going'] = '重'
    text = '\n'.join(rank_check.report_lines(items, items))
    assert '| 芝・良 |' in text and '| ダ・良 |' in text and '・重 |' in text
    assert text.index('芝ダ×馬場の重さ別') < text.index('全レースの合計')
    assert '4〜8着以内率まで足した効果' in text and '今の予想との比較' in text


def test_report_without_records_says_so():
    assert 'まだ結果と突き合わせられる記録がありません' in '\n'.join(rank_check.report_lines([], []))


def test_collect_joins_record_odds_and_result(dirs):
    pages = {'202606040811': ('15:40', page())}
    rank_probs.record(DAY, at('07:20'), pages, dirs['out'], dirs['recorder'])
    place_odds.snapshot(DAY, at('07:20'), fetcher=lambda rid: page(), cards_dir=dirs['cards'], out_dir=dirs['odds'])
    result = {'race_id': '202606040811', 'day': DAY.toordinal(), 'surface': '芝', 'going': '良', 'distance': 1600.0,
              'field_size': 10, 'horses': [{'umaban': u, 'rank': u, 'odds': 2.0 * u, 'name': f'ウマ{u}'}
                                           for u in range(1, 11)]}
    got = rank_check.collect('last', rank_dir=dirs['out'], odds_dir=dirs['odds'], results=[result])
    assert len(got) == 1 and got[0]['finish'][1] == 1
    # 発走までに取消が出たレースは、率の合計が合わないので採点しない
    result['horses'] = result['horses'][1:]
    assert rank_check.collect('last', rank_dir=dirs['out'], odds_dir=dirs['odds'], results=[result]) == []
