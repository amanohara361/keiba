#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""買い目データの契約（スキーマ）と読み書き。

このファイルが定める JSON 形式が、予想する側と検算する側の唯一の接点である。

    予想する側              →  data/bets/YYYY-MM-DD.json  →  検算する側
    （いまは Cowork の朝タスク）                              （check.py・GitHub Actions）

**完全自動化を見据えた設計**：検算側はこの JSON しか見ない。将来 Claude API が
印を打つようになっても、同じ形を吐きさえすれば check.py 側は一切変更しなくてよい。
`source` にどこが作ったかを記録しておき、あとで精度を比較できるようにしている。

外部ライブラリは使わない（jra_bias.py と同じ方針。Python 3.x だけで動く）。
"""

import json
import os
import re
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))


def now_jst():
    return datetime.now(JST)

ROOT = os.path.dirname(os.path.abspath(__file__))
BETS_DIR = os.path.join(ROOT, 'data', 'bets')
CHECKS_DIR = os.path.join(ROOT, 'data', 'checks')

# 予想メソッド 第13章で扱う券種。jra_bias.py の TYPE_NAMES と対応させる。
BET_TYPES = {
    '単勝': '1',
    '複勝': '2',
    '馬連': '4',
    'ワイド': '5',
    '馬単': '6',
    '3連複': '7',
}

# 印の序列。第13章F案の「上位印／下位印」の判定に使う。
MARK_ORDER = ['◎', '○', '▲', '△']
SENIOR_MARKS = ['◎', '○']   # これが相手から外れたら矛盾を疑う
JUNIOR_MARKS = ['▲', '△']
PARTNER_ORDER = ['○', '▲', '△']   # ◎を除いた印の優先順（相手プールの並び順）

# 予想メソッド 第1章「予想の手順（7ステップ）」。印1つ1つに、どの手順が
# 根拠になったかをタグ付けする（2026-08-12・後ろ向き研究のための仕込み）。
#
# 厳密な統計評価をやるにはまだサンプルが足りないが、「外した時は手順のどこが
# ズレたか振り返る」（第1章）という振り返りの単位は最初から手順1〜7で
# 決まっている。的中率・回収率だけを記録すると、半年後に「そもそもどの手順が
# 効いていないのか」を知る手段が無い。noteの自由記述には理由が書かれているが、
# 構造化されていないため後から集計できない。番号だけなら書く側の負担も小さい。
#
# 過去分（steps を持たない buy 目）は遡って埋められない。ここから先の分だけが
# 対象になる。
STEPS = {
    1: 'トラックバイアスの設定',
    2: '厩舎コメントの確認',
    3: '出走馬の絞り込み（消去法・減点方式）',
    4: '展開予想',
    5: '危険な人気馬の割り出し',
    6: '印をつける',
    7: '競馬新聞の印との照合',
}

CONFIDENCE_LEVELS = ['A', 'B', 'C']


class BetsError(ValueError):
    """買い目ファイルの形式が契約に合っていない。"""


class Bet:
    """1点の買い目。"""

    def __init__(self, bet_type, horses, stake=100):
        if bet_type not in BET_TYPES:
            raise BetsError(f'知らない券種です: {bet_type}（{"・".join(BET_TYPES)} のいずれか）')
        self.type = bet_type
        self.horses = [int(h) for h in horses]
        self.stake = int(stake)
        if not self.horses:
            raise BetsError(f'{bet_type} に馬番がありません')

    @property
    def combination(self):
        return '-'.join(str(h) for h in self.horses)

    def __repr__(self):
        return f'{self.type} {self.combination}'

    def to_dict(self):
        return {'type': self.type, 'horses': self.horses, 'stake': self.stake}


def context_name(name):
    return name or '（レース名なし）'


class RaceBets:
    """1レース分の印・勝負度・買い目。"""

    # 主催者。オッズの取得先がここで決まる。
    #   jra … netkeiba API（odds.py）
    #   nar … 地方競馬公式のオッズCSV（nar.py）
    # **race_id は両方とも12桁の数字で、数字だけでは見分けが付かない。**
    # 判別はこのフィールドだけで行い、race_id の中身から推測しない。
    ORGS = ['jra', 'nar']

    def __init__(self, race_id, name, start_time, marks, bets,
                 confidence=None, subjective_hit_rate=None, venue=None, race_no=None,
                 note='', org='jra', partners=None, win_probabilities=None,
                 revisions=None, skip_reason=None, unmarked=None, win_reasons=None,
                 pace_scenarios=None, fact_checks=None):
        self.race_id = str(race_id)
        self.name = name
        self.start_time = start_time          # "15:25"
        self.marks = marks                    # [{'mark': '◎', 'umaban': 7}, ...]
        self.bets = bets                      # [Bet, ...]
        # 勝負度 A/B/C。**Noneは「直前検算がまだ一度も評価していない」を表す
        # 別の状態**であり、Bの代用ではない（2026-08-14）。朝タスクはもう
        # confidenceを書かないので、直前検算が一度も走らないまま発走すると
        # Noneのまま残る。これと「評価した結果Cで見送った」を区別できないと、
        # 発走済みの通知が「本当に未評価のまま見逃した」のか「評価済みで
        # たまたま最後の検算が発走後に遅れて来ただけ」なのか後から分からない
        # （discipline.check_already_started 参照）。
        self.confidence = confidence
        # **非推奨（2026-08-26）。** レース単位の1つの数字で、券種が変わっても
        # 同じ値が使い回されていた。実測29件の検証で、この自己申告値の平均が
        # 28.9%に対し実際の的中率は7.1%（市場推定は13.6%）と判明し、期待値の
        # 判定が機能していなかった。二項検定でも28.9%は棄却される（P=0.005）。
        # 新しい買い目は win_probabilities を使うこと。本フィールドは過去の
        # 買い目ファイルを読めるようにするためだけに残している。
        self.subjective_hit_rate = subjective_hit_rate

        # 馬番ごとの主観勝率 {馬番: 0.0〜1.0}。bet_builder がこれを Harville
        # モデルに通し、**券種ごとに**的中率を算出する。市場勝率（単勝オッズ）
        # からの補正だけを書けばよく、指定しなかった馬は残りを市場比で按分する。
        self.win_probabilities = {int(k): float(v)
                                  for k, v in (win_probabilities or {}).items()}
        self.venue = venue
        self.race_no = race_no
        self.note = note
        self.org = org
        # 中穴候補（印は無いが7ステップの分析シート上でプラス材料があった馬）。
        # [{'umaban': 9, 'reason': '...'}, ...]。直前検算の bet_builder が
        # 「相手の広げ方」（第13章）の候補プールとして使う。朝タスクが出す。
        self.partners = partners or []
        # 昼の見直しで印・主観勝率を書き換えたときの履歴。書き換える前の値を
        # 残し、朝の印と見直し後の印のどちらが当たったかを後から比べられるようにする。
        # [{'at': ..., 'trigger': ..., 'reason': ..., 'marks_before': [...],
        #   'win_probabilities_before': {...}}, ...]
        self.revisions = revisions or []
        # 朝の予想が「このレースは見送り」と判断した理由（2026-10-27 ユーザー承認）。
        # 入っていれば、直前検算は実オッズが規律を満たしても買い目を出さない
        # （bet_builder.build_bets）。それまでは note に「見送り寄り」と書いても
        # 買い目は規律だけで決まり、鎌倉記念・ミズナラ盃で勝負度Bの買い目が出ていた。
        self.skip_reason = (skip_reason or '').strip() or None
        # 無印にした理由（2026-11-11 ユーザー承認）。印も partners も付けずに下げた馬の
        # [{'umaban': 13, 'reason': '...', 'loss_date': '2026/07/30'}, ...]。
        # 前走などの負けを理由にするときは loss_date にその走りの日付を書く。
        # make_bets.py --show がカードの近走から着差・馬場・距離を引いて並べ、
        # 着差1.5秒未満や条件違いなら知らせる（unmarked_check.py）。
        # 理由を note の地の文に埋めると、着差の数字や条件を書かないまま切る形が
        # 注意点に2度昇格させても止まらなかった（検証ノート 2026-11-09週：深掘り10件中8件）。
        self.unmarked = unmarked or []
        # 勝率を動かした理由の区分（2026-11-11 ユーザー承認）。win_probabilities に書いた馬ごとの
        # [{'umaban': 13, 'category': '馬場', 'direction': '+', 'strength': 2, 'reason': '...'}, ...]。
        # 1頭に複数行でよく、主な理由を先頭に置く。区分は WIN_REASON_CATEGORIES。
        # direction・strength は 2026-12-14〜の任意欄（古いファイルには無い）。後で「どの区分の理由が
        # 市場に勝っているか」を測るための欄（reason_check.py）。欠けは make_bets.py --show が知らせる。
        self.win_reasons = win_reasons or []
        # 展開の分岐（2026-12-01 ユーザー指示「なんとかしろ」）。本線・速い・遅いの3つを
        # [{'case': '本線', 'leader': [2], 'favored': [11, 6], 'note': '...'}, ...] で書く。
        # note の地の文に分岐を書かせていたが、片側（たいてい「速くなれば差し」）だけで、
        # 逃げ馬が行けない／遅くなる側や、そこで浮く馬が印に入らない外れが5週続いた
        # （検証ノート 2026-11-30週：深掘り9件中7件）。点検は pace_check.py。
        self.pace_scenarios = pace_scenarios or []
        # 事実の表の大事な行を「見たが勝率を動かさない」と書く欄（2026-12-22）。
        # [{'umaban': 5, 'fact': '乗り替わり', 'reason': '...'}, ...]。fact は FACT_KINDS。点検は facts_check.py。
        self.fact_checks = fact_checks or []

        if org not in self.ORGS:
            raise BetsError(f'org は {"／".join(self.ORGS)} のいずれかです: {org}')
        if confidence is not None and confidence not in CONFIDENCE_LEVELS:
            raise BetsError(f'勝負度は A/B/C のいずれかです: {confidence}')
        if not re.fullmatch(r'\d{12}', self.race_id):
            raise BetsError(f'race_id は12桁の数字です: {race_id}')
        for umaban, prob in self.win_probabilities.items():
            if not 0.0 < prob < 1.0:
                raise BetsError(
                    f'{context_name(name)}の主観勝率が範囲外です'
                    f'（馬番{umaban}: {prob}）。0より大きく1未満で指定します')
        total = sum(self.win_probabilities.values())
        if total >= 1.0:
            raise BetsError(
                f'{context_name(name)}の主観勝率の合計が {total:.3f} で1.0以上です。'
                f'指定しなかった馬に配る余地がありません')

    # --- 印の参照 ---

    def horses_for(self, mark):
        """その印がついた馬番のリスト（△は複数ありうる）。"""
        return [m['umaban'] for m in self.marks if m['mark'] == mark]

    def mark_of(self, umaban):
        """馬番から印を引く。印が無ければ None（＝無印）。"""
        for m in self.marks:
            if m['umaban'] == umaban:
                return m['mark']
        return None

    @property
    def marked_horses(self):
        return {m['umaban'] for m in self.marks}

    @property
    def partner_pool(self):
        """買い目組み立て用の相手プール（優先順）。

        印馬（○▲△、序列順）を先に、次に中穴候補を分析シートに書かれた順で
        並べる。◎自身と重複した馬番は除く（軸と相手を兼ねない）。
        """
        axis = set(self.horses_for('◎'))
        pool = [u for mark in PARTNER_ORDER for u in self.horses_for(mark) if u not in axis]
        for p in self.partners:
            u = p['umaban']
            if u not in axis and u not in pool:
                pool.append(u)
        return pool

    @property
    def horses_in_bets(self):
        """買い目に1度でも登場する馬番。"""
        return {h for bet in self.bets for h in bet.horses}

    def start_datetime(self, day):
        """発走時刻を JST の datetime にする。時刻が無ければ None。"""
        if not self.start_time:
            return None
        try:
            hour, minute = (int(x) for x in self.start_time.split(':'))
        except ValueError:
            return None
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=JST)

    def to_dict(self):
        return {
            'race_id': self.race_id,
            'org': self.org,
            'name': self.name,
            'venue': self.venue,
            'race_no': self.race_no,
            'start_time': self.start_time,
            'confidence': self.confidence,
            'subjective_hit_rate': self.subjective_hit_rate,
            'win_probabilities': self.win_probabilities or None,
            'marks': self.marks,
            'partners': self.partners,
            'bets': [b.to_dict() for b in self.bets],
            'note': self.note,
            **({'revisions': self.revisions} if self.revisions else {}),
            **({'skip_reason': self.skip_reason} if self.skip_reason else {}),
            **({'unmarked': self.unmarked} if self.unmarked else {}),
            **({'win_reasons': self.win_reasons} if self.win_reasons else {}),
            **({'pace_scenarios': self.pace_scenarios} if self.pace_scenarios else {}),
            **({'fact_checks': self.fact_checks} if self.fact_checks else {}),
        }


class BetSheet:
    """1日分の買い目ファイル全体。"""

    def __init__(self, date, races, generated_at=None, source='cowork'):
        self.date = date                      # datetime.date
        self.races = races
        self.generated_at = generated_at
        self.source = source

    def to_dict(self):
        return {
            'date': self.date.isoformat(),
            'generated_at': self.generated_at,
            'source': self.source,
            'races': [r.to_dict() for r in self.races],
        }


# ----------------------------------------------------------------------
# 読み込み
# ----------------------------------------------------------------------

def _require(obj, key, context):
    if key not in obj:
        raise BetsError(f'{context} に "{key}" がありません')
    return obj[key]


REVISION_KEYS = ('at', 'trigger', 'reason', 'marks_before')


def _parse_revisions(raw, context):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BetsError(f'{context}: revisions はリストです')
    for i, rev in enumerate(raw, 1):
        for key in REVISION_KEYS:
            _require(rev, key, f'{context}の見直し{i}件目')
    return raw


def _parse_skip_reason(raw, context):
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise BetsError(f'{context}: skip_reason は文字列です（見送りにした理由を一言）')
    return raw


LOSS_DATE_RE = re.compile(r'\d{4}[/-]?\d{2}[/-]?\d{2}')


def _parse_unmarked(raw, context):
    """unmarked（無印にした理由）を読む。loss_date は YYYY/MM/DD・YYYY-MM-DD・YYYYMMDD。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BetsError(f'{context}: unmarked はリストです（[{{"umaban": 13, "reason": "..."}}]）')
    out = []
    for u in raw:
        if not isinstance(u, dict):
            raise BetsError(f'{context}: unmarked の各要素は {{"umaban", "reason"}} の形です')
        entry = {'umaban': int(_require(u, 'umaban', f'{context}の無印')),
                 'reason': str(u.get('reason', ''))}
        loss_date = u.get('loss_date')
        if loss_date:
            if not LOSS_DATE_RE.fullmatch(str(loss_date)):
                raise BetsError(f'{context}の無印{entry["umaban"]}: loss_date は日付です'
                                f'（YYYY/MM/DD）: {loss_date}')
            entry['loss_date'] = str(loss_date)
        out.append(entry)
    return out


# コース適性 は 2026-12-15〜（docs/コース特性.md の「重視する資質」と馬の実績が合う／合わない材料。枠は含めない）。
WIN_REASON_CATEGORIES = ('馬場', '展開', '条件', 'コース適性', '相手', '騎手陣営', '状態', '不利', 'その他')

# 向き（direction）と強さ（strength）は 2026-12-14〜（docs/決定ログ.md「材料に向きと強さを足す」）。
# 任意欄：書いていない古いファイルもそのまま読める。欠けは make_bets.py --show が知らせる（reason_check.py）。
WIN_REASON_DIRECTIONS = {'+': '+', '-': '-', '上げ': '+', '下げ': '-', 1: '+', -1: '-'}
WIN_REASON_STRENGTHS = (1, 2, 3)


def _parse_direction(raw, where):
    key = raw
    if isinstance(raw, str):
        key = raw.strip()
        key = {'＋': '+', '－': '-', '−': '-'}.get(key, key)
    elif isinstance(raw, bool):
        key = None
    try:
        return WIN_REASON_DIRECTIONS[key]
    except (KeyError, TypeError):
        raise BetsError(f'{where}: direction は "+"（上げ）か "-"（下げ）です: {raw}')


def _parse_strength(raw, where):
    if isinstance(raw, bool):
        raise BetsError(f'{where}: strength は 1・2・3 のどれかです: {raw}')
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise BetsError(f'{where}: strength は 1・2・3 のどれかです: {raw}')
    if value != raw and str(value) != str(raw).strip():
        raise BetsError(f'{where}: strength は 1・2・3 のどれかです: {raw}')
    if value not in WIN_REASON_STRENGTHS:
        raise BetsError(f'{where}: strength は 1・2・3 のどれかです: {raw}')
    return value


def _parse_win_reasons(raw, context):
    """win_reasons（勝率を動かした理由の区分）を読む。category は WIN_REASON_CATEGORIES のどれか。

    direction（"+"/"-"）と strength（1〜3）は任意。書いてあれば形を確かめて残す。
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BetsError(f'{context}: win_reasons はリストです'
                        '（[{"umaban": 13, "category": "馬場", "direction": "+", "strength": 2, "reason": "..."}]）')
    out = []
    for w in raw:
        if not isinstance(w, dict):
            raise BetsError(f'{context}: win_reasons の各要素は {{"umaban", "category", "reason"}} の形です')
        umaban = int(_require(w, 'umaban', f'{context}の勝率理由'))
        where = f'{context}の勝率理由{umaban}'
        category = _require(w, 'category', where)
        if category not in WIN_REASON_CATEGORIES:
            raise BetsError(f'{where}: category は '
                            f'{"／".join(WIN_REASON_CATEGORIES)} のいずれかです: {category}')
        entry = {'umaban': umaban, 'category': category}
        if w.get('direction') is not None:
            entry['direction'] = _parse_direction(w['direction'], where)
        if w.get('strength') is not None:
            entry['strength'] = _parse_strength(w['strength'], where)
        entry['reason'] = str(w.get('reason', ''))
        out.append(entry)
    return out


FACT_KINDS = ('乗り替わり', '馬場', '斤量', 'ブリンカー')


def _parse_fact_checks(raw, context):
    """fact_checks（事実の表を見たが勝率を動かさない理由）を読む。fact は FACT_KINDS のどれか。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BetsError(f'{context}: fact_checks はリストです'
                        '（[{"umaban": 5, "fact": "乗り替わり", "reason": "..."}]）')
    out = []
    for f in raw:
        if not isinstance(f, dict):
            raise BetsError(f'{context}: fact_checks の各要素は {{"umaban", "fact", "reason"}} の形です')
        umaban = int(_require(f, 'umaban', f'{context}の事実の確認'))
        fact = _require(f, 'fact', f'{context}の事実の確認{umaban}')
        if fact not in FACT_KINDS:
            raise BetsError(f'{context}の事実の確認{umaban}: fact は {"／".join(FACT_KINDS)} のいずれかです: {fact}')
        out.append({'umaban': umaban, 'fact': fact, 'reason': str(f.get('reason') or '')})
    return out


PACE_CASES = ('本線', '速い', '遅い')


def _parse_pace_scenarios(raw, context):
    """pace_scenarios（展開の分岐）を読む。case は PACE_CASES のどれか。

    形だけを確かめる。3つそろっているか・浮く馬が印にいるかは pace_check.py が見る
    （古い買い目ファイルや書きかけを読めなくしないため）。
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BetsError(f'{context}: pace_scenarios はリストです'
                        '（[{"case": "本線", "leader": [2], "favored": [11, 6], "note": "..."}]）')
    out = []
    for sc in raw:
        if not isinstance(sc, dict):
            raise BetsError(f'{context}: pace_scenarios の各要素は {{"case", "leader", "favored", "note"}} の形です')
        case = _require(sc, 'case', f'{context}の展開の分岐')
        if case not in PACE_CASES:
            raise BetsError(f'{context}の展開の分岐: case は {"／".join(PACE_CASES)} のいずれかです: {case}')
        try:
            leader = [int(n) for n in sc.get('leader') or []]
            favored = [int(n) for n in sc.get('favored') or []]
        except (TypeError, ValueError):
            raise BetsError(f'{context}の展開の分岐（{case}）: leader・favored は馬番のリストです')
        out.append({'case': case, 'leader': leader, 'favored': favored,
                    'note': str(sc.get('note', ''))})
    return out


def parse_sheet(payload):
    """辞書を BetSheet にする。契約違反はここで全部はじく。"""
    from datetime import date as _date

    raw_date = _require(payload, 'date', '買い目ファイル')
    try:
        day = _date.fromisoformat(raw_date)
    except ValueError:
        raise BetsError(f'date は YYYY-MM-DD 形式です: {raw_date}')

    races = []
    for i, raw in enumerate(_require(payload, 'races', '買い目ファイル'), 1):
        context = f'{i}件目のレース'
        marks = []
        for m in raw.get('marks', []):
            mark = _require(m, 'mark', f'{context}の印')
            if mark not in MARK_ORDER:
                raise BetsError(f'{context}: 知らない印です {mark}（{"".join(MARK_ORDER)} のいずれか）')
            steps = [int(s) for s in m.get('steps', [])]
            for s in steps:
                if s not in STEPS:
                    raise BetsError(f'{context}の{mark}: 知らない手順番号です {s}'
                                    '（第1章の1〜7のいずれか）')
            entry = {'mark': mark, 'umaban': int(_require(m, 'umaban', f'{context}の印'))}
            if steps:
                entry['steps'] = steps
            marks.append(entry)

        partners = [
            {'umaban': int(_require(p, 'umaban', f'{context}の中穴候補')),
             'reason': p.get('reason', '')}
            for p in raw.get('partners', [])
        ]

        bets = [
            Bet(_require(b, 'type', f'{context}の買い目'),
                _require(b, 'horses', f'{context}の買い目'),
                b.get('stake', 100))
            for b in raw.get('bets', [])
        ]

        races.append(RaceBets(
            race_id=_require(raw, 'race_id', context),
            name=raw.get('name', ''),
            start_time=raw.get('start_time'),
            marks=marks,
            partners=partners,
            bets=bets,
            confidence=raw.get('confidence'),
            subjective_hit_rate=raw.get('subjective_hit_rate'),
            win_probabilities=raw.get('win_probabilities'),
            venue=raw.get('venue'),
            race_no=raw.get('race_no'),
            note=raw.get('note', ''),
            # 既定は中央。**このリポジトリが先に中央だけで動いていたので、
            # org の無い過去の買い目ファイルはすべて中央である。**
            org=raw.get('org', 'jra'),
            revisions=_parse_revisions(raw.get('revisions'), context),
            skip_reason=_parse_skip_reason(raw.get('skip_reason'), context),
            unmarked=_parse_unmarked(raw.get('unmarked'), context),
            win_reasons=_parse_win_reasons(raw.get('win_reasons'), context),
            pace_scenarios=_parse_pace_scenarios(raw.get('pace_scenarios'), context),
            fact_checks=_parse_fact_checks(raw.get('fact_checks'), context),
        ))

    return BetSheet(
        date=day,
        races=races,
        generated_at=payload.get('generated_at'),
        source=payload.get('source', 'cowork'),
    )


def sheet_path(day):
    return os.path.join(BETS_DIR, f'{day.isoformat()}.json')


def load_sheet(day):
    """その日の買い目ファイルを読む。無ければ None（＝朝タスクが届いていない）。"""
    path = sheet_path(day)
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return parse_sheet(json.load(f))


def save_sheet(sheet):
    path = sheet_path(sheet.date)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(sheet.to_dict(), f, ensure_ascii=False, indent=2)
        f.write('\n')
    return path


def save_check_result(day, payload):
    """検算の記録を残す。あとで「規律が実際に効いたか」を検証するため。"""
    path = os.path.join(CHECKS_DIR, f'{day.isoformat()}.json')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    history = []
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            history = json.load(f)
    history.append(payload)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(history, f, ensure_ascii=False, indent=2)
        f.write('\n')
    return path


def mark_last_check_mailed(day, kind):
    """直近の検算の記録に、その回に送ったメールの種類を書き足す。

    記録は送信より先に保存する（送信に失敗しても検算の記録を失わないため）ので、
    送れたことを確かめてから後で足す。次の回が「同じメールの繰り返しか」の判断に使う。
    """
    path = os.path.join(CHECKS_DIR, f'{day.isoformat()}.json')
    with open(path, encoding='utf-8') as f:
        history = json.load(f)
    history[-1]['mail'] = kind
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(history, f, ensure_ascii=False, indent=2)
        f.write('\n')


def load_checks(day):
    """その日の検算の記録を、古い順にすべて返す（無ければ空）。"""
    path = os.path.join(CHECKS_DIR, f'{day.isoformat()}.json')
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def load_last_check(day):
    """当日の直前検算のうち直近1回分を返す（記録が無ければNone）。

    直前検算は1日に複数回走る。その回のあいだで買い目が変わったかを
    比較するために、new_checkが上書きする前の「前回の記録」を読む
    （2026-09-16、買い目が変わったのにメールが「問題なし」としか
    言わなかった件への対応）。
    """
    path = os.path.join(CHECKS_DIR, f'{day.isoformat()}.json')
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        history = json.load(f)
    return history[-1] if history else None


def load_prestart_snapshots(day):
    """レースごとに「発走前の最後の検算」を返す（{race_id: 保存済みの1レース分 + checked_at}）。

    発走後の検算はオッズを取りに行かない（odds_meta.skipped）ので、bet_odds が空になる。
    報告ページ（report_md / report_html）がそれをそのまま描くと、買い目の表が空になり
    「購入したのに何も買っていない」ように見えていた（2026-11-22 マイルCSで発覚、
    11/3 以降の土日に毎回起きていた）。発走済みのレースは、購入を決めた時点＝発走前の
    最後の検算のオッズで見せるために使う。保存データ自体は書き換えない。
    """
    path = os.path.join(CHECKS_DIR, f'{day.isoformat()}.json')
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as f:
        history = json.load(f)
    latest = {}
    for entry in history:
        for race in entry.get('races') or []:
            if (race.get('odds_meta') or {}).get('skipped'):
                continue
            latest[str(race.get('race_id'))] = dict(race, checked_at=entry.get('checked_at'))
    return latest
