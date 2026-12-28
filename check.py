#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直前検算タスク（GitHub Actions から定刻に実行される）。

やること:
  1. その日の買い目ファイル（data/bets/YYYY-MM-DD.json）を読む
  2. 発走前のレースについて実オッズを取り直す
  3. 予想メソッド 第13章の規律を機械的にあてる
  4. 結果をメールで送り、data/checks/ に記録する

**朝の買い目が届いていなければ、それ自体を警報としてメールする。**
2026-08-01は朝07:21に予想が完成していたのに配信が20:30まで止まり、
13時間だれも気づかなかった。あの日に鳴るべきだったのがこの警報である。

印は打たない。判断には関与しない。算術と規則だけを担当する。
"""

import argparse
import itertools
import json
import logging
import os
import sys
from datetime import date, datetime, timedelta

import bets
import bet_builder
import bet_rebuild
import card_health
import conditions as conditions_module
import discipline
import form as form_module
import jra_official
import nar as nar_module
import odds as odds_module
import rank_probs
import report_html
import report_md
from mailer import Mailer

# bet_builder が組み立てを試す券種。単勝は odds.fetch_tables が常に足すので
# 明示しなくてよい。
# **2026-08-26に3連複を追加した。** 予想メソッド第13章「相手の広げ方」は
# 「3連複を組む際、3頭すべてを印馬から選ぶ構成は原則として避ける」「相手には
# 印を打たなかった中穴馬を最低1頭含める」と3連複の組み方を明示的に規定して
# いるのに、実装の候補に入っていなかった。馬連は1着2着を当てなければ0円で、
# 3着に来ても0円のため、検証ノートが記録する「印から2頭以上が3着内なのに
# 0円」（6鞍連続・買い目構成ミス率48%）を構造的に生んでいた。
BUILD_BET_TYPES = ('複勝', '馬連', 'ワイド', '3連複')

# 終了コードは「このジョブが役目を果たせたか」で決める。
#
# 「朝の買い目が無い」「発注を止めた」は、検知して知らせた時点で役目は果たしている。
# これを失敗扱いにすると買い目を出さない日は毎回赤くなり、本当の障害
# （SMTPが落ちた、netkeibaの構造が変わった）が同じ色に埋もれて気づけなくなる。
EXIT_OK = 0                # 検算完了・規律クリア
EXIT_NEEDS_ATTENTION = 3   # 要確認の事象を検知し、正常に通知した（ジョブは成功）
EXIT_ERROR = 1             # 知らせられなかった（送信失敗・設定不備）

# 同じ「問題なし」を続けて送らない間隔（分）。定時の検算どうしは最短でも1時間あくので、
# 定時の「問題なし」は消えない（2026-12-28）。
REPEAT_MAIL_MINUTES = 30

# 検算の記録に残す、その回に送ったメールの種類。
MAIL_ALERT = 'alert'      # 【要確認】
MAIL_CHANGED = 'changed'  # 買い目変更あり
MAIL_CLEAN = 'clean'      # 問題なし

# mailer など各モジュールのログを実行ログへ出す。
# これが無いとメール送信の成否が一切表示されず、SMTPが落ちても気づけない。
logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
logger = logging.getLogger(__name__)


def deliver(mailer, subject, body):
    """メールを送り、結果を必ず実行ログに残す。"""
    if not mailer.is_configured():
        logger.error('メールの認証情報が未設定です。GitHub Secrets を確認してください。')
        return False
    if not mailer.send(subject, body):
        logger.error('メール送信に失敗しました（件名: %s）', subject)
        return False
    logger.info('メールを送信しました（件名: %s）', subject)
    return True


def _clean_mail_is_repeat(history, verdicts, now):
    """いま「問題なし」を送ると、直前に送ったメールの繰り返しになるか。

    中央用（check.yml）と地方用（nar_check.yml）の検算は、どちらも全レースを見る。
    14:07 には両方が起動し、16時台は遅れた schedule の便が重なるので、同じ
    「問題なし」が数分差で2通届いていた（2026-12-26・27）。

    直前のメールが【要確認】なら、「問題なし」は解消の知らせなので繰り返しではない。
    対象レースが変わったときも、前のメールに載っていないレースがあるので送る。
    """
    last = next((e for e in reversed(history) if e.get('mail')), None)
    if last is None or last['mail'] == MAIL_ALERT:
        return False
    if {r['race_id'] for r in last['races']} != {v.race.race_id for v in verdicts}:
        return False
    elapsed = now - datetime.fromisoformat(last['checked_at'])
    return timedelta(0) <= elapsed <= timedelta(minutes=REPEAT_MAIL_MINUTES)


def resolve_now(override=None):
    """現在時刻を決める。

    CLAUDE.md の「現在時刻の確定」に対応する。GitHub Actions のランナーは
    毎回新しいコンテナで起動するため、Coworkで起きたような
    「システム時計が起動時刻で凍結する」事象は構造的に起こらない。
    それでも手動確認できるよう、上書きの口を用意しておく。
    """
    if override:
        return datetime.fromisoformat(override).replace(tzinfo=bets.JST)
    return datetime.now(bets.JST)


def _jra_odds_for(tables, numbers, bet_type):
    return odds_module.odds_for(tables.get(bet_type, {}), numbers, bet_type)


def _nar_odds_for(tables, numbers, bet_type):
    return nar_module.odds_for(tables, numbers, bet_type)


def _build_race_bets(race, tables, odds_for, win_table=None, withdrawn=None,
                     reference_odds=None):
    """race.bets/confidence を実オッズで確定する（bet_builder、第13章）。

    印は朝タスクが確定済み。ここが決めるのは買い目だけ（2026-08-14ユーザー承認）。
    毎回の検算ごとに最新の実オッズで組み直す（ロックしない・実オッズ優先の原則）。
    odds_for は (tables, numbers, bet_type) -> オッズ|None。中央・地方でtablesの
    形が違う（中央は券種ごとの表、地方は券種込みの1枚）ので、呼び出し側が
    _jra_odds_for / _nar_odds_for のどちらを渡すかで吸収する。

    戻り値は (bet_builder の説明文, 値付け済みオッズ)。説明文は
    その回だけの一時的な情報。**race.note には書かない。** race.note は
    朝タスクが書いた分析メモで、data/bets/ に永続化される。ここに毎回追記
    すると、検算が走るたびに同じ説明文が積み重なって無限に伸びる
    （2026-08-15、同じ「見送り」文言が3回連結される不具合で発覚）。

    値付け済みオッズは {券種: {"馬番-馬番": オッズ}}。bet_builder が
    `_build_candidates` / `_axis_hedge` で lookup を呼ぶたびに、None でない
    結果だけを貯める（2026-09-15、採用されなかった候補のオッズも
    data/checks/ に残すため）。
    """
    priced = {}

    def lookup(bet_type, horses):
        result = odds_for(tables, horses, bet_type)
        if result is not None:
            combo = '-'.join(str(h) for h in sorted(horses))
            priced.setdefault(bet_type, {})[combo] = result
        return result

    # win_table は {馬番: (単勝オッズ, 人気)}。bet_builder が Harville モデルで
    # 券種ごとの的中率を出すのに、出走全頭の勝率分布が要る（2026-08-26）。
    win_odds = {n: v[0] for n, v in (win_table or {}).items() if v and v[0]}
    # 実際に買う形は build_policy_bets（中央は◎単複の固定形、地方は買わない。2026-11-03）。
    # 従来の build_bets の結果は説明文に参考として入る。
    confidence, built_bets, note = bet_builder.build_policy_bets(race, lookup, win_odds,
                                                                 withdrawn=withdrawn)
    race.confidence = confidence
    race.bets = built_bets
    _price_axis_partner_pairs(race, lookup)
    _price_rebuild_pairs(race, lookup, win_odds, withdrawn, reference_odds)
    return note, priced


# ◎×partners の組を記録用に値付けする券種（2026-10-04〜）。
AXIS_PARTNER_BET_TYPES = ('ワイド', '馬連')


def _price_axis_partner_pairs(race, lookup):
    """◎×partners（中穴候補）の組のオッズも取って priced_odds に残す。**買い目は変えない。**

    bet_builder は相手を「印馬が先、partners が後」の順に取るので、印馬がいる限り
    ◎×partners の組は候補にならず、オッズも記録に残らなかった（2026-10-04 の
    バックテストで判明、data/review/wide_axis_backtest_2026-10-04.md）。
    「相手も期待値で選ぶべきでは」というユーザーの提案を、同じレースで今の方式と
    比べられるようにするための記録。lookup は値が取れた組だけを priced に貯める。
    """
    honmei = race.horses_for('◎')
    if not honmei:
        return
    axis = honmei[0]
    for partner in race.partners:
        umaban = partner.get('umaban')
        if umaban is None or umaban == axis:
            continue
        for bet_type in AXIS_PARTNER_BET_TYPES:
            lookup(bet_type, [axis, umaban])


def _price_rebuild_pairs(race, lookup, win_odds, withdrawn, reference_odds):
    """券種別の立て直し案（案1〜5、bet_rebuild）が要る組のオッズも priced_odds に残す。**買い目は変えない。**

    案4は◎以外の馬を軸にするので、◎軸の組しか値段を取らない今のままでは、週次レビューで
    「こう買っていたら」を再現できない（2026-12-14）。券種の表は取得済みなので、追加の通信は無い。
    仮想記録のための処理なので、失敗しても検算は止めない。
    """
    try:
        bet_rebuild.price_for_check(race, lookup, win_odds, withdrawn or (), reference_odds)
    except Exception:  # noqa: BLE001 - 仮想記録の値付けで本番の検算を止めない
        logger.exception('%s: 立て直し案の値付けに失敗しました（買い目には影響しません）',
                         getattr(race, 'race_id', '?'))


def fetch_entries_jra_first(race_id):
    """馬体重は JRA 公式を正本にし、取れなければ netkeiba の出馬表を読む（2026-11-28）。

    11-28 12:07 に netkeiba が 400 を返したとき、馬体重が空になって ±15kg の
    上乗せ取り消しが効かないまま買い目が出る状態だった。JRA 公式の単勝・複勝ページに
    馬体重も載っていて、単勝・複勝（odds.py）と同じ1ページを使い回す。
    """
    try:
        return jra_official.entries_from_win(jra_official.fetch_win_once(race_id))
    except jra_official.JraError as exc:
        logger.warning('%s の馬体重を JRA 公式から取得できませんでした（netkeiba で取り直します）: %s',
                       race_id, exc)
    return form_module.fetch_entries(race_id)


CARDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'cards')


def load_card_races(day):
    """その日の中央カード（data/cards/YYYY-MM-DD.json）を {race_id: レース} で返す。無ければ空。"""
    path = os.path.join(CARDS_DIR, f'{day.isoformat()}.json')
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    races = data.get('races', []) if isinstance(data, dict) else data
    return {str(r.get('race_id')): r for r in races if isinstance(r, dict)}


def fetch_conditions_jra_first(race_id, card_race=None):
    """馬場状態・天候は JRA 公式の馬場発表を正本にし、取れなければ netkeiba を読む（2026-11-28）。

    馬場発表は開催場ごと（芝・ダート別）なので、レースの芝ダと距離はカードから取る。
    未発表・芝ダ不明・JRA 公式に届かないときは netkeiba の出馬表に回る。
    netkeiba も駄目なら、JRA 公式で読めた分（天候など）だけ返す。
    """
    card_race = card_race or {}
    surface = card_race.get('surface')
    jra = {}
    try:
        jra = jra_official.going_for_race(jra_official.fetch_baba_once(), race_id, surface)
    except jra_official.JraError as exc:
        logger.warning('%s の馬場状態を JRA 公式から取得できませんでした: %s', race_id, exc)
    if jra.get('going'):
        return {'going': jra['going'], 'weather': jra.get('weather'),
                'surface': surface, 'distance': card_race.get('distance'),
                'source': 'jra_official'}
    try:
        return conditions_module.fetch(race_id)
    except conditions_module.ConditionsError as exc:
        logger.warning('%s の馬場状態を netkeiba からも取得できませんでした: %s', race_id, exc)
    return {'going': None, 'weather': jra.get('weather'),
            'surface': surface, 'distance': card_race.get('distance')}


def review_sheet(sheet, now, fetcher=None, conditions_fetcher=None,
                 forms_fetcher=None, nar_fetcher=None, entries_fetcher=None):
    """買い目ファイル全体を検算して、レースごとの判定を返す。

    中央と地方が同じファイルに混ざっていてよい。**違うのはオッズと馬場の
    取得先だけで、買い目の組み立て（bet_builder）も第13章の規律をあてる
    部分（discipline）も完全に同じコードが通る。**
    """
    fetcher = fetcher or odds_module.fetch
    if conditions_fetcher is None:
        cards = load_card_races(sheet.date)
        conditions_fetcher = lambda race_id: fetch_conditions_jra_first(  # noqa: E731
            race_id, cards.get(str(race_id)))
    forms_fetcher = forms_fetcher or form_module.collect
    entries_fetcher = entries_fetcher or fetch_entries_jra_first

    # 地方の公式CSVは1回のダウンロードで全場・全レース・全券種が入る。
    # レースごとに叩き直さない（サーバへの配慮であり、速度の話ではない）。
    nar_data = _NarDay(sheet, nar_fetcher) if any(
        r.org == 'nar' for r in sheet.races) else None

    # 朝に見た単勝オッズ（立て直し案の案5。仮想記録の値付けにだけ使う）
    try:
        references = bet_rebuild.load_reference_odds(sheet.date)
    except Exception:  # noqa: BLE001 - 仮想記録のための読み込みで検算を止めない
        logger.exception('朝に見た単勝オッズを読めませんでした（買い目には影響しません）')
        references = {}

    verdicts = []
    for race in sheet.races:
        # 発走済みなら実オッズを取りに行かない（netkeibaは朝の値しか返さない）。
        # 買い目も組み直さない（購入できないレースを触っても意味が無い）。
        start = race.start_datetime(sheet.date)
        if start and now >= start:
            verdicts.append(discipline.review_race(
                race, [], {}, {'skipped': '発走済みのため取得せず'}, now, sheet.date))
            continue

        if race.org == 'nar':
            # 地方は馬場状態もオッズも同じ公式CSVに入っている。
            # 各馬の道悪実績は netkeiba 側の仕組み（form.py）なので使えないが、
            # 出馬表CSVに当競馬場成績・ダート左右別成績があり、それは
            # カードの段階で判断側に渡っている。ここで引き直す必要はない。
            track = nar_data.conditions(race.race_id)
            tables = nar_data.raw_tables(race.race_id)
            win_table = nar_module.win_odds_table(tables, nar_data.ninki(race.race_id))
            entries = nar_data.entries(race.race_id)
            bet_note, priced_odds = _build_race_bets(
                race, tables, _nar_odds_for, win_table,
                discipline.weight_withdrawals(race, entries))
            bet_odds = [_nar_odds_for(tables, bet.horses, bet.type)
                        for bet in race.bets]
            meta = nar_data.meta(race.race_id)
            verdict = discipline.review_race(
                race, bet_odds, win_table, meta, now, sheet.date, track, {}, entries)
            verdict.bet_note = bet_note
            verdict.priced_odds = priced_odds
            verdicts.append(verdict)
            continue

        # 馬場状態は朝は未発表のことが多い。取れなくても検算は続ける。
        try:
            track = conditions_fetcher(race.race_id)
        except conditions_module.ConditionsError as exc:
            logger.warning('%s の馬場状態を取得できませんでした: %s', race.name, exc)
            track = {}

        # 馬場が渋ったときだけ各馬の実績を引く。良馬場なら不要なアクセスをしない。
        forms = {}
        if conditions_module.is_heavy(track):
            marked = sorted(race.marked_horses)
            try:
                forms = forms_fetcher(race.race_id, marked)
            except form_module.FormError as exc:
                logger.warning('%s の各馬の戦績を取得できませんでした: %s', race.name, exc)

        # 馬体重は発走の1時間前に出る。出馬表1ページで全頭分取れるので、
        # 馬場に関わらず毎回引く（2026-10-08。それまでは道悪の日しか見ていなかった）。
        try:
            entries = entries_fetcher(race.race_id)
        except form_module.FormError as exc:
            logger.warning('%s の馬体重を取得できませんでした: %s', race.name, exc)
            entries = {}
        withdrawn = discipline.weight_withdrawals(race, entries)

        # 単勝・馬連・ワイドをまとめて1回で取得する（bet_builder が任意の
        # 組み合わせを試せるよう、買い目を先に決めずに券種の表だけ取る）。
        tables, meta = odds_module.fetch_tables(race.race_id, BUILD_BET_TYPES, fetcher)
        win_table = odds_module.win_odds_table(tables.get('単勝', {}))
        bet_note, priced_odds = _build_race_bets(
            race, tables, _jra_odds_for, win_table, withdrawn,
            (references.get(str(race.race_id)) or {}).get('win_odds'))
        bet_odds = [_jra_odds_for(tables, bet.horses, bet.type)
                    for bet in race.bets]
        verdict = discipline.review_race(
            race, bet_odds, win_table, meta, now, sheet.date, track, forms, entries)
        verdict.bet_note = bet_note
        verdict.priced_odds = priced_odds
        verdicts.append(verdict)
    return verdicts


class _NarDay:
    """その日の地方データを1度だけ取って、レースごとに配る。

    公式CSVは全場・全レースぶんが1ファイルなので、レースの数だけ
    ダウンロードするのは無意味にサーバを叩くことになる。
    """

    def __init__(self, sheet, fetcher=None):
        self.errors = []
        self._odds_rows = None
        self._odds_error = None
        self._fetcher = fetcher
        self._races = {}
        self._horses = []
        self._parsed_cache = {}
        try:
            data = nar_module.race_data(nar_module.DAILY)
            rows = nar_module.parse_races(data['racelist'], sheet.date)
            self._races = {r['race_id']: r for r in rows}
            self._horses = data.get('horselist') or []
        except nar_module.NarError as exc:
            logger.warning('地方のレース情報を取得できませんでした: %s', exc)
            self.errors.append(str(exc))

    def conditions(self, race_id):
        """馬場・天候・距離。conditions.py と同じ形にして label() に渡せるようにする。"""
        race = self._races.get(str(race_id))
        if not race:
            return {}
        return {
            'surface': race['surface'],
            'distance': race['distance'],
            'weather': race['weather'] or None,
            'going': race['going'] or None,
        }

    def entries(self, race_id):
        """出馬表CSVの馬体重を中央の form.parse_entries と同じ形で返す（2026-10-08）。

        公式CSVの「馬体重」「馬体重増減」は発走の直前まで空のことがある。
        空は None のまま（0 と読み替えない）。
        """
        try:
            rows = nar_module.parse_entries(self._horses, race_id)
        except nar_module.NarError:
            return {}
        out = {}
        for e in rows:
            diff = e.get('horse_weight_diff')
            try:
                diff = int(diff.replace('±', '')) if diff else None
            except ValueError:
                diff = None
            out[e['umaban']] = {'name': e['name'], 'age': e['age'],
                                'weight': e['horse_weight'], 'weight_diff': diff}
        return out

    def _rows(self):
        """当日オッズCSVの行を1度だけ取り、以後はキャッシュを返す。

        取得に失敗したことを空リストで隠さない。1回の失敗をレースの数だけ
        持ち回れるよう、例外そのものを取っておく。
        """
        if self._odds_rows is None and self._odds_error is None:
            fetch = self._fetcher or (lambda: nar_module.odds_data(nar_module.DAILY))
            try:
                self._odds_rows = fetch()
            except nar_module.NarError as exc:
                logger.warning('地方のオッズを取得できませんでした: %s', exc)
                self.errors.append(str(exc))
                self._odds_error = exc
        if self._odds_error is not None:
            raise self._odds_error
        return self._odds_rows

    def _parsed(self, race_id):
        """券種ごとのオッズ表・人気・エラーを1レースぶんまとめて返す（結果はキャッシュする）。"""
        cache = self._parsed_cache
        race_id = str(race_id)
        if race_id not in cache:
            try:
                tables, ninki = nar_module.parse_odds(self._rows(), race_id)
                errors = []
            except nar_module.NarError as exc:
                tables, ninki, errors = {}, {}, [str(exc)]
            cache[race_id] = (tables, ninki, errors)
        return cache[race_id]

    def raw_tables(self, race_id):
        """買い目を問わない、券種ごとのオッズ表（bet_builder用）。"""
        tables, _ninki, _errors = self._parsed(race_id)
        return tables

    def ninki(self, race_id):
        _tables, ninki, _errors = self._parsed(race_id)
        return ninki

    def meta(self, race_id):
        """odds.collect() と同じ形のメタ情報（当日ファイルの発売前/発売中の別）。"""
        tables, _ninki, errors = self._parsed(race_id)
        status = 'middle' if tables else 'yoso'
        if errors:
            status = None
        return {
            'per_type': {t: {'status': status, 'count': len(v)} for t, v in tables.items()},
            'errors': errors,
            'status': status,
            'official_datetime': nar_module.datetime.now(nar_module.JST)
                .strftime('%Y-%m-%d %H:%M:%S'),
        }


# ----------------------------------------------------------------------
# 本文の組み立て
# ----------------------------------------------------------------------

DIVIDER = '-' * 46


def format_missing_sheet(day, now):
    return '\n'.join([
        '⚠ 朝の買い目が届いていません',
        DIVIDER,
        f'対象日: {day.isoformat()} / 確認時刻: {now:%H:%M} JST',
        '',
        f'data/bets/{day.isoformat()}.json が見つかりませんでした。',
        '朝の予想タスクが完走していないか、コミットされていない可能性があります。',
        '',
        '2026-08-01は朝07:21に予想が完成していたのに配信が20:30まで止まり、',
        '◎2鞍とも1着（払戻1,300円相当）を購入できませんでした。',
        'このメールはその再発を検知するためのものです。手元の状況を確認してください。',
        '',
    ])


def _verdict_win_odds(verdict):
    return {n: v[0] for n, v in (verdict.win_table or {}).items() if v and v[0]}


def format_verdict(verdict):
    race = verdict.race
    lines = []

    header = f'【{race.name}】'
    if race.venue and race.race_no:
        header += f' {race.venue}{race.race_no}R'
    if race.start_time:
        header += f' {race.start_time}発走'
    header += f' 勝負度{race.confidence or "未評価"}'
    lines.append(header)

    track = conditions_module.label(verdict.conditions)
    if track:
        lines.append(f'  {track}')

    marks = ' '.join(f"{m['mark']}{m['umaban']}" for m in race.marks)
    if marks:
        lines.append(f'  印: {marks}')
    # 朝の主観勝率（win_probabilities）。メールから見えず、◎と勝率の最上位が
    # 違うレース（2026-11-07 ノベンバーS）に気づけなかった（2026-11-11 ユーザー依頼）。
    if race.win_probabilities:
        probs = sorted(race.win_probabilities.items(), key=lambda kv: -kv[1])
        lines.append('  朝の勝率: ' + ' '.join(
            f"{race.mark_of(u) or ''}{u}:{p:.0%}" for u, p in probs))
        blend = bet_builder.blend_line(race, _verdict_win_odds(verdict),
                                       discipline.weight_withdrawals(race, verdict.entries))
        if blend:
            lines.append('  ' + blend)
    rates = rank_probs.mail_line(verdict)
    if rates:
        lines.append('  ' + rates)

    going = (verdict.conditions or {}).get('going')
    for entry in race.marks:
        detail = verdict.forms.get(entry['umaban'])
        weight = verdict.entries.get(entry['umaban']) or detail or {}
        if not detail and not weight.get('weight'):
            continue
        bits = []
        if weight.get('weight'):
            diff = weight.get('weight_diff')
            bits.append(f"{weight['weight']}kg"
                        + (f'({diff:+d})' if diff is not None else ''))
        if detail:
            bits.append(form_module.summarise(detail.get('record') or {}, going))
        lines.append(f"    {entry['mark']}{entry['umaban']} "
                     f"{weight.get('name', '')} " + ' / '.join(bits))

    if race.bets:
        lines.append('  買い目:')
        # verdict.bet_odds は race.bets と長さが揃わないことがある
        # （発走済みで今回はオッズを取りに行っていない場合。買い目自体は
        # 直近の検算結果のまま表示する）。zip_longest で欠けを許容する。
        for bet, value in itertools.zip_longest(race.bets, verdict.bet_odds):
            shown = f'{value:.1f}倍' if value else 'オッズ取得できず'
            lines.append(f'    {bet.type} {bet.combination}  {shown}  {bet.stake}円')

    if verdict.composite:
        summary = f'  合成オッズ {verdict.composite:.2f}倍'
        if verdict.expected_value:
            summary += f' / 期待値 {verdict.expected_value:.2f}'
        lines.append(summary)

    if verdict.bet_note:
        lines.append(f'  買い目メモ: {verdict.bet_note}')

    if verdict.blocked:
        lines.append('')
        lines.append('  ■ 発注を止めました')
        for finding in verdict.blocks:
            lines.append(f'    × {finding.message}')
            if finding.remedy:
                lines.append(f'      → {finding.remedy}')

    for finding in verdict.warnings:
        lines.append(f'  △ {finding.message}')
        if finding.remedy:
            lines.append(f'      → {finding.remedy}')

    if not verdict.blocked and not verdict.warnings:
        if race.bets:
            lines.append('  ✓ 第13章の規律をすべてクリアしています')
        else:
            # 買い目が無いのに「規律をクリア」は誤読を招く（クリアしたのは
            # 何も無い、という状態であって、買い目が規律に合格したのではない）。
            lines.append('  － 見送り（買い目なし）')

    meta = verdict.meta or {}
    status = meta.get('status')
    if status:
        label = odds_module.STATUS_LABELS.get(status, status)
        lines.append(f'  （オッズ: {label} {meta.get("official_datetime") or ""}）')
    for error in meta.get('errors', []):
        lines.append(f'  ！ {error}')

    lines.append(DIVIDER)
    return lines


def format_report(sheet, verdicts, now, changed=()):
    blocked = [v for v in verdicts if v.blocked]
    warned = [v for v in verdicts if not v.blocked and v.warnings]

    # **入力欠落は規律違反より先に出す。** 規律の見送りは「基準に届かなかった」
    # という判断の結果だが、入力欠落は「判断そのものが行われていない」状態で、
    # 直せば買い目が出る可能性がある。同じ見出しに混ぜると区別がつかない
    # （2026-08-26、地方の朝タスクの書き漏らしが正常な見送りに見えた）。
    missing = [v for v in verdicts
               if bet_builder.MISSING_INPUT in (v.bet_note or '')]

    lines = ['🏇 直前検算（予想メソッド 第13章）', DIVIDER]
    if missing:
        lines.append(f'⚠ 朝タスクの入力が欠けているレース: {len(missing)}件')
        for verdict in missing:
            lines.append(f'   ・{verdict.race.name}'
                         f'（win_probabilities なし → 買い目が出ません）')
        lines.append('   朝タスクが馬番ごとの主観勝率を書いていません。')
        lines.append('   規律による見送りではないので、書けば買い目が出ます。')
        lines.append('')
    if changed:
        lines.extend(_format_bet_changes(changed))
    if blocked:
        lines.append(f'■ 発注を止めたレース: {len(blocked)}件')
        for verdict in blocked:
            lines.append(f'   ・{verdict.race.name}')
        lines.append('')
    elif warned:
        lines.append(f'△ 要検討: {len(warned)}件')
        lines.append('')
    else:
        lines.append('✓ 全レース、規律をクリアしています')
        lines.append('')

    lines.append(f'対象日 {sheet.date.isoformat()} / 検算 {now:%H:%M} JST'
                 f' / 買い目の作成元 {sheet.source}')
    if sheet.generated_at:
        lines.append(f'買い目の作成時刻 {sheet.generated_at}')
    lines.append(DIVIDER)

    for verdict in verdicts:
        lines.extend(format_verdict(verdict))

    lines.append('')
    lines.append('※ 本検算は買い目設計の規律のみを見ています。印の判断には関与しません。')
    lines.append('※ 基準: 合成オッズ3.0倍以上 / 期待値1.2以上 / 単勝4.0〜9.9倍。')
    return '\n'.join(lines)


def _detect_bet_changes(verdicts, previous):
    """前回の直前検算から、レースごとの買い目が変わったかを調べる。

    比較対象は**同日内の前回の検算結果**（`data/checks/<date>.json`の直近
    1件）であって、朝タスクが書いた買い目欄（常に空）ではない。オッズが
    動いてbet_builderの選ぶ候補が変わることがあり、2026-09-16に実際に
    起きたのに「問題なし」メールが変化に触れなかった（ユーザー指摘）。
    前回の記録に無いレース（その日の最初の検算・新規追加分）は比較の
    しようがないので対象外。
    """
    if not previous:
        return []
    prev_bets = {r['race_id']: {b['bet'] for b in r.get('bet_odds', [])}
                 for r in previous.get('races', [])}
    changed = []
    for v in verdicts:
        # 発走済みレースは組み直さない（review_sheetがbet_odds=[]で記録する
        # だけでrace.betsは前回のまま）。ここを比較すると、race.betsが
        # 空でない限り「前回の記録=空」対「今回のrace.bets=中身あり」で
        # 恒久的にold!=newとなり、発走後何時間経っても「買い目が変わった」
        # と誤検出し続けてしまう（2026-09-20、全レース発走済みのはずの回に
        # メールが届き続けた件で発覚）。発走済みは比較対象から外す。
        if v.meta.get('skipped'):
            continue
        if v.race.race_id not in prev_bets:
            continue
        old = prev_bets[v.race.race_id]
        new = {str(b) for b in v.race.bets}
        if old != new:
            changed.append((v.race.name, sorted(old), sorted(new)))
    return changed


def _format_bet_changes(changed):
    lines = [f'◆ 買い目が変わったレース: {len(changed)}件']
    for name, old, new in changed:
        old_label = '／'.join(old) if old else '見送り'
        new_label = '／'.join(new) if new else '見送り'
        lines.append(f'   ・{name}：{old_label} → {new_label}')
    lines.append('')
    return lines


def _all_races_already_started(verdicts):
    """対象日の全レースが発走済みで、今日はもう確認できる対象が無いか。

    review_sheet()は発走済みのレースに meta={'skipped': '発走済みのため
    取得せず'} を付けて返す（実オッズを取りに行かず、買い目も組み直さない）。
    レースが1件も無い（見送り0件の空の日など）場合は「まだ何か来るかも
    しれない」区別が付かないので、ここではFalse扱いにする。
    """
    return bool(verdicts) and all(v.meta.get('skipped') for v in verdicts)


def format_clean_summary(verdicts, now, changed=()):
    """規律クリア時に送る1行サマリ（フルレポートは docs/index.html を見てもらう）。"""
    parts = []
    for verdict in verdicts:
        piece = verdict.race.name
        if verdict.composite:
            piece += f'（合成{verdict.composite:.2f}倍'
            if verdict.expected_value:
                piece += f'・期待値{verdict.expected_value:.2f}'
            piece += '）'
        parts.append(piece)
    races = '／'.join(parts) if parts else '対象レースなし'
    lines = [f'{now:%H:%M} 直前検算 問題なし：{races}']
    rates = [f'{v.race.name} {text}' for v in verdicts
             for text in [rank_probs.honmei_text(v)] if text]
    if rates:
        lines.append('機械の勝率/連対率/複勝率（◎・記録中で買い目には不使用）：' + '／'.join(rates))
    if changed:
        lines.append('')
        lines.extend(_format_bet_changes(changed))
    return '\n'.join(lines)


def health_problems(day, verdicts, card=None):
    """カードと検算時の馬場・天候で、ほとんど空の欄を集める（2026-11-14）。

    カードは前夜に作るので、カード作成のログだけでは誰も見ない。直前検算のメールに載せる。
    """
    if card is None:
        card = card_health.load(day)
    problems = list((card or {}).get('health') or [])
    jra = [v.conditions for v in verdicts if getattr(v.race, 'org', 'jra') == 'jra']
    problems += card_health.check_conditions(jra)
    return problems


def write_job_summary(body):
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if not path:
        return
    with open(path, 'a', encoding='utf-8') as f:
        f.write('```\n' + body + '\n```\n')


# ----------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description='買い目に第13章の規律をあてる')
    parser.add_argument('--date', help='対象日 (YYYY-MM-DD)。既定は今日。')
    parser.add_argument('--now', help='現在時刻 (YYYY-MM-DDTHH:MM)。動作確認用。')
    parser.add_argument('--no-email', action='store_true', help='メールを送らない')
    parser.add_argument('--no-save', action='store_true', help='検算結果を保存しない')
    parser.add_argument('--no-html', action='store_true', help='HTMLレポートを書き出さない')
    parser.add_argument('--no-md', action='store_true',
                         help='data/checks_md/ へのMarkdown書き出しをしない')
    parser.add_argument('--quiet-if-clean', action='store_true',
                         help='規律クリア（問題なし）のときだけメールを送らない。'
                              '発注を止めた／入力欠落のメールは通常どおり送る。')
    args = parser.parse_args(argv)

    now = resolve_now(args.now)
    day = date.fromisoformat(args.date) if args.date else now.date()

    mailer = Mailer()
    sheet = bets.load_sheet(day)

    if sheet is None:
        body = format_missing_sheet(day, now)
        print(body)
        write_job_summary(body)
        if not args.no_html:
            page = report_html.render_missing(day, now)
            report_html.save_day(page, day)
            if report_html.save_latest(page, day) is None:
                print('検算ページはより新しい日のものなので、上書きしませんでした。')
        if not args.no_md:
            report_md.save(report_md.render_missing(day, now), report_md.path_for(day))
        if args.no_email:
            return EXIT_NEEDS_ATTENTION
        # 知らせられたかどうかで結果を分ける。
        # 知らせられたなら役目は果たしている（＝ジョブとしては成功）。
        return (EXIT_NEEDS_ATTENTION
                if deliver(mailer, '【要確認】朝の買い目が届いていません', body)
                else EXIT_ERROR)

    verdicts = review_sheet(sheet, now)
    # 全頭の1〜8着以内率（機械の計算・表示だけ。買い目には使わない。2026-12-28）
    rank_probs.attach(day, verdicts)
    # 上書きされる前の「前回の検算結果」を読み、買い目が変わったレースを探す。
    previous = bets.load_last_check(day)
    changed = _detect_bet_changes(verdicts, previous)
    body = format_report(sheet, verdicts, now, changed)
    health = health_problems(day, verdicts)
    if health:
        body = '\n'.join(card_health.format_problems(health)) + '\n\n' + body
    print(body)
    write_job_summary(body)

    # 発走済みのレースは、発走前の最後の検算のオッズで買い目を見せる（2026-11-22）。
    prestart = bets.load_prestart_snapshots(day)
    record = {'checked_at': now.isoformat(), 'races': [v.to_dict() for v in verdicts]}
    history = bets.load_checks(day)

    if not args.no_html:
        trail = history + [record]
        page = report_html.render(sheet, verdicts, now, prestart, trail)
        report_html.save_day(page, day)
        if report_html.save_latest(page, day) is None:
            print('検算ページはより新しい日のものなので、上書きしませんでした。')

    if not args.no_md:
        report_md.save(report_md.render(sheet, verdicts, now, prestart), report_md.path_for(day))

    if not args.no_save:
        # 買い目（bet_builder が実オッズで組み直した bets・確定した confidence）
        # を書き戻す。data/bets/YYYY-MM-DD.json がここで最終形になる
        # （印は朝タスクのまま・買い目は直前検算が確定、2026-08-14ユーザー承認）。
        bets.save_sheet(sheet)
        path = bets.save_check_result(day, record)
        print(f'\n検算結果を保存しました: {path}')

    # **入力欠落は「問題なし」ではない。** 朝タスクが win_probabilities を
    # 書き漏らすと、blocked は0のまま買い目だけが消える。2026-08-26 の実測では
    # この状態で「直前検算 問題なし」のメールが出る寸前だった。買い目が1点も
    # 出ていないのに問題なしと知らせるのは、いちばん質の悪い沈黙にあたる。
    missing = sum(1 for v in verdicts
                  if bet_builder.MISSING_INPUT in (v.bet_note or ''))

    mailed = None
    if not args.no_email:
        blocked = sum(1 for v in verdicts if v.blocked)
        if blocked:
            subject = '【要確認】直前検算で発注を止めた買い目があります'
            if not deliver(mailer, subject, body):
                return EXIT_ERROR
            mailed = MAIL_ALERT
        elif missing:
            subject = f'【要確認】朝タスクの入力が欠けています（{missing}件）'
            if not deliver(mailer, subject, body):
                return EXIT_ERROR
            mailed = MAIL_ALERT
        elif (args.quiet_if_clean or _all_races_already_started(verdicts)) and not changed:
            # 黙らせるのは2パターン。
            # (1) --quiet-if-clean（push起因、2026-09-05）: data/bets/への
            #     pushのたびに走るので、そのたびに「問題なし」を送ると同じ
            #     内容が積み重なる（2026-09-09、戸塚記念で5通届いた実例）。
            # (2) 対象日の全レースが既に発走済み（2026-09-09追加）: schedule
            #     実行はGitHub Actions側の都合で数時間単位で遅れることがあり
            #     （このファイル冒頭のコメント参照）、4回の定時実行が軒並み
            #     遅れて深夜に固まって届いた実例がある。今日はもう何も
            #     できることが無い回に「問題なし」を送っても、遅延と規律
            #     クリアの区別という元々の目的（2026-08-13）を果たさない。
            # 発注を止めた／入力欠落は上のブロックで通常どおり即時に送って
            # いるので、ここを黙らせても実害の見落としにはならない。
            # **買い目が変わった回は黙らせない**（2026-09-16）。黙らせる
            # 前提は「同じ問題なしの繰り返し」であって、買い目が変わったのは
            # 繰り返しではなく新しい情報。(2)は発走済みレースを組み直さない
            # ためchangedは常に空だが、(1)ではpush起因でも変化を伝える。
            print(format_clean_summary(verdicts, now))
        elif not changed and not health and _clean_mail_is_repeat(history, verdicts, now):
            print(format_clean_summary(verdicts, now))
            print(f'{REPEAT_MAIL_MINUTES}分以内に同じ内容のメールを送っているので、送りませんでした。')
        else:
            # 「問題なし」を完全に無音にすると、メールが来ないことが
            # 「規律クリア」なのか「そもそもまだ実行されていない／遅延中」
            # なのか受信側で区別できない（2026-08-13、定時実行が最大92分
            # 遅れる仕様と重なって「壊れてるのでは」と誤認させた）。
            # フルレポートは重いので、1行サマリだけ毎回送る。
            # ここを通るのは、まだ何かしら今日中に確認できる対象が残っている
            # 定時実行、または買い目が変わった回（quiet設定でも送る）。
            summary = format_clean_summary(verdicts, now, changed)
            if health:
                # 欄が読めていないのは「問題なし」ではない（2026-11-14）。件名で分かるようにする。
                # 黙らせる条件（push起因・全レース発走済み）は「問題なし」と同じに扱う。
                subject = (f'【要確認】カードの欄が読めていません'
                           f'（{card_health.subject_labels(health)}）')
                summary = '\n'.join(card_health.format_problems(health)) + '\n\n' + summary
                mailed = MAIL_ALERT
            elif changed:
                subject = f'直前検算 買い目変更あり（{now:%H:%M}）'
                mailed = MAIL_CHANGED
            else:
                subject = f'直前検算 問題なし（{now:%H:%M}）'
                mailed = MAIL_CLEAN
            if not deliver(mailer, subject, summary):
                return EXIT_ERROR

    if mailed and not args.no_save:
        bets.mark_last_check_mailed(day, mailed)

    if any(v.blocked for v in verdicts) or missing:
        return EXIT_NEEDS_ATTENTION
    return EXIT_OK


if __name__ == '__main__':
    sys.exit(main())
