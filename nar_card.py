#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""地方競馬の当日カードを作る。data/cards/nar/YYYY-MM-DD.json。

中央の card.py と役割は同じ（取得側・判断しない）だが、中身はかなり違う。

  card.py（中央）                       nar_card.py（地方）
  netkeiba の HTML を1頭ずつ叩く         公式CSVを2〜3回ダウンロードして終わり
  1頭1.5秒のウェイトが要る               ウェイト不要（サーバに1回しか触らない）
  クラスをアイコン番号から推測する         `競走種類名称` に書いてある
  土日だけ                              **毎日ある。重賞も平日に出る**

平日に地方の重賞が組まれるので、土日固定の仕組みでは拾えない。
これがこのファイルを作った理由（2026-08-12）。

近走は月次ファイルから復元する。地方の出馬表CSVには「全成績 3-1-0-9」のような
通算成績しか載らないが、月次の出馬表CSVは確定後に着順・タイム・上がり3F・人気が
埋まるので、**同じ馬を過去の日付から引けば近走が組み上がる**。
中央のように1頭ずつページを叩く必要がない。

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

import form as form_module
import nar
import snavi_horse

logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
logger = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.abspath(__file__))
CARDS_DIR = os.path.join(ROOT, 'data', 'cards', 'nar')

# 近走を何走まで載せるか。第2章の減点方式が見るのは主に前走と前々走で、
# 5走あれば「6か月以上の休み明け」の判定にも足りる。
RECENT_RUNS = 5

# 近走を復元するために遡る月数。
# 月初は前月分が要る（月をまたいだ直後に前走が引けないと、第2章のチェックが
# 丸ごと効かなくなる）。加えて第2章は「6か月以上の休み明け」を減点条件に
# 持つので、そこに届く長さが要る。6か月あれば「この範囲に1走も無い」が
# そのまま休み明けの根拠になる。月次ファイル1本あたり数秒なので、
# 長さより「判定できないまま通す」ほうが高くつく。
LOOKBACK_MONTHS = 6

# JpnI/II/IIIなどの交流重賞に出るJRA所属馬の近走をnetkeibaへ問い合わせる間隔。
# form.pyのREQUEST_INTERVALと同じ考え方（サーバへの配慮）。
JRA_REQUEST_INTERVAL = 1.5

# JRA所属馬は何走まで載せるか。**地方馬の RECENT_RUNS より深く取る。**
# 地方馬は月次CSVがあるので5走を超えて知りたければ後から遡れるが、JRA所属馬に
# ついてはこのフィールドが唯一の窓で、切り捨てた分は二度と見えない。
#
# 2026-08-27の門別11R・ペンダントで実害が出た。通算7戦のうち5走だけを保存した
# 結果、芝で敗れた2走のうち1走（2025/08/24 新馬 芝1600m 4着）がカードから
# 落ちた。この馬は「ダート5戦3-2-0-0・芝2戦0-0-0-2」で、**着外がどちらも芝**
# という点が本日のダート戦の評価を決める材料だったのに、カードだけを見ると
# 芝の敗戦が1走しか無く、その根拠を確かめられない状態になっていた。
# 通算20戦程度までなら1頭1ページで収まるので、深さで損はしない。
JRA_RECENT_RUNS = 20

# 前走の相手を何頭まで追うか。中央（card.py の PREV_OPPONENTS）と揃える。
# 地方は月次CSVで全馬の成績を既に持っているので、増やしても通信は増えない。
PREV_OPPONENTS = 3

# 終了コードの意味は check.py と揃える。
# **赤は「知らせられなかった」だけに絞る。** 買い目が無い日・重賞が無い日が
# 毎回赤くなると、本当の障害（SMTP断・公式サイトの構造変更）が同じ色に埋もれる。
EXIT_OK = 0
EXIT_ERROR = 1        # 知らせられなかった
EXIT_NOTIFIED = 3     # 要確認だが通知はできた


class CardError(RuntimeError):
    pass


# ----------------------------------------------------------------------
# 近走の復元
# ----------------------------------------------------------------------

def _horse_key(row):
    """同名馬を取り違えないよう、馬名だけでなく生年月日も鍵に入れる。"""
    return ((row.get('馬名') or '').strip(), (row.get('生年月日') or '').strip())


def corner_positions(race_row, umaban):
    """レース一覧の「コーナー通過順」から、その馬の各コーナーの位置を拾う。

    公式CSVはレース単位で全馬分の通過順を持っている（第14章）。
    馬番の並び順の中で何番目にいるかが、そのまま通過順位。

    記法の区切り（',' '-' '=' '( )'）は順序の解釈に影響しないので数字だけ拾う
    （nar_csv.py の parse_corner と同じ扱い）。
    """
    out = []
    for i in range(1, 9):
        raw = race_row.get(f'コーナー通過順{i}') or ''
        order = [int(x) for x in re.findall(r'\d+', raw)]
        if not order:
            continue
        out.append(order.index(umaban) + 1 if umaban in order else None)
    return out


def running_style(positions, field_size):
    """通過順から脚質を1語で。第2章「前走逃げて好走」の判定に使う。

    地方ダートは構造的に前有利（第5章・第11章で指数2.07が平常値）なので、
    前走の位置取りは中央よりも重い情報になる。
    """
    known = [p for p in positions if p]
    if not known or not field_size:
        return None
    first = known[0]
    if first == 1:
        return '逃げ'
    if first <= max(2, round(field_size * 0.3)):
        return '先行'
    if first <= round(field_size * 0.7):
        return '差し'
    return '追い込み'


def build_history(racelist_rows, horselist_rows):
    """過去の出馬表を馬ごとにまとめる。戻り値は {馬の鍵: [走った記録, ...]}。

    着順が空の行は未確定（＝これから走るレース）なので入れない。
    """
    races = {}
    for row in racelist_rows:
        key = ((row.get('競馬場') or '').strip(),
               (row.get('競走年月日') or '').strip(),
               (row.get('レース番号') or '').strip())
        races[key] = row

    history = {}
    for row in horselist_rows:
        finish = (row.get('着順') or '').strip()
        if not finish.isdigit():
            continue
        key = ((row.get('競馬場') or '').strip(),
               (row.get('競走年月日') or '').strip(),
               (row.get('レース番号') or '').strip())
        race_row = races.get(key)
        if race_row is None:
            continue
        umaban = nar._int(row.get('馬番'))
        field_size = nar._int(race_row.get('頭数'))
        positions = corner_positions(race_row, umaban) if umaban else []
        history.setdefault(_horse_key(row), []).append({
            'date': key[1],
            'venue': key[0],
            'race_no': nar._int(key[2]),
            'race_name': (race_row.get('レース名') or '').strip(),
            'grade': (race_row.get('競走種類名称') or '').strip(),
            'distance': nar._int(race_row.get('距離')),
            'surface': (race_row.get('芝ダート区分') or '').strip(),
            'going': (race_row.get('馬場') or '').strip(),
            'field_size': field_size,
            'umaban': umaban,
            'finish': int(finish),
            'popularity': nar._int(row.get('人気')),
            'time': (row.get('タイム') or '').strip() or None,
            'margin': (row.get('着差') or '').strip() or None,
            'last_3f': (row.get('上がり3F') or '').strip() or None,
            'jockey': (row.get('騎手名') or '').strip(),
            # 前走の相手を netkeiba で引くとき、同名馬を父名で絞るのに使う（2026-12-11）。
            'sire': (row.get('父馬名') or '').strip() or None,
            'horse_weight': nar._int(row.get('馬体重')),
            'corners': positions,
            'style': running_style(positions, field_size),
        })

    for runs in history.values():
        runs.sort(key=lambda r: (r['date'], r['race_no'] or 0), reverse=True)
    return history


def months_back(day, count):
    """day を含む直近 count か月分の（年,月）を新しい順に返す。"""
    out = []
    year, month = day.year, day.month
    for _ in range(count):
        out.append(date(year, month, 1))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return out


# ----------------------------------------------------------------------
# 出走馬に近走を貼る
# ----------------------------------------------------------------------

def _history_of(entry, history):
    """出走馬の過去の走り（新しい順）。鍵は馬名＋生年月日で、引けなければ馬名だけで探す。"""
    runs = history.get((entry['name'], entry.get('birth') or ''))
    if runs is None:
        # 生年月日が引けない場合の保険。馬名だけで一致を探す。
        runs = next((v for k, v in history.items() if k[0] == entry['name']), [])
    return runs


# 馬場状態の表記を正式名にそろえる（地方CSVは正式名、中央の近走は略記）。
GOING_FULL = {**snavi_horse.GOING_FULL, **{v: v for v in snavi_horse.GOING_FULL.values()}}


def _going_window(basis, runs, rank_key):
    """芝ダ別・馬場別の着別度数に、数えた範囲と走数を添える。1走も数えられなければ None。"""
    table = form_module.tally_by_surface(
        (r.get('surface'), GOING_FULL.get((r.get('going') or '').strip()), r.get(rank_key)) for r in runs)
    if not table:
        return None
    return {'basis': basis, 'runs': sum(sum(c) for g in table.values() for c in g.values()), 'by_surface': table}


def add_going_window(entry):
    """中央所属馬の馬場別成績を jra_recent_runs から作る（地方所属馬の分は annotate が作る）。

    スポーツナビの表には馬場が無く、data_jra で補えたレースにしか入らない。馬場の分からない走りが
    1つでもあれば「たまたま馬場が分かった走りだけ」の成績になるので、作らない。
    """
    runs = [r for r in entry.get('jra_recent_runs') or [] if isinstance(r.get('rank'), int)]
    if entry.get('jra_partial') or any(
            not r.get('surface') or not GOING_FULL.get((r.get('going') or '').strip()) for r in runs):
        return
    window = _going_window(f'中央の近走（最大{JRA_RECENT_RUNS}走）', runs, 'rank')
    if window:
        entry['going_window'] = window


def annotate(entries, history, day, distance=None):
    """出走各馬に近走と、そこから機械的に出る事実を足す。

    **判断はしない。** 足すのは第2章の減点方式チェックリストが要求する事実
    （前走着順・距離の延長短縮・乗り替わり・休み明けの期間・脚質）だけで、
    点数は付けない。点を付けるのは印を打つ側の仕事。
    """
    for entry in entries:
        runs = _history_of(entry, history)
        runs = [r for r in runs if r['date'] < day.strftime('%Y%m%d')]
        # 馬場別の成績は、カードに載せる5走で切る前の全走で数える（朝の予想が読む事実。2026-12-28〜）。
        # 中央所属馬は地方の走りだけ数えても偏るので、ここでは作らない（add_going_window）。
        window = (None if entry.get('belongs_jra')
                  else _going_window(f'地方の直近{LOOKBACK_MONTHS}か月', runs, 'finish'))
        if window:
            entry['going_window'] = window
        runs = runs[:RECENT_RUNS]
        entry['recent_runs'] = runs

        if not runs:
            # **空の last_run を null で済ませない。**
            # 「調べたが1走も無かった」と「調べていない」を同じ形にすると、
            # 第2章の「6か月以上の休み明け」が静かに効かなくなる。
            #
            # そして中央馬（交流重賞の遠征馬）は、NAR のCSVに近走が
            # 1走も無いのが**正常**である。休み明けと同じ形で出すと真逆に読む。
            entry['last_run'] = {
                'note': ('中央（JRA）所属。地方のデータに近走は入らない。'
                         '休み明けではない。近走は別途あたること'
                         if entry.get('belongs_jra') else
                         f'直近{LOOKBACK_MONTHS}か月の地方に出走記録なし'
                         '（休み明け・中央からの移籍初戦・デビュー戦のいずれか）'),
            }
            continue

        last = runs[0]
        try:
            gap = (day - datetime.strptime(last['date'], '%Y%m%d').date()).days
        except ValueError:
            gap = None
        entry['last_run'] = {
            'finish': last['finish'],
            'style': last['style'],
            'distance': last['distance'],
            'venue': last['venue'],
            'jockey': last['jockey'],
            'days_since': gap,
            # 距離の延長・短縮は第2章の減点条件。事実なので機械が出す。
            'distance_change': (None if not last['distance'] or not distance
                                else distance - last['distance']),
            'jockey_change': (bool(entry.get('jockey'))
                              and entry['jockey'] != last['jockey']),
        }
    return entries


# JRA所属馬の近走の取り先（2026-12-16〜）。上から順に試し、最初に取れたものを使う。
#   sportsnavi … 馬を手元のデータ（中央のカード・data_jra）で特定し、スポーツナビの馬のページを読む。
#                名前検索をしないので同名馬を取り違えにくく、netkeiba に負荷をかけない。
#   netkeiba   … 従来の馬名検索（form.fetch_jra_recent_runs）。12-12 から 403 が続く。
#   local      … 通信しない。中央のカードの近走（5走まで）＋ data_jra（07-26〜）。抜けがありうるので jra_partial を立てる。
JRA_SOURCE_SPORTSNAVI = 'sportsnavi'
JRA_SOURCE_NETKEIBA = 'netkeiba'
JRA_SOURCE_LOCAL = 'local'

_JRA_SOURCE_NOTE = {
    JRA_SOURCE_SPORTSNAVI: 'スポーツナビの競走成績',
    JRA_SOURCE_NETKEIBA: 'netkeibaの競走成績',
    JRA_SOURCE_LOCAL: ('中央のカードと data_jra から組んだ近走（スポーツナビ・netkeibaに届かず。'
                       '2026-07-26より前の走りと地方の走りが抜けることがある＝要確認）'),
}


def _find_jra_runs(entry, sources, sleep, day, stop_if_ambiguous=False):
    """取り先を上から試し、(近走, 使った取り先, 絞れなかったか, エラーの並び) を返す。

    どこからも取れなければ、使った取り先は None。手元に手がかりが無い（NotFoundLocally）だけなら
    通信していないので、間隔も空けない。
    """
    # 馬齢は「年 − 生年」（2001年からの満年齢表記）。
    birth_year = day.year - entry['age'] if entry.get('age') else None
    ambiguous, errors = False, []
    for label, source in sources:
        # 一時的な取得失敗は1回だけ取り直す（2026-10-06、同じ馬が3分前は取れて
        # 次の実行では取れなかった）。手元に手がかりが無い（NotFoundLocally）のは取り直さない。
        for attempt in range(JRA_RETRIES + 1):
            local = label == JRA_SOURCE_LOCAL
            try:
                found = source(entry['name'], sire=entry.get('sire'),
                               birth_year=birth_year, limit=JRA_RECENT_RUNS)
                break
            except form_module.FormError as exc:
                missing = isinstance(exc, snavi_horse.NotFoundLocally)
                local = local or missing
                if attempt < JRA_RETRIES and not missing:
                    sleep(JRA_REQUEST_INTERVAL * 2)
                    continue
                errors.append((label, exc))
                found = False
                break
        if not local:
            sleep(JRA_REQUEST_INTERVAL)
        if found is None:
            logger.warning('%s は %s で馬を1頭に絞れませんでした', entry['name'], label)
            ambiguous = True
            if stop_if_ambiguous:
                break
            continue
        if found is not False:
            return found, label, ambiguous, errors
    return None, None, ambiguous, errors


def _annotate_jra_horse(entry, fetcher, sleep, day):
    """交流重賞に出るJRA所属馬の近走を補う。

    annotate() は地方のCSVに近走が無いJRA所属馬に定型文（「近走は別途あたること」）
    を入れる。ここは「別途あたる」側の実装で、見つかれば jra_recent_runs に
    競走成績を入れて note を上書きする。

    fetcher は1つの取り先（従来どおり netkeiba とみなす）か、(名前, 取り先) の並び。
    並びは上から試し、最初に取れたものを使う（jra_source に残す）。どれも取れなければ、
    1つでも「1頭に絞れない」と答えた取り先があれば unresolved、無ければ error。

    **馬名検索は同姓同名で複数該当することがある。1頭に絞れないときは
    取り先が None を返す設計にしてあり、その場合は推測で当てない
    （第12章「不明点は推測せず要確認と明記する」）。**

    ただし出馬表CSVは父名と馬齢を持っているので、それを手がかりとして渡す。
    突き合わせできる材料を使うのは推測ではない。2026-08-27の門別11R・
    ペンダント（オルフェーヴル産駒・2023年生）は、netkeibaに1997年生の
    同名馬がいるため名前だけでは割れて取りこぼしていた。
    """
    sources = fetcher if isinstance(fetcher, (list, tuple)) else [(JRA_SOURCE_NETKEIBA, fetcher)]
    runs, used, ambiguous, errors = _find_jra_runs(entry, sources, sleep, day)
    for label, exc in errors:
        logger.warning('%s（JRA所属）の近走を %s から取得できませんでした: %s', entry['name'], label, exc)

    if used is None:
        entry['jra_lookup'] = JRA_LOOKUP_UNRESOLVED if ambiguous else JRA_LOOKUP_ERROR
        if errors:
            entry['jra_lookup_error'] = ' / '.join(f'{label}: {exc}' for label, exc in errors)
        return
    entry['jra_lookup'] = JRA_LOOKUP_OK
    entry['jra_recent_runs'] = runs
    if len(sources) > 1:
        entry['jra_source'] = used
    if used == JRA_SOURCE_LOCAL:
        entry['jra_partial'] = True
    where = _JRA_SOURCE_NOTE.get(used, used)
    note = (f'中央（JRA）所属。{where}を jra_recent_runs に入れた'
            if runs else
            f'中央（JRA）所属。{where}で馬は特定できたが競走成績が0件（新馬の可能性）')

    # **地方の近走がある馬の last_run を、注記だけの辞書で上書きしない。**
    # JRA所属でも交流重賞に遠征していれば地方のCSVに近走が残る。annotate() が
    # そこから組み立てた last_run（着順・脚質・距離・場・間隔・距離増減・
    # 乗り替わり）は第2章の減点条件をあてるための材料で、注記に差し替えると
    # 消えてしまう。2026-08-27の門別11R・ペンダントがこの形で、関東オークス
    # JpnII を勝った事実が last_run から落ちる寸前だった（このときは netkeiba
    # 側の検索が失敗して上書き自体が起きず、結果的に露見しなかった）。
    # 注記は既存の last_run に足すだけにする。
    if entry.get('recent_runs'):
        entry['last_run'] = dict(entry.get('last_run') or {}, note=note)
    else:
        entry['last_run'] = {'note': note}


def _annotate_transfer(entry, sources, sleep, day):
    """地方所属の馬に、中央にいたころの近走を足す（2026-12-27〜）。

    `belongs_jra` は「いま」の所属なので、中央から移ってきた馬は _annotate_jra_horse を通らない。
    12-27 中島記念のテイエムサンレーヴは中央のダート1800mで2勝していたのに、カードには佐賀の1走しか無く、
    朝の予想が「1800mの経験は要確認」と書いた。

    - 通算の出走数がカードの近走より多い馬だけ探す（全走が見えている馬は探す必要が無い）。
    - **netkeiba は使わない。** 地方馬の大半は中央の経験が無く、馬名検索を頭数分くり返すと遮断の引き金になる。
    - 父・生年が合わない同名馬がいたら、父・生年を見ない local には進まずに止める。
    - 結果は transfer_lookup に残す。not_found は「手元に手がかりが無い」で、中央の経験が無いという意味ではない。
      jra_lookup（JRA所属馬用。error なら◎を打たない・カードを作り直す）とは分ける。
    """
    shown = len(entry.get('recent_runs') or [])
    if ((entry.get('record_all') or {}).get('starts') or 0) <= shown:
        return
    sources = [(label, source) for label, source in sources if label != JRA_SOURCE_NETKEIBA]
    runs, used, ambiguous, errors = _find_jra_runs(entry, sources, sleep, day, stop_if_ambiguous=True)
    if used is None:
        reached = [(label, exc) for label, exc in errors
                   if not isinstance(exc, snavi_horse.NotFoundLocally)]
        if ambiguous:
            entry['transfer_lookup'] = JRA_LOOKUP_UNRESOLVED
        elif reached:
            entry['transfer_lookup'] = JRA_LOOKUP_ERROR
            logger.warning('%s（地方所属）の中央の近走を取得できませんでした: %s', entry['name'], reached)
        else:
            entry['transfer_lookup'] = TRANSFER_NOT_FOUND
        return
    entry['transfer_lookup'] = JRA_LOOKUP_OK
    # race_id の5・6桁目が競馬場。01〜10 が中央。中央の走りが1つも無ければ足すものが無い。
    if not any('01' <= str(r.get('race_id') or '')[4:6] <= '10' for r in runs):
        return
    entry['jra_recent_runs'] = runs
    entry['jra_source'] = used
    if used == JRA_SOURCE_LOCAL:
        entry['jra_partial'] = True
    note = f'地方所属だが中央の出走歴あり。{_JRA_SOURCE_NOTE.get(used, used)}を jra_recent_runs に入れた'
    # 地方の近走から組んだ last_run（着順・距離増減など）は消さず、注記だけ足す。
    entry['last_run'] = (dict(entry.get('last_run') or {}, note=note) if shown else {'note': note})


def jra_sources(day):
    """実運用の取り先の並び（main() が使う）。手元のデータの索引は、使うときに1回だけ作る。"""
    index = {}

    def get_index():
        if 'v' not in index:
            index['v'] = snavi_horse.LocalIndex(day)
        return index['v']

    return [
        (JRA_SOURCE_SPORTSNAVI,
         lambda name, **kw: snavi_horse.fetch_recent_runs(name, get_index(), **kw)),
        (JRA_SOURCE_NETKEIBA, form_module.fetch_jra_recent_runs),
        (JRA_SOURCE_LOCAL,
         lambda name, **kw: snavi_horse.local_recent_runs(name, get_index(), **kw)),
    ]


# ----------------------------------------------------------------------
# カード作成
# ----------------------------------------------------------------------

# ----------------------------------------------------------------------
# 前走の相手（2026-12-11。中央 card.py の attach_prev_opponents の地方版）
# ----------------------------------------------------------------------

def _seconds(text):
    """走破タイムを秒にする。公式CSVは「1521」（1分52秒1）の形。「1:52.1」も読む。"""
    text = (text or '').strip()
    m = re.fullmatch(r'(\d+):(\d{1,2})\.(\d)', text)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 10
    if text.isdigit() and len(text) >= 3:
        minutes = int(text[:-3] or 0)
        return minutes * 60 + int(text[-3:-1]) + int(text[-1]) / 10
    return None


def _gap(time_a, time_b):
    a, b = _seconds(time_a), _seconds(time_b)
    if a is None or b is None:
        return None
    return round(a - b, 1)


def _brief(run):
    return {k: run.get(k) for k in
            ('date', 'venue', 'race_name', 'grade', 'field_size', 'popularity', 'finish')}


def _brief_netkeiba(run):
    """netkeiba の競走成績1行を、地方CSVの走りと同じ形にそろえる。"""
    rank = run.get('rank')
    return {
        'date': (run.get('date') or '').replace('/', ''),
        'venue': run.get('meeting'),
        'race_name': run.get('race'),
        'grade': None,               # netkeiba はレース名に格が入る（例「ファンタジーS(G3)」）
        'field_size': run.get('field_size'),
        'popularity': run.get('ninki'),
        'finish': rank if isinstance(rank, int) else None,   # 中止は None
    }


# 前走の相手を netkeiba で引くときの1頭あたりの走数。JRA所属馬と同じ深さにする。
OPPONENT_NETKEIBA_RUNS = JRA_RECENT_RUNS

# 続けてこの頭数だけ取れなければ、netkeiba が落ちている・遮断されていると見て、その回は引くのをやめる。
# 相手は1日で数十頭になるので、1頭ずつ失敗と取り直しを待つとカード作成（毎朝04:07、地方の予想は08:00）が遅れる。
# 引けなかった相手は地方CSVの走りで載る（source で分かる）。2026-12-11、セッションから試して403が続いた。
OPPONENT_GIVE_UP = 5
_DOWN = '__netkeiba_down__'   # cache に置く目印（連続失敗の数）


def _netkeiba_runs(key, sire, fetcher, sleep, cache):
    """相手1頭の全成績（中央・地方・6か月より前を含む）を netkeiba から新しい順で返す。

    1頭に絞れない・取れないときは None（呼ぶ側は地方CSVの走りに戻る）。同じ馬は1回だけ引く。
    """
    if key in cache:
        return cache[key]
    if cache.get(_DOWN, 0) >= OPPONENT_GIVE_UP:
        return None
    name, birth = key
    birth_year = int(birth[:4]) if birth[:4].isdigit() else None
    runs = None
    for attempt in range(JRA_RETRIES + 1):
        sleep(JRA_REQUEST_INTERVAL)
        try:
            found = fetcher(name, sire=sire, birth_year=birth_year,
                            limit=OPPONENT_NETKEIBA_RUNS)
            runs = None if found is None else [_brief_netkeiba(r) for r in found]
            break
        except form_module.FormError as exc:
            if attempt == JRA_RETRIES:
                logger.warning('前走の相手 %s の戦績を netkeiba から取れませんでした: %s', name, exc)
                cache[_DOWN] = cache.get(_DOWN, 0) + 1
                if cache[_DOWN] == OPPONENT_GIVE_UP:
                    logger.warning('netkeiba から続けて%d頭取れなかったので、残りの相手は地方CSVで載せます',
                                   OPPONENT_GIVE_UP)
                cache[key] = None
                return None
    cache[_DOWN] = 0
    cache[key] = runs
    return runs


def attach_prev_opponents(entries, history, day, fetcher=None, sleep=time.sleep, cache=None):
    """各馬に prev_opponents を付ける。中央のカードと同じ考え方・ほぼ同じ形。

    前走で自分を除いた上位 PREV_OPPONENTS 頭が、前走の後にどう走ったか（later_runs）と、
    前走より前に何をしてきたか（earlier_runs）。相手がまだ次走を走っていなくても、
    前走の時点の実績で格を測れる（決定ログ 2026-12-11）。

    前走の顔ぶれは月次CSVから組んだ history で決まる。相手の走りは、fetcher（netkeiba の
    馬名検索 → 競走成績）が渡されればそちらを使う。netkeiba には中央の走りも、6か月より前の
    走りも入っているので、地方CSVだけでは見えない「中央から転入してきた相手の実績」まで見える。
    1頭に絞れない・取れない相手だけ、地方CSVの走り（直近 LOOKBACK_MONTHS か月の地方だけ）に戻る。
    どちらを使ったかは各相手の source に残す。

    prev_opponents = {
        date, venue, race_no, race_name, self_finish, self_time,
        opponents: [{finish, name, gap_to_self, source, later_runs, earlier_runs}],
        later_starts, later_wins, later_top3, earlier_starts, earlier_wins,
    }
    近走が無い馬（休み明け・移籍初戦・中央馬）は None。
    """
    today = day.strftime('%Y%m%d')
    cache = {} if cache is None else cache
    by_race = {}
    for key, runs in history.items():
        for run in runs:
            by_race.setdefault((run['venue'], run['date'], run['race_no']), []).append((key, run))

    for entry in entries:
        entry['prev_opponents'] = None
        runs = [r for r in _history_of(entry, history) if r['date'] < today]
        if not runs:
            continue
        prev = runs[0]
        field = sorted(by_race.get((prev['venue'], prev['date'], prev['race_no']), []),
                       key=lambda kr: kr[1]['finish'])
        rivals = [kr for kr in field if kr[1]['umaban'] != prev['umaban']][:PREV_OPPONENTS]
        opponents = []
        for key, run in rivals:
            theirs = history.get(key, [])
            source = SOURCE_NAR_CSV
            if fetcher is not None:
                fetched = _netkeiba_runs(key, run.get('sire'), fetcher, sleep, cache)
                if fetched is not None:
                    theirs, source = fetched, SOURCE_NETKEIBA
            later = [_brief(r) for r in reversed(theirs) if prev['date'] < r['date'] < today]
            earlier = [_brief(r) for r in reversed(theirs) if r['date'] and r['date'] < prev['date']]
            opponents.append({
                'finish': run['finish'], 'name': key[0],
                'gap_to_self': _gap(run['time'], prev['time']),
                'source': source,
                'later_runs': later,       # [] は「その後まだ走っていない」
                'earlier_runs': earlier,   # [] は「前走が初出走」（地方CSVなら直近6か月の地方で）
            })
        known = [r for o in opponents for r in o['later_runs']]
        prior = [r for o in opponents for r in o['earlier_runs']]
        entry['prev_opponents'] = {
            'date': prev['date'], 'venue': prev['venue'], 'race_no': prev['race_no'],
            'race_name': prev['race_name'],
            'self_finish': prev['finish'], 'self_time': prev['time'],
            'opponents': opponents,
            'later_starts': len(known),
            'later_wins': sum(1 for r in known if r['finish'] == 1),
            'later_top3': sum(1 for r in known
                              if isinstance(r['finish'], int) and r['finish'] <= 3),
            'earlier_starts': len(prior),
            'earlier_wins': sum(1 for r in prior if r['finish'] == 1),
        }
    return entries


SOURCE_NETKEIBA = 'netkeiba'   # 中央・地方・6か月より前を含む全成績
SOURCE_NAR_CSV = '地方CSV'     # 直近6か月の地方だけ（netkeiba で1頭に絞れなかった相手）


def _fetch_months(fetch, day):
    """近走用の月次ファイルを新しい順に取る。戻り値は (月次データの並び, 注記)。

    **当月だけは必須**で、取れなければ NarError をそのまま上げる（その日のレースが
    入っているので、無ければカードが組めない）。過去月は取れなかった時点で打ち切る。
    以前は6か月のうち1ファイルが欠けただけでカード全体を作れなかった（2026-11-08 の
    添削）。nar_csv.py の前月の扱いと同じ考え方。

    欠けた月を飛ばしてさらに古い月を取りに行かないのは、近走に穴が空くと
    「前走」が黙って1走前にずれるため（推測で埋めない・第12章）。打ち切れば、
    残る近走は途切れなく正しく、足りない分は注記で判断側に知らせられる。
    """
    months = []
    for i, month in enumerate(months_back(day, LOOKBACK_MONTHS)):
        try:
            months.append(fetch(nar.MONTHLY, month))
        except nar.NarError as exc:
            if i == 0:
                raise
            logger.warning('%d年%d月の月次ファイルを取れませんでした（近走は直近%dか月で打ち切り）: %s',
                           month.year, month.month, i, exc)
            note = (f'{month.year}年{month.month}月以前の公式データを取得できず、'
                    f'近走は直近{i}か月分のみ。それより前の戦績は要確認')
            return months, note
    return months, None


def build_card(day, levels=('重賞', '準重賞'), with_entries=True, fetcher=None, today=None,
               jra_fetcher=None, jra_sleep=None, opponent_fetcher=None, jra_sources=None):
    """その日のカードを組む。

    fetcher はテスト用の差し替え口。`fetcher(type_, month)` が
    {'racelist':..., 'horselist':...} を返せばよい。
    today もテスト用の差し替え口（既定は実際の現在日）。**ここを実時刻に
    直結させたままだと、day と実際の「今日」がたまたま一致する/しないかで
    テストの通る道筋が日付をまたぐたびに変わり、テストの結果が壊れる**
    （2026-08-12に書いたテストが翌13日に失敗した）。
    jra_fetcher も同様にテスト用の差し替え口（既定は netkeiba への実アクセス）。
    jra_sources は JRA所属馬の近走の取り先の並び（jra_sources() の形）。既定は None で jra_fetcher だけを使う。
    実運用では main() がスポーツナビ → netkeiba → 手元のデータの並びを渡す。
    opponent_fetcher は前走の相手の全成績を netkeiba から引く口。**既定は None（引かない）**で、
    実運用では main() が渡す。テストが知らないうちに netkeiba へ出ていかないようにするため。
    """
    fetch = fetcher or (lambda type_, month=None: nar.race_data(type_, month))
    jra_fetcher = jra_fetcher or form_module.fetch_jra_recent_runs
    jra_sleep = jra_sleep or time.sleep

    # 当日ファイルにはその日のレースだけが入っており、いちばん新しい。
    # 取れなければ月次で代替する（月次は当日＋2日先まで入っている）。
    today = today if today is not None else nar.today_jst()
    daily = None
    if day == today:
        try:
            daily = fetch(nar.DAILY)
        except nar.NarError as exc:
            logger.warning('当日ファイルを取れませんでした（月次で代替します）: %s', exc)

    months, history_note = _fetch_months(fetch, day)

    racelist = (daily or {}).get('racelist') or []
    horselist = (daily or {}).get('horselist') or []
    if not racelist:
        racelist = [r for m in months for r in m['racelist']]
        horselist = [r for m in months for r in m['horselist']]

    races = nar.parse_races(racelist, day)
    if not races:
        raise CardError(f'{day} のレースが公式データに見つかりません（開催なし、または未掲載）')

    targets = nar.graded(races, levels)
    for race in targets:
        race['candidate'] = True

    if with_entries and targets:
        opponent_cache = {}   # 同じ相手が別のレースの前走にも居れば、netkeiba は1回だけ
        history = build_history(
            [r for m in months for r in m['racelist']],
            [r for m in months for r in m['horselist']],
        )
        for race in targets:
            entries = nar.parse_entries(horselist, race['race_id'])
            annotate(entries, history, day, race['distance'])
            attach_prev_opponents(entries, history, day, fetcher=opponent_fetcher,
                                  sleep=jra_sleep, cache=opponent_cache)
            for entry in entries:
                # 生年月日は近走の突き合わせにしか使わないので、カードには残さない。
                entry.pop('birth', None)
                # JRA所属馬は地方のCSVに近走が無いのが仕様。スポーツナビ・netkeiba・
                # 手元のデータで近走を補う（見つからなければ定型文のまま）。
                if entry.get('belongs_jra'):
                    _annotate_jra_horse(entry, jra_sources or jra_fetcher, jra_sleep, day)
                    add_going_window(entry)
                elif jra_sources:
                    _annotate_transfer(entry, jra_sources, jra_sleep, day)
            race['entries'] = entries
            # 交流重賞かどうか。中央馬が1頭でもいれば、そのレースの近走は
            # 地方のデータだけでは揃わない。判断側にそれを先に知らせる。
            race['jra_horses'] = [e['umaban'] for e in entries if e.get('belongs_jra')]
            try:      # 重賞の回顧（中央の重賞とダート交流重賞）。付け損ねてもカード作りは止めない。
                import kaiko
                kaiko.attach(race, day.isoformat())
            except Exception as exc:  # noqa: BLE001
                logger.warning('重賞の回顧を付けられませんでした: %s', exc)

    return {
        'date': day.isoformat(),
        'org': 'nar',
        'generated_at': nar.datetime.now(nar.JST).isoformat(timespec='seconds'),
        'source': 'keiba.go.jp 公式データダウンロード',
        'levels': list(levels),
        'race_count': len(races),
        # 近走の材料に使えた月数。欠けたときは判断側が「要確認」と分かるように残す。
        'history_months': len(months),
        'history_note': history_note,
        # 該当なしでも races: [] のカードを書く。**ファイルが無い状態は
        # 「取得できなかった」を意味させたい**（決定ログ「取得できなかったことを
        # 静かに0件と出さない」）。両方を同じ形にすると区別が付かなくなる。
        'races': targets,
    }


def card_path(day):
    return os.path.join(CARDS_DIR, f'{day.isoformat()}.json')


def save_card(card):
    path = card_path(date.fromisoformat(card['date']))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(card, f, ensure_ascii=False, indent=2)
        f.write('\n')
    return path


# カードの状態を1語で表す。地方は毎日どこかで開催しているが、重賞は毎日ない。
# **「今日は重賞が無い」と「カードが作れていない」を同じ扱いにしない。**
# 前者で警報を鳴らすと、平日はほぼ毎日鳴ることになり、
# 2026-08-01 を捕まえるための「買い目が届いていません」が意味を失う。
GATE_RUN = 'run'          # 対象レースがある → 検算する
GATE_NONE = 'none'        # 取得できて、該当なし → 何もしない（正常）
GATE_MISSING = 'missing'  # カードそのものが無い → 取得側が転んでいる（要確認）


def gate(day):
    path = card_path(day)
    if not os.path.exists(path):
        return GATE_MISSING, f'{path} がありません'
    try:
        with open(path, encoding='utf-8') as f:
            card = json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        return GATE_MISSING, f'{path} を読めません: {exc}'
    races = card.get('races') or []
    if not races:
        return GATE_NONE, f"{day} は {'・'.join(card.get('levels') or [])} がありません"
    return GATE_RUN, '／'.join(
        f"{r['venue']}{r['race_no']}R {r['name']}（{r['start_time']}）" for r in races)


# JRA所属馬の近走を netkeiba から取れたか（2026-10-06〜）。
#   ok         … 取れた（0件＝新馬の可能性も含む）
#   unresolved … 馬名で1頭に絞れなかった（同名馬。推測で選ばない）
#   error      … 取りに行けなかった（netkeiba に届かない Claude のサンドボックスで作った等）
# 記録が無い・error のカードは「作りたて」でも作り直す。2026-10-06 は定時実行が
# 5時間半遅れ、08:00 の朝タスクがサンドボックスでカードを作った（中央の近走が入らない）。
# 遅れて走った Actions は「作りたてのカードがある」で何もしなかった。
JRA_RETRIES = 1
JRA_LOOKUP_OK = 'ok'
JRA_LOOKUP_UNRESOLVED = 'unresolved'
JRA_LOOKUP_ERROR = 'error'
TRANSFER_NOT_FOUND = 'not_found'   # 地方所属馬の transfer_lookup だけで使う


def jra_lookup_incomplete(card):
    """JRA所属馬のうち、近走を取りに行けていない馬（馬番つき）を返す。"""
    missing = []
    for race in card.get('races') or []:
        for entry in race.get('entries') or []:
            if entry.get('belongs_jra') and entry.get('jra_lookup') not in (
                    JRA_LOOKUP_OK, JRA_LOOKUP_UNRESOLVED):
                missing.append(f"{race.get('venue', '')}{race.get('race_no', '')}R "
                               f"{entry.get('umaban')} {entry.get('name')}")
    return missing


def card_age_hours(day):
    """既にあるカードが何時間前のものか。無ければ None。"""
    path = card_path(day)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding='utf-8') as f:
            generated = json.load(f).get('generated_at')
        made = datetime.fromisoformat(generated)
    except (ValueError, TypeError, json.JSONDecodeError):
        return None
    if made.tzinfo is None:
        made = made.replace(tzinfo=nar.JST)
    return (nar.datetime.now(nar.JST) - made).total_seconds() / 3600


# ----------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description='地方競馬の当日カードを作る')
    parser.add_argument('--date', help='対象日 (YYYY-MM-DD)。既定は今日（JST）')
    parser.add_argument('--levels', default='重賞,準重賞',
                        help='拾う競走種類。既定は 重賞,準重賞')
    parser.add_argument('--no-entries', action='store_true',
                        help='出馬表を付けずに一覧だけ作る（動作確認用）')
    parser.add_argument('--skip-if-fresh', type=float, metavar='時間',
                        help='この時間以内に作ったカードがあれば何もしない')
    parser.add_argument('--notify-missing', action='store_true',
                        help='カードが無いときだけメールで知らせる')
    parser.add_argument('--gate', action='store_true',
                        help=f'カードを作らず、状態を1語で出す'
                             f'（{GATE_RUN}／{GATE_NONE}／{GATE_MISSING}）。'
                             '検算を回すかどうかの判断に使う')
    args = parser.parse_args(argv)

    day = date.fromisoformat(args.date) if args.date else nar.today_jst()
    levels = tuple(x.strip() for x in args.levels.split(',') if x.strip())

    if args.gate:
        state, detail = gate(day)
        print(state)
        logger.info('%s: %s', state, detail)
        return EXIT_OK

    if args.notify_missing:
        state, detail = gate(day)
        if state != GATE_MISSING:
            logger.info('カードはあります（%s）。知らせることはありません。', state)
            return EXIT_OK
        body = '\n'.join([
            '⚠ 地方のカードが作れていません',
            '-' * 46,
            f'対象日: {day.isoformat()}',
            f'状態: {detail}',
            '',
            'data/cards/nar/ にその日のカードがないため、地方の直前検算を',
            '回せませんでした。重賞・準重賞があったかどうかも分かりません。',
            '',
            '「地方カード作成」ワークフローの実行結果を確認してください。',
            '手動実行（workflow_dispatch）は定時実行と違って遅延しません。',
            '',
        ])
        from mailer import Mailer
        if not Mailer().send(f'⚠ 地方カード未作成 {day.isoformat()}', body):
            # 通知できなかったときだけ赤にする（check.py と同じ規約）。
            return EXIT_ERROR
        return EXIT_NOTIFIED

    if args.skip_if_fresh:
        age = card_age_hours(day)
        if age is not None and age <= args.skip_if_fresh:
            with open(card_path(day), encoding='utf-8') as f:
                incomplete = jra_lookup_incomplete(json.load(f))
            if not incomplete:
                logger.info('%s のカードは%.1f時間前に作成済みです。何もしません。', day, age)
                return EXIT_OK
            logger.warning('%s のカードは作りたてですが、JRA所属馬の近走を取れていない馬が'
                           'います（%s）。作り直します。', day, '、'.join(incomplete))

    try:
        # 前走の相手は地方CSVだけで載せる（2026-12-12〜）。netkeiba の馬名検索は 12-12 から
        # 403 が続き、その検索の多さが db.netkeiba の遮断の引き金になった疑いがある。
        # 中央のカード（近走・血統）を巻き添えにしないため、相手のためには netkeiba へ出ていかない。
        # JRA所属馬の近走（交流重賞で数頭）はスポーツナビ → netkeiba → 手元のデータの順に補う（2026-12-16〜）。
        card = build_card(day, levels=levels, with_entries=not args.no_entries,
                          jra_sources=jra_sources(day))
    except nar.NarError as exc:
        logger.error('%s', exc)
        return EXIT_ERROR
    except CardError as exc:
        # 開催が無い日は珍しくない（地方は毎日どこかでやっているが、
        # 対象日のデータが未掲載のこともある）。異常ではないので赤にしない。
        logger.info('%s', exc)
        return EXIT_OK

    path = save_card(card)
    logger.info('カードを書き出しました: %s', path)

    print(f"## {day} の地方カード（全{card['race_count']}レース / "
          f"{'・'.join(card['levels'])} {len(card['races'])}鞍）")
    print('')
    if not card['races']:
        print('該当なし。この日は重賞・準重賞がありません。')
        return EXIT_OK
    print('| 場 | R | 発走 | 種別 | レース名 | 距離 | 頭数 |')
    print('|---|---|---|---|---|---|---|')
    for race in card['races']:
        print(f"| {race['venue']} | {race['race_no']} | {race['start_time'] or ''} "
              f"| {race['grade']} | {race['name']} | {race['surface']}{race['distance']} "
              f"| {len(race.get('entries', [])) or race['field_size']} |")
    return EXIT_OK


if __name__ == '__main__':
    sys.exit(main())
