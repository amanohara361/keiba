#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""券種別の買い目の組み方の立て直し案（案1〜5）。**仮想記録専用。実際の買い目は変えない。**

2026-12-14 の見直し（docs/決定ログ.md「券種別の組み方の立て直し案を仮想記録で回す」）で、
参考の組み立て（bet_builder.build_bets）の期待値は、主観ではなく Harville の計算のずれで
生まれていると分かった。期待値＝的中率×オッズを

    期待値 = H × 持ち上げ
      H        = 市場の単勝から出した Harville 的中率 × その組のオッズ
      持ち上げ = 主観を混ぜた Harville 的中率 ÷ 市場の Harville 的中率

に分けると、券種のオッズが正しければ H は払戻率（0.75〜0.80）前後になるはずなのに、
Harville が甘い組（人気馬どうし）では H が1を超え、そこで期待値1.2を越えていた。
検算で値段を取った7,453組では、実際の的中は「Harville と、払戻率÷オッズの小さい方」に近かった。

ここでは次の5つを入れた組み立てを作り、週次レビューで「こう買っていたら」を数える。

- 案1 土台の的中率 = min(市場の Harville, 払戻率 ÷ オッズ)。Harville のずれで期待値を作らない。
- 案2 持ち上げは 11/11 の混ぜ方（bet_builder.blend_subjective、強さ0.5・上げのみ）で作る。
      apply_subjective（全力・下げも反映し、他の馬を膨らませる）は使わない。
- 案3 上限は持ち上げそのものに掛けて1.6倍。期待値の線は券種共通で1.1。
      合成オッズ3.0倍の下限は外す（期待値で値段は見ているので二重になる）。的中率5%の足切りは残す。
- 案4 軸は◎に固定せず、持ち上げが最大の馬にする。印（勝率の順番）と買い目の軸を分ける。
- 案5 持ち上げは「朝の主観 ÷ 朝に見た市場」で測り、検算の市場に掛ける。
      朝の後にオッズが下がっただけ（人気が落ちただけ）の馬が、上げた馬に見えるのを除くため。
      朝に見た市場は data/morning_odds/（morning_odds.py）、無ければ前夜のカードの単勝。

印・勝率・本番の買い目（中央は◎単複の固定形）には触れない。
"""

import json
import math
import os

import bet_builder

ROOT = os.path.dirname(os.path.abspath(__file__))
MORNING_ODDS_DIR = os.path.join(ROOT, 'data', 'morning_odds')
CARDS_DIR = os.path.join(ROOT, 'data', 'cards')

EV_LINE = 1.1          # 案3：損益分岐1.0に、検算から発走までのオッズの動きと見積もりの誤差の分を1割
LIFT_CAP = 1.6         # 案3：持ち上げの上限（組ごと）
WEIGHT = 0.5           # 案2：11/11 の強さ（bet_builder.SUBJECTIVE_WEIGHT['jra'] と同じ値）
MIN_HIT_RATE = bet_builder.MIN_HIT_RATE   # 的中率5%の足切りは残す

# 週次レビューに並べる形。(名前, 説明, 軸の決め方, 朝に見た市場で測るか)
VARIANTS = [
    ('honmei', '案1〜3（軸は◎・持ち上げは検算の市場で測る）', 'honmei', False),
    ('lift', '案1〜4（軸は持ち上げ最大の馬・検算の市場で測る）', 'lift', False),
    ('lift_ref', '案1〜5（軸は持ち上げ最大の馬・朝に見た市場で測る）', 'lift', True),
]

# 1頭の持ち上げの判定（立て直し案 5章の2：単勝は持ち上げ1.25倍以上が100頭たまった時点で見る）
SINGLE_LIFT = 1.25


def harville(bet_type, p, combo):
    """その組が当たる確率（Harville）。単勝・馬連・ワイド・3連複だけ。"""
    if bet_type == '単勝':
        return p.get(combo[0], 0.0)
    if any(h not in p for h in combo):
        return 0.0
    if bet_type == '馬連':
        return bet_builder.p_quinella(p, tuple(combo))
    if bet_type == 'ワイド':
        return bet_builder.p_wide(p, tuple(combo))
    if bet_type == '3連複':
        return bet_builder.p_trio(p, tuple(combo))
    return 0.0


def scaled_overrides(market, overrides, reference_market=None):
    """主観を検算の市場の目盛りに直す。

    reference_market が無ければそのまま（案1〜4）。あれば 主観 × 検算の市場 ÷ 朝の市場（案5）。
    blend_subjective は 市場 ×（主観÷市場）^強さ なので、これを渡すと
    検算の市場 ×（主観÷朝の市場）^強さ になり、「朝の判断としての上げ」だけが持ち上げになる。
    朝の市場に居ない馬の主観は使わない（判断の基準が分からないため）。
    """
    out = {}
    for h, s in (overrides or {}).items():
        h = int(h)
        if h not in market or s is None or s <= 0:
            continue
        if reference_market is None:
            out[h] = s
        elif reference_market.get(h):
            out[h] = s * market[h] / reference_market[h]
    return out


def lifted_probabilities(market, overrides, withdrawn=(), reference_market=None):
    """案2（＋案5）の勝率。馬体重±15kgの馬の上げは取り消す（build_bets と同じ）。"""
    ov = scaled_overrides(market, overrides, reference_market)
    for u in withdrawn or ():
        if u in ov and ov[u] > market.get(u, 0):
            del ov[u]
    return bet_builder.blend_subjective(market, ov, WEIGHT, raise_only=True)


def horse_lifts(market, p):
    """{馬番: 混ぜた勝率 ÷ 市場勝率}。"""
    return {h: p[h] / m for h, m in market.items() if m > 0 and h in p}


def pick_axis(race, market, p, mode):
    """案4。mode='honmei' は◎、'lift' は持ち上げ最大の馬（持ち上げが1以下しか居なければ None）。"""
    if mode == 'honmei':
        honmei = race.horses_for('◎')
        return honmei[0] if honmei and honmei[0] in market else None
    lifts = horse_lifts(market, p)
    best = max(lifts.items(), key=lambda kv: (kv[1], p[kv[0]]), default=None)
    if not best or best[1] <= 1.0 + 1e-9:
        return None
    return best[0]


def pool_for(race, axis, market):
    """相手の候補：◎（軸でなければ）→ 印馬・中穴候補（race.partner_pool の順）。軸と市場に無い馬は除く。"""
    pool = []
    for u in race.horses_for('◎') + list(race.partner_pool):
        if u != axis and u in market and u not in pool:
            pool.append(u)
    return pool


def _evaluate(candidate, market, p, axis):
    """案1・案3で1案を値付けする。戻り値 (的中率, 期待値, 組ごとの明細) または None。"""
    pay = bet_builder.PAYOUT_RATE.get(candidate.bet_type, 0.775)
    legs = []
    for combo, odds in zip(candidate.combos, candidate.odds):
        hm = harville(candidate.bet_type, market, combo)
        hp = harville(candidate.bet_type, p, combo)
        if hm <= 0 or not odds:
            return None
        lift = min(hp / hm, LIFT_CAP)
        base = min(hm, pay / odds)
        legs.append({'horses': sorted(int(h) for h in combo), 'odds': odds,
                     'base': base, 'lift': lift, 'prob': base * lift})
    if not legs:
        return None
    rate = sum(leg['prob'] for leg in legs)
    if candidate.bet_type == 'ワイド' and len(legs) > 1:
        # ワイドは複数組が同時に当たりうるので、流し全体の的中率は p_wide_group で数える
        # （bet_builder と同じ）。土台に下げた割合だけ縮める。
        raw = sum(harville('ワイド', p, leg['horses']) for leg in legs)
        partners = [h for leg in legs for h in leg['horses'] if h != axis]
        rate = bet_builder.p_wide_group(p, axis, partners) * (rate / raw if raw else 0.0)
    ev = sum(leg['prob'] * leg['odds'] for leg in legs) / len(legs)
    return rate, ev, legs


def build(race, lookup, win_odds, withdrawn=(), reference_odds=None, mode='lift',
          use_reference=False):
    """1レース分の仮想の買い目。

    戻り値 {'axis', 'bet_type', 'legs': [{horses, odds, base, lift, prob}], 'hit_rate', 'ev', 'note'}。
    買わないときは legs が空で note に理由。lookup は (券種, [馬番]) -> オッズ|None。
    """
    out = {'axis': None, 'bet_type': None, 'legs': [], 'hit_rate': None, 'ev': None, 'note': ''}
    skip = bet_builder.skip_reason(race)
    if skip:
        out['note'] = f'朝の予想が見送り（{skip}）'
        return out
    market = bet_builder.market_win_probabilities(win_odds or {})
    if not market:
        out['note'] = '単勝オッズが無い'
        return out
    reference_market = None
    if use_reference:
        reference_market = bet_builder.market_win_probabilities(reference_odds or {})
        if not reference_market:
            out['note'] = '朝に見た市場の記録が無い'
            return out
    p = lifted_probabilities(market, race.win_probabilities, withdrawn, reference_market)
    axis = pick_axis(race, market, p, mode)
    if axis is None:
        out['note'] = '持ち上げた馬が居ない' if mode == 'lift' else '◎が無い'
        return out
    out['axis'] = axis
    pool = pool_for(race, axis, market)
    marked = set(race.marked_horses)
    candidates = bet_builder._build_candidates(axis, pool, marked, p, market, lookup,
                                               cap=float('inf'))
    best = None
    for c in candidates:
        got = _evaluate(c, market, p, axis)
        if not got:
            continue
        rate, ev, legs = got
        if ev < EV_LINE or rate < MIN_HIT_RATE:
            continue
        if best is None or (rate, ev) > best[0]:
            best = ((rate, ev), c, legs)
    if best is None:
        out['note'] = f'期待値{EV_LINE}・的中率{MIN_HIT_RATE:.0%}を越える組が無い'
        return out
    (rate, ev), c, legs = best
    out.update({'bet_type': c.bet_type, 'legs': legs, 'hit_rate': rate, 'ev': ev,
                'note': f'{c.bet_type} {len(legs)}点 期待値{ev:.2f} 的中率{rate:.0%}'})
    return out


def price_for_check(race, lookup, win_odds, withdrawn=(), reference_odds=None):
    """直前検算（check.py）から呼ぶ。案1〜5の組み立てを一度ずつ走らせ、要る組のオッズを
    lookup 経由で priced_odds に残す（週次レビューが後から同じ組み立てを再現できるように）。
    **買い目は変えない。** 中央だけ。失敗は呼び出し側が握りつぶす。"""
    if (race.org or 'jra') != 'jra':
        return
    for _, _, mode, use_reference in VARIANTS:
        build(race, lookup, win_odds, withdrawn, reference_odds, mode, use_reference)


# ----------------------------------------------------------------------
# 朝に見た市場（案5）
# ----------------------------------------------------------------------

def _int_keys(odds):
    return {int(k): float(v) for k, v in (odds or {}).items() if v}


def load_reference_odds(day, morning_dir=None, cards_dir=None):
    """その日の「朝に見た単勝オッズ」を {race_id: {'win_odds', 'source', 'at'}} で返す。

    data/morning_odds/YYYY-MM-DD.json（朝の予想が morning_odds.py で残した JRA 公式の値）を正とし、
    そこに無いレースは前夜のカード（data/cards/YYYY-MM-DD.json の odds.win_odds）で埋める。
    2026-12-14 以前は朝の値が残っていないので、カードだけになる。
    """
    out = {}
    path = os.path.join(cards_dir or CARDS_DIR, f'{day.isoformat()}.json')
    try:
        with open(path, encoding='utf-8') as f:
            card = json.load(f)
        races = card.get('races', []) if isinstance(card, dict) else card
        for r in races:
            odds = (r.get('odds') or {}) if isinstance(r, dict) else {}
            win = _int_keys(odds.get('win_odds'))
            if win:
                out[str(r.get('race_id'))] = {'win_odds': win, 'source': 'card',
                                              'at': odds.get('official_datetime')}
    except (OSError, ValueError):
        pass
    path = os.path.join(morning_dir or MORNING_ODDS_DIR, f'{day.isoformat()}.json')
    try:
        with open(path, encoding='utf-8') as f:
            morning = json.load(f)
        for race_id, r in (morning.get('races') or {}).items():
            win = _int_keys(r.get('win_odds'))
            if win:
                out[str(race_id)] = {'win_odds': win, 'source': r.get('source', 'jra_official'),
                                     'at': r.get('updated') or morning.get('fetched_at')}
    except (OSError, ValueError, AttributeError):
        pass
    return out


# ----------------------------------------------------------------------
# 週次レビューで精算する
# ----------------------------------------------------------------------

def lookup_from_check(prestart_check):
    """data/checks の発走前の最後の検算から lookup を作る（priced_odds と単勝オッズ）。"""
    priced = (prestart_check or {}).get('priced_odds') or {}
    win = _int_keys((prestart_check or {}).get('win_odds'))

    def lookup(bet_type, horses):
        key = '-'.join(str(h) for h in sorted(int(x) for x in horses))
        got = (priced.get(bet_type) or {}).get(key)
        if got is None and bet_type == '単勝' and len(horses) == 1:
            got = win.get(int(horses[0]))
        return got
    return lookup


def withdrawn_from_check(race, prestart_check):
    """検算に残る馬体重から、上げを取り消す馬番（discipline.weight_withdrawals と同じ判定）。"""
    import discipline
    entries = {}
    for k, w in ((prestart_check or {}).get('weights') or {}).items():
        if isinstance(w, dict):
            entries[int(k)] = {'weight': w.get('weight'), 'weight_diff': w.get('diff'),
                               'age': w.get('age')}
    return discipline.weight_withdrawals(race, entries)


def settle(race, result, prestart_check, reference=None, payout_for=None):
    """案1〜5を確定払戻で精算する。中央で発走前の検算があるレースだけ。

    戻り値 {名前: {'bets', 'hits', 'staked', 'returned', 'base', 'axis', 'bet_type'}, 'singles': {...}}。
    買わなかった形は入れない。base はその買い目の土台の見込み的中数（組ごとの min(Harville, 払戻率÷オッズ) の和）。
    singles は1頭ごとの判定材料（持ち上げ SINGLE_LIFT 以上の馬の勝ち数と、検算の市場での見込み）。
    """
    if payout_for is None:
        import results
        payout_for = results.payout_for
    if (race.org or 'jra') != 'jra' or not (prestart_check or {}).get('win_odds'):
        return None
    win_odds = _int_keys(prestart_check['win_odds'])
    lookup = lookup_from_check(prestart_check)
    withdrawn = withdrawn_from_check(race, prestart_check)
    reference_odds = (reference or {}).get('win_odds')
    payouts = result.get('payouts') or {}
    out = {}
    for name, _, mode, use_reference in VARIANTS:
        got = build(race, lookup, win_odds, withdrawn, reference_odds, mode, use_reference)
        if not got['legs']:
            continue
        returned = [payout_for(payouts, got['bet_type'], leg['horses']) for leg in got['legs']]
        out[name] = {
            'bets': len(got['legs']), 'hits': sum(1 for y in returned if y > 0),
            'staked': 100 * len(got['legs']), 'returned': sum(returned),
            'base': sum(leg['base'] for leg in got['legs']),
            'axis': got['axis'], 'bet_type': got['bet_type'],
        }

    # 1頭ごとの判定材料（回収率ではなく「市場の見込みより勝ったか」で見る）
    market = bet_builder.market_win_probabilities(win_odds)
    winners = {int(e['combination'][0]) for e in payouts.get('単勝', []) if e.get('combination')}
    singles = {}
    for key, use_reference in (('check', False), ('ref', True)):
        ref_market = (bet_builder.market_win_probabilities(reference_odds or {})
                      if use_reference else None)
        if use_reference and not ref_market:
            continue
        p = lifted_probabilities(market, race.win_probabilities, withdrawn, ref_market)
        lifted = [h for h, v in horse_lifts(market, p).items() if v >= SINGLE_LIFT]
        singles[key] = {
            'horses': len(lifted),
            'wins': sum(1 for h in lifted if h in winners),
            'expected': sum(market[h] for h in lifted),
            'variance': sum(market[h] * (1 - market[h]) for h in lifted),
            'win_returned': sum(payout_for(payouts, '単勝', [h]) for h in lifted),
        }
    out['singles'] = singles
    out['reference_source'] = (reference or {}).get('source')
    return out


def tracking(rows):
    """settle の結果（レースごと）を足し上げる。rows は settle の戻り値のリスト。"""
    total = {'races': len(rows)}
    for name, *_ in VARIANTS:
        picked = [r[name] for r in rows if name in r]
        staked = sum(v['staked'] for v in picked)
        returned = sum(v['returned'] for v in picked)
        biggest = max((v['returned'] for v in picked), default=0)
        total[name] = {
            'races': len(picked), 'bets': sum(v['bets'] for v in picked),
            'hits': sum(v['hits'] for v in picked), 'base': sum(v['base'] for v in picked),
            'staked': staked, 'returned': returned,
            'roi': returned / staked if staked else None,
            'roi_drop_max': (returned - biggest) / staked if staked else None,
            'by_type': _count_by(picked, 'bet_type'),
        }
    for key in ('check', 'ref'):
        s = [r['singles'][key] for r in rows if key in (r.get('singles') or {})]
        horses = sum(v['horses'] for v in s)
        wins = sum(v['wins'] for v in s)
        expected = sum(v['expected'] for v in s)
        variance = sum(v['variance'] for v in s)
        total[f'single_{key}'] = {
            'races': len(s), 'horses': horses, 'wins': wins, 'expected': expected,
            'ratio': wins / expected if expected else None,
            'z': (wins - expected) / math.sqrt(variance) if variance > 0 else None,
            'roi': sum(v['win_returned'] for v in s) / (100 * horses) if horses else None,
        }
    total['ref_sources'] = _count_by(rows, 'reference_source')
    return total


def _count_by(rows, key):
    out = {}
    for r in rows:
        k = r.get(key) or '無し'
        out[k] = out.get(k, 0) + 1
    return out
