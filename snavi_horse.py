#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中央所属馬の近走を、netkeiba を使わずに取る（地方カードの交流重賞用。2026-12-16〜）。

`nar_card.py` は交流重賞に出る中央所属馬の近走を netkeiba の馬名検索で補ってきた
（`form.fetch_jra_recent_runs`）。db.netkeiba.com は 2026-12-12 から 403 が続き、
12-16 の全日本2歳優駿では中央5頭の近走が全部空になった。その代わりの取り先がこのファイル。

  1. 馬を特定する … 手元のデータで行う（名前検索はしない）。
       - 中央のカード（data/cards/*.json）に同じ名前の馬がいれば、その horse_id。
       - いなければ中央の結果の蓄積（data_jra/）で同じ名前の馬が走ったいちばん新しいレースを探し、
         スポーツナビの結果ページの馬リンクから horse_id を読む（netkeiba と同じ10桁）。
       - それも無ければ、過去の重賞の蓄積（data/trends/races/）の horse_id、
         カードの近走の「勝ち馬（自分が勝った走りでは2着馬）」の欄に名前が出る中央のレースの順に探す
         （2026-12-23、名古屋大賞典の中央馬3頭がここにしか載っておらず、近走が空になった）。
  2. スポーツナビの馬のページ（`keiba/directory/horse/{horse_id}/`）の「出走レース」を読む。
     JRA・地方・海外の全成績が載る。父と生年月日も載るので、出馬表CSVの父・馬齢と突き合わせる。
  3. JRA のレースは data_jra/ から馬場状態・正式なレース名・前後半3Fを補う
     （スポーツナビの表はレース名が4文字で切れ、馬場状態の列が無い）。

スポーツナビにも届かないときの最後の手として `local_recent_runs` がある。
中央のカードの近走（5走まで）と data_jra/ の走り（2026-07-26〜）を合わせたもので、
それより前の走り・地方の走りが抜けることがある（呼ぶ側が `jra_partial` で印を付ける）。

返す形は `form.parse_recent_runs`（netkeiba の競走成績）と同じキーにそろえる。
判断側（地方の予想）は `jra_recent_runs` の中身がどこから来たかを気にせず読めるようにするため。

外部ライブラリは使わない。
"""

import glob
import html as html_module
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request

import form
from form import FormError
from jra_card import VENUE_CODES

BASE = os.path.dirname(os.path.abspath(__file__))
CARDS_DIR = os.path.join(BASE, 'data', 'cards')
RESULTS_DIR = os.path.join(BASE, 'data_jra')
TRENDS_DIR = os.path.join(BASE, 'data', 'trends', 'races')

RESULT_URL = 'https://sports.yahoo.co.jp/keiba/race/result/{short}'
HORSE_URL = 'https://sports.yahoo.co.jp/keiba/directory/horse/{horse_id}/'
UA = 'Mozilla/5.0'   # snavi_odds.py と同じ

GOING_SHORT = {'良': '良', '稍重': '稍', '重': '重', '不良': '不'}
SURFACE = {'芝': '芝', 'ダ': 'ダート', '障': '障'}
NOT_RUN = ('取消', '除外')
# 同じ名前の候補がこれより多ければ、1頭ずつ確かめずに諦める（通信を増やさない）。
MAX_CANDIDATES = 3


class NotFoundLocally(FormError):
    """手元のデータ（中央のカード・data_jra）にその名前の馬がいない。取り直しても変わらない。"""


def _norm(text):
    """名前・父名の突き合わせ用。全角半角・大小文字・空白の違いを無くす。"""
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or '')).casefold()


def _text(fragment):
    return re.sub(r'\s+', ' ', html_module.unescape(re.sub(r'<[^>]+>', ' ', fragment or ''))).strip()


def _fetch(url, opener=None, timeout=20):
    request = urllib.request.Request(url, headers={'User-Agent': UA})
    try:
        with (opener or urllib.request.urlopen)(request, timeout=timeout) as response:
            return response.read().decode('utf-8', errors='replace')
    except (urllib.error.URLError, OSError) as exc:
        raise FormError(f'{url} を取得できませんでした: {exc}')


def _int(text):
    text = (text or '').strip()
    return int(text) if text.isdigit() else None


def _float(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _seconds(text):
    m = re.fullmatch(r'(?:(\d+):)?(\d{1,2})\.(\d)', (text or '').strip())
    if not m:
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2)) + int(m.group(3)) / 10


# ----------------------------------------------------------------------
# 手元のデータ（中央のカード・data_jra）
# ----------------------------------------------------------------------

def _race_id_from_run(run):
    """カードの近走（date・meeting「3東京4」・race_no）から中央の race_id を組む。地方・海外は None。"""
    m = re.fullmatch(r'(\d{1,2})(\D+)(\d{1,2})', str(run.get('meeting') or ''))
    date = re.match(r'(\d{4})/\d{2}/\d{2}$', str(run.get('date') or ''))
    code = VENUE_CODES.get(m.group(2)) if m else None
    if not (code and date and run.get('race_no')):
        return None
    return f'{date.group(1)}{code}{int(m.group(1)):02d}{int(m.group(3)):02d}{int(run["race_no"]):02d}'


class LocalIndex:
    """中央のカードと data_jra を名前で引けるようにしたもの。1回のカード作成で1つ作る。

    before（地方のレースの日）より前のファイルだけを読む。当日以降の結果を混ぜると、
    カードを作り直したときに中身が日によって変わってしまう。
    """

    def __init__(self, before, cards_dir=CARDS_DIR, results_dir=RESULTS_DIR, trends_dir=TRENDS_DIR):
        self.before = before.strftime('%Y%m%d')
        self.card_entries = {}   # 名前 → [(日付, entry)]
        self.card_ids = {}       # 名前 → {horse_id}（出走馬に加え、前走の相手など horse_id つきで載った馬すべて）
        self.trend_ids = {}      # 名前 → {horse_id}（data/trends/races の出走馬）
        self.winner_races = {}   # 名前 → {(日付, race_id)}（カードの近走の winner 欄に出る中央のレース）
        self.result_rows = {}    # 名前 → [(日付, race, horse)]
        self.races = {}          # race_id → race（data_jra の1レース）
        self.result_dates = set()
        self.card_dates = set()

        for path in sorted(glob.glob(os.path.join(cards_dir, '*.json'))):
            day = os.path.basename(path)[:10].replace('-', '')
            if not re.fullmatch(r'\d{8}', day) or day >= self.before:
                continue
            try:
                with open(path, encoding='utf-8') as f:
                    card = json.load(f)
            except (OSError, json.JSONDecodeError):
                continue
            self.card_dates.add(day)
            self._collect_ids(card)
            for race in card.get('races') or []:
                for entry in race.get('entries') or []:
                    if entry.get('name'):
                        self.card_entries.setdefault(_norm(entry['name']), []).append((day, entry))

        for path in sorted(glob.glob(os.path.join(results_dir, '*.json'))):
            day = os.path.basename(path)[:8]
            if not re.fullmatch(r'\d{8}', day) or day >= self.before:
                continue
            try:
                with open(path, encoding='utf-8') as f:
                    races = json.load(f)
            except (OSError, json.JSONDecodeError):
                continue
            self.result_dates.add(day)
            for race in races:
                if race.get('race_id'):
                    self.races[str(race['race_id'])] = race
                for horse in race.get('horses') or []:
                    if horse.get('馬名'):
                        self.result_rows.setdefault(_norm(horse['馬名']), []).append((day, race, horse))

        for path in sorted(glob.glob(os.path.join(trends_dir, '*.json'))):
            try:
                with open(path, encoding='utf-8') as f:
                    race = json.load(f)
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(race, dict) or not '' < str(race.get('date') or '') < self.before:
                continue
            for horse in race.get('runners') or []:
                if horse.get('name') and re.fullmatch(r'\d{10}', str(horse.get('horse_id') or '')):
                    self.trend_ids.setdefault(_norm(horse['name']), set()).add(str(horse['horse_id']))

    def _collect_ids(self, node):
        """カードのどこかに name と horse_id の組で載っている馬を拾う。

        出走馬だけだと、7月以降に中央を走っていない馬（交流重賞だけを回る古馬）が拾えない。
        前走の相手（prev_opponents）にはそういう馬も horse_id つきで載る（2026-12-16 の実測で、
        過去の交流重賞の中央馬71頭のうち出走馬・data_jra で32頭、これを足して47頭）。
        """
        if isinstance(node, dict):
            if node.get('name') and re.fullmatch(r'\d{10}', str(node.get('horse_id') or '')):
                self.card_ids.setdefault(_norm(node['name']), set()).add(str(node['horse_id']))
            if node.get('winner'):
                race_id = _race_id_from_run(node)
                if race_id:
                    # 自分が勝った走りでは、2着馬が括弧つきで入る。どちらも同じレースの出走馬。
                    winner = _norm(str(node['winner'])).strip('()')
                    self.winner_races.setdefault(winner, set()).add((node['date'], race_id))
            for value in node.values():
                self._collect_ids(value)
        elif isinstance(node, list):
            for value in node:
                self._collect_ids(value)

    def horse_ids(self, name):
        """中央のカードに載っていた horse_id（同じ名前で複数あれば複数）。"""
        return set(self.card_ids.get(_norm(name), set()))

    def latest_race_id(self, name):
        rows = self.result_rows.get(_norm(name)) or []
        return str(max(rows, key=lambda r: r[0])[1]['race_id']) if rows else None

    def fallback_ids(self, name):
        """過去の重賞の蓄積に載っていた horse_id。カードと data_jra に手がかりが無いときに使う。"""
        return set(self.trend_ids.get(_norm(name), set()))

    def winner_race_id(self, name):
        """カードの近走の winner 欄に名前が出る中央のレースのうち、いちばん新しいもの。"""
        races = self.winner_races.get(_norm(name))
        return max(races)[1] if races else None

    def known(self, name):
        key = _norm(name)
        return key in self.card_ids or key in self.result_rows


# ----------------------------------------------------------------------
# スポーツナビ
# ----------------------------------------------------------------------

HORSE_LINK = re.compile(r'/keiba/directory/horse/(\d{10})/"[^>]*>([^<]+)</a>')


def horse_id_from_result(page, name):
    """結果ページの馬リンクから、名前が一致する馬の horse_id。1頭に決まらなければ None。"""
    found = {hid for hid, text in HORSE_LINK.findall(page) if _norm(text) == _norm(name)}
    return found.pop() if len(found) == 1 else None


def parse_profile(page):
    """馬の名前・父・生年を読む。"""
    name = re.search(r'class="hr-profile__name"[^>]*>(.*?)</h2>', page, re.S)
    sire = re.search(r'class="hr-horsePedigree__gen1st hr-horsePedigree__gen1st--sire"[^>]*>(.*?)</div>',
                     page, re.S)
    birth = re.search(r'生年月日</dt>\s*<dd[^>]*>\s*(\d{4})年', page)
    return {
        'name': _text(name.group(1)) if name else None,
        'sire': _text(sire.group(1)) if sire else None,
        'birth_year': int(birth.group(1)) if birth else None,
    }


def parse_runs(page, limit=20):
    """「出走レース」の表を読む。新しい順。取消・除外は数えない（中止は残す。form.parse_recent_runs と同じ）。"""
    start = page.find('出走レース')
    table = re.search(r'<tbody>(.*?)</tbody>', page[start:], re.S) if start >= 0 else None
    if not table:
        return []
    runs = []
    for row in re.findall(r'<tr[^>]*>(.*?)</tr>', table.group(1), re.S):
        # 1着・2着・3着の着順のセルには色分けの class（hr-denma__first など）が足される。
        tds = re.findall(r'<td class="hr-table__data hr-table__data--(\w+)[^"]*">(.*?)</td>', row, re.S)
        cells = dict(tds)
        # 着順・馬番は同じ class（number）なので、並び順で取る。
        numbers = [value for kind, value in tds if kind == 'number']
        if 'date' not in cells or len(numbers) < 2:
            continue
        run = {'date': _text(cells['date']), 'source': 'sportsnavi'}

        race = cells.get('race', '')
        link = re.search(r'/keiba/race/index/(\d{10})', race)
        if link:
            run['race_id'] = '20' + link.group(1)
            run['race_no'] = int(link.group(1)[-2:])
        title = re.search(r'<a[^>]*>(.*?)</a>', race, re.S)
        run['race'] = _text(title.group(1) if title else re.sub(r'<p>.*', '', race, flags=re.S))
        detail = re.search(r'<p>(.*?)</p>', race, re.S)
        m = re.match(r'(\S+)\s+(芝|ダ|障)(\d{3,4})m\s+(\d+)頭', _text(detail.group(1)) if detail else '')
        if m:
            run['meeting'] = m.group(1)
            run['surface'] = SURFACE[m.group(2)]
            run['distance'] = int(m.group(3))
            run['field_size'] = int(m.group(4))

        rank = _text(numbers[0])
        if rank in NOT_RUN:
            continue
        run['rank'] = int(rank) if rank.isdigit() else rank
        if rank == '中止':
            run['status'] = '中止'
        umaban = _int(_text(numbers[1]))
        if umaban is not None:
            run['umaban'] = umaban

        jockey = re.match(r'(.*?)<p>\(([\d.]+)\)</p>', cells.get('name', ''), re.S)
        if jockey:
            # スポーツナビは「幸 英明」と姓名の間に空白を入れる。netkeiba・data_jra に合わせて詰める。
            run['jockey'] = re.sub(r'\s+', '', _text(jockey.group(1)))
            run['kinryo'] = _float(jockey.group(2))
        odds = re.match(r'\s*(\d+)\s*<p>\(([\d.]+)\)</p>', cells.get('odds', ''))
        if odds:
            run['ninki'] = int(odds.group(1))
            run['odds'] = _float(odds.group(2))
        weight = re.match(r'(\d{3})(?:\(([-+±]?\d+)\))?', _text(cells.get('weight')))
        if weight:
            run['weight'] = int(weight.group(1))
            if weight.group(2):
                run['weight_diff'] = int(weight.group(2).replace('±', '').replace('+', ''))
        time_cell = re.match(r'\s*([\d:.]+)\s*(?:<p>\(([-+]?[\d.]+)\)</p>)?', cells.get('time', ''))
        if time_cell:
            run['time'] = time_cell.group(1)
            if time_cell.group(2):
                run['margin'] = time_cell.group(2).lstrip('+')
        order = re.match(r'\s*([\d-]+)?\s*(?:<p>([\d.]+)</p>)?', cells.get('order', ''))
        if order:
            if order.group(1):
                run['passing'] = '-'.join(str(int(p)) for p in order.group(1).split('-') if p)
            if order.group(2):
                run['last3f'] = _float(order.group(2))
        runs.append(run)
        if len(runs) >= limit:
            break
    return runs


def parse_pedigree(page):
    """血統表から父・母・母父を読む（form.parse_pedigree と同じキー）。

    2代目は「父の父・父の母・母の父・母の母」の順に並ぶので、母父は2代目の3つめ。
    """
    def cells(gen):
        return [_text(c) for c in re.findall(
            rf'class="hr-horsePedigree__{gen} hr-horsePedigree__{gen}--(?:sire|dam)"[^>]*>(.*?)</div>',
            page, re.S)]
    first, second = cells('gen1st'), cells('genSecond')
    return {
        'sire': first[0] if len(first) > 0 else None,
        'dam': first[1] if len(first) > 1 else None,
        'broodmare_sire': second[2] if len(second) > 2 else None,
    }


# 馬場状態の略記を、form.parse_going_record の正式名に戻す。
GOING_FULL = {'良': '良', '稍': '稍重', '重': '重', '不': '不良'}


def going_record(runs):
    """近走から馬場状態別の着別度数を作る（form.parse_going_record と同じ形）。

    スポーツナビの表には馬場状態の列が無く、data_jra で補えた JRA のレースだけが数に入る。
    呼ぶ側は going_record_partial で「一部だけ」と分かるようにする。
    """
    record = {}
    for run in runs:
        going = GOING_FULL.get(run.get('going'))
        if not going or not isinstance(run.get('rank'), int):
            continue
        counts = record.setdefault(going, [0, 0, 0, 0])
        counts[min(run['rank'], 4) - 1] += 1
    return record


def going_by_surface(runs):
    """芝ダ別・馬場状態別の着別度数（form.tally_by_surface の形）。"""
    return form.tally_by_surface(
        (run.get('surface'), GOING_FULL.get(run.get('going')), run.get('rank')) for run in runs)


def card_fallback(horse_id, day, index, opener=None, limit=5):
    """中央のカードの1頭分（近走・馬場別・血統）を、netkeiba の代わりにスポーツナビから組む。

    horse_id は出馬表から分かっているので、特定の手間は無い。対象日以降の走りは落とす。
    """
    page = _fetch(HORSE_URL.format(horse_id=horse_id), opener=opener)
    before = day.strftime('%Y%m%d')
    runs = enrich([r for r in parse_runs(page, limit=999)
                   if r.get('date', '').replace('/', '') < before], index)
    return {
        'recent': runs[:limit],
        'going_record': going_record(runs),
        'going_record_by_surface': going_by_surface(runs),
        'pedigree': parse_pedigree(page),
    }


def enrich(runs, index):
    """JRA のレースに data_jra の馬場状態・正式なレース名・前後半3Fを足す。"""
    for run in runs:
        race = index.races.get(run.get('race_id') or '')
        if not race:
            continue
        run['race'] = race.get('レース名') or run.get('race')
        going = GOING_SHORT.get(race.get('馬場状態'))
        if going:   # data_jra に馬場状態が無いレースもある（その時は欄ごと載せない）
            run['going'] = going
        if race.get('前半3F') and race.get('後半3F'):
            run['pace'] = f"{race['前半3F']}-{race['後半3F']}"
    return runs


def _matches(profile, name, sire, birth_year):
    if profile.get('name') and _norm(profile['name']) != _norm(name):
        return False
    if sire and profile.get('sire') and _norm(profile['sire']) != _norm(sire):
        return False
    if birth_year and profile.get('birth_year') and profile['birth_year'] != birth_year:
        return False
    return True


def fetch_recent_runs(name, index, sire=None, birth_year=None, limit=20, opener=None):
    """スポーツナビから近走を取る。form.fetch_jra_recent_runs と同じ約束で返す。

    - list … 取れた（0件もありうる）
    - None … 1頭に絞れない・父や生年が出馬表と合わない（推測で当てない）
    - NotFoundLocally … 手元のデータにその名前が無い（馬を特定する手がかりが無い）
    - FormError … スポーツナビに届かない
    """
    ids = sorted(index.horse_ids(name))
    if not ids:
        race_id = index.latest_race_id(name)
        if not race_id:
            ids = sorted(index.fallback_ids(name))
            race_id = None if ids else index.winner_race_id(name)
        if not ids and not race_id:
            raise NotFoundLocally(f'{name} は中央のカードにも data_jra にもいません')
        if not ids:
            page = _fetch(RESULT_URL.format(short=race_id[2:]), opener=opener)
            horse_id = horse_id_from_result(page, name)
            if not horse_id:
                return None
            ids = [horse_id]
    if len(ids) > MAX_CANDIDATES:
        return None
    # 同じ名前の馬が複数いれば、父と生年が出馬表と合う馬だけを残す（突き合わせで、推測ではない）。
    matched = []
    for horse_id in ids:
        page = _fetch(HORSE_URL.format(horse_id=horse_id), opener=opener)
        if _matches(parse_profile(page), name, sire, birth_year):
            matched.append(page)
    if len(matched) != 1:
        return None
    # 馬のページは今日までの全成績を出す。対象日（当日を含む）以降の走りは落とす。
    # 過去の日のカードを作り直したときに、その後の結果が混ざらないようにするため。
    runs = [r for r in parse_runs(matched[0], limit=999)
            if r.get('date', '').replace('/', '') < index.before]
    return enrich(runs[:limit], index)


# ----------------------------------------------------------------------
# 最後の手：手元のデータだけで組む
# ----------------------------------------------------------------------

def _run_from_result(day, race, horse):
    """data_jra の1頭を、netkeiba の競走成績と同じ形にする。"""
    run = {
        'date': f'{day[:4]}/{day[4:6]}/{day[6:]}',
        'meeting': race.get('競馬場'),
        'race_id': str(race.get('race_id') or ''),
        'race_no': race.get('R'),
        'race': race.get('レース名'),
        'field_size': race.get('頭数'),
        'surface': SURFACE.get(race.get('馬場'), race.get('馬場')),
        'distance': race.get('距離'),
        'going': GOING_SHORT.get(race.get('馬場状態')),
        'rank': horse.get('着順'),
        'umaban': horse.get('馬番'),
        'waku': _int(str(horse.get('枠番') or '')),
        'jockey': horse.get('騎手'),
        'kinryo': _float(horse.get('斤量')),
        'odds': _float(horse.get('単勝')),
        'ninki': _int(str(horse.get('人気') or '')),
        'time': horse.get('タイム'),
        'passing': horse.get('通過'),
        'last3f': _float(horse.get('上り')),
        'source': 'data_jra',
    }
    if race.get('前半3F') and race.get('後半3F'):
        run['pace'] = f"{race['前半3F']}-{race['後半3F']}"
    weight = re.match(r'(\d{3})\(([-+]?\d+)\)', str(horse.get('馬体重') or ''))
    if weight:
        run['weight'], run['weight_diff'] = int(weight.group(1)), int(weight.group(2))
    # 着差：勝ち馬は2着との差をマイナスで、ほかは勝ち馬との差（netkeiba と同じ向き）。
    times = sorted((h.get('着順'), _seconds(h.get('タイム'))) for h in race.get('horses') or []
                   if isinstance(h.get('着順'), int) and _seconds(h.get('タイム')) is not None)
    mine = _seconds(horse.get('タイム'))
    if mine is not None and len(times) >= 2:
        base = times[1][1] if horse.get('着順') == times[0][0] else times[0][1]
        run['margin'] = f'{mine - base:.1f}'
    return {k: v for k, v in run.items() if v not in (None, '')}


def local_recent_runs(name, index, limit=20, **_):
    """中央のカードの近走と data_jra の走りを合わせる。スポーツナビにも届かないときだけ使う。

    抜けがありうる：カードの近走は5走まで、data_jra は 2026-07-26 から。
    カードに載っていない馬は data_jra の走りだけになり、地方・海外の走りも入らない。
    """
    key = _norm(name)
    if not index.known(name):
        raise NotFoundLocally(f'{name} は中央のカードにも data_jra にもいません')
    entry_ids = {e.get('horse_id') for _, e in index.card_entries.get(key, []) if e.get('horse_id')}
    if len(entry_ids) > 1:
        return None
    runs = {}
    cards = sorted(index.card_entries.get(key, []), key=lambda c: c[0])
    for day, entry in cards[-1:]:
        if entry.get('error'):
            continue
        for run in entry.get('recent') or []:
            runs[run.get('date')] = dict(run, source='card')
    for day, race, horse in index.result_rows.get(key, []):
        run = _run_from_result(day, race, horse)
        runs.setdefault(run['date'], run)   # 同じ日はカード（netkeiba）の行を残す
    ordered = sorted(runs.values(), key=lambda r: r.get('date') or '', reverse=True)
    return ordered[:limit]


def main(argv=None):
    import argparse
    from datetime import date
    parser = argparse.ArgumentParser(description='中央所属馬の近走をスポーツナビ（手元で特定）から取る')
    parser.add_argument('name')
    parser.add_argument('--before', help='この日より前のデータで特定する (YYYY-MM-DD)。既定は今日')
    parser.add_argument('--sire')
    parser.add_argument('--birth-year', type=int)
    parser.add_argument('--local', action='store_true', help='通信せず手元のデータだけで組む')
    args = parser.parse_args(argv)
    before = date.fromisoformat(args.before) if args.before else date.today()
    index = LocalIndex(before)
    finder = local_recent_runs if args.local else fetch_recent_runs
    try:
        runs = finder(args.name, index, sire=args.sire, birth_year=args.birth_year)
    except FormError as exc:
        print(f'取れませんでした: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(runs, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
