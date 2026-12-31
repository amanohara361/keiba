#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""その日の出馬表データを集めて data/cards/YYYY-MM-DD.json にする。

**方針B（朝タスクのクラウド化）の取得側。判断は一切しない。**

  GitHub Actions（ここ）          Claude のセッション（判断側）
  JRA公式→スポーツナビ→netkeiba    netkeiba には届かない（JRA公式は届く）
  の順に読む                       ので、ここが作れない日は自分で回せる
  事実を集める・機械的に絞る        7ステップで印を打つ
  ↓                                ↓
  data/cards/YYYY-MM-DD.json ─読む→ data/bets/YYYY-MM-DD.json
                                    ↓
                            直前検算（check.py）が読む

分担線は予想メソッド 第14章がすでに引いている。1次スクリーニングは
「出馬表・クラス・頭数・オッズの概況のみで**機械的に**候補を絞り込む」と
書かれており、除外条件も優先度の上下も条文になっている。ここはそのまま実装できる。
2次選別（7ステップ本分析）は判断なので手を出さない。

このファイルが集めるのは、第2章の減点方式チェックリストと第8章の7つの視点が
必要とする事実である。前走着順・距離の延長短縮・騎手の乗り替わり・休み明けの
期間・脚質（通過順）・昇級初戦かどうか・前走がローカル場か——これらは
すべて1頭あたり1ページ（競走成績）から取れる。

外部ライブラリは使わない。
"""

import argparse
import json
import logging
import os
import re
import sys
import time
from datetime import date, datetime, timedelta

import bets
import form as form_module

logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
logger = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.abspath(__file__))
CARDS_DIR = os.path.join(ROOT, 'data', 'cards')

RACE_LIST_URL = 'https://race.netkeiba.com/top/race_list_sub.html?kaisai_date={ymd}'

VENUES = {
    '01': '札幌', '02': '函館', '03': '福島', '04': '新潟', '05': '東京',
    '06': '中山', '07': '中京', '08': '京都', '09': '阪神', '10': '小倉',
}

# 中央のローカル場。第2章の「前走ローカル場」判定に使う。
LOCAL_VENUES = {'小倉', '福島', '新潟', '函館', '札幌', '中京'}

# netkeiba のクラス表示アイコン。2026-08-09の実物で確認した対応。
#
# **16〜18は重賞ではなくクラス**である。ここを重賞と読み違えると、
# 浜名湖特別（2勝クラス）がG2に化けて1次スクリーニングを素通りする。
# 実際に一度そうなった。番号の意味は推測せず、実物を見て決めること。
#   3 → レパードS・CBC賞（本物のGIII）
#   5 → UHB賞（オープン特別）
#   16 → 佐渡S（3勝クラス）  17 → 浜名湖特別・驀進特別（2勝クラス）
#   18 → 石狩特別（1勝クラス）
# 知らない番号は None にする（重賞に化けるより、印が付かないほうが安全）。
GRADE_ICONS = {'1': 'G1', '2': 'G2', '3': 'G3', '4': '重賞', '5': 'OP',
               '15': 'L', '16': '3勝', '17': '2勝', '18': '1勝'}

# クラス表示は Icon_GradePos01 が付いた方。同じ塊にもう1つ
# Icon_GradeType13（別の意味の印）が入るので、位置で選び分ける。
GRADE_PATTERN = r'Icon_GradeType(\d+)\s+Icon_GradePos01'

REQUEST_INTERVAL = 1.0
HORSE_INTERVAL = 1.5

# 1次スクリーニングを通す候補の上限。2次選別で2〜5レースに絞るので、
# その倍ほど渡しておけば足りる。増やすほど取得が重くなる。
DEFAULT_CANDIDATES = 6

EXIT_OK = 0
EXIT_ERROR = 1


class CardError(RuntimeError):
    pass


# ----------------------------------------------------------------------
# その日のレース一覧
# ----------------------------------------------------------------------

def _blocks(page, marker='RaceList_DataItem'):
    """目印で切り分ける。入れ子の構造に依存しない。

    netkeiba は div の階層をよく変えるが、race_id を持つ塊が
    レース1つに対応するという関係は変わらない。
    """
    parts = page.split(marker)
    return parts[1:] if len(parts) > 1 else []


def parse_race_list(page):
    """その日の全レースを返す。

    race_id の12桁から場・回・日・R が引けるので、HTMLの見た目に依存する
    項目（レース名・発走時刻・距離）だけを緩く拾う。
    """
    races = []
    seen = set()
    for block in _blocks(page):
        found = re.search(r'race_id=(\d{12})', block)
        if not found:
            continue
        race_id = found.group(1)
        if race_id in seen:
            continue
        seen.add(race_id)

        text = form_module.strip_tags(block)
        name = re.search(r'class="ItemTitle"[^>]*>\s*([^<]+?)\s*<', block)
        start = re.search(r'(\d{1,2}:\d{2})', text)
        # 「芝1200m」「芝・右 1200m」「ダ・左1800m」など書き方に揺れがある。
        course = re.search(r'(芝|ダート|ダ|障)[・\s右左直外内]{0,6}(\d{3,4})\s*m', text)
        turn = re.search(r'(?:芝|ダート|ダ|障)\s*・?\s*(右|左|直線?)', text)
        field = re.search(r'(\d{1,2})\s*頭', text)
        grade = re.search(GRADE_PATTERN, block)

        surface = course.group(1) if course else None
        if surface == 'ダ':
            surface = 'ダート'

        races.append({
            'race_id': race_id,
            'venue': VENUES.get(race_id[4:6], race_id[4:6]),
            'race_no': int(race_id[10:12]),
            'name': name.group(1).strip() if name else '',
            'start_time': start.group(1) if start else None,
            'surface': surface,
            'distance': int(course.group(2)) if course else None,
            'turn': turn.group(1) if turn else None,
            'field_size': int(field.group(1)) if field else None,
            'grade': GRADE_ICONS.get(grade.group(1)) if grade else None,
        })
    races.sort(key=lambda r: (r['venue'], r['race_no']))
    return races


def fetch_race_list(day, opener=None, fallback=None, first=None):
    """その日の全レース。

    first は netkeiba より先に試す取り先の並び（[(名前, fetch(day)), ...]。実運用では main() が
    JRA公式 → スポーツナビを渡す。2026-12-16〜）。fallback は netkeiba で読めなかったときの予備。
    どちらも既定は None（テストが知らないうちに外へ出ていかないように）。
    """
    errors = []
    for label, fetch in first or []:
        try:
            races = fetch(day)
        except Exception as exc:
            races = []
            errors.append(f'{label}: {exc}')
        if races:
            return races
        logger.warning('%s のレース一覧を %s で読めませんでした（%s）', day, label,
                       errors[-1] if errors else '0件')
    try:
        page = form_module._fetch(
            RACE_LIST_URL.format(ymd=day.strftime('%Y%m%d')), opener=opener)
        races = parse_race_list(page)
        error = None if races else '開催が無い日かページ構造の変更'
    except form_module.FormError as exc:
        races, error = [], str(exc)
    if not races and fallback:
        logger.warning('%s のレース一覧を netkeiba で読めませんでした（%s）。スポーツナビで読みます', day, error)
        try:
            races = fallback(day)
        except Exception as exc:
            logger.warning('スポーツナビでもレース一覧を読めませんでした: %s', exc)
    if not races:
        raise CardError(f'{day} のレース一覧を読めませんでした（{"; ".join(errors + [str(error)])}）')
    return races


# ----------------------------------------------------------------------
# 1次スクリーニング（第14章・機械的な絞り込み）
# ----------------------------------------------------------------------

# 上位クラスほど条件好転・危険な人気馬の判定がしやすい（第14章）
SENIOR_CLASSES = ('G1', 'G2', 'G3', '重賞', 'L')
JUNIOR_CLASSES = ('未勝利', '1勝')


def race_class(race):
    """クラスを判定する。アイコンを優先し、無ければレース名から読む。

    特別戦（浜名湖特別など）は名前にクラスが入らないので、アイコンが
    唯一の手がかりになる。逆に「3歳以上2勝クラス」のような名前の
    レースは名前から読める。"""
    if race.get('grade'):
        return race['grade']
    name = race.get('name') or ''
    for keyword, label in [('新馬', '新馬'), ('未勝利', '未勝利'),
                           ('1勝クラス', '1勝'), ('2勝クラス', '2勝'),
                           ('3勝クラス', '3勝'), ('オープン', 'OP')]:
        if keyword in name:
            return label
    return None


def screen(race, odds_view=None):
    """第14章の1次スクリーニングを機械的にあてる。

    条文をそのまま写しただけで、上乗せはしていない。点数の重みだけは
    条文に無いので決めたが、除外条件（新馬・障害）は点数と関係なく効く。
    """
    name = race.get('name') or ''
    klass = race_class(race)
    reasons = []

    # --- 除外条件（該当すれば無条件で不採用）---
    if race.get('surface') == '障' or '障害' in name:
        return {'excluded': '障害レース（メソッドが平地競走を前提にしている）',
                'score': 0, 'reasons': [], 'race_class': klass}
    if klass == '新馬' or ('新馬' in name and '2歳' in name):
        return {'excluded': '2歳新馬戦（情報不足のため無理に買わない）',
                'score': 0, 'reasons': [], 'race_class': klass}

    score = 0

    # --- 優先度を上げる材料 ---
    if klass in SENIOR_CLASSES:
        score += 3
        reasons.append(f'{klass}（データが厚く条件好転・危険な人気馬を判定しやすい）')
    elif klass in ('OP', '3勝'):
        score += 2
        reasons.append(f'{klass}クラス（上位クラス）')

    # 中央のレース名には競走条件が入らない（「京成杯AH」「ローズS」）。出馬表の
    # 競走条件（conditions.parse_terms）を優先し、読めなかったときだけ名前に頼る。
    terms = race.get('conditions') or {}
    handicap = (terms.get('weight_rule') == 'ハンデ') if terms.get('weight_rule') else ('ハンデ' in name)
    female_only = terms['female_only'] if terms.get('female_only') is not None else ('牝' in name)
    if handicap:
        score += 1
        reasons.append('ハンデ戦（第13章の高配当条件）')
    if female_only and klass in SENIOR_CLASSES:
        score += 1
        reasons.append('牝馬限定重賞（第5章・第9章が働きやすい）')

    # --- 優先度を下げる材料 ---
    if klass in JUNIOR_CLASSES:
        score -= 2
        reasons.append(f'{klass}（戦績が薄く比較材料に乏しい）')

    if odds_view:
        favourite = odds_view.get('favourite')
        if favourite is not None and favourite < 1.5:
            score -= 3
            reasons.append(f'1番人気が{favourite}倍の圧倒的人気'
                           '（第8章「1倍台の圧倒的1番人気は見送り」）')
        spread = odds_view.get('spread')
        if spread is not None and spread <= 3.0 and (favourite or 0) >= 3.0:
            score += 2
            reasons.append(f'上位人気が割れている（1〜5番人気の差 {spread}倍）')

    return {'excluded': None, 'score': score, 'reasons': reasons, 'race_class': klass}


def odds_view(race_id, opener=None, official=None):
    """単勝オッズの概況。1次スクリーニングが見るのはここまで。

    official は JRA 公式の単勝（`official(race_id)` が jra_official.parse_win の形を返す。実運用では
    main() が jra_official.fetch_win_once を渡す。2026-12-16〜）。JRA は土曜のレースを金曜の夜から、
    日曜のレースを土曜の夜から前日発売していて、前夜のカードの時刻には発売中のオッズが出ている
    （12-11 21:26 の netkeiba は30レースとも middle だった）。まだ発売していないレースは JRA 公式の
    オッズのページに無いので、netkeiba（予想オッズ）に回る。既定は None（netkeiba だけ）。
    """
    import odds as odds_module
    table = None
    if official:
        try:
            parsed = official(race_id)
            table = {'status': 'jra_official',
                     'official_datetime': (f"{bets.now_jst().date().isoformat()} "
                                           f"{parsed['updated'].replace('時', ':').replace('分', '')}"
                                           if parsed.get('updated') else None),
                     'odds': odds_module.tables_from_jra_official(parsed)['単勝']}
            if not odds_module.win_odds_table(table['odds']):
                table = None
        except Exception as exc:
            logger.info('%s の単勝を JRA公式で読めませんでした（%s）。netkeiba で読みます', race_id, exc)
            table = None
    if table is None:
        try:
            table = odds_module.fetch(race_id, '単勝', opener=opener)
        except Exception as exc:
            logger.warning('%s の単勝オッズを取得できませんでした: %s', race_id, exc)
            return None

    # 取消馬の除外と人気の取り出しは odds.py が既に持っている。
    win = odds_module.win_odds_table(table.get('odds') or {})
    if not win:
        return None

    ordered = sorted(odds for odds, _ in win.values())
    top = ordered[:5]
    return {
        'status': table.get('status'),
        'official_datetime': table.get('official_datetime'),
        'favourite': ordered[0],
        # 1〜5番人気の開き。小さいほど「割れている」（第14章）。
        'spread': round(top[-1] - top[0], 1) if len(top) > 1 else None,
        'win_odds': {umaban: odds for umaban, (odds, _) in sorted(win.items())},
        'ninki': {umaban: ninki for umaban, (_, ninki) in sorted(win.items()) if ninki},
    }


def select_candidates(races, limit=DEFAULT_CANDIDATES):
    """点数の高い順に候補を選ぶ。最終的に2〜5に絞るのは2次選別（人の判断）。"""
    alive = [r for r in races if not r['screening']['excluded']]
    alive.sort(key=lambda r: (-r['screening']['score'], r['start_time'] or ''))
    return alive[:limit]


# ----------------------------------------------------------------------
# 候補レースの詳細
# ----------------------------------------------------------------------

class NetkeibaBreaker:
    """db.netkeiba が続けて取れなければ、その回は叩くのをやめる（2026-12-16〜）。

    12-16 に db.netkeiba が Actions からトップページまで 403（CloudFront の遮断）になった。
    遮断の最中に1頭2ページずつ・前走の相手まで叩き続けると、遮断を長引かせかねない。
    続けて LIMIT 頭失敗したら、残りの馬は netkeiba に行かず予備（スポーツナビ）だけを使う。
    """
    LIMIT = 3

    def __init__(self):
        self.fails = 0

    @property
    def tripped(self):
        return self.fails >= self.LIMIT

    def ok(self):
        self.fails = 0

    def fail(self):
        self.fails += 1
        if self.fails == self.LIMIT:
            logger.warning('db.netkeiba が続けて%d頭取れませんでした。この回は netkeiba に行かず、'
                           '予備（スポーツナビ）だけで近走・血統を埋めます', self.LIMIT)


def _netkeiba_horse(horse_id, opener, interval, sleep):
    """db.netkeiba の競走成績と血統（別ページに分かれている。2026-08-11に確認）。"""
    sleep(interval)
    results_page = form_module._fetch(form_module.RESULT_URL.format(horse_id=horse_id), opener=opener)
    going_record = form_module.parse_going_record(results_page)
    recent = form_module.parse_recent_runs(results_page)
    sleep(interval)
    return {'going_record': going_record,
            'going_record_by_surface': form_module.parse_going_by_surface(results_page), 'recent': recent,
            'pedigree': form_module.fetch_pedigree(horse_id, opener=opener)}


def _entries_from(race_id, sources):
    """出馬表を、並べた取り先の順に読む。どれも読めなければ最後の例外を投げる。"""
    last = None
    for label, fetch in sources:
        try:
            entries = fetch(race_id)
        except Exception as exc:
            last = exc
            logger.warning('%s の出馬表を %s で読めませんでした（%s）', race_id, label, exc)
            continue
        if entries:
            return entries
        logger.warning('%s の出馬表が %s で0頭でした', race_id, label)
    if last:
        raise last
    return {}


def build_entries(race_id, opener=None, interval=HORSE_INTERVAL, sleep=time.sleep, day=None,
                  fallback=None, breaker=None, entries_fallback=None,
                  entries_first=None, horse_first=None):
    """出走各馬の事実を集める。評価はしない。

    取り先は「entries_first / horse_first → netkeiba → 予備（entries_fallback / fallback）」の順。
    実運用では main() が JRA公式 → スポーツナビを first に渡し、netkeiba は最後になる（2026-12-16〜）。
    horse_first は [(名前, fetch(horse_id))]。fetch は {recent, going_record, pedigree} を返す。
    fallback は netkeiba の成績・血統が取れなかった馬の予備（`fallback(horse_id)`）。
    既定はどれも None（netkeiba だけ）で、テストが知らないうちに外へ出ていかないようにしている。
    """
    breaker = breaker or NetkeibaBreaker()
    sources = list(entries_first or [])
    sources.append(('netkeiba', lambda rid: form_module.fetch_entries(rid, opener=opener)))
    if entries_fallback:
        sources.append(('sportsnavi', entries_fallback))
    entries = _entries_from(race_id, sources)
    out = []
    for umaban in sorted(entries):
        entry = dict(entries[umaban])
        entry['umaban'] = umaban
        jra_pedigree = entry.pop('pedigree', None)   # 出馬表に載っていた血統（JRA公式・スポーツナビ）
        errors = {}

        def netkeiba(horse_id):
            if breaker.tripped:
                raise form_module.FormError('db.netkeiba が続けて取れないため、この回は取りに行っていません')
            try:
                got = _netkeiba_horse(horse_id, opener, interval, sleep)
            except Exception:
                breaker.fail()
                raise
            breaker.ok()
            return got

        horse_sources = list(horse_first or []) + [('netkeiba', netkeiba)]
        if fallback:
            horse_sources.append(('sportsnavi', fallback))
        entry.update({'going_record': {}, 'recent': [], 'pedigree': jra_pedigree or {}, 'error': None})
        for label, fetch in horse_sources:
            if not entry.get('horse_id'):
                break
            try:
                if label != 'netkeiba':
                    sleep(interval)
                got = fetch(entry['horse_id'])
            except Exception as exc:
                errors[label] = str(exc)
                continue
            entry.update(got)
            if label != 'netkeiba':
                entry['source'] = 'jra' if label == 'jra' else label
            if label == 'sportsnavi':
                # 馬場別の度数は data_jra で馬場が分かった JRA のレースだけで数えているので、一部だけ。
                entry['going_record_partial'] = True
                if not entry['recent']:
                    # スポーツナビは地方の走りを載せない。0走は「新馬」とも「地方から来た馬」とも
                    # 読めるので、取れたことにしない（12-13 のベストグリーンは地方5走が0走になった）。
                    entry['error'] = ('予備（スポーツナビ）で0走。スポーツナビは地方の走りを載せないので、'
                                      '新馬でなければ近走は要確認')
            break
        else:
            # error は今までどおり netkeiba の失敗の文言。ほかの取り先の失敗は {名前}_error に残る。
            entry['error'] = errors.get('netkeiba') or '; '.join(errors.values()) or '馬の番号が無い'
            logger.warning('%s の戦績を取得できませんでした: %s', entry.get('name'), entry['error'])
        for label, message in errors.items():
            entry[f'{label}_error'] = message
        if not entry['pedigree'] and jra_pedigree:
            entry['pedigree'] = jra_pedigree
        out.append(entry)
    past = attach_equipment_and_training(race_id, out, opener=opener, interval=interval,
                                         sleep=sleep)
    attach_prev_opponents(out, past, opener=opener, interval=interval, sleep=sleep, day=day,
                          breaker=breaker)
    attach_jra_laps(out)
    return out


def attach_kaiko(race, day):
    """重賞の回顧（data/kaiko/）を各馬に entries[].kaiko として付ける（2026-12-31 ユーザー依頼）。

    近走5走より前の回顧も含めて全部。手元のファイルを読むだけで、付け損ねてもカード作りは止めない。
    """
    try:
        import kaiko
        return kaiko.attach(race, day.isoformat())
    except Exception as exc:
        logger.warning('重賞の回顧を付けられませんでした: %s', exc)
        return 0


def attach_unlucky(race, day):
    """前走が「不利の重なった負け」（data/unlucky/）の馬に entries[].unlucky を付ける（2026-12-31 ユーザー依頼）。

    手元のファイルを読むだけで、付け損ねてもカード作りは止めない。印・勝率には使わない。
    """
    try:
        import unlucky
        return unlucky.attach(race, day.isoformat())
    except Exception as exc:
        logger.warning('不利の重なった負けを付けられませんでした: %s', exc)
        return 0


def attach_jra_laps(entries):
    """近走のうちGⅠ（JRA公式の各馬ラップがあるレース）に recent[].lap を付ける（2026-12-22 ユーザー承認）。

    data/jra_laps/ は jra_laps.yml が GⅠの翌日に作る。取りに行かず、手元のファイルを読むだけ。
    付け損ねてもカード作りは止めない。
    """
    try:
        import jra_laps
        return jra_laps.attach(entries)
    except Exception as exc:
        logger.warning('各馬ラップを付けられませんでした: %s', exc)
        return 0


# ----------------------------------------------------------------------
# 前走の相手のその後（2026-11-09 ユーザー承認）
# ----------------------------------------------------------------------
# 前走の着順だけでは、そのレースの相手が強かったのか弱かったのかが分からない
# （第2章「着差・メンバーレベルとセットで評価する」）。カードにその材料が無く、
# 判断側はメンバーレベルを測れていなかった。前走で上位に来た相手が、その後
# どう走ったかを事実として付ける。点数化はしない（判断は印付けの側）。
# 外部のAI検証記事（2019〜2023年・約21万頭）で最も効いた項目とされたもの。
# 回収率で効くかは確かめられていないので、入れた後の週次レビューで見る。
# 取得量を抑えるため、前走だけ・相手は自分を除く上位3頭まで（ユーザー了承）。
PREV_OPPONENTS = 3
# 相手の競走成績を直近何走まで読むか。「その後」（前走から今回まで。多くは1〜3走）に加えて
# 「それまで」（前走より前）も同じページから拾うので、5走では前走より前が切れやすい。
# ページは1回取るだけなので、読む行数を増やしても通信は増えない（2026-12-11）。
OPPONENT_RUNS = 10


def _later_runs(runs, after_date, before_date=None):
    """相手の競走成績から、前走の日付より後・対象日より前の走りだけを古い順に返す。

    before_date を切るのは、カードを後から作り直したときに対象レースそのもの
    （同じ前走の馬どうしが今回も同じレースに出ることは多い）や当日の別レースの
    結果が混ざらないようにするため。定時の作成は前夜なので本来は入らない。
    """
    later = [r for r in runs if after_date < (r.get('date') or '')
             and (before_date is None or (r.get('date') or '') < before_date)]
    later.reverse()
    return [{k: r.get(k) for k in ('date', 'race', 'field_size', 'ninki', 'rank')}
            for r in later]


def _earlier_runs(runs, prev_date):
    """相手の競走成績から、前走の日付より前の走りだけを古い順に返す（2026-12-11）。

    相手がその後まだ走っていないと「その後」では格を測れない（2026-10 末の2歳重賞は
    12月の時点で大半が未出走だった）。そのときは、前走の時点で相手が何を勝ってきたかで測る。
    """
    earlier = [r for r in runs if (r.get('date') or '') and r['date'] < prev_date]
    earlier.reverse()
    return [{k: r.get(k) for k in ('date', 'race', 'field_size', 'ninki', 'rank')}
            for r in earlier]


def _gap(time_a, time_b):
    a, b = _seconds(time_a), _seconds(time_b)
    if a is None or b is None:
        return None
    return round(a - b, 1)


def attach_prev_opponents(entries, past, opener=None, interval=HORSE_INTERVAL,
                          sleep=time.sleep, day=None, breaker=None):
    """各馬に prev_opponents を付ける。前走がJRAでなければ None。取れなければ error を残す。

    prev_opponents = {
        race_id, date, self_rank, self_time,
        opponents: [{rank, name, horse_id, gap_to_self, later_runs:[...], earlier_runs:[...]}],
        later_starts, later_wins, later_top3,   # 相手全員の「その後」の合計
        earlier_starts, earlier_wins,           # 相手全員の「前走より前」の合計
    }
    gap_to_self は 相手のタイム − 自分のタイム（秒）。マイナスなら相手が先着。
    """
    before = day.strftime('%Y/%m/%d') if day else None
    results = {}     # 同じ前走の馬が複数いても結果ページは1回だけ取る
    horse_runs = {}  # 同じ相手も1回だけ

    def result_of(race_id):
        if race_id not in results:
            if breaker is not None and breaker.tripped:
                return form_module.FormError('db.netkeiba が続けて取れないため、この回は取りに行っていません')
            try:
                sleep(interval)
                results[race_id] = form_module.fetch_result_horses(race_id, opener=opener)
            except Exception as exc:
                logger.warning('前走 %s の結果を取得できませんでした: %s', race_id, exc)
                results[race_id] = exc
                if breaker is not None:
                    breaker.fail()
        return results[race_id]

    def runs_of(horse_id):
        # db.netkeiba が続けて落ちている回は、相手の戦績を取りに行かない（取れなかった＝None）。
        if breaker is not None and breaker.tripped:
            return None
        if horse_id not in horse_runs:
            try:
                sleep(interval)
                page = form_module._fetch(
                    form_module.RESULT_URL.format(horse_id=horse_id), opener=opener)
                horse_runs[horse_id] = form_module.parse_recent_runs(page, limit=OPPONENT_RUNS)
                if breaker is not None:
                    breaker.ok()
            except Exception as exc:
                # 近走を JRA公式から読むようになり、db.netkeiba に行くのはここだけになった（2026-12-16〜）。
                # 遮断中に相手を1頭ずつ叩き続けないよう、失敗はここでも数える。
                logger.warning('相手 %s の戦績を取得できませんでした: %s', horse_id, exc)
                horse_runs[horse_id] = None
                if breaker is not None:
                    breaker.fail()
        return horse_runs[horse_id]

    for entry in entries:
        entry['prev_opponents'] = None
        info = (past or {}).get(entry['umaban'])
        if not info or info.get('horse_id') != entry.get('horse_id'):
            continue
        race_id = info.get('prev_race_id')
        if not form_module.is_jra_race_id(race_id):
            continue      # 新馬・地方・海外の前走は netkeiba の結果ページが無い
        result = result_of(race_id)
        if isinstance(result, Exception):
            entry['prev_opponents'] = {'race_id': race_id, 'error': str(result)}
            continue
        horses = result['horses']
        me = next((h for h in horses if h['horse_id'] == entry.get('horse_id')), None)
        if me is None:
            # 前走で中止・除外だと結果の着順に居ない。推測で埋めない。
            entry['prev_opponents'] = {'race_id': race_id,
                                       'error': '前走の着順に見当たりません（中止・除外など）'}
            continue
        rivals = [h for h in horses if h['horse_id'] != me['horse_id']][:PREV_OPPONENTS]
        opponents = []
        for rival in rivals:
            runs = runs_of(rival['horse_id']) if rival['horse_id'] else None
            later = (_later_runs(runs, result['date'], before)
                     if runs is not None and result['date'] else None)
            earlier = (_earlier_runs(runs, result['date'])
                       if runs is not None and result['date'] else None)
            opponents.append({
                'rank': rival['rank'], 'name': rival['name'], 'horse_id': rival['horse_id'],
                'gap_to_self': _gap(rival['time'], me['time']),
                # None は「取れなかった」、[] は「その後まだ走っていない」。
                'later_runs': later,
                # None は「取れなかった」、[] は「前走が初出走」（新馬戦など）。
                'earlier_runs': earlier,
            })
        known = [r for o in opponents for r in (o['later_runs'] or [])]
        prior = [r for o in opponents for r in (o['earlier_runs'] or [])]
        entry['prev_opponents'] = {
            'race_id': race_id, 'date': result['date'],
            'self_rank': me['rank'], 'self_time': me['time'],
            'opponents': opponents,
            'later_starts': len(known),
            'later_wins': sum(1 for r in known if r.get('rank') == 1),
            'later_top3': sum(1 for r in known if isinstance(r.get('rank'), int)
                              and r['rank'] <= 3),
            'earlier_starts': len(prior),
            'earlier_wins': sum(1 for r in prior if r.get('rank') == 1),
        }


def all_female(entries):
    """出走全頭が牝馬か。牝馬限定戦の予備の目印にする。

    正は出馬表の競走条件（conditions.female_only）。そちらが読めなかったときの
    予備として残す。性別が1頭でも読めなければ None（分からない）を返し、推測で埋めない。
    """
    if not entries:
        return None
    sexes = [e.get('sex') for e in entries]
    if any(s is None for s in sexes):
        return None
    return all(s == '牝' for s in sexes)


def blinker_change(now, prev):
    """今回と前走のブリンカーから変化を言う。どちらかが分からなければ None。"""
    if now is None or prev is None:
        return None
    if now and not prev:
        return 'on'
    if prev and not now:
        return 'off'
    return 'same'


def attach_equipment_and_training(race_id, entries, opener=None,
                                  interval=HORSE_INTERVAL, sleep=time.sleep):
    """第1章 手順2の材料のうち、機械で取れるもの（装備・追い切り）を各馬に付ける。

    厩舎コメントそのものはプレミアム会員向けで取れない（form.py 参照）。
    取れなかった項目は None のまま残す（推測で埋めない。第12章）。
    """
    for entry in entries:
        # 今回のブリンカーは JRA公式の出馬表にも載る（2026-12-16〜）。netkeiba の馬柱が読めれば上書きする。
        entry.update({'blinker': entry.get('blinker'), 'blinker_prev': None, 'blinker_change': None,
                      'blinker_last_jra': None, 'oikiri': None})

    try:
        sleep(interval)
        past = form_module.fetch_past_table(race_id, opener=opener)
    except Exception as exc:
        logger.warning('%s の馬柱を取得できませんでした: %s', race_id, exc)
        past = {}

    prev_tables = {}

    def blinker_in(other_race_id, horse_id):
        # 同じ過去レースの馬柱は1回だけ取る（同じ前走の馬が多い）。
        if other_race_id not in prev_tables:
            try:
                sleep(interval)
                prev_tables[other_race_id] = form_module.fetch_past_table(
                    other_race_id, opener=opener)
            except Exception as exc:
                logger.warning('過去走 %s の馬柱を取得できませんでした: %s', other_race_id, exc)
                prev_tables[other_race_id] = {}
        for other in prev_tables[other_race_id].values():
            if other.get('horse_id') == horse_id:
                return other['blinker']
        return None

    for entry in entries:
        info = past.get(entry['umaban'])
        if not info or info.get('horse_id') != entry.get('horse_id'):
            continue
        entry['blinker'] = info['blinker']
        prev_id = info.get('prev_race_id')
        if form_module.is_jra_race_id(prev_id):
            entry['blinker_prev'] = blinker_in(prev_id, entry['horse_id'])
            entry['blinker_change'] = blinker_change(entry['blinker'], entry['blinker_prev'])
            continue
        # 前走が地方・海外なら装備は分からない（地方のページは装備を出さない）。
        # 代わりに馬柱に載る過去走から直近のJRA戦を探して比べる。**前走との比較ではない**ので
        # blinker_prev / blinker_change には入れず、何走前かを付けて別の欄に置く。
        for runs_back, other_id in enumerate(info.get('past_race_ids') or [], start=1):
            if runs_back == 1 or not form_module.is_jra_race_id(other_id):
                continue
            then = blinker_in(other_id, entry['horse_id'])
            entry['blinker_last_jra'] = {
                'runs_back': runs_back, 'race_id': other_id, 'blinker': then,
                'change': blinker_change(entry['blinker'], then)}
            break

    try:
        sleep(interval)
        oikiri = form_module.fetch_oikiri(race_id, opener=opener)
    except Exception as exc:
        logger.warning('%s の追い切りを取得できませんでした: %s', race_id, exc)
        oikiri = {}
    for entry in entries:
        entry['oikiri'] = oikiri.get(entry['umaban'])
    # 馬柱は前走の race_id を持っている。前走の相手を追う処理が同じページを
    # 取り直さなくて済むように返す。
    return past


# 「僅差ライバル」の条件（2026-09-27 ユーザー承認）。直近の同条件レースで、
# 今回オッズが半分以下の馬と互角に走っていた馬を拾う。判断はしない。
RIVAL_MAX_GAP = 0.2      # 秒。相手より遅くてもこの差まで（先着はすべて含む）
RIVAL_MIN_RATIO = 2.0    # 今回の単勝が相手の何倍以上か
RIVAL_DAYS = 120         # 比べるレースの新しさ
RIVAL_DIST_TOL = 200     # 距離の許容差（m）
# 相手は今回の人気上位この頭数に限る。「人気馬と互角なのに人気が無い」だけを拾う。
# 2026-08-15〜09-27の96レースで、絞らない場合は1着8（見込み5.1）・3着内率は
# 同じオッズ帯と同じだったが、上位3頭に絞ると1着7（見込み3.2）・単勝回収率178%。
# 8通り試した中の1つなので、数週分たまったら見直す（docs/決定ログ.md）。
RIVAL_VS_TOP = 3


def _seconds(text):
    m = re.match(r'^(?:(\d+):)?(\d+)\.(\d)$', (text or '').strip())
    if not m:
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2)) + int(m.group(3)) / 10


def close_rivals(race, day):
    """直近の同条件レースで、今回の人気上位3頭（かつ2倍以上人気）と0.2秒差以内だった馬を拾う。

    2026-09-27 スプリンターズSの1着ピューロマジック（17倍）はセントウルSで
    ◎フリッカージャブ（7倍）と0.1秒差、3着サウンドモリアーナ（27倍）は
    キーンランドCで○パンジャタワー（5倍）に先着していた。着差ほど実力差が
    無いのにオッズが開いている馬で、判断側（朝タスク）に吟味させるための材料。
    1頭につき、差が最も小さかった1件だけを返す。
    """
    odds = {int(k): v for k, v in ((race.get('odds') or {}).get('win_odds') or {}).items()}
    surface, distance = race.get('surface'), race.get('distance')
    if not odds or not distance:
        return []
    shared = {}
    for entry in race.get('entries') or []:
        for run in entry.get('recent') or []:
            seconds = _seconds(run.get('time'))
            try:
                ran = datetime.strptime(run.get('date') or '', '%Y/%m/%d').date()
            except ValueError:
                continue
            if (seconds is None or not str(run.get('rank')).isdigit()
                    or (day - ran).days > RIVAL_DAYS
                    or run.get('surface') != surface
                    or abs((run.get('distance') or 0) - distance) > RIVAL_DIST_TOL):
                continue
            # 同じ日に同じ名前のレースは何鞍もある（「2歳新馬」「1勝クラス」）。
            # 名前と日付だけで突き合わせると、別の場の別のレースを同じレースとして
            # 比べてしまう（2026-11-28 京都2歳S：中山芝1800と阪神芝2000の新馬戦で -9.5秒）。
            # 開催（「4中山8」）とレース番号も鍵に入れる。
            key = (run['date'], run.get('meeting'), run.get('race_no'), run.get('race') or '')
            shared.setdefault(key, []).append((entry['umaban'], entry.get('name'), seconds))

    favourites = set(sorted(odds, key=odds.get)[:RIVAL_VS_TOP])
    best = {}
    for (ran, _meeting, _race_no, name), runners in shared.items():
        for horse, rival in ((a, b) for a in runners for b in runners if a is not b):
            if horse[0] not in odds or rival[0] not in favourites:
                continue
            if odds[horse[0]] < odds[rival[0]] * RIVAL_MIN_RATIO:
                continue
            gap = round(horse[2] - rival[2], 1)
            if gap > RIVAL_MAX_GAP:
                continue
            if horse[0] in best and best[horse[0]]['gap'] <= gap:
                continue
            best[horse[0]] = {
                'umaban': horse[0], 'name': horse[1], 'odds': odds[horse[0]],
                'vs_umaban': rival[0], 'vs_name': rival[1], 'vs_odds': odds[rival[0]],
                'date': ran, 'race': name, 'gap': gap,
            }
    return sorted(best.values(), key=lambda r: (r['gap'], r['umaban']))


# 逃げ候補一覧の下書き（予想メソッド 第1章 手順4。2026-11-24 ユーザー承認）。
#
# 朝の手順は「近5走のうち2走以上で先頭〜2番手」の馬を候補にしていたが、
# 2026-08-09〜11-23 の中央191レースで、実際に初角を先頭で通った馬の4割を
# 一覧から落としていた（拾えたのは60%、一覧は平均3.4頭）。直近3走の初角位置を
# 新しい順に 3:2:1 で重み付けして上位5頭を取ると 82%（前半・後半とも同じ水準）。
# 重みは合わせ込んでいない。距離延長（1200以下から）とブリンカー着用は、拾った馬が
# 実際に前へ行った割合が全馬の平均とほぼ同じだったので順位には入れず、注記だけにする。
# 根拠：data/review/pace_candidates_backtest_2026-11-24.md、docs/決定ログ.md 2026-11-24。
PACE_WEIGHTS = (3, 2, 1)
PACE_TOP = 5
PACE_SHORT_DISTANCE = 1200


def _first_corner(passing):
    m = re.match(r'^\s*(\d+)', str(passing or ''))
    return int(m.group(1)) if m else None


def pace_score(entry):
    """直近3走の初角位置（0＝先頭、1＝最後方）の重み付き平均。材料が無ければ None。"""
    total = weight_sum = 0.0
    for weight, run in zip(PACE_WEIGHTS, (entry.get('recent') or [])[:len(PACE_WEIGHTS)]):
        pos = _first_corner(run.get('passing'))
        size = run.get('field_size')
        if not pos or not isinstance(size, int) or size < 2:
            continue
        total += weight * min(pos - 1, size - 1) / (size - 1)
        weight_sum += weight
    return round(total / weight_sum, 3) if weight_sum else None


def pace_notes(race, entry):
    """順位には入れない注記（前へ行く可能性の材料）。"""
    notes = []
    recent = entry.get('recent') or []
    last = recent[0] if recent else {}
    distance = race.get('distance')
    if (last.get('distance') and distance and last['distance'] <= PACE_SHORT_DISTANCE
            and distance > last['distance']):
        notes.append(f"{last['distance']}からの距離延長")
    if entry.get('blinker_change') == 'on':
        notes.append('ブリンカー着用')
    return notes


def pace_candidates(race, top=PACE_TOP):
    """逃げ候補一覧の下書き。判断はしない（誰がハナかは朝の手順4で決める）。

    top: 重み付き初角位置の上位 top 頭（同点は馬番順）。
    watch: 上位の外で、注記（距離延長・ブリンカー着用）が付いた馬。
    unknown: 近3走に通過順が無い馬（新馬・地方/海外帰りなど）。朝に個別に判断する。
    """
    rows, unknown = [], []
    for entry in race.get('entries') or []:
        row = {
            'umaban': entry.get('umaban'),
            'name': entry.get('name'),
            'first_corners': [
                f"{_first_corner(run.get('passing'))}/{run.get('field_size')}"
                for run in (entry.get('recent') or [])[:len(PACE_WEIGHTS)]
                if _first_corner(run.get('passing'))
            ],
            'score': pace_score(entry),
            'notes': pace_notes(race, entry),
        }
        (unknown if row['score'] is None else rows).append(row)
    rows.sort(key=lambda r: (r['score'], r['umaban'] or 0))
    return {
        'method': '直近3走の初角位置（0＝先頭、1＝最後方）を新しい順に3:2:1で重み付けした平均の小さい順',
        'top': rows[:top],
        'watch': [r for r in rows[top:] if r['notes']],
        'unknown': unknown,
    }


def build_card(day, limit=DEFAULT_CANDIDATES, opener=None, sleep=time.sleep,
               with_entries=True, fallback=None, list_fallback=None, entries_fallback=None,
               list_first=None, conditions_first=None, entries_first=None, horse_first=None,
               odds_first=None):
    """fallback は build_entries と同じ（`fallback(horse_id, day)` の形で渡す。既定は None）。

    list_fallback・entries_fallback はレース一覧・出馬表の予備（snavi_card。既定は None）。
    *_first は netkeiba より先に試す取り先（2026-12-16〜。main() が JRA公式 → スポーツナビを渡す）。
      list_first・entries_first・horse_first は [(名前, fetch)]。horse_first の fetch は (horse_id, day)。
      conditions_first は fetch(race_id)。競走条件（牝馬限定・斤量の決め方・回り・内外）を返す。
      odds_first は単勝の概況の取り先（odds_view の official）。
    """
    import conditions as conditions_module
    breaker = NetkeibaBreaker()

    races = fetch_race_list(day, opener=opener, fallback=list_fallback, first=list_first)
    logger.info('%s: %dレースを一覧しました', day, len(races))

    for race in races:
        sleep(REQUEST_INTERVAL)
        view = None
        if not (race.get('surface') == '障' or '新馬' in (race.get('name') or '')):
            view = odds_view(race['race_id'], opener=opener, official=odds_first)
            # 競走条件（牝馬限定・ハンデ）は1次スクリーニングの加点に使うので、先に読む。
            # 予備経路（db.netkeiba.com）は候補に絞ってから当たる。
            sleep(REQUEST_INTERVAL)
            race['conditions'] = None
            if conditions_first:
                try:
                    race['conditions'] = conditions_first(race['race_id'])
                except Exception as exc:
                    logger.warning('%s の競走条件を JRA公式で読めませんでした: %s', race['race_id'], exc)
            if not race['conditions']:
                try:
                    race['conditions'] = conditions_module.fetch(race['race_id'], fallback=False)
                except Exception as exc:
                    logger.warning('%s の競走条件を取得できませんでした: %s', race['race_id'], exc)
                    race.pop('conditions')
            if race.get('turn') is None and (race.get('conditions') or {}).get('turn'):
                race['turn'] = race['conditions']['turn']   # JRA公式の一覧には回りが無い
        race['odds'] = view
        race['screening'] = screen(race, view)

    candidates = select_candidates(races, limit)
    logger.info('1次スクリーニング通過: %s',
                ', '.join(f"{r['venue']}{r['race_no']}R {r['name']}" for r in candidates))

    for race in candidates:
        race['candidate'] = True
        if not (race.get('conditions') or {}).get('going'):
            try:
                # db.netkeiba の予備は確定した馬場を読むためのもの。前夜（まだ走っていない日）は
                # 読んでも馬場が無いので行かない（遮断中の db を空振りで叩かない。2026-12-16）。
                fetched = conditions_module.fetch(race['race_id'], fallback=day <= bets.now_jst().date())
                # 先に読んだ競走条件（JRA公式）は残し、馬場・コース区分など足りない項目だけ埋める。
                merged = dict(race.get('conditions') or {})
                merged.update({k: v for k, v in fetched.items()
                               if v is not None and merged.get(k) is None})
                race['conditions'] = merged
            except Exception as exc:
                logger.warning('%s の馬場を取得できませんでした: %s', race['race_id'], exc)
                race.setdefault('conditions', None)
        if with_entries:
            race['entries'] = build_entries(
                race['race_id'], opener=opener, sleep=sleep, day=day, breaker=breaker,
                fallback=(lambda horse_id: fallback(horse_id, day)) if fallback else None,
                entries_fallback=entries_fallback, entries_first=entries_first,
                horse_first=[(label, (lambda f: lambda horse_id: f(horse_id, day))(fetch))
                             for label, fetch in horse_first or []])
            if race.get('field_size') is None and race['entries']:
                race['field_size'] = len(race['entries'])   # スポーツナビの一覧には頭数が無い
            race['all_female'] = all_female(race['entries'])
            race['close_rivals'] = close_rivals(race, day)
            race['pace_candidates'] = pace_candidates(race)
            attach_kaiko(race, day)
            attach_unlucky(race, day)

    if with_entries:
        # 手順2の材料。重賞だけ、スポーツ紙の追い切り談話を各馬に付ける（comments.py）。
        import comments as comments_module
        comments_module.attach(candidates, day, fetch=(lambda url: form_module._fetch(url, opener=opener))
                               if opener else None, sleep=sleep)

    return {
        'date': day.isoformat(),
        'generated_at': bets.now_jst().isoformat(timespec='seconds'),
        'source': 'actions',
        'note': ('1次スクリーニングまでが機械の担当。2次選別（7ステップ）と印は'
                 '予想メソッド第14章に従って判断側が行う。'),
        'races': races,
    }


def sportsnavi_fallback():
    """build_card の予備（スポーツナビ）。data_jra の索引は使うときに1回だけ作る。"""
    import snavi_horse
    index = {}

    def fallback(horse_id, day):
        if 'v' not in index:
            index['v'] = snavi_horse.LocalIndex(day)
        return snavi_horse.card_fallback(horse_id, day, index['v'])
    return fallback


def save_card(card):
    os.makedirs(CARDS_DIR, exist_ok=True)
    path = os.path.join(CARDS_DIR, f"{card['date']}.json")
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(card, f, ensure_ascii=False, indent=1)
        f.write('\n')
    return path


# 前夜に走らせるので、日付を指定しなければ「次の開催日」を対象にする。
# 夕方以降なら翌日、そうでなければ当日。この1行の規則で全部の呼ばれ方を賄える。
#   21:07 金 → 翌日=土 ／ 01:07 土 → 当日=土
#   07:00 土（取り直し）→ 当日=土 ／ 21:07 土 → 翌日=日
# 分岐をワークフロー側の if に置くと、手動実行でその枝を通れず、
# 定時実行でしか動かないコードが本番の経路に残る。
EVENING_HOUR = 18


def target_day(now=None):
    now = now or bets.now_jst()
    day = now.date()
    return day + timedelta(days=1) if now.hour >= EVENING_HOUR else day


def card_age_hours(day, now=None):
    """保存済みカードが何時間前のものか。無ければ None。"""
    card = load_card(day)
    if not card or not card.get('generated_at'):
        return None
    try:
        made = datetime.fromisoformat(card['generated_at'])
    except ValueError:
        return None
    now = now or bets.now_jst()
    return (now - made).total_seconds() / 3600.0


def newly_empty(old, new):
    """前のカードでは埋まっていたのに、新しいカードで空になった欄の表示名。

    欄の空き具合は card_health と同じ物差しで測る。前のカードが無ければ空のリスト。
    """
    import card_health
    if not old:
        return []
    before = {p['key'] for p in card_health.check(old)}
    after = new.get('health')
    if after is None:
        after = card_health.check(new)
    return [p['label'] for p in after if p['key'] not in before]


def load_card(day):
    path = os.path.join(CARDS_DIR, f'{day.isoformat()}.json')
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return json.load(f)


# ----------------------------------------------------------------------
# 調査（推測で正規表現をいじる前に、生のページを見る）
# ----------------------------------------------------------------------

def probe_list(day):
    page = form_module._fetch(RACE_LIST_URL.format(ymd=day.strftime('%Y%m%d')))
    print(f'取得サイズ: {len(page)} 文字')
    for marker in ['RaceList_DataItem', 'race_id=', 'ItemTitle',
                   'Icon_GradeType', 'RaceList_Itemtime', 'ItemLong']:
        print(f'  {marker}: {page.count(marker)} 箇所')

    blocks = _blocks(page)
    print(f'\n--- 1レース目の生HTML（先頭1200文字）---')
    print(blocks[0][:1200] if blocks else '(切り分けできませんでした)')

    # グレードアイコンの意味は推測できない。実物のマークアップを見る。
    shown = 0
    for block in blocks:
        if 'Icon_GradeType' not in block:
            continue
        title = re.search(r'class="ItemTitle"[^>]*>\s*([^<]+?)\s*<', block)
        icons = re.findall(r'<span[^>]*Icon_GradeType[^>]*>.*?</span>', block, re.S)
        print(f'\n--- {title.group(1) if title else "?"} のアイコン ---')
        for icon in icons:
            print(' ', icon.strip()[:200])
        shown += 1
        if shown >= 6:
            break

    races = parse_race_list(page)
    print(f'\n--- パース結果 {len(races)}件（先頭5件）---')
    for race in races[:5]:
        print(json.dumps(race, ensure_ascii=False))

    missing = {}
    for key in ('name', 'start_time', 'surface', 'distance', 'field_size'):
        blank = [r['race_id'] for r in races if not r.get(key)]
        if blank:
            missing[key] = len(blank)
    print(f'\n読めなかった項目: {missing or "なし"}')


def probe_entries(race_id):
    """出馬表を読み、その先頭の馬について競走成績まで通しで確かめる。"""
    entries = form_module.fetch_entries(race_id)
    print(f'出馬表: {len(entries)}頭')
    for umaban in sorted(entries)[:5]:
        print(' ', umaban, json.dumps(entries[umaban], ensure_ascii=False))
    if not entries:
        print('出馬表を読めませんでした')
        return
    first = entries[sorted(entries)[0]]
    print(f"\n=== {first['name']}（{first['horse_id']}）の馬ページ ===")
    probe_horse(first['horse_id'])


def probe_entries_raw(race_id):
    """出馬表の生HTMLを見る。

    parse_entries は馬体重（weight/weight_diff）しか読んでおらず、斤量は
    読んでいない（2026-09-20、ユーザーから「斤量は取れるはずでは」と
    指摘を受けて判明）。同じページに載っているはずの斤量セルのクラス名を
    推測で正規表現化する前に、まず実物を見る
    （決定ログ「ページ構造は推測せず、Actions の probe で実物を見る」）。
    """
    page = form_module._fetch(form_module.SHUTUBA_URL.format(race_id=race_id))
    print(f'取得サイズ: {len(page)} 文字')
    rows = re.findall(r'<tr class="[^"]*HorseList[^"]*"[^>]*>(.*?)</tr>', page, re.S)
    print(f'HorseList行: {len(rows)} 件')
    if not rows:
        print('HorseList行が見つかりませんでした（ページ構造が変わった可能性）')
        return
    row = rows[0]
    classes = sorted(set(re.findall(r'<td[^>]*class="([^"]*)"', row)))
    print(f'\n1頭目の<td>クラス一覧: {classes}')
    print(f'\n1頭目の生HTML:\n{row[:4000]}')
    # 手順2の材料（装備・追い切り）を本番と同じ経路で付けて並べる。
    # 装備マークの位置・追い切りの行の形は 2026-10-01 にこの probe で確かめた
    # （tests/fixtures/nk_shutuba_past_row_*.html・nk_oikiri_*.html）。
    entries = [dict(v, umaban=k) for k, v in sorted(form_module.fetch_entries(race_id).items())]
    attach_equipment_and_training(race_id, entries)
    print('\n=== 装備・追い切り（馬番 馬名: blinker 前走 変化 / 直近JRA戦 / 追い切り） ===')
    for e in entries:
        print(f"{e['umaban']} {e.get('name')}: {e['blinker']} {e['blinker_prev']} "
              f"{e['blinker_change']} / {e['blinker_last_jra']} / {e['oikiri']}")


def probe_horse_search(name):
    """馬名からnetkeibaのhorse_idを引けるか調べる。

    交流重賞に出走するJRA所属馬は、地方の公式データ（keiba.go.jp）には
    馬名しか無くhorse_idが載っていない。中央の出馬表（form_module.fetch_entries）
    はレースごとにしか引けないため、名前から検索する経路が要る。
    URLの形はまだ確認していないので、まずここで実物を見る
    （決定ログ「ページ構造は推測せず、Actions の probe で実物を見る」）。
    """
    import urllib.parse
    url = form_module.horse_search_url(name)
    page = form_module._fetch(url)
    print(f'取得サイズ: {len(page)} 文字')
    print(f'URL: {url}')
    for marker in ['/horse/', 'horse_list', 'No.', '該当', 'nowrap']:
        print(f'  {marker}: {page.count(marker)} 箇所')

    title = re.search(r'<title>(.*?)</title>', page, re.S)
    print(f'\ntitle: {title.group(1).strip() if title else "(なし)"}')

    canonical = re.search(r'<link[^>]*rel=["\']canonical["\'][^>]*href=["\']([^"\']+)', page)
    print(f'canonical: {canonical.group(1) if canonical else "(なし)"}')

    og_url = re.search(r'<meta[^>]*property=["\']og:url["\'][^>]*content=["\']([^"\']+)', page)
    print(f'og:url: {og_url.group(1) if og_url else "(なし)"}')

    # 検索結果一覧ページによく出る目印（1頭に絞れず候補が並ぶ形かどうか）
    for marker in ['db_h_race_results', 'RaceKind_result', 'horse_result', '該当馬', '件が該当']:
        print(f'  {marker}: {page.count(marker)} 箇所')

    ids = re.findall(r'/horse/(\d{10})/?["\'\s]', page)
    uniq = list(dict.fromkeys(ids))
    print(f'\n見つかった horse_id 候補: {len(uniq)}件')
    for hid in uniq[:10]:
        idx = page.find(hid)
        start = max(0, idx - 200)
        print(f'\n--- {hid} の前後400文字 ---')
        print(page[start:start + 400])


def probe_horse(horse_id):
    """馬の3ページを順に見て、パーサーが実際に読めるか確かめる。"""
    pages = {}
    for label, url in [('トップ', form_module.HORSE_URL),
                       ('競走成績', form_module.RESULT_URL),
                       ('血統', form_module.PED_URL)]:
        page = form_module._fetch(url.format(horse_id=horse_id))
        pages[label] = page
        print(f'\n=== {label}: {url.format(horse_id=horse_id)} ({len(page)}文字) ===')
        for name in re.findall(r'<table[^>]*class="([^"]*)"', page):
            print('  table:', name)

    print('\n--- パース結果 ---')
    runs = form_module.parse_recent_runs(pages['競走成績'])
    print(f'近走 {len(runs)}件:')
    for run in runs[:3]:
        print(' ', json.dumps(run, ensure_ascii=False))
    print('馬場別:', json.dumps(
        form_module.parse_going_record(pages['競走成績']), ensure_ascii=False))
    print('血統:', json.dumps(
        form_module.parse_pedigree(pages['血統']), ensure_ascii=False))


# ----------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description='当日の出馬表データを集める')
    sub = parser.add_subparsers(dest='command')

    build = sub.add_parser('build', help='カードを作る')
    build.add_argument('--date',
                       help='対象日 (YYYY-MM-DD)。既定は次の開催日（夕方以降なら翌日）')
    build.add_argument('--limit', type=int, default=DEFAULT_CANDIDATES,
                       help=f'詳細を集める候補レース数（既定{DEFAULT_CANDIDATES}）')
    build.add_argument('--no-entries', action='store_true',
                       help='一覧とスクリーニングまでで止める（動作確認用）')
    build.add_argument('--skip-if-fresh', type=float, metavar='時間',
                       help='この時間以内に作ったカードがあれば何もしない。'
                            '定時実行を二重にかけても取得が二度走らないようにする')

    probe = sub.add_parser('probe', help='ページ構造を調べる')
    probe.add_argument('target',
                       choices=['list', 'entries', 'entries-raw', 'horse', 'horse-search'])
    probe.add_argument('value',
                       help='list なら YYYY-MM-DD、entries/entries-raw なら race_id、'
                            'horse なら horse_id、horse-search なら馬名')

    args = parser.parse_args(argv)

    if args.command == 'probe':
        if args.target == 'list':
            probe_list(date.fromisoformat(args.value))
        elif args.target == 'entries':
            probe_entries(args.value)
        elif args.target == 'entries-raw':
            probe_entries_raw(args.value)
        elif args.target == 'horse-search':
            probe_horse_search(args.value)
        else:
            probe_horse(args.value)
        return EXIT_OK

    day = date.fromisoformat(args.date) if getattr(args, 'date', None) else target_day()

    # 定時実行を二重にかけておくための逃げ道。1本目が済んでいれば2本目は何もしない。
    # 前夜に作れば遅延は無害なので、朝に間に合わないという事故を構造的に消せる。
    if args.skip_if_fresh:
        age = card_age_hours(day)
        if age is not None and age <= args.skip_if_fresh:
            logger.info('%s のカードは%.1f時間前に作成済みです。何もしません。', day, age)
            return EXIT_OK

    try:
        # 取り先は JRA公式 → スポーツナビ → netkeiba（2026-12-16、ユーザー「公式から取れるならそっちが上」）。
        # netkeiba にしか無いもの（追い切り・前走の装備・前走の相手のその後）だけを netkeiba から読む。
        import jra_card
        import jra_official
        import snavi_card
        card = build_card(day, limit=args.limit, with_entries=not args.no_entries,
                          list_first=[('jra', jra_card.fetch_race_list),
                                      ('sportsnavi', snavi_card.fetch_race_list)],
                          conditions_first=jra_card.fetch_conditions,
                          odds_first=jra_official.fetch_win_once,
                          entries_first=[('jra', jra_card.fetch_entries),
                                         ('sportsnavi', snavi_card.fetch_entries)],
                          horse_first=[('jra', jra_card.card_horse),
                                       ('sportsnavi', sportsnavi_fallback())])
    except (CardError, form_module.FormError) as exc:
        # FormError はレース一覧の取得失敗（再試行しても取れなかった）。
        # 以前は CardError しか捕まえず、トレースバックで落ちていた（2026-11-08 添削 H2）。
        logger.error('%s', exc)
        return EXIT_ERROR

    # 欄の空き具合（2026-11-14）。書き方の変化で全部空になった欄を、カードに残して知らせる。
    # 直前検算がこれを読んでメールの件名に出す。カード作成自体は止めない。
    import card_health
    card['health'] = card_health.check(card)
    for line in card_health.format_problems(card['health']):
        logger.warning('%s', line)

    # 作り直しで中身が痩せるなら、前のカードを残す（2026-12-12）。
    # 03:07 の予備が14:45まで遅れて当日に走り、db.netkeiba の 403 で近走・血統が
    # 全部空のカードを、前夜の埋まったカードの上に書いてしまった。
    worse = newly_empty(load_card(day), card)
    if worse:
        logger.warning('作り直したカードは %s が空になったので、前のカードを残します。',
                       '・'.join(worse))
        print(f"## {day} のカードは作り直しませんでした（{'・'.join(worse)} が新たに空）")
        return EXIT_OK

    path = save_card(card)
    logger.info('カードを書き出しました: %s', path)

    candidates = [r for r in card['races'] if r.get('candidate')]
    print(f"## {day} のカード（全{len(card['races'])}レース / 候補{len(candidates)}）")
    print('')
    print('| 場 | R | レース | クラス | 点 | 判定 |')
    print('|---|---|---|---|---|---|')
    for race in card['races']:
        screening = race['screening']
        verdict = screening['excluded'] or ('候補' if race.get('candidate') else '—')
        print(f"| {race['venue']} | {race['race_no']} | {race['name']} "
              f"| {screening['race_class'] or ''} | {screening['score']} | {verdict} |")
    health = card_health.format_problems(card['health'])
    if health:
        print('')
        print('\n'.join(health))
    return EXIT_OK


if __name__ == '__main__':
    sys.exit(main())
