#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""勝率を動かした理由の区分（`win_reasons`）の点検と、区分別の集計（2026-11-11 ユーザー承認）。

朝の予想は `win_probabilities` に馬番ごとの主観勝率を書くが、市場より上げた理由は
`note` の地の文にしか無く、「どの種類の理由が市場に勝っているか」を機械で測れなかった。
そこで理由を `win_reasons`（馬番・区分・理由）に分けて書く（`unmarked` と同じ作り）。

1. 点検：`missing_reasons(race)` … 勝率を書いたのに理由の行が無い馬番。
   `missing_weights(race)` … 向き（direction）か強さ（strength）が欠けた行の馬番（2026-12-14〜）。
   `make_bets.py --show` が呼んで知らせるだけ（終了コードは変えない）。
   `net_scores(race)` … 馬ごとの「向き×強さ」の合計（区分別の係数を実績で推定するための材料）。
2. 集計：`analyze` / `render_lines` … 確定結果のあるレースについて、`win_reasons` の
   **先頭の区分**ごとに、中央・地方別で頭数・勝ち・市場の見込み勝利数・回収率などを出す。
   週次レビューの観察節（review.py）。判定はしない。外部通信もしない
   （保存済みの確定結果 `review.cached_result` だけを読む）。

外部ライブラリは使わない。
"""

import math
from datetime import date

import bets

SINCE = date(2026, 11, 11)
MIN_HORSES = 30          # これ未満の区分は判定しない
NO_CATEGORY = '(区分なし)'
FIRST_DATA_DAY = '2026-11-14'

ORG_LABELS = (('jra', '中央'), ('nar', '地方'))


# ----------------------------------------------------------------------
# 点検
# ----------------------------------------------------------------------

def missing_reasons(race):
    """win_probabilities に書いたのに win_reasons に行が無い馬番（昇順）。"""
    covered = {w['umaban'] for w in race.win_reasons}
    return sorted(n for n in (race.win_probabilities or {}) if n not in covered)


def check_race(race):
    """[(馬番 or None, 知らせる文), ...]。知らせるだけで、問題の数には数えない。"""
    if not race.win_probabilities:
        return []
    if not race.win_reasons:
        return [(None, 'win_probabilities があるのに win_reasons が空です'
                       '（docs/朝タスク手順.md「勝率を動かした理由を書く」）')]
    out = [(n, f'{n}番の勝率に理由の区分がありません') for n in missing_reasons(race)]
    out += [(n, f'{n}番の勝率理由に向き（direction）か強さ（strength）がありません')
            for n in missing_weights(race)]
    return out


# コース適性の reason の先頭に書く資質名（docs/コース特性.md「資質の語」。2026-12-16）。
# 同じ語で中身が割れていた「持続力」「パワー」は括弧で分けた。資質別の内訳を後から出すために、
# この先頭語が無い行は make_bets.py --show が止める（push の前に直す）。
COURSE_TRAITS = ('先行力', '瞬発力', '持続力（ロングスパート）', '持続力（粘り）', 'スタミナ',
                 'パワー（坂）', 'パワー（洋芝）', 'パワー（砂）', '器用さ', '勝ちパターン')


def course_trait(reason):
    """reason の先頭の資質名（「資質名：証拠」の形）。COURSE_TRAITS に無ければ None。"""
    head = str(reason or '').replace(':', '：').split('：', 1)
    if len(head) < 2:
        return None
    name = head[0].strip().replace('(', '（').replace(')', '）')
    return name if name in COURSE_TRAITS else None


def bad_course_traits(race):
    """区分 コース適性 なのに reason の先頭が資質名でない行の馬番（重複なし・昇順）。"""
    return sorted({w['umaban'] for w in race.win_reasons
                   if w.get('category') == 'コース適性' and course_trait(w.get('reason')) is None})


def missing_weights(race):
    """win_reasons のうち direction か strength が欠けた行の馬番（重複なし・昇順）。"""
    return sorted({w['umaban'] for w in race.win_reasons
                   if 'direction' not in w or 'strength' not in w})


def net_scores(race, categories=None):
    """{馬番: {区分: Σ 向き×強さ}}。向きか強さが欠けた行は数えない。

    categories を渡すとその区分だけ。係数は実績で推定する（初期値0）ので、ここでは足し合わせるだけ。
    """
    out = {}
    for w in race.win_reasons:
        if 'direction' not in w or 'strength' not in w:
            continue
        if categories is not None and w['category'] not in categories:
            continue
        sign = 1 if w['direction'] == '+' else -1
        cell = out.setdefault(w['umaban'], {})
        cell[w['category']] = cell.get(w['category'], 0) + sign * w['strength']
    return out


# ----------------------------------------------------------------------
# 集計
# ----------------------------------------------------------------------

def final_odds_and_ranks(result):
    """確定結果から ({馬番: 確定オッズ}, {馬番: 着順})。取れなければ (None, None)。

    競走中止の馬も確定オッズに含める（発走の時点では走る馬。edge_check.final_odds_and_winner と同じ）。
    """
    order = (result or {}).get('finishing_order') or []
    odds, ranks = {}, {}
    for h in order:
        if h.get('umaban') is None:
            continue
        n = int(h['umaban'])
        if h.get('odds'):
            odds[n] = float(h['odds'])
        if isinstance(h.get('rank'), int):
            ranks[n] = h['rank']
    for h in (result or {}).get('non_finishers') or []:
        if h.get('status') == '中止' and h.get('umaban') and h.get('odds'):
            odds.setdefault(int(h['umaban']), float(h['odds']))
    if not odds or 1 not in ranks.values():
        return None, None
    return odds, ranks


def collect(days, cached_result):
    """対象日の (日付, RaceBets, 確定結果) を返す。結果が無いレース・win_probabilities の無いレースは除く。"""
    out = []
    for day in days:
        if day < SINCE:
            continue
        sheet = bets.load_sheet(day)
        if not sheet:
            continue
        for race in sheet.races:
            if not race.win_probabilities:
                continue
            result = cached_result(race.race_id)
            if result:
                out.append((day, race, result))
    return out


def _blank():
    return {'n': 0, 'wins': 0, 'expected': 0.0, 'var': 0.0, 'payout': 0.0, 'place': 0}


def _add(cell, p_market, odds, rank):
    cell['n'] += 1
    cell['expected'] += p_market
    cell['var'] += p_market * (1 - p_market)
    if rank == 1:
        cell['wins'] += 1
        cell['payout'] += odds * 100
    if rank is not None and rank <= 3:
        cell['place'] += 1


def finish(cell):
    """集計セルに倍率・z・回収率を足して返す。"""
    n, exp = cell['n'], cell['expected']
    return {
        **cell,
        'ratio': cell['wins'] / exp if exp > 0 else None,
        'z': (cell['wins'] - exp) / math.sqrt(cell['var']) if cell['var'] > 0 else None,
        'roi': cell['payout'] / (n * 100) if n else None,
    }


def analyze(dated_races):
    """dated_races: [(日付, RaceBets, 確定結果)]。

    戻り値: {'by_org': {org: {'cats': {区分: セル}, 'up': セル, 'down': セル, 'all': セル}},
             'horses': 区分のある馬の頭数, 'races': 対象レース数}
    区分は win_reasons の先頭の行。行が無い馬は NO_CATEGORY。
    市場の勝率は確定単勝オッズの 1/オッズ を全頭で合計1に割り戻した値。
    """
    by_org = {}
    horses = races = 0
    for _day, race, result in dated_races:
        odds, ranks = final_odds_and_ranks(result)
        if odds is None or not race.win_probabilities:
            continue
        inv = {n: 1.0 / o for n, o in odds.items() if o > 0}
        total = sum(inv.values())
        if total <= 0:
            continue
        first = {}
        for w in race.win_reasons:
            first.setdefault(w['umaban'], w['category'])
        used = False
        for n, p in race.win_probabilities.items():
            if n not in inv:
                continue
            used = True
            pm = inv[n] / total
            rank = ranks.get(n)
            block = by_org.setdefault(race.org, {'cats': {}, 'up': _blank(),
                                                 'down': _blank(), 'all': _blank()})
            cat = first.get(n, NO_CATEGORY)
            _add(block['cats'].setdefault(cat, _blank()), pm, odds[n], rank)
            _add(block['all'], pm, odds[n], rank)
            if p > pm:
                _add(block['up'], pm, odds[n], rank)
            elif p < pm:
                _add(block['down'], pm, odds[n], rank)
            if n in first:
                horses += 1
        races += used
    return {'by_org': by_org, 'horses': horses, 'races': races}


# ----------------------------------------------------------------------
# 出力
# ----------------------------------------------------------------------

def _row(label, cell):
    c = finish(cell)
    ratio = f"{c['ratio']:.2f}" if c['ratio'] is not None else '—'
    z = f"{c['z']:+.2f}" if c['z'] is not None else '—'
    roi = f"{c['roi']:.0%}" if c['roi'] is not None else '—'
    note = '' if c['n'] >= MIN_HORSES else f'（{MIN_HORSES}頭未満・判定しない）'
    return (f"| {label} | {c['n']} | {c['wins']} | {c['expected']:.1f} | {ratio} | {z} | "
            f"{roi} | {c['place']} |{note}")


def render_lines(analysis):
    """週次レビューの詳細ファイルに載せる Markdown の行。判定はしない。"""
    lines = [
        '勝率に理由を付けた馬を、`win_reasons` の先頭の区分ごとに、確定結果と突き合わせる。'
        '見込み勝利数は確定単勝オッズを全頭で正規化した市場の勝率の合計。'
        f'**{MIN_HORSES}頭未満の区分は判定しない。規則にはしない。**',
        '',
    ]
    if not analysis or not analysis['by_org'] or not analysis['horses']:
        return lines + [f'まだ記録がありません（{FIRST_DATA_DAY} の朝の予想から）', '']
    head = ['| 区分 | 頭数 | 勝ち | 見込み勝利数 | 倍率 | z | 単勝回収率 | 3着内 |',
            '|---|---|---|---|---|---|---|---|']
    for org, label in ORG_LABELS:
        block = analysis['by_org'].get(org)
        if not block:
            continue
        lines += [f'### {label}', ''] + head
        order = [c for c in bets.WIN_REASON_CATEGORIES if c in block['cats']]
        order += [c for c in block['cats'] if c not in order]
        for cat in order:
            lines.append(_row(cat, block['cats'][cat]))
        lines.append(_row('**全体**', block['all']))
        lines.append(_row('市場より上げた馬', block['up']))
        lines.append(_row('市場より下げた馬', block['down']))
        lines.append('')
    return lines


# ----------------------------------------------------------------------
# 事前登録：コース適性の係数1つ（2026-12-15、docs/決定ログ.md「コース特性表を採点に組み込む」）
# ----------------------------------------------------------------------
#
# 中央で COURSE_SINCE 以降に win_probabilities を書いたレースが COURSE_TARGET_RACES に届いたら、
# 確定単勝の市場勝率を土台（オフセット）にした条件付きロジットで、
#   P(勝ち) ∝ 市場勝率 × exp(β × x)、x = その馬の「コース適性」の Σ 向き×強さ（行が無ければ 0）
# の β を1つだけ推定する。判定は β>0・95%区間が0を含まない・前半と後半で β の符号がそろう、の3つ。
# 判定の条件は後から動かさない（docs/追跡台帳.md「判定のルール」）。

COURSE_CATEGORY = 'コース適性'
COURSE_SINCE = date(2026, 12, 19)   # 朝の予想で書き始める日（運用に入れる週の土曜）
COURSE_TARGET_RACES = 300


def course_rows(dated_races, category=COURSE_CATEGORY, org='jra', since=COURSE_SINCE):
    """[(日付, [(log 市場勝率, x, 勝ったか)])]。勝ち馬が1頭に決まらないレースは除く。"""
    out = []
    for day, race, result in dated_races:
        if race.org != org or day < since or not race.win_probabilities:
            continue
        odds, ranks = final_odds_and_ranks(result)
        if odds is None:
            continue
        inv = {n: 1.0 / o for n, o in odds.items() if o > 0}
        total = sum(inv.values())
        winners = [n for n, r in ranks.items() if r == 1 and n in inv]
        if total <= 0 or len(winners) != 1:
            continue
        scores = net_scores(race, categories={category})
        horses = [(math.log(inv[n] / total), scores.get(n, {}).get(category, 0), n == winners[0])
                  for n in sorted(inv)]
        out.append((day, horses))
    return out


def fit_one_coef(rows, iterations=50):
    """オフセット付き条件付きロジットの係数1つ。戻り値 (β, 標準誤差) 。x が全部0なら (0.0, None)。"""
    beta = 0.0
    info = 0.0
    for _ in range(iterations):
        grad = info = 0.0
        for _day, horses in rows:
            s = [lp + beta * x for lp, x, _w in horses]
            m = max(s)
            e = [math.exp(v - m) for v in s]
            tot = sum(e)
            p = [v / tot for v in e]
            mu = sum(pi * x for pi, (_lp, x, _w) in zip(p, horses))
            var = sum(pi * (x - mu) ** 2 for pi, (_lp, x, _w) in zip(p, horses))
            grad += next(x for _lp, x, w in horses if w) - mu
            info += var
        if info <= 0:
            return 0.0, None
        step = grad / info
        beta += step
        if abs(step) < 1e-9:
            break
    return beta, 1.0 / math.sqrt(info)


def course_fit(dated_races, target=COURSE_TARGET_RACES):
    """事前登録した判定。届く前は {'races': n, 'target': target, 'ready': False}。"""
    rows = course_rows(dated_races)
    out = {'races': len(rows), 'target': target, 'ready': len(rows) >= target,
           'horses_with_x': sum(1 for _d, hs in rows for _lp, x, _w in hs if x)}
    if not out['ready']:
        return out
    rows = sorted(rows, key=lambda r: r[0])[:target]
    beta, se = fit_one_coef(rows)
    half = len(rows) // 2
    b1, _ = fit_one_coef(rows[:half])
    b2, _ = fit_one_coef(rows[half:])
    lo, hi = (beta - 1.96 * se, beta + 1.96 * se) if se else (None, None)
    passed = bool(se) and beta > 0 and lo > 0 and b1 > 0 and b2 > 0
    return {**out, 'beta': beta, 'se': se, 'ci': (lo, hi), 'halves': (b1, b2), 'passed': passed}


def course_fit_lines(fit):
    """週次レビューに載せる行。"""
    head = (f'中央・{COURSE_SINCE.isoformat()}〜。`{COURSE_CATEGORY}` の材料（Σ 向き×強さ）が、確定単勝の市場勝率に'
            f'上積みしているかを係数1つで見る。{COURSE_TARGET_RACES}R で1回だけ判定する（決定ログ 2026-12-15）。')
    if not fit['ready']:
        return [head, '', f"- 対象 {fit['races']}R / {fit['target']}R（材料を書いた馬 {fit['horses_with_x']}頭）。判定前。", '']
    lo, hi = fit['ci']
    b1, b2 = fit['halves']
    verdict = '効く材料と認める（勝率への反映を会話で決める）' if fit['passed'] else '認めない（勝率の核にしない。記録は続けてよい）'
    ci = f'{lo:+.3f}〜{hi:+.3f}' if lo is not None else '—'
    return [head, '',
            f"- β = {fit['beta']:+.3f}（95%区間 {ci}）、前半 {b1:+.3f}・後半 {b2:+.3f}。対象 {fit['target']}R。",
            f'- 判定：{verdict}', '']


# ----------------------------------------------------------------------
# 参考表：コース適性の資質別・コース別（2026-12-16）。判定はしない。
# ----------------------------------------------------------------------
#
# 事前登録の判定は上の係数1つだけ。ここは「どの資質・どのコースで効いていそうか」を眺める表で、
# 300R でも1コース数レースしか無いので、ここから合否を決めない（分けて何本も判定すると偶然が当たって見える）。

def course_breakdown(dated_races, course_of=None, org='jra', since=COURSE_SINCE):
    """{'trait': {資質: cell}, 'course': {コース: cell}}。cell は向き別（'+'/'-'）の
    頭数・勝ち・市場の見込み勝利数。course_of(day, race) がコース名を返す（無ければコース別は空）。"""
    out = {'trait': {}, 'course': {}}
    for day, race, result in dated_races:
        if race.org != org or day < since or not race.win_probabilities:
            continue
        odds, ranks = final_odds_and_ranks(result)
        if odds is None:
            continue
        inv = {n: 1.0 / o for n, o in odds.items() if o > 0}
        total = sum(inv.values())
        if total <= 0:
            continue
        course = course_of(day, race) if course_of else None
        for w in race.win_reasons:
            if w.get('category') != COURSE_CATEGORY or w['umaban'] not in inv:
                continue
            sign = w.get('direction') or '+'
            p = inv[w['umaban']] / total
            won = ranks.get(w['umaban']) == 1
            keys = [('trait', course_trait(w.get('reason')) or '(資質名なし)')]
            if course:
                keys.append(('course', course))
            for kind, k in keys:
                cell = out[kind].setdefault(k, {'+': [0, 0, 0.0], '-': [0, 0, 0.0]})[sign]
                cell[0] += 1
                cell[1] += int(won)
                cell[2] += p
    return out


def _bd_cell(c):
    n, wins, exp = c
    if not n:
        return '—'
    return f'{n}頭 {wins}勝/見込み{exp:.1f}' + (f'（{wins / exp:.2f}倍）' if exp > 0 else '')


def course_breakdown_lines(bd, top_courses=15):
    """週次レビューに載せる参考表。"""
    if not bd['trait']:
        return []
    lines = ['参考表（判定はしない）。「倍」は勝ち数÷市場の見込み勝利数。上げた馬は1倍より上、下げた馬は1倍より下なら材料が合っている。', '',
             '| 資質 | 上げた馬 | 下げた馬 |', '|---|---|---|']
    order = [t for t in COURSE_TRAITS if t in bd['trait']] + [t for t in bd['trait'] if t not in COURSE_TRAITS]
    for t in order:
        c = bd['trait'][t]
        lines.append(f"| {t} | {_bd_cell(c['+'])} | {_bd_cell(c['-'])} |")
    if bd['course']:
        lines += ['', f'コース別（材料を書いた頭数の多い順に{top_courses}まで）', '',
                  '| コース | 上げた馬 | 下げた馬 |', '|---|---|---|']
        ranked = sorted(bd['course'].items(), key=lambda kv: -(kv[1]['+'][0] + kv[1]['-'][0]))
        for k, c in ranked[:top_courses]:
            lines.append(f"| {k} | {_bd_cell(c['+'])} | {_bd_cell(c['-'])} |")
    return lines + ['']
