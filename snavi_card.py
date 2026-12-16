#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中央のレース一覧と出馬表を、netkeiba の代わりにスポーツナビから読む（2026-12-16〜）。

`card.py` はレース一覧（race.netkeiba の race_list_sub）と出馬表（race.netkeiba の shutuba）を
netkeiba から読む。db.netkeiba が 12-16 に Actions から遮断されているのが分かり、
race.netkeiba も同じになればカードそのものが作れない。その予備。

たどり方（1日分で 1 + 1 + 開催場の数 回。出馬表は1レース1回）
  1. 月の日程（keiba/schedule/monthly/?year=&month=）で、その日の開催のページ（race/list/{8桁}）を1つ見つける
  2. そのページの開催場の切り替え（同じ日のほかの場）を読む
  3. 開催場ごとのページで、レース（race/index/{10桁}）・発走時刻・レース名・格・コース・距離を読む
  4. 出馬表（race/denma/{10桁}）で、馬番・馬の番号・性齢・斤量・騎手・所属・馬体重・血統を読む

返す形は card.parse_race_list と form.parse_entries にそろえる。頭数は一覧に無いので None
（出馬表を読んだあとで数える）。騎手は「松山弘平」のように姓名を詰めて返す（netkeiba は「松山」）。

外部ライブラリは使わない。
"""

import re

from form import FormError
from snavi_horse import _fetch, _text

BASE = 'https://sports.yahoo.co.jp'
MONTHLY_URL = BASE + '/keiba/schedule/monthly/?year={year}&month={month}'
LIST_URL = BASE + '/keiba/race/list/{list_id}'
DENMA_URL = BASE + '/keiba/race/denma/{short}'

# card.VENUES と同じ（race_id の5〜6桁目）。
VENUES = {
    '01': '札幌', '02': '函館', '03': '福島', '04': '新潟', '05': '東京',
    '06': '中山', '07': '中京', '08': '京都', '09': '阪神', '10': '小倉',
}
GRADE_LABELS = {'g1': 'G1', 'g2': 'G2', 'g3': 'G3', 'jg1': 'G1', 'jg2': 'G2', 'jg3': 'G3', 'l': 'L'}


def day_list_ids(monthly_page, day):
    """月の日程から、その日の開催のページの番号（8桁）を拾う。"""
    ids = []
    for cell in re.findall(r'hr-tableSchedule__data--date"[^>]*>(.*?)</td>', monthly_page, re.S):
        if re.match(rf'\s*{day.day}日', cell):
            ids += re.findall(r'/keiba/race/list/(\d{8})', cell)
    return ids


def venue_list_ids(list_page):
    """開催のページの「場の切り替え」から、同じ日の全開催場のページ番号。"""
    return sorted(set(re.findall(r'/keiba/race/list/(\d{8})"[^>]*>[^<]+<', list_page)))


def _grade(block, status):
    label = re.search(r'hr-label--(\w+)', block)
    if label and label.group(1).lower() in GRADE_LABELS:
        return GRADE_LABELS[label.group(1).lower()]
    if 'オープン' in status:
        return 'OP'
    klass = re.search(r'(\d)勝クラス', status)
    return f'{klass.group(1)}勝' if klass else None


def parse_list(page):
    """開催場1つ分のレース。card.parse_race_list と同じキー。"""
    races = []
    for row in re.findall(r'hr-tableSchedule__data--date"[^>]*>(.*?)</td>\s*'
                          r'<td class="hr-tableSchedule__data"[^>]*>(.*?)</td>', page, re.S):
        head, body = row
        link = re.search(r'/keiba/race/index/(\d{10})', body)
        if not link:
            continue
        short = link.group(1)
        start = re.search(r'(\d{1,2}:\d{2})', head)
        title = re.search(r'hr-tableSchedule__title">(.*?)</span>', body, re.S)
        status = _text((re.search(r'hr-tableSchedule__statusText">(.*?)</span>', body, re.S) or [None, ''])[1])
        course = re.search(r'(芝|ダート|ダ|障害|障)・?(右|左|直線?)?[^\d]*(\d{3,4})m', status)
        surface = None
        if course:
            surface = {'ダ': 'ダート', '障害': '障'}.get(course.group(1), course.group(1))
        races.append({
            'race_id': '20' + short,
            'venue': VENUES.get(short[2:4], short[2:4]),
            'race_no': int(short[-2:]),
            # 「サラ系2歳未勝利」の「サラ系」は netkeiba に無い。そろえる。
            'name': re.sub(r'^サラ系', '', _text(title.group(1))) if title else '',
            'start_time': start.group(1) if start else None,
            'surface': surface,
            'distance': int(course.group(3)) if course else None,
            'turn': course.group(2) if course and course.group(2) else None,
            'field_size': None,
            'grade': _grade(body, status),
            'source': 'sportsnavi',
        })
    return races


def fetch_race_list(day, opener=None):
    """その日の全レース（card.fetch_race_list の予備）。開催が見つからなければ FormError。"""
    monthly = _fetch(MONTHLY_URL.format(year=day.year, month=day.month), opener=opener)
    ids = day_list_ids(monthly, day)
    if not ids:
        raise FormError(f'{day} の開催がスポーツナビの日程に見つかりません')
    first = _fetch(LIST_URL.format(list_id=ids[0]), opener=opener)
    pages = {ids[0]: first}
    for list_id in venue_list_ids(first):
        if list_id not in pages:
            pages[list_id] = _fetch(LIST_URL.format(list_id=list_id), opener=opener)
    races = [race for page in pages.values() for race in parse_list(page)]
    races.sort(key=lambda r: (r['venue'], r['race_no']))
    return races


def parse_denma(page):
    """出馬表。form.parse_entries と同じ {馬番: {...}} に、血統（pedigree）を足す。"""
    entries = {}
    for umaban, row in re.findall(r'<tr class="hr-table__row" data-uma-ban="(\d+)"[^>]*>(.*?)</tr>', page, re.S):
        horse = re.search(r'/keiba/directory/horse/(\d{10})/"[^>]*>([^<]+)</a>\s*<p>([^<]*)</p>', row)
        if not horse:
            continue
        sexage = re.match(r'\s*(牡|牝|セ)(\d+)', horse.group(3))
        jockey = re.search(r'/keiba/directory/jockey/[^"]*"[^>]*>([^<]*)</a>\s*<p>([\d.]+)</p>', row)
        trainer = re.search(r'/keiba/directory/trainer/[^"]*"[^>]*>[^<]*</a>\s*<p>\(([^)]+)\)</p>', row)
        weight = re.search(r'<p>(\d{3})(?:\(([-+±]?\d+)\))?</p>', row)
        pedigree = row[row.find('horsePedigree'):] if 'horsePedigree' in row else ''
        sire = re.search(r'父：\s*(.*?)\s*</p>', pedigree, re.S)
        dam = re.search(r'母：\s*(.*?)\s*</p>', pedigree, re.S)
        bms = re.search(r'母父：\s*(.*?)\)\s*</p>', pedigree, re.S)
        entries[int(umaban)] = {
            'horse_id': horse.group(1),
            'age': int(sexage.group(2)) if sexage else None,
            'sex': sexage.group(1) if sexage else None,
            'affiliation': trainer.group(1) if trainer else None,
            'name': _text(horse.group(2)),
            'weight': int(weight.group(1)) if weight else None,
            'weight_diff': (int(weight.group(2).replace('±', '').replace('+', ''))
                            if weight and weight.group(2) else None),
            'kinryo': float(jockey.group(2)) if jockey else None,
            'jockey': re.sub(r'\s+', '', _text(jockey.group(1))) or None if jockey else None,
            'pedigree': {
                'sire': _text(sire.group(1)) if sire else None,
                'dam': _text(dam.group(1)) if dam else None,
                'broodmare_sire': _text(bms.group(1)) if bms else None,
            },
        }
    return entries


def fetch_entries(race_id, opener=None):
    """出馬表（form.fetch_entries の予備）。"""
    return parse_denma(_fetch(DENMA_URL.format(short=str(race_id)[2:]), opener=opener))
