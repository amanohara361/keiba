#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""オッズを伏せた印・全頭の勝率・材料を、影の記録として残す（段階3・2026-12-28〜）。

印付けのサブエージェントは1回だけ呼び、その中を2段に分ける。
  1. 伏せ段：`open` が、当日のオッズと人気を消したカードと事実の表を出す。
     それだけを見て、伏せた印・全頭の勝率・材料を書き、`seal` で記録する。
  2. 見る段：`seal` が通ると朝の単勝が表示される。ここから先は今までの手順どおり、本番の印と勝率を書く。
記録を先に固めてからオッズを出すので、オッズを見た後に伏せた印を書き直せない（`seal` は上書きを断る）。

**本番の印・勝率・買い目・配信には一切使わない。** `data/bets/` には触らない。
記録が作れないときは `skip` で理由を残してオッズを出し、本番の予想を止めない。
中央だけ（地方は朝にオッズが無く、購入も停止中）。合否の測り方は blind_edge.py。

使い方:
    python blind_marks.py open 2027-01-09 --venue 中山
    python blind_marks.py seal 2027-01-09 --venue 中山 伏せ段.json
    python blind_marks.py skip 2027-01-09 --venue 中山 --reason "seal が2回通らない"
    python blind_marks.py status 2027-01-09
  レースを指定するときは --race <race_id> を並べる（candidate でないレースも指定できる）。

伏せ段.json の形:
    {"races": [{"race_id": "202706010111",
                "blind_marks": [{"mark": "◎", "umaban": 5}, ...],
                "blind_probabilities": {"1": 0.03, "2": 0.11, ...},   # 出走する全頭、合計1
                "materials": [{"umaban": 5, "category": "馬場", "direction": "+", "strength": 2, "reason": "..."}],
                "odds_seen": false}]}                                  # オッズ・人気を見てしまったら true

印付けのモデルの版と effort は、書いた本人の申告ではなく、Claude Code が渡す値から取る。
  - `.claude/hooks/blind-run.sh`（PostToolUse）が `seal`・`skip` の直後に `hook` を呼び、model と effort を書き足す。
  - フックが動かなくても effort は環境変数 CLAUDE_EFFORT から取る。
  - 取れなかった値は「不明」のまま残す（推測で埋めない）。
"""

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date

import bet_builder
import bet_rebuild
import bets
import blind_edge
import facts_sheet
import kaiko
import unlucky

ROOT = os.path.dirname(os.path.abspath(__file__))
BLIND_DIR = os.path.join(ROOT, 'data', 'blind')
UNKNOWN = '不明'
SUM_TOLERANCE = 0.02          # 合計1からのずれ。これ以内なら1に割り戻す
MIN_PROBABILITY = 0.001       # 0 は対数が取れない

# 伏せたカードに残す欄。足し忘れたオッズ由来の欄が漏れないよう、消す欄ではなく残す欄を並べる。
# 落とすもの：odds・screening（人気の割れ方が書いてある）・close_rivals（今回の人気から選んだ一覧）・candidate。
RACE_KEYS = ('race_id', 'venue', 'race_no', 'name', 'start_time', 'surface', 'distance', 'turn', 'field_size',
             'grade', 'conditions', 'all_female', 'pace_candidates', 'comments')
# 近走（recent・prev_opponents）の人気とオッズは過去の事実なので残す。
ENTRY_KEYS = ('umaban', 'horse_id', 'name', 'age', 'sex', 'affiliation', 'weight', 'weight_diff', 'kinryo', 'jockey',
              'blinker', 'blinker_prev', 'blinker_change', 'blinker_last_jra', 'going_record',
              'going_record_by_surface', 'going_record_partial', 'recent', 'pedigree', 'oikiri', 'prev_opponents',
              'error', 'source', 'kaiko', 'unlucky')   # 重賞の回顧と不利の重なった負け（当時の人気だけで、当日のオッズは無い）


class BlindError(Exception):
    """伏せ段の記録が決まりに合わない。"""


# ----------------------------------------------------------------------
# カード
# ----------------------------------------------------------------------

def select_races(card, venue, race_ids=None):
    """対象レース。race_ids が無ければ、その開催場の候補レース（facts_sheet と同じ）。"""
    races = [r for r in card.get('races', []) if r.get('venue') == venue]
    if race_ids:
        wanted = {str(x) for x in race_ids}
        races = [r for r in races if str(r.get('race_id')) in wanted]
        missing = wanted - {str(r.get('race_id')) for r in races}
        if missing:
            raise BlindError(f'{venue}のカードに無いレースです: {"、".join(sorted(missing))}')
    else:
        races = [r for r in races if r.get('candidate')]
    if not races:
        raise BlindError(f'{venue}に対象レースがありません')
    return races


def strip_race(race):
    """当日のオッズと人気が分かる欄を落とした写し。"""
    out = {k: race[k] for k in RACE_KEYS if k in race}
    out['entries'] = [{k: e[k] for k in ENTRY_KEYS if k in e} for e in race.get('entries') or []]
    return out


# ----------------------------------------------------------------------
# 記録の読み書き。開催日×開催場で1ファイル（同時に走る開催場どうしが書き合わない）
# ----------------------------------------------------------------------

def record_path(day, venue, blind_dir=None):
    return os.path.join(blind_dir or BLIND_DIR, f'{day.isoformat()}_{venue}.json')


def load_record(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_record(path, record):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(record, f, ensure_ascii=False, indent=1)
        f.write('\n')
    os.replace(tmp, path)


def load_day(day, blind_dir=None):
    """その日の {race_id: レースの記録}。各レースに run（その回の model・effort など）を添える。"""
    folder = blind_dir or BLIND_DIR
    out = {}
    if not os.path.isdir(folder):
        return out
    for name in sorted(os.listdir(folder)):
        if not (name.startswith(day.isoformat() + '_') and name.endswith('.json')):
            continue
        rec = load_record(os.path.join(folder, name))
        for race_id, r in (rec.get('races') or {}).items():
            out[str(race_id)] = {**r, 'run': rec['runs'][r['run']]}
    return out


# ----------------------------------------------------------------------
# 点検
# ----------------------------------------------------------------------

def _probabilities(raw, umabans, context):
    if not isinstance(raw, dict):
        raise BlindError(f'{context}: blind_probabilities は {{"馬番": 勝率}} の形です')
    try:
        p = {int(k): float(v) for k, v in raw.items()}
    except (TypeError, ValueError):
        raise BlindError(f'{context}: blind_probabilities に数字でない値があります')
    missing, extra = sorted(umabans - set(p)), sorted(set(p) - umabans)
    if missing:
        raise BlindError(f'{context}: 勝率の無い馬がいます（全頭に書く）: {missing}')
    if extra:
        raise BlindError(f'{context}: カードに無い馬番です: {extra}')
    low = sorted(k for k, v in p.items() if not v >= MIN_PROBABILITY)
    if low:
        raise BlindError(f'{context}: 勝率は {MIN_PROBABILITY} 以上にしてください: {low}')
    total = sum(p.values())
    if not abs(total - 1.0) <= SUM_TOLERANCE:
        raise BlindError(f'{context}: 勝率の合計が {total:.3f} です（1にそろえる）')
    return {k: v / total for k, v in p.items()}


def _marks(raw, p, context):
    marks = []
    for m in raw or []:
        if not isinstance(m, dict) or m.get('mark') not in bets.MARK_ORDER:
            raise BlindError(f'{context}: blind_marks は {{"mark": "◎", "umaban": 5}} の形です')
        try:
            marks.append({'mark': m['mark'], 'umaban': int(m['umaban'])})
        except (KeyError, TypeError, ValueError):
            raise BlindError(f'{context}: 印の馬番が読めません')
    nums = [m['umaban'] for m in marks]
    if len(set(nums)) != len(nums) or not set(nums) <= set(p):
        raise BlindError(f'{context}: 印の馬番が重なっているか、カードにありません: {nums}')
    honmei = [m['umaban'] for m in marks if m['mark'] == '◎']
    if len(honmei) != 1:
        raise BlindError(f'{context}: ◎は必ず1頭です（見送りたいレースでも打つ）')
    if p[honmei[0]] < max(p.values()) - 1e-9:
        raise BlindError(f'{context}: ◎{honmei[0]} の勝率がいちばん高くありません（◎＝勝率最上位）')
    return marks


def _materials(raw, umabans, context):
    try:
        rows = bets._parse_win_reasons(raw, context)
    except bets.BetsError as exc:
        raise BlindError(str(exc).replace('win_reasons', 'materials'))
    for w in rows or []:
        if w['umaban'] not in umabans:
            raise BlindError(f'{context}: materials の馬番 {w["umaban"]} がカードにありません')
        if 'direction' not in w or 'strength' not in w:
            raise BlindError(f'{context}: materials の {w["umaban"]}番に direction か strength がありません')
    return rows or []


def validate(payload, card_races):
    """伏せ段の出力を点検して {race_id: 記録} を返す。対象レースが1つでも欠けたら通さない。"""
    if not isinstance(payload, dict) or not isinstance(payload.get('races'), list):
        raise BlindError('{"races": [...]} の形で書いてください')
    by_id = {str(r['race_id']): r for r in card_races}
    out = {}
    for raw in payload['races']:
        race_id = str(raw.get('race_id')) if isinstance(raw, dict) else None
        if race_id not in by_id or race_id in out:
            raise BlindError(f'対象でないか、2回書いてあるレースです: {race_id}')
        race = by_id[race_id]
        context = f'{race.get("venue")}{race.get("race_no")}R'
        umabans = {int(e['umaban']) for e in race.get('entries') or [] if e.get('umaban')}
        if not isinstance(raw.get('odds_seen'), bool):
            raise BlindError(f'{context}: odds_seen を true か false で書いてください')
        p = _probabilities(raw.get('blind_probabilities'), umabans, context)
        out[race_id] = {
            'race_no': race.get('race_no'), 'name': race.get('name'), 'odds_seen': raw['odds_seen'],
            'blind_marks': _marks(raw.get('blind_marks'), p, context),
            'blind_probabilities': {str(k): round(v, 5) for k, v in sorted(p.items())},
            'materials': _materials(raw.get('materials'), umabans, context),
        }
    missing = sorted(set(by_id) - set(out))
    if missing:
        raise BlindError(f'書いていないレースがあります: {missing}')
    return out


# ----------------------------------------------------------------------
# 記録
# ----------------------------------------------------------------------

def add_run(day, venue, races, now, blind_dir=None, skipped=None):
    """1回分（run）を足して (ファイル, run の番号) を返す。オッズを出した後のレースは上書きしない。"""
    path = record_path(day, venue, blind_dir)
    record = load_record(path) or {'date': day.isoformat(), 'venue': venue, 'runs': [], 'races': {}}
    done = {str(i) for r in record['runs'] for i in r['race_ids']}
    again = sorted(done & set(races))
    if again:
        raise BlindError(f'記録済みのレースです。オッズを出した後は書き直せません: {again}')
    index = len(record['runs'])
    effort = os.environ.get('CLAUDE_EFFORT')
    run = {'sealed_at': now.isoformat(timespec='seconds'), 'race_ids': sorted(races),
           'model': UNKNOWN, 'effort': effort or UNKNOWN, 'source': 'env' if effort else None}
    if skipped:
        run['skipped'] = skipped
    else:
        record['races'].update({k: {**v, 'run': index} for k, v in races.items()})
    record['runs'].append(run)
    write_record(path, record)
    return path, index


def add_market(races, reference):
    """朝の市場と、市場を土台にした影の勝率を足す（係数が0のうちは市場と同じ値）。"""
    for race_id, r in races.items():
        ref = reference.get(race_id)
        umabans = {int(k) for k in r['blind_probabilities']}
        market = bet_builder.market_win_probabilities(
            {k: v for k, v in (ref or {}).get('win_odds', {}).items() if k in umabans})
        if not market:
            r['market'] = None
            continue
        shadow = blind_edge.shadow_probabilities(market, r['materials'])
        r['market'] = {'source': ref['source'], 'at': ref['at'], 'coef_version': blind_edge.COEF_VERSION,
                       'market_probabilities': {str(k): round(v, 5) for k, v in sorted(market.items())},
                       'shadow_probabilities': {str(k): round(v, 5) for k, v in sorted(shadow.items())}}


def reveal_lines(races, reference):
    """見る段で使う朝の単勝。"""
    lines = ['【ここから見る段】朝の単勝。カードの本体（data/cards/）も読んでよい。伏せ段の記録は書き直さない。']
    for r in races:
        ref = reference.get(str(r['race_id']))
        head = f'{r.get("venue")}{r.get("race_no")}R {r["race_id"]}'
        if not ref:
            lines.append(f'{head} 単勝なし')
            continue
        odds = ' '.join(f'{n}:{v:g}' for n, v in sorted(ref['win_odds'].items()))
        label = 'JRA公式' if ref['source'] == 'jra_official' else '前夜のカード'
        lines.append(f'{head}（{label} {ref["at"] or "時刻不明"}） {odds}')
    return lines


RUN_TAG = re.compile(r'\[blind-run:([^\]#/\\]+\.json)#(\d+)\]')


def record_run_settings(event, blind_dir=None):
    """フックの入力から model と effort を記録に書く。書いたら (ファイル名, run の番号)、対象外なら None。"""
    response = event.get('tool_response')
    text = response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)
    m = RUN_TAG.search(text or '')
    if not m:
        return None
    path = os.path.join(blind_dir or BLIND_DIR, m.group(1))
    record = load_record(path)
    index = int(m.group(2))
    if not record or index >= len(record['runs']):
        return None
    run = record['runs'][index]
    effort = event.get('effort')
    level = effort.get('level') if isinstance(effort, dict) else effort
    if event.get('model'):
        run['model'] = str(event['model'])
    if level:
        run['effort'] = str(level)
    if event.get('model') or level:
        run['source'] = 'hook'
    if event.get('agent_id'):
        run['agent_id'] = str(event['agent_id'])
    write_record(path, record)
    return m.group(1), index


# ----------------------------------------------------------------------
# 点検の表示（make_bets.py --show からも呼ぶ）
# ----------------------------------------------------------------------

def status_lines(day, race_ids=None, blind_dir=None):
    """記録の有無と、取れたモデルの版・effort。知らせるだけで、本番の push は止めない。"""
    if day < blind_edge.SINCE:
        return []
    folder = blind_dir or BLIND_DIR
    names = sorted(n for n in (os.listdir(folder) if os.path.isdir(folder) else [])
                   if n.startswith(day.isoformat() + '_') and n.endswith('.json'))
    lines, seen = [], set()
    for name in names:
        try:
            record = load_record(os.path.join(folder, name))
        except (OSError, ValueError) as exc:
            lines.append(f'⚠ 伏せた印の記録が読めません: {name}（{exc}）')
            continue
        for run in record['runs']:
            seen |= {str(i) for i in run['race_ids']}
            bad = run.get('skipped') or UNKNOWN in (run['model'], run['effort'])
            what = f'飛ばした（{run["skipped"]}）' if run.get('skipped') else '記録あり'
            lines.append(f'{"⚠" if bad else "✓"} 伏せた印 {record["venue"]} {len(run["race_ids"])}R {what}'
                         f'／モデル {run["model"]}・effort {run["effort"]}')
    missing = sorted({str(i) for i in race_ids or []} - seen)
    if missing:
        lines.append(f'⚠ 伏せた印の記録が無いレース: {"、".join(missing)}（影の記録なので push は止めない）')
    return lines


# ----------------------------------------------------------------------
# コマンド
# ----------------------------------------------------------------------

def _open(day, venue, races):
    folder = os.path.join(tempfile.gettempdir(), 'keiba_blind')
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f'{day.isoformat()}_{venue}.json')
    for r in races:
        kaiko.attach(r, day.isoformat())       # カードを作った後に書かれた回顧も拾う
        unlucky.attach(r, day.isoformat())
    stripped = [strip_race(r) for r in races]
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'date': day.isoformat(), 'venue': venue, 'races': stripped}, f, ensure_ascii=False, indent=1)
    print(f'【伏せ段】当日のオッズと人気を消したカード: {path}')
    print('seal が通るまで、data/cards/・data/morning_odds/・data/place_odds/・jra_official.py odds は見ない。\n')
    for r in stripped:
        print(facts_sheet.race_sheet(r))
        print()


def _hook():
    """PostToolUse の入口。何があっても 0 で終わる（予想を止めない）。"""
    try:
        record_run_settings(json.load(sys.stdin))
    except Exception as exc:  # noqa: BLE001 - 記録の付け足しなので、失敗しても本番を止めない
        print(f'blind_marks hook: {exc}', file=sys.stderr)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description='オッズを伏せた印の影の記録')
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('open', 'seal', 'skip'):
        p = sub.add_parser(name)
        p.add_argument('date', help='YYYY-MM-DD')
        p.add_argument('--venue', required=True, help='開催場（中山・阪神など）')
        p.add_argument('--race', action='append', help='レースを指定（並べてよい）')
        if name == 'seal':
            p.add_argument('file', help='伏せ段の出力（JSON）')
        if name == 'skip':
            p.add_argument('--reason', required=True)
    sub.add_parser('status').add_argument('date')
    sub.add_parser('hook')
    args = ap.parse_args(argv)
    if args.cmd == 'hook':
        return _hook()
    day = date.fromisoformat(args.date)
    if args.cmd == 'status':
        print('\n'.join(status_lines(day)) or '伏せた印の記録はありません')
        return 0

    try:
        races = select_races(facts_sheet.load_card(day), args.venue, args.race)
        if args.cmd == 'open':
            _open(day, args.venue, races)
            return 0
        reference = bet_rebuild.load_reference_odds(day)
        if args.cmd == 'seal':
            with open(args.file, encoding='utf-8') as f:
                record = validate(json.load(f), races)
            add_market(record, reference)
            path, index = add_run(day, args.venue, record, bets.now_jst())
        else:
            path, index = add_run(day, args.venue, {str(r['race_id']): None for r in races}, bets.now_jst(),
                                  skipped=args.reason)
    except (OSError, ValueError, BlindError) as exc:
        print(f'⚠ {exc}', file=sys.stderr)
        return 1
    print(f'伏せ段を{"記録しました" if args.cmd == "seal" else "飛ばしました"} [blind-run:{os.path.basename(path)}#{index}]\n')
    print('\n'.join(reveal_lines(races, reference)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
