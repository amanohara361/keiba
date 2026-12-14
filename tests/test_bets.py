#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""買い目ファイルの契約（bets.py のスキーマ）を確かめる。ネットワークには接続しない。"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bets  # noqa: E402


def race(marks, **overrides):
    payload = {
        'date': '2026-08-15',
        'races': [{
            'race_id': '202601020811',
            'name': 'テストステークス',
            'start_time': '15:25',
            'marks': marks,
            'bets': [],
        }],
    }
    payload['races'][0].update(overrides)
    return bets.parse_sheet(payload).races[0]


# ----------------------------------------------------------------------
# 手順タグ（第1章「予想の手順（7ステップ）」、2026-08-12 追加）
# ----------------------------------------------------------------------

def test_印にどの手順が根拠だったかをタグ付けできる():
    r = race([{'mark': '◎', 'umaban': 7, 'steps': [1, 3, 5]}])
    assert r.marks[0]['steps'] == [1, 3, 5]


def test_手順タグが無くても読める():
    """過去分（steps を持たない買い目）は遡って埋められない。読めなくなってはいけない。"""
    r = race([{'mark': '◎', 'umaban': 7}])
    assert 'steps' not in r.marks[0]


def test_知らない手順番号は弾く():
    with pytest.raises(bets.BetsError):
        race([{'mark': '◎', 'umaban': 7, 'steps': [8]}])


def test_手順0も弾く():
    with pytest.raises(bets.BetsError):
        race([{'mark': '◎', 'umaban': 7, 'steps': [0]}])


def test_書き出しても手順タグが残る():
    r = race([{'mark': '◎', 'umaban': 7, 'steps': [1, 5]}])
    assert r.to_dict()['marks'][0]['steps'] == [1, 5]


def test_手順は第1章の7つで全部揃っている():
    assert set(bets.STEPS) == set(range(1, 8))


# ----------------------------------------------------------------------
# 中穴候補（partners、2026-08-14 追加）
# ----------------------------------------------------------------------

def test_中穴候補を読める():
    r = race([{'mark': '◎', 'umaban': 7}],
             partners=[{'umaban': 9, 'reason': '前走出遅れ'}])
    assert r.partners == [{'umaban': 9, 'reason': '前走出遅れ'}]


def test_中穴候補は無くても読める():
    r = race([{'mark': '◎', 'umaban': 7}])
    assert r.partners == []


def test_中穴候補の理由は省略できる():
    r = race([{'mark': '◎', 'umaban': 7}], partners=[{'umaban': 9}])
    assert r.partners == [{'umaban': 9, 'reason': ''}]


def test_書き出しても中穴候補が残る():
    r = race([{'mark': '◎', 'umaban': 7}],
             partners=[{'umaban': 9, 'reason': '前走出遅れ'}])
    assert r.to_dict()['partners'] == [{'umaban': 9, 'reason': '前走出遅れ'}]


def test_相手プールは印の優先順で中穴候補が最後につく():
    r = race([
        {'mark': '◎', 'umaban': 7},
        {'mark': '○', 'umaban': 11},
        {'mark': '▲', 'umaban': 2},
        {'mark': '△', 'umaban': 3},
        {'mark': '△', 'umaban': 14},
    ], partners=[{'umaban': 9, 'reason': '前走出遅れ'}, {'umaban': 5, 'reason': '距離短縮'}])
    assert r.partner_pool == [11, 2, 3, 14, 9, 5]


def test_相手プールは軸と重複した中穴候補を除く():
    r = race([{'mark': '◎', 'umaban': 7}], partners=[{'umaban': 7, 'reason': '軸と同じ'}])
    assert r.partner_pool == []


def test_相手プールは印馬と重複した中穴候補を足さない():
    r = race([
        {'mark': '◎', 'umaban': 7},
        {'mark': '○', 'umaban': 11},
    ], partners=[{'umaban': 11, 'reason': '重複'}])
    assert r.partner_pool == [11]


# ----------------------------------------------------------------------
# 勝負度が「未評価」を表せること（2026-08-14 追加）
# ----------------------------------------------------------------------

def test_confidenceを省くとBではなくNoneになる():
    """朝タスクはもうconfidenceを書かない。Bの代用にすると、直前検算が
    一度も評価しないまま発走した場合と、評価してBと判定した場合の
    区別がつかなくなる（discipline.check_already_started 参照）。"""
    r = race([{'mark': '◎', 'umaban': 7}])
    assert r.confidence is None


def test_confidenceを明示すればそのまま読める():
    r = race([{'mark': '◎', 'umaban': 7}], confidence='A')
    assert r.confidence == 'A'


def test_confidenceに知らない値を入れると弾く():
    with pytest.raises(bets.BetsError):
        race([{'mark': '◎', 'umaban': 7}], confidence='S')


def test_Noneのconfidenceも書き出せる():
    r = race([{'mark': '◎', 'umaban': 7}])
    assert r.to_dict()['confidence'] is None


# ----------------------------------------------------------------------
# 昼の見直しの履歴（revisions、2026-09-27 追加）
# ----------------------------------------------------------------------

REVISION = {
    'at': '2026-09-27T12:40:00+09:00',
    'trigger': '馬場区分の変化（重→稍重）',
    'reason': '◎15の重実績で上げた分を市場寄りに戻した',
    'marks_before': [{'mark': '◎', 'umaban': 15}],
    'win_probabilities_before': {'15': 0.17},
}


def test_見直し履歴は書き出しても残る():
    """check.py は読んだ買い目を書き戻す。履歴が落ちると朝の印と比べられなくなる。"""
    r = race([{'mark': '◎', 'umaban': 15}], revisions=[REVISION])
    assert r.to_dict()['revisions'] == [REVISION]


def test_見直しが無ければ項目自体を出さない():
    r = race([{'mark': '◎', 'umaban': 15}])
    assert 'revisions' not in r.to_dict()


def test_見直し履歴に書き換え前の印が無ければ弾く():
    broken = {k: v for k, v in REVISION.items() if k != 'marks_before'}
    with pytest.raises(bets.BetsError):
        race([{'mark': '◎', 'umaban': 15}], revisions=[broken])


# ----------------------------------------------------------------------
# 見送りの理由（2026-10-27 追加）
# ----------------------------------------------------------------------

def test_見送りの理由を読める():
    r = race([{'mark': '◎', 'umaban': 7}], skip_reason='2番手以下が拮抗した混戦')
    assert r.skip_reason == '2番手以下が拮抗した混戦'


def test_見送りの理由は無くても読める():
    assert race([{'mark': '◎', 'umaban': 7}]).skip_reason is None


def test_空の見送り理由は見送りにしない():
    assert race([{'mark': '◎', 'umaban': 7}], skip_reason='  ').skip_reason is None


def test_見送りの理由は文字列でないと弾く():
    with pytest.raises(bets.BetsError):
        race([{'mark': '◎', 'umaban': 7}], skip_reason=True)


def test_書き出しても見送りの理由が残り無ければ欄を出さない():
    assert race([{'mark': '◎', 'umaban': 7}], skip_reason='混戦').to_dict()['skip_reason'] == '混戦'
    assert 'skip_reason' not in race([{'mark': '◎', 'umaban': 7}]).to_dict()


# ----------------------------------------------------------------------
# 勝率を動かした理由の区分（win_reasons、2026-11-11 追加）
# ----------------------------------------------------------------------

M = [{'mark': '◎', 'umaban': 7}]


def test_勝率の理由を読める():
    r = race(M, win_reasons=[{'umaban': 13, 'category': '馬場', 'reason': '内前有利'},
                             {'umaban': 13, 'category': '展開', 'reason': '単騎'}])
    assert [w['category'] for w in r.win_reasons] == ['馬場', '展開']
    assert r.win_reasons[0]['umaban'] == 13


def test_勝率の理由は無くても読める():
    assert race(M).win_reasons == []
    assert 'win_reasons' not in race(M).to_dict()


def test_知らない区分は弾く():
    with pytest.raises(bets.BetsError):
        race(M, win_reasons=[{'umaban': 1, 'category': '気合', 'reason': 'x'}])


def test_区分が無い行は弾く():
    with pytest.raises(bets.BetsError):
        race(M, win_reasons=[{'umaban': 1, 'reason': 'x'}])


def test_勝率の理由はリストでないと弾く():
    with pytest.raises(bets.BetsError):
        race(M, win_reasons={'13': '馬場'})


def test_勝率の理由の区分は全部通る():
    for c in bets.WIN_REASON_CATEGORIES:
        race(M, win_reasons=[{'umaban': 1, 'category': c, 'reason': ''}])


def test_書き出して読み戻しても勝率の理由が残る():
    wr = [{'umaban': 13, 'category': '相手', 'reason': 'prev_opponents'}]
    r = race(M, win_reasons=wr)
    assert r.to_dict()['win_reasons'] == wr
    back = race(M, win_reasons=r.to_dict()['win_reasons'])
    assert back.win_reasons == wr


# 向きと強さ（2026-12-14 追加。任意欄）

def test_向きと強さを読める():
    r = race(M, win_reasons=[
        {'umaban': 13, 'category': '状態', 'direction': '+', 'strength': 2, 'reason': '一変の追い切り'},
        {'umaban': 4, 'category': '馬場', 'direction': '下げ', 'strength': '1', 'reason': '外差し不利'},
        {'umaban': 5, 'category': '条件', 'direction': -1, 'strength': 3.0, 'reason': '距離'},
        {'umaban': 6, 'category': '展開', 'direction': '－', 'strength': 1, 'reason': '全角'}])
    assert [(w['direction'], w['strength']) for w in r.win_reasons] == \
        [('+', 2), ('-', 1), ('-', 3), ('-', 1)]


def test_向きと強さが無い古い形もそのまま読める():
    r = race(M, win_reasons=[{'umaban': 13, 'category': '馬場', 'reason': 'x'}])
    assert 'direction' not in r.win_reasons[0] and 'strength' not in r.win_reasons[0]
    assert r.to_dict()['win_reasons'] == [{'umaban': 13, 'category': '馬場', 'reason': 'x'}]


@pytest.mark.parametrize('bad', ['up', '0', 0, 2, True, '++'])
def test_知らない向きは弾く(bad):
    with pytest.raises(bets.BetsError):
        race(M, win_reasons=[{'umaban': 1, 'category': '状態', 'direction': bad,
                              'strength': 1, 'reason': 'x'}])


@pytest.mark.parametrize('bad', [0, 4, -1, 2.5, '強', True])
def test_範囲外の強さは弾く(bad):
    with pytest.raises(bets.BetsError):
        race(M, win_reasons=[{'umaban': 1, 'category': '状態', 'direction': '+',
                              'strength': bad, 'reason': 'x'}])


def test_書き出して読み戻しても向きと強さが残る():
    wr = [{'umaban': 13, 'category': '状態', 'direction': '+', 'strength': 2, 'reason': 'a'}]
    r = race(M, win_reasons=wr)
    assert r.to_dict()['win_reasons'] == wr
    assert race(M, win_reasons=r.to_dict()['win_reasons']).win_reasons == wr
