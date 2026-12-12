#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""スポーツナビの単勝・複勝（発売中の中間オッズ）を読む（2026-12-12〜）。

JRA 公式（jra_official.py）と netkeiba API の両方が取れないときの、単勝・複勝の3番手。
2026-12-12 に JRA 公式のオッズのページがこのセッションから 403 を返し、
netkeiba（race.netkeiba.com）も 11-14 からセッションの要求を大半弾いている。
スポーツナビは発走前から「中間オッズ」を出していて、セッションからも Actions からも届く。

  URL  https://sports.yahoo.co.jp/keiba/race/odds/tfw/{短縮race_id}
       短縮race_id は netkeiba の12桁から先頭の「20」を落とした10桁。
  発走前 … ページ上部の札が「中間オッズ」。末尾に「YYYY/MM/DD HH:MM 更新」。
  発走後 … 札が「確定オッズ」になる（CLAUDE.md の発走後の取得元と同じページ）。

戻り値は jra_official.parse_win と同じ形にしてあるので、odds.tables_from_jra_official で
netkeiba と同じ形の表になる（買い目の組み立て側を変えずに済む）。

使い方（セッションでの確認）:
  python snavi_odds.py 202609050411
"""

import argparse
import html as html_module
import re
import sys
import urllib.error
import urllib.request

URL = 'https://sports.yahoo.co.jp/keiba/race/odds/tfw/{short}'
UA = 'Mozilla/5.0'
STATUS_MIDDLE = '中間オッズ'
STATUS_FINAL = '確定オッズ'


class SnaviError(RuntimeError):
    pass


def short_id(race_id):
    race_id = str(race_id)
    if len(race_id) == 12 and race_id.startswith('20'):
        return race_id[2:]
    if len(race_id) == 10:
        return race_id
    raise SnaviError(f'race_id の形が想定外です: {race_id}')


def _text(fragment):
    return re.sub(r'\s+', ' ', html_module.unescape(re.sub(r'<[^>]+>', ' ', fragment or ''))).strip()


def _float(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def parse(page):
    """単勝・複勝の表を読む。

    戻り値：{'status': '中間オッズ' | '確定オッズ' | None, 'updated': '2026-12-12T23:40:18',
            'horses': {馬番: {name, win, win_text, place_min, place_max}}}
    取消などでオッズが数字でない馬は win を None にし、win_text に元の文字を残す。
    """
    head = re.search(r'<h3[^>]*>\s*単勝・複勝\s*</h3>', page)
    if not head:
        raise SnaviError('単勝・複勝の見出しが見つかりません（ページの書き方が変わった可能性）')
    table = re.search(r'<tbody[^>]*>(.*?)</tbody>', page[head.end():], re.S)
    if not table:
        raise SnaviError('単勝・複勝の表が見つかりません（ページの書き方が変わった可能性）')
    horses = {}
    for row in re.findall(r'<tr[^>]*>(.*?)</tr>', table.group(1), re.S):
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)
        if len(cells) < 5:
            continue
        number = _text(cells[1])
        if not number.isdigit():
            continue
        win_text = _text(cells[3])
        places = [_float(_text(s)) for s in re.findall(r'<span[^>]*>(.*?)</span>', cells[4], re.S)]
        horses[int(number)] = {
            'name': _text(cells[2]),
            'win': _float(win_text),
            'win_text': win_text,
            'place_min': places[0] if places else None,
            'place_max': places[1] if len(places) > 1 else None,
        }
    if not horses:
        raise SnaviError('単勝・複勝の表に馬の行がありません（発売前か、ページの書き方が変わった可能性）')
    status = re.search(r'hr-label--oddsStatus[^>]*>\s*([^<]+?)\s*<', page)
    updated = re.search(r'<time[^>]*datetime="([^"]+)"[^>]*>[^<]*更新', page)
    return {'status': status.group(1) if status else None,
            'updated': updated.group(1) if updated else None,
            'horses': horses}


def fetch(race_id, opener=None, timeout=20):
    request = urllib.request.Request(URL.format(short=short_id(race_id)),
                                     headers={'User-Agent': UA})
    try:
        open_url = opener or urllib.request.urlopen
        with open_url(request, timeout=timeout) as response:
            page = response.read().decode('utf-8', errors='replace')
    except (urllib.error.URLError, OSError) as exc:
        raise SnaviError(f'スポーツナビの単勝・複勝（{race_id}）を取得できませんでした: {exc}')
    return parse(page)


def main(argv=None):
    parser = argparse.ArgumentParser(description='スポーツナビの単勝・複勝（中間オッズ）を読む')
    parser.add_argument('race_id', help='netkeiba 形式の12桁（10桁の短縮形も可）')
    args = parser.parse_args(argv)
    try:
        got = fetch(args.race_id)
    except SnaviError as exc:
        print(f'エラー: {exc}', file=sys.stderr)
        return 1
    print(f"{got['status'] or '（札なし）'}  {got['updated'] or '更新時刻不明'}")
    for number, h in sorted(got['horses'].items()):
        place = (f"{h['place_min']}-{h['place_max']}" if h['place_min'] is not None else '-')
        print(f"{number:>2} {h['name']:<12} 単勝 {h['win_text']:>6}  複勝 {place}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
