#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""土日以外の中央開催の記録（weekday_record.py）。ネットワークにも git にも触らない。"""

import json
import os
import re
import sys
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import weekday_record as wr  # noqa: E402

MON = date(2027, 1, 4)


def at(hhmm, day=MON):
    h, m = map(int, hhmm.split(':'))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=wr.JST)


class World:
    """時計・カード・起動の記録だけを持つ、にせの環境。"""

    def __init__(self, now, card=False, meetings=('20270104', '20270105'), card_after=15):
        self.now, self.card, self.days = now, card, set(meetings)
        self.card_after, self.card_at = card_after, None
        self.dispatched, self.recorded, self.menu = [], [], 0
        self.works = True

    def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)

    def meetings(self):
        self.menu += 1
        return self.days

    def ready(self, day):
        return self.card or (self.card_at is not None and self.now >= self.card_at)

    def dispatch(self, workflow, inputs):
        self.dispatched.append((workflow, inputs['date']))
        if workflow == wr.CARD_WORKFLOW and self.card_after is not None:
            self.card_at = self.now + timedelta(minutes=self.card_after)
        return True

    def record(self, day, now):
        if self.works:
            self.recorded.append(now)
        return self.works

    def last(self, day):
        return self.recorded[-1] if self.recorded else None

    def run(self, day=MON):
        return wr.run(day, self.now, meetings=self.meetings, card_ready=self.ready,
                      dispatcher=self.dispatch, recorder=self.record, last_record=self.last,
                      syncer=lambda: None, sleep=self.sleep, clock=lambda: self.now)

    def hhmm(self):
        return [t.strftime('%H:%M') for t in self.recorded]


def test_開催の無い平日は_開催選択を1回読むだけで何も起こさない():
    w = World(at('04:10'), meetings=('20270109', '20270110'))
    assert w.run() == 0
    assert (w.menu, w.dispatched, w.recorded) == (1, [], [])


def test_土日は開催選択も読まない():
    w = World(at('04:10', date(2027, 1, 9)), meetings=('20270109',))
    assert w.run(date(2027, 1, 9)) == 0
    assert (w.menu, w.dispatched, w.recorded) == (0, [], [])


def test_開催日は_カードを作らせてから_引き継ぎながら全部の時刻を記録する():
    w = World(at('04:10'))
    runs = 0
    while True:
        before = len(w.dispatched)
        assert w.run() == 0
        runs += 1
        new = [x for x in w.dispatched[before:] if x[0] == wr.WORKFLOW]
        if not new:
            break
        assert new == [(wr.WORKFLOW, '2027-01-04')]
    assert w.hhmm() == list(wr.RECORD_TIMES)      # 引き継ぎのたびに余分に読まない
    assert [x for x in w.dispatched if x[0] == wr.CARD_WORKFLOW] == [('card.yml', '2027-01-04')]
    assert runs == 3
    assert w.menu == 1


def test_前の晩に起きた便も_翌日の朝まで引き継ぐ():
    now = at('23:40', date(2027, 1, 3))
    assert wr.target_day(now) == MON
    w = World(now)
    while True:
        before = len(w.dispatched)
        assert w.run(MON) == 0
        if not [x for x in w.dispatched[before:] if x[0] == wr.WORKFLOW]:
            break
    assert w.hhmm() == list(wr.RECORD_TIMES)


def test_遅れて起きたら_すぐ1回記録してから残りを回る():
    w = World(at('11:00'), card=True)
    assert w.run() == 0
    assert w.hhmm() == ['11:00', '12:12', '13:12', '14:12', '15:12']


def test_最後の時刻を過ぎていたら何もしない():
    w = World(at('15:30'))
    assert w.run() == 0
    assert (w.menu, w.dispatched, w.recorded) == (0, [], [])


def test_JRA公式を読めないときは落とさず_予備の便に任せる():
    w = World(at('04:10'))

    def broken():
        raise RuntimeError('届かない')
    w.meetings = broken
    assert w.run() == 0
    assert w.dispatched == []


def test_カードができなければ2回起こして失敗にする():
    w = World(at('04:10'), card_after=None)
    assert w.run() == 1
    assert w.dispatched == [('card.yml', '2027-01-04')] * 2


def test_1回も記録できなければ失敗にする():
    w = World(at('12:30'), card=True)
    w.works = False
    assert w.run() == 1


def write_record(tmp_path, taken_at):
    (tmp_path / '2027-01-04.json').write_text(json.dumps(
        {'202706010101': {'start': '09:50', 'last': {'taken_at': taken_at, 'horses': {}}}}))


def test_検算が直前に記録していれば読み直さない(tmp_path):
    write_record(tmp_path, '2027-01-04T10:08+09:00')
    calls = []
    ok = wr.record_once(MON, at('10:12'), snapshot=calls.append, pusher=lambda d: True,
                        out_dir=str(tmp_path))
    assert ok and calls == []


def test_古い記録しか無ければ読み_読めたときだけpushする(tmp_path):
    write_record(tmp_path, '2027-01-04T07:25+09:00')
    pushed = []

    def push(day):
        pushed.append(day)
        return True
    assert not wr.record_once(MON, at('10:12'), snapshot=lambda d: None, pusher=push,
                              out_dir=str(tmp_path))
    assert pushed == []
    assert wr.record_once(MON, at('10:12'), pusher=push, out_dir=str(tmp_path),
                          snapshot=lambda d: write_record(tmp_path, '2027-01-04T10:12+09:00'))
    assert pushed == [MON]


def test_Actionsの外では作業場所にもリポジトリにも触らない(monkeypatch):
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    calls = []
    monkeypatch.setattr(wr, '_git', lambda *a: calls.append(a))
    wr.sync()
    assert wr.push_record(MON) is True
    assert calls == []


def card(cards, day, venues, generated_at='2027-01-03T21:20:00+09:00'):
    (cards / f'{day}.json').write_text(json.dumps({'generated_at': generated_at, 'races': [
        {'race_id': f'2027060101{i:02d}', 'venue': v, 'start_time': '10:00'}
        for i, v in enumerate(venues, 1)]}, ensure_ascii=False), encoding='utf-8')


def test_前日の夕方より前に作った暫定カードは_無い扱いにする(tmp_path):
    assert not wr.has_card(MON, str(tmp_path))
    card(tmp_path, '2027-01-04', ['中山'], '2027-01-02T10:00:00+09:00')
    assert not wr.has_card(MON, str(tmp_path))
    card(tmp_path, '2027-01-04', ['中山'], '2027-01-03T21:20:00+09:00')
    assert wr.has_card(MON, str(tmp_path))


def test_結果の抜けた開催日だけをさかのぼって拾う(tmp_path):
    cards, jra = tmp_path / 'cards', tmp_path / 'jra'
    cards.mkdir()
    jra.mkdir()
    card(cards, '2026-12-27', ['中山'])            # 8日前：見ない
    card(cards, '2027-01-02', ['中山', '京都'])     # 京都だけ無い
    card(cards, '2027-01-03', ['中山'])            # 済み
    card(cards, '2027-01-04', ['中山'])            # 今日
    for name in ('20270102_中山', '20270103_中山', '20270104_中山'):
        (jra / f'{name}.json').write_text('[]')
    days = wr.bias_days(MON, str(cards), str(jra))
    assert days == [date(2027, 1, 2), MON]
    # 日付をまたいで遅れた便（開催の無い翌々日の早朝）でも、前の開催日の抜けを拾う
    (jra / '20270104_中山.json').unlink()
    assert wr.bias_days(date(2027, 1, 6), str(cards), str(jra)) == [date(2027, 1, 2), MON]


def workflow(name):
    with open(os.path.join(ROOT, '.github', 'workflows', name), encoding='utf-8') as f:
        return f.read()


def test_起こし元のワークフロー名が実物と一致している():
    listened = re.search(r"workflows: \['([^']+)'\]", workflow('weekday_record.yml')).group(1)
    assert re.match(r'name: (.+)', workflow('nar_card.yml')).group(1).strip() == listened


def test_メールの設定を持たず_待ち行列に入らない():
    text = workflow('weekday_record.yml')
    assert 'SMTP' not in text and 'secrets.' not in text
    assert 'group: weekday-record' in text
