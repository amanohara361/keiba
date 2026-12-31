#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""無印にした理由（`unmarked`）を、カードの近走と突き合わせる（2026-11-11 ユーザー承認）。

朝の予想が「前走の負け」を理由に馬を無印にするとき、着差の数字・馬場・距離を
見ないまま切る形が続いた。検証ノートの注意点に2度昇格させても止まらず、
2026-11-09週の深掘り10レースのうち8件がこの形だった（AR共和国杯の6＝稍重の1.0秒差、
錦秋Sの8＝差し決着を先行しての負け、道営スプリントの13＝「逃げて崩れ」の一言など）。

ここでは判断はしない。朝の予想が書いた `unmarked[].loss_date` の走りをカードから引き、
着差・馬場・芝ダ・距離を今回と並べて、次に当たれば知らせるだけ。

  - 着差が1.5秒未満（予想メソッド第2章(a)の基準に届かない）
  - 芝ダ・距離（400m以上）・馬場（良と道悪）のどれかが今回と違う（第9章）
  - 負けを理由に書いているのに `loss_date` が無い

`make_bets.py --show`（朝の push 前の自己点検）が呼ぶ。知らせるだけで、push は止めない。

2026-11-21〜、reason に「負け以外の理由」（下の OTHER_REASON）を見出しにして中身を書いた馬は、
条件違いがあっても ⚠ ではなく ✓ で出す。理由を書き足した後も ⚠ が残り続け、1日30件ほど並んで
本当に直すべき馬が埋もれたため（docs/決定ログ.md 2026-11-21）。理由の中身の良し悪しは判断しない。
地方のカードの着差は「前の馬との差」（馬身）なので、勝ち馬との差は2着のときしか出せない。
3着以下で条件差が無いときの「勝ち馬との差が出せない」⚠ も、負け以外の理由があれば ✓ にする（2026-12-03）。

外部ライブラリは使わない。
"""

import json
import os
import re

import kaiko

HERE = os.path.dirname(os.path.abspath(__file__))
CARDS_DIR = os.path.join(HERE, 'data', 'cards')

MARGIN_LIMIT = 1.5      # 第2章(a)：勝ち馬から1.5秒以上
DISTANCE_GAP = 400      # 距離が違うとみなす差（北野特別：1600m の負けで2000m を消した）

# reason に負けを書いているかの目安。「着差」「前走1着」なども拾うが、
# 知らせるだけなので取りこぼしより拾いすぎを選ぶ。
LOSS_WORDS = re.compile(r'大敗|崩れ|凡走|負け|敗|\d+着|着差|秒差|\d\.\d差')

# 負けのほかに切る理由を書いた印（docs/朝タスク手順.md「無印にした理由を書く」）。
# 見出しだけで中身が無い書き方を通さないよう、後ろに OTHER_REASON_MIN 字以上を求める。
OTHER_REASON = re.compile(r'負け以外の理由|負け以外に切る理由|実力不足の別の証拠|それでも(?:切る|下げる)理由')
OTHER_REASON_MIN = 10

WARN, OK, INFO = 'warn', 'ok', 'info'   # ⚠ 直す／✓ 負け以外の理由あり／基準どおり


def has_other_reason(reason):
    m = OTHER_REASON.search(reason or '')
    return bool(m) and len(re.sub(r'[\s：:、。は]', '', reason[m.end():])) >= OTHER_REASON_MIN


def _digits(date_text):
    return re.sub(r'\D', '', str(date_text or ''))


def _surface(text):
    if not text:
        return None
    return '芝' if '芝' in text else ('ダ' if 'ダ' in text else text)


def _going_group(text):
    if not text:
        return None
    return '良' if text == '良' else '道悪'


def load_card_race(day, race_id, org='jra'):
    """その日のカードから race_id のレースを返す。無ければ None。"""
    sub = ('nar',) if org == 'nar' else ()
    path = os.path.join(CARDS_DIR, *sub, f'{day}.json')
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        card = json.load(f)
    return next((r for r in card.get('races', []) if str(r.get('race_id')) == str(race_id)), None)


def today_conditions(card_race):
    """今回の芝ダ・距離・馬場。馬場は朝は未発表のことがある（None）。"""
    if card_race is None:
        return {}
    cond = card_race.get('conditions') or {}
    return {
        'surface': _surface(card_race.get('surface') or cond.get('surface')),
        'distance': card_race.get('distance') or cond.get('distance'),
        'going': cond.get('going') or card_race.get('going'),
    }


def runs_of(entry):
    """カードの近走を、中央・地方で同じ形にそろえる。"""
    out = []
    for r in entry.get('recent') or []:            # 中央
        try:
            margin = float(r.get('margin'))
        except (TypeError, ValueError):
            margin = None
        out.append({
            'date': _digits(r.get('date')), 'race': r.get('race', ''),
            'rank': r.get('rank'), 'margin': margin, 'margin_text': r.get('margin'),
            'going': r.get('going'), 'surface': _surface(r.get('surface')),
            'distance': r.get('distance'), 'passing': r.get('passing'),
        })
    for r in entry.get('recent_runs') or []:       # 地方
        out.append({
            'date': _digits(r.get('date')), 'race': r.get('race_name', ''),
            'rank': r.get('finish'), 'margin': None,
            # 地方の着差は前の馬との差。2着なら勝ち馬との差になる。
            'margin_text': (None if not r.get('margin') else
                            (f"勝ち馬と{r['margin']}" if r.get('finish') == 2
                             else f"前の馬と{r['margin']}")),
            'going': r.get('going'), 'surface': _surface(r.get('surface')),
            'distance': r.get('distance'),
            'passing': '-'.join(str(c) for c in r.get('corners') or []) or None,
        })
    return out


def describe(run):
    bits = [f"{run['date'][:4]}/{run['date'][4:6]}/{run['date'][6:]}", run['race'] or '']
    if run['rank'] is not None:
        bits.append(f"{run['rank']}着")
    if run['margin'] is not None:
        bits.append(f"{run['margin']:.1f}秒差")
    elif run['margin_text']:
        bits.append(run['margin_text'])
    bits.append(f"{run['going'] or '馬場?'} {run['surface'] or ''}{run['distance'] or ''}m")
    if run['passing']:
        bits.append(f"通過{run['passing']}")
    return ' '.join(b for b in bits if b)


def loss_flags(run, today):
    """その負けで切ってよいかを疑う点。空なら知らせることは無い。"""
    flags = []
    if run['margin'] is not None and run['margin'] < MARGIN_LIMIT:
        flags.append(f'着差{run["margin"]:.1f}秒は1.5秒未満（第2章(a)の基準に届かない）')
    if run['margin'] is None and run['rank'] == 2 and '大差' not in (run['margin_text'] or ''):
        flags.append('2着で、大敗ではない')
    if today.get('surface') and run['surface'] and run['surface'] != today['surface']:
        flags.append(f'芝ダが違う（{run["surface"]}→今回{today["surface"]}）')
    if today.get('distance') and run['distance'] and \
            abs(int(run['distance']) - int(today['distance'])) >= DISTANCE_GAP:
        flags.append(f'距離が違う（{run["distance"]}m→今回{today["distance"]}m）')
    if _going_group(today.get('going')) and _going_group(run['going']) and \
            _going_group(run['going']) != _going_group(today['going']):
        flags.append(f'馬場が違う（{run["going"]}→今回{today["going"]}）')
    return flags


def check_race(race, card_race):
    """[(馬番 or None, 知らせる文), ...] を返す（重さは check_race_levels）。"""
    return [(num, text) for num, text, _ in check_race_levels(race, card_race)]


def check_race_levels(race, card_race):
    """[(馬番 or None, 知らせる文, WARN/OK/INFO), ...] を返す。"""
    notes = []
    if not race.marks:
        return notes
    if not race.unmarked:
        notes.append((None, 'unmarked（無印にした理由）がありません。'
                            '個別に吟味して無印にした馬を書いてください（docs/朝タスク手順.md「無印にした理由を書く」）', WARN))
        return notes

    kept = race.marked_horses | {p['umaban'] for p in race.partners}
    entries = {e.get('umaban'): e for e in (card_race or {}).get('entries') or []}
    today = today_conditions(card_race)

    for u in race.unmarked:
        num = u['umaban']
        if num in kept:
            notes.append((num, '印か partners にも入っています。unmarked から外してください', WARN))
            continue
        loss_date = _digits(u.get('loss_date'))
        if not loss_date:
            if LOSS_WORDS.search(u.get('reason', '')):
                notes.append((num, '負けを理由にしているのに loss_date がありません。'
                                   'どの走りの負けかを日付で書いてください', WARN))
            continue
        if card_race is None:
            notes.append((num, 'カードが見つからず、loss_date の走りを確かめられません', WARN))
            continue
        runs = runs_of(entries.get(num) or {})
        run = next((r for r in runs if r['date'] == loss_date), None)
        if run is None:
            have = '・'.join(r['date'] for r in runs) or 'なし'
            notes.append((num, f'loss_date {u["loss_date"]} の走りがカードの近走にありません（近走：{have}）', WARN))
            continue
        flags = loss_flags(run, today)
        text = describe(run)
        if not flags and run['margin'] is None and run['rank'] not in (None, 1):
            if has_other_reason(u.get('reason')):
                notes.append((num, f'{text} → 勝ち馬との差はカードから出せません。'
                                   '負け以外の理由あり（中身は reason を読んで確かめる）', OK))
            else:
                notes.append((num, f'{text} → 勝ち馬との差がカードから出せません'
                                   '（地方は前の馬との差）。着差を確かめてから切ってください', WARN))
        elif flags and has_other_reason(u.get('reason')):
            notes.append((num, f'{text} → ' + '／'.join(flags)
                          + '。負け以外の理由あり（中身は reason を読んで確かめる）', OK))
        elif flags:
            notes.append((num, f'{text} → ' + '／'.join(flags)
                          + '。この負けだけでは切らない（検証ノート注意点 2026-10-27・11-03）。'
                            'partners に残すか、「負け以外の理由：」に続けて切る理由を reason に足してください', WARN))
        else:
            notes.append((num, f'{text}（基準どおりの負け）', INFO))
    return notes


# ----------------------------------------------------------------------
# 好転材料（2026-12-08 ユーザー承認「これは進めて」）
# ----------------------------------------------------------------------
# 11-23週・11-30週・12-07週の深掘りで、無印・partners の馬に「今回の条件で好転する材料」が
# カードにあったのに note に書いていない形が3週続いた（7/13・5/9・5/6レース）。
# 上の check_race_levels は「負け以外の理由」を足したかしか見ておらず、向きが逆だった。
# ここではカードから材料を機械で並べ、reason が「好転材料：」の見出しで触れていなければ知らせる。
# 判断はしない（材料があっても切ってよい。触れたうえで切ったかを見るだけ）。
# 経緯：検証ノート「2026-12-08 提示（月初・12-07週）」、docs/決定ログ.md 2026-12-08。

UPTURN = re.compile(r'好転材料')
UPTURN_MIN = 10
GOING_FULL = {'良': '良', '稍': '稍重', '稍重': '稍重', '重': '重', '不': '不良', '不良': '不良'}
GOING_RATE_GAP = 0.15      # 今日の馬場の3着内率が、負けた走りの馬場より15ポイント以上高い
GOING_MIN_RUNS = 3         # 今日の馬場の出走がこれ未満なら比べない
WEIGHT_DROP = 3.0          # 前走から3kg以上軽い（ハンデ戦の2kg減は多すぎて埋もれる）
LAST3F_TOP = 2             # 近5走の最速の上がり（今回と同じ芝ダ）が出走馬で2位以内
# 知らせるきっかけになる材料と、添えるだけの材料。12-05・06 の中央で試すと、
# 追い切りB・乗り替わりも数えたら2日で88件になり、11-21 と同じく本当に見るべき馬が埋もれた。
# 追い切りBと乗り替わりは、ほかの材料があるときに並べるだけにする。
APPRENTICE = re.compile(r'^[△▲☆◇★]')


def has_upturn_note(reason):
    m = UPTURN.search(reason or '')
    return bool(m) and len(re.sub(r'[\s：:、。は]', '', reason[m.end():])) >= UPTURN_MIN


def _full_going(text):
    return GOING_FULL.get((text or '').strip())


def _rate(rec):
    if not rec or sum(rec) == 0:
        return None
    return sum(rec[:3]) / sum(rec)


def _rec_text(rec):
    return '-'.join(str(x) for x in rec)


def _surface_key(text):
    if not text:
        return None
    if '障' in text:
        return '障'
    return '芝' if '芝' in text else ('ダ' if 'ダ' in text else None)


def going_record_for(entry, surface):
    """(その芝ダの馬場別成績, 芝ダ別に分かれているか)。

    芝の重とダートの重は別の条件なので、カードに芝ダ別の成績（going_record_by_surface、2026-12-23〜）が
    あればそれだけを使う。古いカードと、今回の芝ダが分からないときは、芝ダ込みの going_record を返す。
    """
    by_surface = (entry or {}).get('going_record_by_surface')
    key = _surface_key(surface)
    if by_surface and key:
        return by_surface.get({'ダ': 'ダート'}.get(key, key)) or {}, True
    return (entry or {}).get('going_record') or {}, False


def _jockey_name(text):
    return re.sub(r'^[△▲☆◇★]', '', (text or '').strip()).replace('．', '').replace('.', '')[:2]


def best_last3f(entry, surface):
    vals = []
    for r in entry.get('recent') or []:
        if _surface_key(r.get('surface')) != surface:
            continue
        try:
            vals.append(float(r.get('last3f')))
        except (TypeError, ValueError):
            continue
    return min(vals) if vals else None


def upturn_materials(entry, card_race, loss_date=None):
    """カードから拾える好転材料の文を並べる。無ければ空。"""
    out, extra = [], []
    recent = entry.get('recent') or []
    last = recent[0] if recent else {}
    today = today_conditions(card_race)

    # ① 今日の馬場の成績と、負けた走り（なければ前走）の馬場
    g_today = _full_going(today.get('going'))
    ref = next((r for r in recent if _digits(r.get('date')) == _digits(loss_date)), None) if loss_date else None
    ref = ref or last
    g_ref = _full_going(ref.get('going')) if ref else None
    if g_today and g_ref and g_today != g_ref:
        # 今日の成績は今回の芝ダ、負けた走りの成績はその走りの芝ダで引く（混ぜない）。
        r_today = going_record_for(entry, today.get('surface'))[0].get(g_today)
        r_ref = going_record_for(entry, ref.get('surface'))[0].get(g_ref)
        if r_today and sum(r_today) >= GOING_MIN_RUNS and _rate(r_today) is not None:
            if _rate(r_ref) is None or _rate(r_today) - _rate(r_ref) >= GOING_RATE_GAP:
                out.append(f'馬場：今日の{g_today} {_rec_text(r_today)}、'
                           f'{"負けた走り" if loss_date else "前走"}の{g_ref} '
                           f'{_rec_text(r_ref) if r_ref else "経験なし"}')

    # ② 斤量（前走比）と減量騎手
    try:
        drop = float(last.get('kinryo')) - float(entry.get('kinryo'))
    except (TypeError, ValueError):
        drop = None
    if drop is not None and drop >= WEIGHT_DROP:
        out.append(f'斤量：前走{last.get("kinryo")}kg→今回{entry.get("kinryo")}kg（-{drop:g}）')
    if APPRENTICE.match(entry.get('jockey') or ''):
        out.append(f'減量騎手：{entry.get("jockey")}')

    # ③ 追い切り
    oik = entry.get('oikiri') or {}
    if oik.get('rank') == 'A':
        out.append(f'追い切りA（{oik.get("critic") or ""}）')
    elif oik.get('rank') == 'B':
        extra.append(f'追い切りB（{oik.get("critic") or ""}）')

    # ④ 上がり（今回と同じ芝ダの近5走の最速が、出走馬で上位）
    surface = _surface_key(today.get('surface'))
    mine = best_last3f(entry, surface) if surface else None
    if mine is not None:
        field = [b for b in (best_last3f(e, surface) for e in (card_race or {}).get('entries') or [])
                 if b is not None]
        rank = 1 + sum(1 for b in field if b < mine)
        if rank <= LAST3F_TOP:
            out.append(f'上がり：近走の最速{mine:.1f}は出走馬で{rank}位')

    # ⑥ 重賞の回顧：直近の負けの理由（はっきり・たぶん）が今回は消えている（2026-12-31 ユーザー依頼）
    gone = kaiko.reason_gone(entry)
    if gone:
        out.append(gone)

    # ⑤ 乗り替わり（追い切りBと同じく、ほかの材料があるときだけ添える）
    if last.get('jockey') and entry.get('jockey') and \
            _jockey_name(last['jockey']) != _jockey_name(entry['jockey']):
        extra.append(f'乗り替わり：{last["jockey"]}→{entry["jockey"]}')
    return out + extra if out else []


def check_upturn_levels(race, card_race):
    """[(馬番, 知らせる文, WARN/OK), ...]。無印（unmarked）と partners の馬が対象。"""
    if card_race is None:
        return []
    entries = {e.get('umaban'): e for e in card_race.get('entries') or []}
    targets = [(u['umaban'], u.get('reason', ''), u.get('loss_date')) for u in race.unmarked or []]
    targets += [(p['umaban'], p.get('reason', ''), None) for p in race.partners or []]
    notes = []
    seen = set()
    for num, reason, loss_date in targets:
        if num in seen or num not in entries:
            continue
        seen.add(num)
        mats = upturn_materials(entries[num], card_race, loss_date)
        if not mats:
            continue
        text = '／'.join(mats)
        if has_upturn_note(reason):
            notes.append((num, f'{text} → 好転材料に触れている（中身は reason を読んで確かめる）', OK))
        else:
            notes.append((num, f'{text} → reason に「好転材料：」が無い。'
                               '触れたうえで切る／partners に残すなら、そう書いてください', WARN))
    return notes


# 追い切りの段階を note に手で書くときの写し間違い（2026-12-05 飛騨S：カードB→note C）。
# note の「追い切りA：4（文句なし）・12（…）。C：1（…）・3（…）」の形だけを読む。
_OIKIRI_BLOCK = re.compile(r'追い切り([^。]*(?:。[A-D][：:][^。]*)*)')
_OIKIRI_GROUP = re.compile(r'([A-D])[：:]\s*((?:\d+（[^）]*）[・、]?)+)')


def check_oikiri_note(race, card_race):
    """[(馬番, 知らせる文), ...]。note に書いた段階がカードの oikiri.rank と違う馬。"""
    if card_race is None or not race.note:
        return []
    ranks = {e.get('umaban'): (e.get('oikiri') or {}).get('rank') for e in card_race.get('entries') or []}
    out, seen = [], set()
    for block in _OIKIRI_BLOCK.finditer(race.note):
        for grade, body in _OIKIRI_GROUP.findall(block.group(1)):
            for num in re.findall(r'(\d+)（', body):
                num = int(num)
                card = ranks.get(num)
                if card and card != grade and num not in seen:
                    seen.add(num)
                    out.append((num, f'note は追い切り{grade}、カードは{card}。カードの oikiri.rank を写してください'))
    return out
