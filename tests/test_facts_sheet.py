# -*- coding: utf-8 -*-
"""カードの事実の表（facts_sheet.py、2026-12-15）。"""

import facts_sheet


def _entry(u, kinryo=57.0, prev_kinryo=58.0, jockey='ルメール', prev_jockey='ルメール',
           oikiri=None, going=None, last3f=34.0, blinker=False, change='same'):
    return {
        'umaban': u, 'name': f'テスト{u}', 'kinryo': kinryo, 'jockey': jockey,
        'oikiri': oikiri or {}, 'going_record': going or {},
        'blinker': blinker, 'blinker_change': change,
        'recent': [{'kinryo': prev_kinryo, 'jockey': prev_jockey, 'surface': '芝',
                    'last3f': last3f, 'going': '良'}],
    }


def _race(entries, going='良'):
    return {
        'race_id': '202606050811', 'venue': '中山', 'race_no': 11, 'name': 'テストS',
        'surface': '芝', 'distance': 2000, 'conditions': {'going': going},
        'entries': entries,
        'pace_candidates': {'top': [
            {'umaban': 2, 'name': 'テスト2', 'first_corners': ['1/16', '2/14'], 'notes': []},
            {'umaban': 1, 'name': 'テスト1', 'first_corners': ['3/16'], 'notes': ['ブリンカー着用']},
            {'umaban': 3, 'name': 'テスト3', 'first_corners': ['4/12'], 'notes': []},
            {'umaban': 4, 'name': 'テスト4', 'first_corners': ['5/12'], 'notes': []},
        ]},
        'comments': {'by_umaban': {'1': 'a', '2': 'b'}},
    }


def test_sheet_lists_facts():
    race = _race([
        _entry(1, kinryo=55.0, prev_kinryo=58.0, jockey='津村', prev_jockey='M.デムーロ',
               oikiri={'rank': 'B', 'critic': '仕上良好'}, going={'良': [1, 3, 3, 13]},
               last3f=33.0, blinker=True, change='on'),
        _entry(2, oikiri={'rank': 'C', 'critic': '平凡'}, last3f=34.5),
        _entry(3, last3f=None),
    ])
    text = facts_sheet.race_sheet(race, {1: 12.0})
    assert '逃げ候補の上位3頭' in text
    assert '1. 2 テスト2' in text and '3. 3 テスト3' in text and 'テスト4（' not in text
    assert '談話（comments）：2頭分' in text
    line1 = next(l for l in text.splitlines() if l.startswith('- 1 '))
    assert '単勝12' in line1
    assert '斤量55（前走58、-3）' in line1
    assert '乗り替わり：前走M.デムーロ' in line1
    assert '追い切りB（仕上良好）' in line1
    assert '馬場 良 1-3-3-13' in line1
    assert '出走馬1位' in line1
    assert 'ブリンカー今回から着用' in line1
    line2 = next(l for l in text.splitlines() if l.startswith('- 2 '))
    assert '乗り替わり' not in line2 and '追い切りC（平凡）' in line2


def test_no_comments_and_unknown_going():
    race = _race([_entry(1, going={'良': [1, 0, 0, 0], '重': [0, 1, 0, 0]})], going=None)
    race.pop('comments')
    text = facts_sheet.race_sheet(race)
    assert '談話（comments）：カードに無い' in text
    assert '馬場 未発表' in text
    assert '良 1-0-0-0 重 0-1-0-0' in text


def test_going_without_experience():
    race = _race([_entry(1, going={'良': [1, 0, 0, 0]})], going='重')
    assert '馬場 重 経験なし' in facts_sheet.race_sheet(race)


def test_馬場の成績は今回の芝ダだけを出す():
    """芝のレースに、ダートの重の1走が「重 0-0-0-1」と出ていた（2026-12-13 知立S）。"""
    e = _entry(1, going={'良': [3, 1, 0, 12], '重': [0, 0, 0, 1]})
    assert facts_sheet.going_text(e, '重', '芝') == '重 0-0-0-1（芝ダ込み）'      # 古いカード
    e['going_record_by_surface'] = {'芝': {'良': [3, 1, 0, 12]}, 'ダート': {'重': [0, 0, 0, 1]}}
    assert facts_sheet.going_text(e, '重', '芝') == '芝の重 経験なし'
    assert facts_sheet.going_text(e, '重', 'ダ') == 'ダートの重 0-0-0-1'
    assert '芝の重 経験なし' in facts_sheet.race_sheet(_race([e], going='重'))
