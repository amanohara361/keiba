# -*- coding: utf-8 -*-
"""◎の成績を1番人気のオッズ帯ごとに並べる記録（fav_bands.py、2027-01-02）。"""

from datetime import date, timedelta

import pytest

import bets
import fav_bands
import review

DAY = date(2027, 1, 9)
RID = '202706010311'


def _sheet(honmei=3, **extra):
    marks = [{'mark': '◎', 'umaban': honmei}] if honmei else [{'mark': '○', 'umaban': 1}]
    return bets.parse_sheet({'date': str(DAY), 'races': [
        {'race_id': RID, 'name': 'テストS', 'marks': marks, **extra}]})


def _result(order=(3, 1, 2, 4), odds=None, gone=()):
    odds = odds or {1: 2.0, 2: 4.0, 3: 5.0, 4: 10.0}
    return {'finishing_order': [{'umaban': n, 'rank': i, 'odds': odds[n]} for i, n in enumerate(order, 1)],
            'non_finishers': [{'umaban': n, 'status': '取消'} for n in gone],
            'payouts': {'複勝': [{'combination': [n], 'yen': 150} for n in order[:3]]}}


SEEN = {'1': 3.2, '2': 3.5, '3': 5.0, '4': 9.0}


def _collect(result=None, sheet=None, seen=SEEN, **kw):
    return fav_bands.collect([DAY], lambda d: sheet or _sheet(),
                             lambda d: {RID: {'win_odds': seen}} if seen else {},
                             lambda r: result or _result(), **kw)


def test_帯は検算の単勝_見込みと払戻は確定で数える():
    (r,), missing = _collect()
    assert r['fav_odds'] == 3.2                                     # 確定は2.0倍だが、見えていたのは3.2倍
    assert (r['fav']['umaban'], r['same']) == (1, False)
    assert r['honmei'] == {'umaban': 3, 'won': True, 'p': pytest.approx(0.2 / 1.05), 'win_yen': 500, 'place_yen': 150}
    assert (r['fav']['won'], r['fav']['win_yen'], r['fav']['place_yen']) == (False, 0, 150)
    assert missing == {'jra': [], 'nar': []}


def test_対象外と欠け():
    assert _collect(sheet=_sheet(honmei=None))[0] == []
    assert _collect(_result(order=(1, 2, 4), gone=(3,)))[0] == []                       # ◎が取消
    assert fav_bands.collect([DAY], lambda d: _sheet(), lambda d: {}, lambda r: None) == ([], {'jra': [], 'nar': []})
    records, missing = _collect(seen=None)                                              # 検算の単勝が無い
    assert (records, missing['jra']) == ([], [DAY])
    (r,), _ = _collect(_result(order=(3, 2, 4), gone=(1,)))                             # 1番人気だけが取消
    assert r['fav'] is None and r['honmei']['won']
    assert _collect(until=DAY - timedelta(days=1))[0] == []
    assert len(_collect(sheet=_sheet(skip_reason='客観：近走なし'))[0]) == 1               # 見送りも数える
    assert _collect(sheet=_sheet(org='nar'))[0][0]['org'] == 'nar'


def _rec(won, fav_odds, day=DAY, org='jra', fav_won=False, track=('芝', '良')):
    def horse(w):
        return {'umaban': 1, 'won': w, 'p': 0.25, 'win_yen': 400 if w else 0, 'place_yen': 0}
    return {'day': day, 'race_id': 'x', 'org': org, 'fav_odds': fav_odds, 'track': track, 'same': False,
            'honmei': horse(won), 'fav': horse(fav_won)}


def _records(firm_every, spread_every, n=600, fav_spread_every=4, **kw):
    """堅い側と割れた側を交互に並べる。見込みはどちらも4回に1回。"""
    out = []
    for i in range(n // 2):
        out.append(_rec(i % firm_every == 0, 1.8, fav_won=i % 4 == 0, **kw))
        out.append(_rec(i % spread_every == 0, 4.5, fav_won=i % fav_spread_every == 0, **kw))
    return out


def test_判定は先頭600Rで1回だけ():
    good = _records(4, 2)
    assert fav_bands.judge(good[:599])['final'] is None
    f = fav_bands.judge(good)['final']
    assert f['found'] and f['better'] == '3倍以上' and not f['market']
    assert f['whole']['diff'] == pytest.approx(1.0)
    assert fav_bands.judge(good + _records(1, 99))['final'] == f
    assert fav_bands.judge(_records(2, 4))['final']['better'] == '3倍未満'
    assert not fav_bands.judge(_records(4, 4))['final']['found']


def test_前半だけの差は通さない():
    f = fav_bands.judge(_records(4, 1, 300) + _records(3, 4, 300))['final']
    assert f['whole']['z'] > 2 and not f['found']


def test_1番人気にも同じ差があれば市場の癖とみる():
    rows = _records(4, 2, fav_spread_every=2)
    f = fav_bands.judge(rows)['final']
    assert f['market'] and not f['found']
    assert '市場の癖とみる' in '\n'.join(fav_bands.render_lines(rows))


def test_2026年と地方は判定に入れない():
    old = _records(4, 2, 700, day=date(2026, 12, 27))
    nar = _records(4, 2, 700, org='nar')
    assert fav_bands.judge(old + nar) == {'races': 0, 'final': None}


def test_境目は重ならず_まとめの行は4つの帯の合計になる():
    rows = [_rec(False, o) for o in (1.9, 2.0, 2.9, 3.0, 3.9, 4.0, 12.0)]
    table = {line.split('|')[1].strip(): line.split('|')[2].strip() for line in fav_bands._table(rows)[2:]}
    assert [table[label] for *_, label in fav_bands.BANDS] == ['1（0）', '2（0）', '2（0）', '2（0）']
    assert (table['**3倍未満（まとめ）**'], table['**3倍以上（まとめ）**']) == ('3（0）', '4（0）')


def test_表示():
    rows = [_rec(True, 1.5), _rec(False, 4.2, track=('ダ', '不良')), _rec(False, 3.1, track=(None, None))]
    text = '\n'.join(fav_bands.render_lines(rows, {'jra': [DAY, date(2026, 8, 9)], 'nar': []},
                                            (date(2027, 1, 5), date(2027, 1, 11))))
    assert '- 中央 3R / 600R' in text and '- 今週の中央：3R' in text
    assert '中央 1R・地方 0R' in text                                                   # 2026年の欠けは数えない
    assert '| 芝・良 | 1R 1/0.2 | — |' in text and '| ダ・不良 | — | 1R 0/0.2 |' in text
    assert '| 記録なし・障害 | — | 1R 0/0.2 |' in text
    assert 'まだ対象のレースが無い。' in '\n'.join(fav_bands.render_lines([]))


def test_芝ダと馬場状態は蓄積した結果から引く():
    (r,), _ = _collect(jra_races=[{'race_id': RID, '馬場': 'ダ', '馬場状態': '重'}])
    assert r['track'] == ('ダ', '重')


def test_週次レビューに載る_失敗しても止まらない(monkeypatch):
    assert '1番人気が堅いレース' in review.render_fav_bands(fav_bands.render_lines([]))[0]
    assert review.render_fav_bands(None) == []
    monkeypatch.setattr(fav_bands, 'collect', lambda *a, **k: 1 / 0)
    assert review.fav_bands_report((DAY, DAY)) is None
