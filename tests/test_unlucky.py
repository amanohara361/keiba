# -*- coding: utf-8 -*-
"""不利の重なった負け（unlucky.py）。"""
import json
from datetime import date, datetime

import blind_marks
import card
import facts_sheet
import jra_bias
import kaiko
import review
import unlucky

NOW = datetime(2027, 1, 12, 9, 30, tzinfo=kaiko.JST)


def horse(rank, num, passing, t='1:34.5', name=None, agari='35.0', odds='8.0', n=10):
    last = int(passing.split('-')[-1])
    return {'着順': rank, '馬番': num, '馬名': name or f'ウマ{num}', '通過': passing, '人気': '4', '単勝': odds, 'タイム': t,
            '上り': agari, '_leg': jra_bias.leg_style(last, n)}


def race(rid='1', day='20270110', horses=(), corner='', going='良', n=10):
    return {'race_id': rid, '競馬場': '中山', '日付': day, 'R': 9, 'レース名': 'テスト', '馬場': '芝', '距離': 1600,
            '馬場状態': going, '頭数': n, '上がり3F': 35.0, 'ラップ': [12.0] * 8, 'コーナー': {'4': corner},
            'horses': list(horses)}


def winner(num=1, name='カチウマ'):
    return horse(1, num, '1-1', '1:34.0', name)


def ask(h, tempo='平均', verdict=(), agari=None, past=(), corner=''):
    r = race(horses=[h], corner=corner)
    h['_lane4'] = kaiko.lanes(corner).get(h['馬番'])
    return unlucky.questions(r, h, {'tempo': tempo}, {'verdict': list(verdict)}, agari or {}, list(past))


# ---------------- 条件 ----------------
def test_同じ事実は1回だけ数える():
    h = horse(5, 5, '8-8')
    got = ask(h, tempo='遅い', verdict=['前有利'])                   # 後ろにいたことが、流れにも偏りにも合わない
    assert list(got) == ['位置'] and len(got['位置']) == 2
    assert not unlucky.flagged({'hits': got})
    got = ask(h, tempo='遅い', verdict=['内有利'], corner='1,(2,3,5)')
    assert list(got) == ['位置', '4角'] and unlucky.flagged({'hits': got})


def test_4角は3頭以上の並びの大外だけ():
    assert '4角' in ask(horse(5, 5, '4-4'), corner='1,(2,3,5)')
    assert '4角' not in ask(horse(5, 5, '4-4'), corner='1,(2,5)')
    assert '4角' not in ask(horse(5, 5, '4-4'), corner='1,(2,5,3)')


def test_いつも前の馬が後ろになったら出遅れの疑いと書く():
    past = [(race(day='20261201'), horse(3, 5, p)) for p in ('2-2', '1-1', '3-3')]
    got = ask(horse(6, 5, '9-9'), past=past)
    assert '疑い' in got['後手'][0]
    back = [(race(day='20261201'), horse(3, 5, '8-8'))] * 3
    assert '後手' not in ask(horse(6, 5, '9-9'), past=back)
    assert '後手' not in ask(horse(6, 5, '9-9'))                    # 過去の位置が分からない馬


def test_4着以下で1秒以内の馬だけ残し印の無い馬も書く():
    hs = [winner(), horse(2, 2, '2-2', '1:34.1'), horse(3, 3, '3-3', '1:34.2'), horse(4, 4, '4-4', '1:35.0', agari='34.0'),
          horse(5, 5, '5-5', '1:35.1')]
    r = race(horses=hs)
    pool = kaiko.add_residuals([r])
    rows = unlucky.race_rows(r, pool, {}, kaiko._next_runs(pool), {'marks': [], 'partners': [{'umaban': 4}]})
    assert [(x['umaban'], x['gap'], x['mark'], list(x['hits'])) for x in rows] == [(4, 1.0, '相手候補', ['上がり'])]


# ---------------- 記録 ----------------
def _record(tmp_path, races, now=NOW):
    return unlucky.record(now, str(tmp_path), load=lambda: json.loads(json.dumps(races)), sheet_of=lambda *a: None)


def test_付けた値は書き直さず足りないレースだけ足す(tmp_path):
    a = race('a', horses=[winner(), horse(4, 4, '4-4')])
    assert _record(tmp_path, [a]) == ['20270110']
    a['horses'][1]['通過'] = '9-9'                                   # 後から結果が直っても、付けた値は残す
    b = race('b', horses=[winner(), horse(4, 4, '4-4')])
    first = unlucky.load_days(str(tmp_path))[0]['races'][0]
    assert _record(tmp_path, [a, b], datetime(2027, 1, 19, tzinfo=kaiko.JST)) == ['20270110']
    got = unlucky.load_days(str(tmp_path))[0]['races']
    assert [r['race_id'] for r in got] == ['a', 'b'] and got[0] == first
    assert _record(tmp_path, [a, b]) == []


def test_当日の分はまだ付けない(tmp_path):
    assert _record(tmp_path, [race('a', day='20270112', horses=[winner()])]) == []


def test_物差しに後の日の結果を混ぜない(tmp_path, monkeypatch):
    seen = []
    real = kaiko.going_shift
    monkeypatch.setattr(kaiko, 'going_shift', lambda races: seen.append(max(r['日付'] for r in races)) or real(races))
    _record(tmp_path, [race('a', day='20270104', horses=[winner()]), race('b', day='20270110', horses=[winner()])])
    assert seen == ['20270104', '20270110']


# ---------------- カード ----------------
def day_of(name='マケウマ', day='20270110', hits=('位置', '上がり'), written='2027-01-12T09:30:00+09:00', surface='芝', **row):
    return {'date': day, 'races': [{'race_id': 'x' + day, 'venue': '中山', 'race_no': 9, 'name': 'テスト', 'surface': surface,
                                    'distance': 1600, 'going': '良', 'field_size': 16, 'rule': 1, 'written_at': written,
                                    'horses': [{'umaban': 4, 'name': name, 'rank': 5, 'gap': .5, 'ninki': 8, 'odds': 20.0,
                                                'hits': {q: [q + 'の中身'] for q in hits}, **row}]}]}


def card_race(last='2027/01/10', name='マケウマ'):
    return {'race_id': '1', 'race_no': 9, 'venue': '中山', 'surface': '芝', 'distance': 1600,
            'entries': [{'umaban': 6, 'name': name, 'recent': [{'date': last, 'meeting': '1中山3', 'rank': 5}]}]}


def test_前走に印がある馬だけカードに付ける():
    idx = unlucky.index([day_of()])
    r = card_race()
    assert unlucky.attach(r, '2027-01-24', idx) == 1
    assert '上がりの中身' in facts_sheet.race_sheet(r) and '不利の重なった負け' in facts_sheet.race_sheet(r)
    assert unlucky.attach(card_race(last='2027/01/17'), '2027-01-24', idx) == 0     # 間に別のレースを走った
    assert unlucky.attach(card_race(), '2027-01-10', idx) == 0                      # 同じ日のレースは見ない
    assert unlucky.attach(card_race(), '2027-01-24', unlucky.index([day_of(hits=('上がり',))])) == 0


def test_伏せたカードにも同じ欄が残り付け損ねてもカードは止めない(monkeypatch):
    assert 'unlucky' in blind_marks.ENTRY_KEYS

    def boom(*a, **k):
        raise RuntimeError('x')
    monkeypatch.setattr(unlucky, 'attach', boom)
    assert card.attach_unlucky(card_race(), date(2027, 1, 24)) == 0


# ---------------- 答え合わせ ----------------
def next_race(name='マケウマ', day='20270130', rank=1):
    return race('n', day=day, horses=[horse(rank, 1, '1-1', name=name, odds='2.0'), horse(3 - rank, 2, '2-2', odds='2.0')])


def test_次走より後に付けた印は参考に回す():
    ok = unlucky.next_rows([next_race()], [day_of()])
    assert [(x['late'], x['flag'], x['rank'], x['p']) for x in ok] == [(False, True, 1, .5)]
    assert unlucky.next_rows([next_race()], [day_of(written='2027-01-30T21:00:00+09:00')])[0]['late']


def rows(n, wins, flag, p=.1):
    return [{'flag': flag, 'rank': 1 if i < wins else 9, 'p': p, 'odds': 8.0,
             'row': {'hits': {'位置': [], '上がり': []} if flag else {}}, 'race': {'surface': '芝', 'going': '良'}} for i in range(n)]


def test_比べる相手の勝ち方で見込みを直し判定の形を返す():
    s = unlucky.score(rows(100, 15, True), rows(1000, 120, False))
    assert (s['win'], round(s['exp'], 6), round(s['ratio'], 6), round(s['peer'], 6)) == (15, 10, 1.5, 12)
    assert s['z'] < (15 - 12) / 3                                     # 相手側の偶然の幅も入れる
    assert unlucky.judge(rows(500, 80, True) + rows(3000, 300, False)).startswith('合格')
    assert unlucky.judge(rows(500, 49, True) + rows(3000, 300, False)).startswith('1.0倍未満')
    assert unlucky.judge(rows(500, 55, True) + rows(3000, 300, False)).startswith('どちらでもない')
    assert unlucky.judge([]) == 'まだ数えられない'


def test_週次レビューの節に今週の印と次走と付け忘れが出る():
    races = [race('x20270110', horses=[winner()]), next_race(day='20270117')]
    text = '\n'.join(unlucky.review_lines(date(2027, 1, 18), races, [day_of()]))
    assert 'マケウマ 中山9R 8→4人気・2倍・1着' in text and 'まだ付けていない開催日 1日：20270117' in text
    assert '| **印あり（2つ以上）** | 1 | 1／0.5' in text


def test_節が作れなくても週次レビューは止めない(monkeypatch):
    def boom(end):
        raise RuntimeError('x')
    monkeypatch.setattr(unlucky, 'review_lines', boom)
    assert review.unlucky_report(date(2027, 1, 11)) is None


def test_保存してある記録の形がそろっている():
    days = unlucky.load_days()
    assert len(days) >= 50
    for d in days:
        for r in d['races']:
            assert r['rule'] == unlucky.RULE and r['written_at']
            for h in r['horses']:
                assert h['rank'] >= 4 and h['gap'] <= unlucky.MAX_GAP and set(h['hits']) <= set(unlucky.QUESTIONS)
