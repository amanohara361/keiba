#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""各馬の馬場状態別の実績と馬体重を取得する。

予想メソッド 第12章の分析シートは「馬場適性（良・稍重・重・不良）」を
必須項目に挙げている。当日の馬場が渋ったとき、印を打った馬がその馬場で
走った実績があるかどうかは**事実の照会**であって判断ではない。
ここはむしろ機械のほうが速く正確なので、直前検算で引いてくる。

**評価はしない。** 「重[0-1-0-1]」という着別度数を出すところまで。
それを見てどの馬を上げ下げするかは第5章・第9章・第10章に沿って人が決める。
かつて analyzer.py で「ゴールドシップは道悪向き」と決め打ちして
第5章（ダート不向きの芝向き父系として名指し）に真っ向から反した過ちを繰り返さない。

外部ライブラリは使わない（jra_bias.py と同じ方針）。
"""

import logging
import re
import time
import urllib.error
import urllib.request

SHUTUBA_URL = 'https://race.netkeiba.com/race/shutuba.html?race_id={race_id}'

# 馬の情報は3ページに分かれている。
# 2026-08-11、トップページ（/horse/{id}/）から競走成績と血統表が消えて
# いることを Actions 側の probe で確認した（table は db_prof_table 1つだけ）。
# それまで競走成績をトップページから読もうとしていたため、
# **道悪実績の照会は本番でずっと空を返していた**。
HORSE_URL = 'https://db.netkeiba.com/horse/{horse_id}/'
RESULT_URL = 'https://db.netkeiba.com/horse/result/{horse_id}/'
PED_URL = 'https://db.netkeiba.com/horse/ped/{horse_id}/'
HORSE_SEARCH_URL = 'https://db.netkeiba.com/?pid=horse_list&word={word}'

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')

GOING_LEVELS = ['良', '稍重', '重', '不良']
# netkeiba の競走成績は「稍」「不」と略記する。正式名に直さないと稍重・不良の
# 出走が黙って捨てられる（2026-09-27：函館SS（稍）1着のピューロマジックが
# 「稍重は出走なし」になっていた。カード全体で近5走の稍1,055走・不107走が漏れていた）。
GOING_ABBR = {'良': '良', '稍': '稍重', '稍重': '稍重', '重': '重', '不': '不良', '不良': '不良'}

# サーバへの配慮。jra_bias.py と同じ間隔にそろえる。
REQUEST_INTERVAL = 1.5

# 一時的な失敗（5xx・タイムアウト・接続断）のときだけ、数秒空けて再試行する。
# 地方の公式データで実際に踏んだ（nar.py、2026-10-07）教訓を中央にも入れる
# （2026-11-08 の添削 H2）。4xx（403=遮断、404=ページ無し）は待っても直らないので
# 再試行しない。馬ごとのページで404が出るたびに30秒待つと、カード作成が間に合わない。
RETRY_WAITS = (3, 10, 20)

logger = logging.getLogger(__name__)


class FormError(RuntimeError):
    pass


def _is_transient(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code >= 500 or exc.code == 429
    return True  # URLError（接続できない）・タイムアウト・接続断


def _fetch(url, timeout=30, opener=None, waits=None, sleep=time.sleep):
    """db.netkeiba.com は EUC-JP、race.netkeiba.com は UTF-8。両対応で読む。

    waits は再試行の間隔（秒）。既定は実アクセスなら RETRY_WAITS、opener を
    差し替えたテストでは再試行しない（nar.fetch_zip と同じ扱い）。
    """
    request = urllib.request.Request(url, headers={'User-Agent': UA})
    open_url = opener or urllib.request.urlopen
    if waits is None:
        waits = RETRY_WAITS if opener is None else ()
    for attempt in range(len(waits) + 1):
        try:
            with open_url(request, timeout=timeout) as response:
                raw = response.read()
            break
        except (urllib.error.URLError, OSError) as exc:
            if attempt < len(waits) and _is_transient(exc):
                logger.warning('%s の取得に失敗（%s）。%s秒後に再試行', url, exc, waits[attempt])
                sleep(waits[attempt])
                continue
            raise FormError(f'{url} を取得できませんでした: {exc}')

    for encoding in ('utf-8', 'euc_jp'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode('euc_jp', errors='replace')


def strip_tags(html):
    text = re.sub(r'<[^>]+>', ' ', html)
    text = text.replace('&nbsp;', ' ').replace('\xa0', ' ')
    return re.sub(r'\s+', ' ', text).strip()


# ----------------------------------------------------------------------
# 出馬表から 馬番 → horse_id・馬体重 を引く
# ----------------------------------------------------------------------

def parse_entries(page):
    """出馬表から {馬番: {horse_id, name, age, sex, affiliation, weight, weight_diff, kinryo, jockey}} を作る。"""
    entries = {}
    for row in re.findall(r'<tr class="[^"]*HorseList[^"]*"[^>]*>(.*?)</tr>', page, re.S):
        umaban = re.search(r'<td[^>]*class="[^"]*Umaban[^"]*"[^>]*>\s*(\d+)\s*</td>', row)
        horse = re.search(r'/horse/(\d+)', row)
        if not umaban or not horse:
            continue

        name = re.search(r'/horse/\d+/?"[^>]*>([^<]+)<', row)
        weight_cell = re.search(r'<td[^>]*class="[^"]*Weight[^"]*"[^>]*>(.*?)</td>', row, re.S)
        weight = weight_diff = None
        if weight_cell:
            text = strip_tags(weight_cell.group(1))
            matched = re.match(r'(\d{3})', text)
            weight = int(matched.group(1)) if matched else None
            diff = re.search(r'\(([-+±]?\d+)\)', text)
            if diff:
                try:
                    weight_diff = int(diff.group(1).replace('±', ''))
                except ValueError:
                    weight_diff = None

        # 斤量：性齢（Barei）セルの直後にある無地の Txt_C セル。
        # 列順は 枠/馬番/印/馬名/性齢/斤量/騎手/厩舎/馬体重/オッズ/人気で固定
        # （2026-09-20、probe entries-raw で実物確認。data/probe/last.txt、
        # 202609040611・ハンデンドレイクで実測。ハンデ戦は各馬ごとに斤量が
        # 違うため、朝タスクがこれまで「未取得」としていた項目）。
        kinryo = None
        kinryo_cell = re.search(
            r'<td[^>]*class="[^"]*Barei[^"]*"[^>]*>.*?</td>\s*'
            r'<td class="Txt_C">([\d.]+)</td>', row, re.S)
        if kinryo_cell:
            try:
                kinryo = float(kinryo_cell.group(1))
            except ValueError:
                kinryo = None

        # 年齢：性齢（Barei）セルの「牡3」。成長期のプラス体重の判定に使う。
        age = None
        barei = re.search(r'<td[^>]*class="[^"]*Barei[^"]*"[^>]*>[^<\d]*(\d+)', row)
        if barei:
            age = int(barei.group(1))

        # 性別：同じセルの先頭1文字（牡・牝・セ）。牝馬限定戦かどうかと斤量の比較に使う。
        # 2026-10-11 京都8R は牝馬限定だったが、カードに性別が無く、朝の note は
        # 「古馬牡馬は56kg」の前提で斤量を比べていた（検証ノート 2026-10-12週）。
        sex = None
        sex_cell = re.search(r'<td[^>]*class="[^"]*Barei[^"]*"[^>]*>\s*(牡|牝|セ)', row)
        if sex_cell:
            sex = sex_cell.group(1)

        # 所属：厩舎（Trainer）セルの先頭のラベル（美浦・栗東・地方・海外）。
        # 東西の遠征の判定に使う（予想メソッド 第2章・第3章、2026-10-24）。
        # ラベルが無ければ None のまま（推測で埋めない）。
        affiliation = None
        label = re.search(r'<td[^>]*class="[^"]*Trainer[^"]*"[^>]*>\s*'
                          r'<span class="Label\d*">\s*([^<\s]+)\s*</span>', row)
        if label:
            affiliation = label.group(1)

        # 騎手：Jockey セルの文字（2026-11-14〜）。カードに騎手が無く、朝の予想は
        # 出馬表を直接見に行っていたが、セッションからは race.netkeiba.com が
        # 大半 400 で弾かれて取れなかった（docs/決定ログ.md 2026-11-14）。
        # 未確定（空欄）なら None。
        jockey = None
        jockey_cell = re.search(r'<td[^>]*class="[^"]*Jockey[^"]*"[^>]*>(.*?)</td>', row, re.S)
        if jockey_cell:
            jockey = strip_tags(jockey_cell.group(1)) or None

        entries[int(umaban.group(1))] = {
            'horse_id': horse.group(1),
            'age': age,
            'sex': sex,
            'affiliation': affiliation,
            'name': (name.group(1).strip() if name else ''),
            'weight': weight,
            'weight_diff': weight_diff,
            'kinryo': kinryo,
            'jockey': jockey,
        }
    return entries


def fetch_entries(race_id, opener=None):
    return parse_entries(_fetch(SHUTUBA_URL.format(race_id=race_id), opener=opener))


# ----------------------------------------------------------------------
# 装備（ブリンカー）と追い切り（第1章 手順2）
# ----------------------------------------------------------------------
# 厩舎コメント（race/comment.html）はプレミアム会員向けで、行が1つも返らない。
# 手順2の材料として機械で取れるのは、馬柱の装備マークと追い切りの短評・評価まで
# （2026-10-01、シリウスS 202609040811 で probe entries-raw により実物確認）。
#
# 出馬表（shutuba.html）には装備が出ない。馬柱（shutuba_past.html）の馬名の横に
# <span class="Mark">B</span> が付く。過去走のセルには装備が出ないので、
# 「今回から着けた」は前走の馬柱と見比べて判断する（過去のレースの馬柱も
# そのレース時点の装備を出す。シリウスSで初ブリンカーの9番にBが付いていた）。

PAST_URL = 'https://race.netkeiba.com/race/shutuba_past.html?race_id={race_id}'
OIKIRI_URL = 'https://race.netkeiba.com/race/oikiri.html?race_id={race_id}'

# JRAの race_id は5・6桁目が場コード 01〜10。地方・海外の前走は race.netkeiba.com に無い。
# 地方の前走は追わない：nar.netkeiba.com の馬柱も、主催者公式（keiba.go.jp）の出馬表も
# 装備を出さない（2026-10-01、帝王賞 202644070111 で確認。前後のJRA戦でBを着けていた
# ラムジェットにどちらも印が無く、公式ページには「ブリンカー」の語が1つも無い）。
JRA_PLACE_CODES = {f'{n:02d}' for n in range(1, 11)}


def is_jra_race_id(race_id):
    return bool(race_id) and len(race_id) == 12 and race_id[4:6] in JRA_PLACE_CODES


def parse_past_table(page):
    """馬柱から {馬番: {horse_id, blinker, prev_race_id, past_race_ids}} を作る。

    prev_race_id は過去走の先頭セル（前走）。新馬など前走が無ければ None。
    past_race_ids は馬柱に載る過去走（最大5走）の race_id を新しい順に。
    """
    out = {}
    for row in re.findall(r'<tr class="HorseList[^"]*"[^>]*>(.*?)</tr>', page, re.S):
        umaban = re.search(r'<td class="Waku">\s*(\d+)\s*</td>', row)
        horse = re.search(r'<div class="Horse02">(.*?)</div>', row, re.S)
        if not umaban or not horse:
            continue
        horse_id = re.search(r'/horse/(\d+)', horse.group(1))
        # 過去走のセルは新しい順。id の末尾が race_id（地方・海外の前走も並ぶ）。
        past_ids = re.findall(r'<td class="Past[^"]*" id="myhorse_(\w+)"', row)
        prev = past_ids[0] if past_ids else None
        out[int(umaban.group(1))] = {
            'horse_id': horse_id.group(1) if horse_id else None,
            'blinker': bool(re.search(r'class="Mark">\s*B\s*<', horse.group(1))),
            'prev_race_id': prev,
            'past_race_ids': past_ids,
        }
    return out


def fetch_past_table(race_id, opener=None):
    return parse_past_table(_fetch(PAST_URL.format(race_id=race_id), opener=opener))


# ----------------------------------------------------------------------
# 過去レースの結果から 着順 → horse_id・タイム を引く（前走の相手のその後を追うため）
# ----------------------------------------------------------------------

RACE_RESULT_URL = 'https://race.netkeiba.com/race/result.html?race_id={race_id}'


def parse_result_horses(page):
    """結果ページから {date, horses:[{rank, umaban, name, horse_id, time, margin}]} を作る。

    ページには同じ HorseList の行を使う別の表（各馬ラップ表など）もあるので、
    着順の <div class="Rank"> がある行だけを読む。中止・除外・取消（着順が数字で
    ない行）は入れない。date は見出しの「2026年10月11日」から取る（無ければ None）。
    """
    date = None
    matched = re.search(r'(\d{4})年(\d{1,2})月(\d{1,2})日', page)
    if matched:
        date = '{}/{:02d}/{:02d}'.format(*(int(g) for g in matched.groups()))
    horses = []
    for row in re.split(r'<tr[^>]*class="HorseList"', page)[1:]:
        row = row.split('</tr>')[0]
        rank = re.search(r'<div class="Rank">\s*([^<]*?)\s*</div>', row)
        if not rank or not rank.group(1).isdigit():
            continue
        horse = re.search(r'/horse/(\w+)', row)
        num = re.search(r'<td class="Num Txt_C">\s*<div>\s*(\d+)', row)
        name = re.search(r'HorseNameSpan">(.*?)</span>', row, re.S)
        times = re.findall(r'<span class="RaceTime">([^<]*)</span>', row)
        horses.append({
            'rank': int(rank.group(1)),
            'umaban': int(num.group(1)) if num else None,
            'name': strip_tags(name.group(1)).strip() if name else '',
            'horse_id': horse.group(1) if horse else None,
            'time': times[0].strip() if times else '',
            'margin': times[1].strip() if len(times) > 1 else '',
        })
    horses.sort(key=lambda h: h['rank'])
    return {'date': date, 'horses': horses}


def fetch_result_horses(race_id, opener=None):
    return parse_result_horses(_fetch(RACE_RESULT_URL.format(race_id=race_id), opener=opener))


def parse_oikiri(page):
    """追い切りページから {馬番: {critic, rank}} を作る。

    critic は短評（「追毎良化」など）、rank は A〜D の評価。空なら None。
    """
    out = {}
    for row in re.findall(r'<tr class\s*=\s*"OikiriDataHead\d*\s+HorseList"[^>]*>(.*?)</tr>',
                          page, re.S):
        umaban = re.search(r'<td[^>]*class="Umaban"[^>]*>\s*(\d+)\s*</td>', row)
        if not umaban:
            continue
        critic = re.search(r'<td[^>]*class="Training_Critic"[^>]*>(.*?)</td>', row, re.S)
        rank = re.search(r'<td[^>]*class="Rank_[^"]*"[^>]*>(.*?)</td>', row, re.S)
        critic = strip_tags(critic.group(1)) if critic else ''
        rank = strip_tags(rank.group(1)) if rank else ''
        out[int(umaban.group(1))] = {
            'critic': critic or None,
            'rank': rank if re.fullmatch(r'[A-E]', rank) else None,
        }
    return out


def fetch_oikiri(race_id, opener=None):
    return parse_oikiri(_fetch(OIKIRI_URL.format(race_id=race_id), opener=opener))


# ----------------------------------------------------------------------
# 馬ごとの馬場状態別成績
# ----------------------------------------------------------------------

def _column_index(header_cells):
    """ヘッダー行から列位置を特定する（列順の変更に耐えるため）。"""
    index = {}
    for position, cell in enumerate(header_cells):
        key = re.sub(r'\s+', '', cell)
        if key.startswith('着順'):
            index.setdefault('着順', position)
        elif key == '馬場':
            index.setdefault('馬場', position)
        elif key == '距離':
            index.setdefault('距離', position)
    return index


def tally_by_surface(runs):
    """[(芝ダ, 馬場の正式名, 着順の数字), ...] を {'芝': {'良': [1着, 2着, 3着, 着外]}, 'ダート': {...}} にする。

    芝の重とダートの重は別の条件なので混ぜない（2026-12-23）。芝ダが分からない走りは数えない。
    1走も数えられなければ空の辞書。
    """
    out = {}
    for surface, going, rank in runs:
        text = surface or ''
        key = '障' if '障' in text else '芝' if '芝' in text else 'ダート' if 'ダ' in text else None
        if not key or not going or not isinstance(rank, int):
            continue
        counts = out.setdefault(key, {}).setdefault(going, [0, 0, 0, 0])
        counts[min(rank, 4) - 1] += 1
    return out


def _result_rows(page):
    """競走成績の表を (列の位置, 行の一覧) で返す。読めなければ ({}, [])。"""
    table = re.search(
        r'<table[^>]*class="[^"]*db_h_race_results[^"]*"[^>]*>(.*?)</table>', page, re.S)
    if not table:
        return {}, []
    rows = []
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', table.group(1), re.S):
        cells = [strip_tags(c) for c in
                 re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', tr, re.S)]
        if cells:
            rows.append(cells)
    return (_column_index(rows[0]), rows[1:]) if len(rows) >= 2 else ({}, [])


def parse_going_by_surface(page):
    """競走成績から、芝ダ別・馬場状態別の着別度数を作る（tally_by_surface の形）。"""
    index, rows = _result_rows(page)
    if not {'着順', '馬場', '距離'} <= set(index):
        return {}
    runs = []
    for cells in rows:
        if len(cells) <= max(index['着順'], index['馬場'], index['距離']):
            continue
        rank = cells[index['着順']].strip()
        runs.append((cells[index['距離']], GOING_ABBR.get(cells[index['馬場']].strip()),
                     int(rank) if rank.isdigit() else None))
    return tally_by_surface(runs)


def parse_going_record(page):
    """競走成績から馬場状態別の着別度数を作る（芝ダ込み。芝ダ別は parse_going_by_surface）。

    戻り値は {'良': [1着, 2着, 3着, 着外], ...}。出走が無い馬場は入らない。
    """
    index, rows = _result_rows(page)
    if '着順' not in index or '馬場' not in index:
        return {}

    record = {}
    for cells in rows:
        if len(cells) <= max(index['着順'], index['馬場']):
            continue
        going = GOING_ABBR.get(cells[index['馬場']].strip())
        rank = cells[index['着順']].strip()
        if going is None or not rank.isdigit():
            continue   # 中止・除外や、障害の「障」などは数えない
        counts = record.setdefault(going, [0, 0, 0, 0])
        place = int(rank)
        counts[place - 1 if place <= 3 else 3] += 1
    return record


def fetch_going_record(horse_id, opener=None):
    return parse_going_record(_fetch(RESULT_URL.format(horse_id=horse_id), opener=opener))


# ----------------------------------------------------------------------
# 近走と血統（方針B・カード作成で使う）
# ----------------------------------------------------------------------

# 競走成績の列。第2章の減点方式チェックリストと第8章の7つの視点が
# 必要とする事実は、ほぼこの1つの表から取れる。
#   前走着順（4〜6着ゾーン）／距離の延長短縮／騎手の乗り替わり／
#   休み明けの期間（日付の間隔）／脚質（通過順）／前走がローカル場か
RUN_COLUMNS = {
    '日付': 'date', '開催': 'meeting', '天気': 'weather', 'R': 'race_no',
    'レース名': 'race', '頭数': 'field_size', '枠番': 'waku', '馬番': 'umaban',
    'オッズ': 'odds', '人気': 'ninki', '着順': 'rank', '騎手': 'jockey',
    '斤量': 'kinryo', '距離': 'distance', '馬場': 'going', 'タイム': 'time',
    '着差': 'margin', '通過': 'passing', 'ペース': 'pace', '上り': 'last3f',
    '馬体重': 'weight', '勝ち馬': 'winner', '勝ち馬(2着馬)': 'winner',
}

NUMERIC_RUN_FIELDS = {'field_size', 'waku', 'umaban', 'ninki', 'rank', 'race_no'}
FLOAT_RUN_FIELDS = {'odds', 'kinryo', 'last3f'}


def _run_columns(header_cells):
    index = {}
    for position, cell in enumerate(header_cells):
        key = re.sub(r'\s+', '', cell)
        field = RUN_COLUMNS.get(key)
        if field:
            index.setdefault(field, position)
    return index


# 競走成績の着順欄に入る、数字以外の表記。
NOT_RUN_RANKS = {'取': '取消', '取消': '取消', '除': '除外', '除外': '除外',
                 '中': '中止', '中止': '中止'}


def parse_recent_runs(page, limit=5):
    """競走成績から直近の走りを取り出す。新しい順。取消・除外は数えない（中止は残す）。

    表の列順は netkeiba 側でよく変わるので、位置ではなく見出しで引く
    （jra_bias.py の col_index と同じ考え方）。
    """
    table = re.search(
        r'<table[^>]*class="[^"]*db_h_race_results[^"]*"[^>]*>(.*?)</table>', page, re.S)
    if not table:
        return []

    rows = []
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', table.group(1), re.S):
        cells = [strip_tags(c) for c in
                 re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', tr, re.S)]
        if cells:
            rows.append(cells)
    if len(rows) < 2:
        return []

    index = _run_columns(rows[0])
    runs = []
    for cells in rows[1:]:
        if not index or len(cells) <= max(index.values()):
            continue
        run = {}
        for field, position in index.items():
            value = cells[position].strip()
            if not value:
                continue
            if field in NUMERIC_RUN_FIELDS and value.isdigit():
                run[field] = int(value)
            elif field in FLOAT_RUN_FIELDS:
                try:
                    run[field] = float(value)
                except ValueError:
                    run[field] = value
            else:
                run[field] = value
        # 距離は「芝1200」の形。コースと数字に割る。
        distance = run.get('distance', '')
        matched = re.match(r'(芝|ダ|障)\s*(\d{3,4})', distance)
        if matched:
            run['surface'] = {'ダ': 'ダート'}.get(matched.group(1), matched.group(1))
            run['distance'] = int(matched.group(2))
        # 馬体重は「424(-2)」の形。
        weight = str(run.get('weight', ''))
        matched = re.match(r'(\d{3})\(([-+±]?\d+)\)', weight)
        if matched:
            run['weight'] = int(matched.group(1))
            try:
                run['weight_diff'] = int(matched.group(2).replace('±', ''))
            except ValueError:
                pass
        # 取消・除外は走っていないので「1走」に数えない。前走の位置に入ると、
        # 休み明けや前走の内容を読み違える（2026-10-20 決定ログ）。中止は走ったので残す。
        status = NOT_RUN_RANKS.get(str(run.get('rank', '')))
        if status in ('取消', '除外'):
            continue
        if status == '中止':
            run['status'] = '中止'
        if run:
            runs.append(run)
        if len(runs) >= limit:
            break
    return runs


def parse_pedigree(page):
    """血統表から父・母・母父を取る。

    第5章（ダート適性の父系）と第12章（血統分析）が使う。

    血統表は5代分あり、セルは rowspan で縦に結合されている。
    **rowspan の大きさが世代そのもの**なので、それだけを使う。
    いちばん大きい2つが父と母、その半分の4つが祖父母で、3番目が母父。
    リンクの出現順に頼ると、深さ優先で父系を潜っていくため
    4つ目が母になるとは限らず、静かに違う馬を拾う。
    """
    table = re.search(
        r'<table[^>]*class="[^"]*blood_table[^"]*"[^>]*>(.*?)</table>', page, re.S)
    if not table:
        return {}

    cells = re.findall(r'<td[^>]*rowspan="?(\d+)"?[^>]*>(.*?)</td>',
                       table.group(1), re.S)
    if not cells:
        return {}

    def name_of(cell_html):
        # セルには「キタサンブラック 2012 鹿毛 [ 血統 ][ 産駒 ] Halo系」と入る。
        # 先頭のリンク文字列が馬名。
        link = re.search(r'<a[^>]*>(.*?)</a>', cell_html, re.S)
        text = strip_tags(link.group(1) if link else cell_html)
        return text.split()[0] if text else ''

    widest = max(int(span) for span, _ in cells)
    parents = [name_of(html) for span, html in cells if int(span) == widest]
    grands = [name_of(html) for span, html in cells if int(span) == widest // 2]

    pedigree = {}
    if len(parents) >= 2:
        pedigree['sire'], pedigree['dam'] = parents[0], parents[1]
    if len(grands) >= 3:
        pedigree['broodmare_sire'] = grands[2]
    return pedigree


def fetch_pedigree(horse_id, opener=None):
    return parse_pedigree(_fetch(PED_URL.format(horse_id=horse_id), opener=opener))


# ----------------------------------------------------------------------
# 馬名からの検索（交流重賞に出るJRA所属馬用）
# ----------------------------------------------------------------------
#
# 地方（NAR）の公式データには馬名しか無く、netkeibaのhorse_idが無い。
# fetch_entries はレースの出馬表からしかhorse_idを引けないため、
# 「地方のレースにいるJRA所属馬」を中央側から特定する経路がここに要る。
#
# 2026-08-13にActionsのprobeで実物を確認した（data/probe/last.txt）。
#   - 検索語で1頭に絞れる場合、一覧ページではなくその馬の詳細ページが
#     直接返る。<link rel="canonical" href=".../horse/{id}/"> で確定できる。
#   - 複数該当する場合は一覧ページが返る。行ごとに
#     `value="{id}" id="chk_horse">...<a href="/horse/{id}/" title="{馬名}">`
#     という形で並ぶ。馬名が完全一致する行が1つだけなら、それを採用する。
#     0件または2件以上一致したら None（同姓同名を推測で選ばない）。

# 2026-10-06 に netkeiba の検索結果の書き方が変わった（チェックボックスの id が
# chk_horse → i-horse_{ID}、馬へのリンクが相対 → 絶対URL）。旧形式も残して両方読む。
# 旧形式だけを見ていたため、同名馬が複数いると1頭も拾えず「絞れない」になっていた
# （10/6 レディスプレリュードのテンカジョウ。2021年生と2002年生の同名馬）。
_SEARCH_ROW = re.compile(
    r'value="(\d{10})" id="(?:chk_horse|i-horse_\1)">.*?'
    r'<a href="(?:https?://db\.netkeiba\.com)?/horse/\1/" title="([^"]+)"',
    re.S)

# 候補行の全体（父名・生年を読むために行ごと取る）。
_SEARCH_ROW_FULL = re.compile(
    r'value="(\d{10})" id="(?:chk_horse|i-horse_\1)">(.*?)</tr>', re.S)

_TAGS = re.compile(r'<[^>]+>')


def _row_text(html):
    return _TAGS.sub(' ', html).replace('&nbsp;', ' ')


def parse_horse_search(page, name, sire=None, birth_year=None):
    """馬名検索の結果ページからhorse_idを1つに絞れれば返す。絞れなければNone。

    **同姓同名は推測で選ばない**という原則は変えない。ただし父名・生年という
    照合できる材料が手元にあるなら、それは推測ではなく突き合わせなので使う。

    2026-08-27、門別11Rのペンダント（オルフェーヴル産駒・2023年生）で
    実際に取りこぼした。netkeibaに1997年生の同名馬がいるため名前だけでは
    2頭に割れて None になり、関東オークスJpnII勝ちを含む中央6走が
    カードに載らなかった。カードは `sire` と `age` を持っているので、
    その2つを渡せばこの馬は一意に決まる。
    """
    canonical = re.search(
        r'<link[^>]*rel="canonical"[^>]*href="https://db\.netkeiba\.com/horse/(\d+)/"',
        page)
    if canonical:
        return canonical.group(1)

    matches = [hid for hid, title in _SEARCH_ROW.findall(page) if title == name]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        return None

    # ここから先は同姓同名が複数いる場合。手がかりが無ければ従来どおり諦める。
    if not sire and not birth_year:
        return None

    rows = {hid: _row_text(html) for hid, html in _SEARCH_ROW_FULL.findall(page)}
    narrowed = []
    for hid in matches:
        text = rows.get(hid, '')
        if sire and sire not in text:
            continue
        if birth_year and str(birth_year) not in text:
            continue
        narrowed.append(hid)
    # 絞った結果が1頭のときだけ採用する。2頭以上残ったらやはり諦める。
    return narrowed[0] if len(narrowed) == 1 else None


def horse_search_url(name, encoding='utf-8'):
    """馬名検索のURL。検索語は encoding でパーセントエンコードする。

    db.netkeiba.com は 2026-10-06 時点で EUC-JP のサイトで、UTF-8 で渡すと
    検索語が化けて1件も当たらなかった（レディスプレリュードの5頭）。
    2026-11-26 までに UTF-8 へ切り替わり、今度は EUC-JP で渡すと化けて
    1件も当たらなくなった（兵庫ジュニアグランプリのJRA所属5頭が全頭
    unresolved）。既定は UTF-8 にし、search_horse_id が当たらなければ
    EUC-JP でもう一度引く。サイトがまた戻っても取りこぼさないため。
    """
    import urllib.parse
    return HORSE_SEARCH_URL.format(
        word=urllib.parse.quote(name.encode(encoding, errors='replace')))


# 検索語のエンコードを試す順。先頭で当たらなければ次を試す。
SEARCH_ENCODINGS = ('utf-8', 'euc_jp')


HORSE_PAGE_URL = re.compile(r'https?://db\.netkeiba\.com/horse/(\d+)/?')


def _fetch_with_url(url, timeout=30, opener=None):
    """_fetch と同じだが、転送後の最終URLも返す。"""
    request = urllib.request.Request(url, headers={'User-Agent': UA})
    try:
        open_url = opener or urllib.request.urlopen
        with open_url(request, timeout=timeout) as response:
            raw = response.read()
            final = response.geturl() if hasattr(response, 'geturl') else url
    except (urllib.error.URLError, OSError) as exc:
        raise FormError(f'{url} を取得できませんでした: {exc}')
    for encoding in ('utf-8', 'euc_jp'):
        try:
            return raw.decode(encoding), final
        except UnicodeDecodeError:
            continue
    return raw.decode('euc_jp', errors='replace'), final


def search_horse_id(name, opener=None, sire=None, birth_year=None):
    for encoding in SEARCH_ENCODINGS:
        page, final = _fetch_with_url(horse_search_url(name, encoding), opener=opener)
        # 1頭に決まると馬のページへ転送される。転送先のURLで決まる。
        moved = HORSE_PAGE_URL.match(final or '')
        if moved:
            return moved.group(1)
        found = parse_horse_search(page, name, sire=sire, birth_year=birth_year)
        if found:
            return found
    return None


def fetch_jra_recent_runs(name, opener=None, limit=5, sire=None, birth_year=None):
    """馬名からnetkeibaの近走を取る。見つからなければNone（0件と区別する）。

    sire・birth_year は同姓同名を絞るための手がかり（任意）。出馬表CSVに
    どちらも入っているので、交流重賞のJRA馬にはカード側から渡している。
    """
    horse_id = search_horse_id(name, opener=opener, sire=sire, birth_year=birth_year)
    if not horse_id:
        return None
    page = _fetch(RESULT_URL.format(horse_id=horse_id), opener=opener)
    return parse_recent_runs(page, limit=limit)


# ----------------------------------------------------------------------
# 表示
# ----------------------------------------------------------------------

def format_record(counts):
    """[1,0,1,3] を "[1-0-1-3]" にする。"""
    return '[' + '-'.join(str(c) for c in counts) + ']'


def summarise(record, going):
    """当日の馬場での実績を1行にする。出走が無ければそう書く。"""
    if not record:
        return '戦績を取得できませんでした'

    parts = []
    if going:
        counts = record.get(going)
        parts.append(f'{going}{format_record(counts)}' if counts
                     else f'{going}は出走なし')
    for level in GOING_LEVELS:
        if level != going and level in record:
            parts.append(f'{level}{format_record(record[level])}')
    return ' / '.join(parts)


def has_experience(record, going):
    """その馬場で走ったことがあるか。"""
    return bool(record.get(going)) if going else True


def collect(race_id, umabans, opener=None, interval=REQUEST_INTERVAL, sleep=time.sleep):
    """指定した馬番について、馬体重と馬場別成績をまとめて引く。

    印を打った馬だけに絞って呼ぶこと（全頭引くとアクセスが増えすぎる）。
    1頭でも失敗したら、その馬だけ空にして続行する。
    """
    entries = fetch_entries(race_id, opener=opener)
    out = {}
    for umaban in umabans:
        entry = entries.get(umaban)
        if not entry:
            out[umaban] = {'record': {}, 'by_surface': {}, 'error': '出馬表に見つかりません'}
            continue
        sleep(interval)
        try:
            page = _fetch(RESULT_URL.format(horse_id=entry['horse_id']), opener=opener)
            record, by_surface, error = parse_going_record(page), parse_going_by_surface(page), None
        except FormError as exc:
            record, by_surface, error = {}, {}, str(exc)
        out[umaban] = {**entry, 'record': record, 'by_surface': by_surface, 'error': error}
    return out
