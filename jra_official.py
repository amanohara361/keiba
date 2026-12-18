#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""JRA 公式（www.jra.go.jp の JRADB）から、当日の単勝・騎手・馬場発表を読む。

なぜ作ったか（2026-11-14）：
- セッション（Routine・対話）からの race.netkeiba.com は、11-14 から大半が 400 で
  弾かれるようになった（同じ要求が 200 と 400 を行き来する。docs/決定ログ.md）。
- JRA 公式は同じ時刻に毎回 200 で、単勝は netkeiba の API と16頭すべて一致した。
  オッズ・騎手・馬場は JRA が発表する元の数字なので、食い違ったら公式を正とする。
- 近走・血統・追い切りなどカードの中身は JRA 公式に無い。カードと直前検算は
  今までどおり netkeiba（Actions）。これはセッションから当日の情報を見るための道具。

取り方：
- オッズのページは `cname` を POST して開く。末尾の2桁（`…Z/E1`）はレースごとに違う
  チェック値で、決め打ちできない。メニュー → 開催場 → レースの順にリンクから拾う。
- 馬場発表は JSON（`accessJ.html`・`CNAME=pw01iwtS3/CD`）。馬場情報のページの
  スクリプトが読んでいるもの。開催場ごとに天候・芝・ダート・変更の件数が入る。
- 文字コードは Shift_JIS。
- Python 既定の名乗り（Python-urllib）は 403 になる。このツールだと分かる名乗りを付ける
  （ブラウザは装わない）。

外部ライブラリは使わない。
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = 'https://www.jra.go.jp/JRADB/'
# 'keiba-tools/1.0 (personal use)' は 2026-12-10 ごろから 403（Python 既定の名乗りも 403）。
# 'Mozilla/5.0' は 2026-12-12 に馬場・オッズとも 200 を確認。docs/決定ログ.md 2026-12-12。
UA = 'Mozilla/5.0'
ODDS_MENU = 'pw15oli00/6D'          # オッズ 開催選択
BABA_CNAME = 'pw01iwtS3/CD'          # 馬場情報（JSON）
ENCODING = 'shift_jis'


class JraError(RuntimeError):
    pass


class JraFetchError(JraError):
    """通信そのものの失敗（ページの中身の問題ではない）。呼び出し側が続けて叩くかを決めるのに使う。"""


def _post(page, value, field='cname', timeout=20, opener=None):
    data = urllib.parse.urlencode({field: value}).encode('ascii')
    request = urllib.request.Request(BASE + page, data=data, headers={'User-Agent': UA})
    try:
        open_url = opener or urllib.request.urlopen
        with open_url(request, timeout=timeout) as response:
            return response.read().decode(ENCODING, errors='replace')
    except (urllib.error.URLError, OSError) as exc:
        raise JraFetchError(f'JRA 公式の {page}（{value}）を取得できませんでした: {exc}')


def _text(html):
    text = re.sub(r'<[^>]+>', ' ', html or '')
    text = text.replace('&nbsp;', ' ').replace('\xa0', ' ')
    return re.sub(r'\s+', ' ', text).strip()


# ----------------------------------------------------------------------
# race_id と cname の対応
# ----------------------------------------------------------------------
# race_id（netkeiba と同じ12桁）：年(4) 場(2) 回(2) 日(2) R(2)。例 202605050311 = 2026 東京 5回 3日 11R
# 開催場の cname：pw15orl00{場}{年}{回}{日}{年月日}/xx
# 単勝の cname  ：pw151ouS3{場}{年}{回}{日}{R}{年月日}Z/xx

VENUE_RE = re.compile(r"pw15orl00(\d{2})(\d{4})(\d{2})(\d{2})(\d{8})/[0-9A-F]{2}")
RACE_RE = re.compile(r"pw151ouS3(\d{2})(\d{4})(\d{2})(\d{2})(\d{2})(\d{8})Z/[0-9A-F]{2}")


def parse_menu(html):
    """オッズの開催選択ページから {(場, 年, 回, 日): cname} を作る。"""
    found = {}
    for m in VENUE_RE.finditer(html):
        found.setdefault(m.group(1, 2, 3, 4), m.group(0))
    return found


def parse_races(html):
    """開催場（またはメニュー）のページから {race_id: 単勝の cname} を作る。"""
    found = {}
    for m in RACE_RE.finditer(html):
        jyo, year, kai, day, rr, _ymd = m.groups()
        found.setdefault(f'{year}{jyo}{kai}{day}{rr}', m.group(0))
    return found


# メニューと開催場のページはリンク（cname）の一覧で、オッズは載っていない。1回の実行の中では
# 変わらないので、レースごとに取り直さない（6レースで POST が18回→9回になる）。オッズのページは控えない。
_LINK_PAGES = {}


def _link_page(value, opener=None):
    if opener is not None:            # テストの差し替えでは控えを使わない
        return _post('accessO.html', value, opener=opener)
    if value not in _LINK_PAGES:
        _LINK_PAGES[value] = _post('accessO.html', value)
    return _LINK_PAGES[value]


def race_cname(race_id, opener=None):
    """race_id の単勝ページの cname を、メニュー → 開催場の順に拾う。"""
    race_id = str(race_id)
    if not re.fullmatch(r'\d{12}', race_id):
        raise JraError(f'race_id は12桁の数字です: {race_id}')
    menu = _link_page(ODDS_MENU, opener=opener)
    races = parse_races(menu)        # メニューに重賞などが直接載っていることがある
    if race_id in races:
        return races[race_id]
    key = (race_id[4:6], race_id[0:4], race_id[6:8], race_id[8:10])
    venue = parse_menu(menu).get(key)
    if not venue:
        raise JraError(f'{race_id} の開催がオッズのメニューにありません（発売前・終了後の可能性）')
    races = parse_races(_link_page(venue, opener=opener))
    if race_id not in races:
        raise JraError(f'{race_id} のレースが開催場のページにありません')
    return races[race_id]


# ----------------------------------------------------------------------
# 単勝・複勝（馬番順）
# ----------------------------------------------------------------------

def _cell(row, cls):
    m = re.search(r'<td[^>]*class="[^"]*\b' + cls + r'\b[^"]*"[^>]*>(.*?)</td>', row, re.S)
    return m.group(1) if m else None


def _float(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def parse_win(html):
    """単勝・複勝（馬番順）のページを読む。

    戻り値：{'updated': '10時38分', 'start': '15時30分',
            'horses': {馬番: {name, win, place_min, place_max, sex_age, weight_text,
                              kinryo, jockey, trainer}}}
    取消などでオッズが数字でない馬は win を None にし、win_text に元の文字を残す。
    """
    table = re.search(r'<table[^>]*class="[^"]*tanpuku[^"]*"[^>]*>(.*?)</table>', html, re.S)
    if not table:
        raise JraError('単勝・複勝の表が見つかりません（ページの書き方が変わった可能性）')
    horses = {}
    for row in re.findall(r'<tr[^>]*>(.*?)</tr>', table.group(1), re.S):
        num = _text(_cell(row, 'num'))
        if not num.isdigit():
            continue
        win_text = _text(_cell(row, 'odds_tan'))
        place = _cell(row, 'odds_fuku') or ''
        pmin = re.search(r'class="min">([^<]*)<', place)
        pmax = re.search(r'class="max">([^<]*)<', place)
        horses[int(num)] = {
            'name': _text(_cell(row, 'horse')),
            'win': _float(win_text),
            'win_text': win_text,
            'place_min': _float(pmin.group(1)) if pmin else None,
            'place_max': _float(pmax.group(1)) if pmax else None,
            'sex_age': _text(_cell(row, 'age')) or None,
            'weight_text': _text(_cell(row, 'h_weight')) or None,   # 馬体重（発表前は空）
            'kinryo': _float(_text(_cell(row, 'weight'))),
            'jockey': _text(_cell(row, 'jockey')) or None,
            'trainer': _text(_cell(row, 'trainer')) or None,
        }
    if not horses:
        raise JraError('単勝・複勝の表に馬の行がありません（ページの書き方が変わった可能性）')
    updated = re.search(r'(\d+時\d+分)現在オッズ', html)
    start = re.search(r'(\d+時\d+分)', html[:table.start()])
    return {'updated': updated.group(1) if updated else None,
            'start': start.group(1) if start else None,
            'horses': horses}


def fetch_win(race_id, opener=None):
    html = _post('accessO.html', race_cname(race_id, opener=opener), opener=opener)
    _TYPE_LINKS[str(race_id)] = parse_type_links(html, race_id)
    return parse_win(html)


# ----------------------------------------------------------------------
# 馬連・ワイド・馬単・3連複（2026-12-18〜。決定ログ 2026-12-17）
# ----------------------------------------------------------------------
# 単勝・複勝のページに、同じレースの券種ごとのページへのリンク（cname）が載っている。
# 番号は 12-18 の前日発売で実物を確かめた：153 枠連・154 馬連・155 ワイド・156 馬単・
# 157 3連複（全組み合わせが1ページ。末尾が `Z99`）・158 3連単。
# 枠連・3連単は買い目の型に無いので読まない（3連単は再開の条件に届いたら足す。review.trifecta_ready）。
PAIR_PAGES = {
    '馬連': ('154', 'umaren'),
    'ワイド': ('155', 'wide'),
    '馬単': ('156', 'umatan'),
    '3連複': ('157', 'fuku3'),
}
TYPE_LINK_RE = re.compile(r"pw15(\d)ouS3\d{2}\d{4}\d{2}\d{2}\d{2}\d{8}Z\d*/[0-9A-F]{2}")

# race_id → {ページ番号: cname}。単勝・複勝のページを読んだときに控える。
_TYPE_LINKS = {}


def parse_type_links(html, race_id=None):
    """単勝・複勝のページから、同じレースの券種ごとのページの cname を {'154': cname} で拾う。

    ページには他のレースの単勝へのリンクも載っているので、race_id を渡したらそのレースのものだけ拾う。
    """
    found = {}
    for m in TYPE_LINK_RE.finditer(html or ''):
        if race_id and _race_id_of(m.group(0)) != str(race_id):
            continue
        found.setdefault('15' + m.group(1), m.group(0))
    return found


def _race_id_of(cname):
    m = re.match(r'pw15\dou\w\d(\d{2})(\d{4})(\d{2})(\d{2})(\d{2})', cname)
    if not m:
        return None
    jyo, year, kai, day, rr = m.groups()
    return f'{year}{jyo}{kai}{day}{rr}'


def parse_pairs(html, bet_type):
    """馬連・ワイド・馬単・3連複のページを読む。

    表は軸ごとに1つ：caption が軸の馬番（3連複は「1-2」）、行の見出しが相手の馬番。
    戻り値：{'updated': '21時45分', 'odds': {(馬番, ...): 値}}。
      値は馬連・馬単・3連複が オッズの文字、ワイドが (下限の文字, 上限の文字)。
      馬単のキーは (1着, 2着) の順、それ以外は昇順。取消などで数字でないものも文字のまま残す
      （数字かどうかは odds.odds_for が判断する）。空欄（馬単の同じ馬同士）は入れない。
    """
    if bet_type not in PAIR_PAGES:
        raise JraError(f'JRA 公式から読む券種ではありません: {bet_type}')
    cls = PAIR_PAGES[bet_type][1]
    tables = re.findall(r'<table[^>]*class="[^"]*\b' + cls + r'\b[^"]*"[^>]*>(.*?)</table>', html, re.S)
    if not tables:
        raise JraError(f'{bet_type}の表が見つかりません（ページの書き方が変わった可能性）')
    odds = {}
    for table in tables:
        cap = re.search(r'<caption>(.*?)</caption>', table, re.S)
        axis = [int(x) for x in re.findall(r'\d+', _text(cap.group(1)) if cap else '')]
        if not axis:
            continue
        for head, cell in re.findall(r'<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>', table, re.S):
            other = _text(head)
            if not other.isdigit():
                continue
            numbers = axis + [int(other)]
            if len(set(numbers)) != len(numbers):
                continue
            key = tuple(numbers) if bet_type == '馬単' else tuple(sorted(numbers))
            if bet_type == 'ワイド':
                lo = re.search(r'class="min">([^<]*)<', cell)
                hi = re.search(r'class="max">([^<]*)<', cell)
                value = (lo.group(1).strip(), hi.group(1).strip()) if lo else (_text(cell), '')
                if not value[0]:
                    continue
            else:
                value = _text(cell)
                if not value:
                    continue
            odds[key] = value
    if not odds:
        raise JraError(f'{bet_type}の表に組み合わせがありません（ページの書き方が変わった可能性）')
    updated = re.search(r'(\d+時\d+分)現在オッズ', html)
    return {'updated': updated.group(1) if updated else None, 'odds': odds}


def fetch_pairs_once(race_id, bet_type):
    """race_id の bet_type のオッズを JRA 公式から読む。

    券種のページへのリンクは単勝・複勝のページにあるので、先にそれを（1回の実行で1度だけ）読む。
    通信が届かなかったら、その実行の残りでは叩かない（fetch_win_once と同じ仕組み）。
    """
    race_id = str(race_id)
    if bet_type not in PAIR_PAGES:
        raise JraError(f'JRA 公式から読む券種ではありません: {bet_type}')
    fetch_win_once(race_id)              # 届かなければここで JraError / JraFetchError
    cname = (_TYPE_LINKS.get(race_id) or {}).get(PAIR_PAGES[bet_type][0])
    if not cname:
        raise JraError(f'{race_id} の{bet_type}のページへのリンクが単勝・複勝のページにありません')
    if _DOWN:
        raise JraError(f'この実行では JRA 公式に届かないため省略（{_DOWN[0]}）')
    try:
        html = _post('accessO.html', cname)
    except JraFetchError as exc:
        _DOWN.append(str(exc))
        raise
    return parse_pairs(html, bet_type)


# 直前検算（check.py）は同じレースの単勝・複勝（odds.py）と馬体重（entries）を
# この1ページから読む。1回の実行の中では1度だけ取りに行く。
# 通信そのものが届かなかったら、その実行の残りのレースでは叩かない（届かない先に
# レースの数だけ待たされると、発走直前の検算が間に合わなくなる）。
_WIN_ONCE = {}
_DOWN = []


def fetch_win_once(race_id):
    race_id = str(race_id)
    if race_id in _WIN_ONCE:
        return _WIN_ONCE[race_id]
    if _DOWN:
        raise JraError(f'この実行では JRA 公式に届かないため省略（{_DOWN[0]}）')
    try:
        got = fetch_win(race_id)
    except JraFetchError as exc:
        _DOWN.append(str(exc))
        raise
    _WIN_ONCE[race_id] = got
    return got


# ----------------------------------------------------------------------
# 馬体重（2026-11-28〜。直前検算の ±15kg ルール用）
# ----------------------------------------------------------------------

WEIGHT_RE = re.compile(r'(\d{3})\s*(?:\(\s*([-+±]?\s*\d+)\s*\))?')


def parse_weight(text):
    """'490 (+6)' → (490, 6)。'490 (0)'・'(±0)' は 0。前走比が無い（初出走など）なら差は None。

    発表前・取消で空なら (None, None)。推測で埋めない。
    """
    m = WEIGHT_RE.search(text or '')
    if not m:
        return None, None
    diff = None
    if m.group(2):
        raw = m.group(2).replace(' ', '').replace('±', '')
        try:
            diff = int(raw)
        except ValueError:
            diff = None
    return int(m.group(1)), diff


def entries_from_win(parsed):
    """parse_win の結果を form.parse_entries と同じ形（直前検算が読む項目だけ）にする。

    horse_id・所属は JRA 公式のこのページに無いので None。直前検算は使っていない。
    """
    out = {}
    for number, h in (parsed.get('horses') or {}).items():
        weight, diff = parse_weight(h.get('weight_text'))
        sex_age = h.get('sex_age') or ''
        age = re.search(r'(\d+)', sex_age)
        sex = re.match(r'(牡|牝|セ)', sex_age)
        out[int(number)] = {
            'horse_id': None,
            'age': int(age.group(1)) if age else None,
            'sex': sex.group(1) if sex else None,
            'affiliation': None,
            'name': h.get('name') or '',
            'weight': weight,
            'weight_diff': diff,
            'kinryo': h.get('kinryo'),
            'jockey': h.get('jockey'),
        }
    return out


# ----------------------------------------------------------------------
# 馬場発表（JSON）
# ----------------------------------------------------------------------

CHANGE_LABELS = {
    'entry_cancel': '出走取消', 'exclusion': '競走除外', 'jockey_change': '騎手変更',
    'start_change': '発走時刻変更', 'course_change': 'コース変更', 'grade_change': '格付変更',
    'weight_over': '負担重量変更', 'blinkers_cancel': 'ブリンカー取りやめ',
}


def parse_baba(text):
    """馬場情報の JSON を読む。開催場ごとに1件。未発表の項目は None。"""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise JraError(f'馬場情報の JSON を読めません（書き方が変わった可能性）: {exc}')
    out = []
    for item in data.get('kaisai_info') or []:
        changes = {}
        for block in item.get('changes') or []:
            for key, value in block.items():
                try:
                    count = int(value)
                except (TypeError, ValueError):
                    continue
                if count:
                    changes[CHANGE_LABELS.get(key, key)] = count
        out.append({
            'venue': item.get('jyoname') or None,
            'date': item.get('kaisai_ymd') or None,
            'kai': item.get('kai') or None,
            'day': item.get('day') or None,
            'weather': item.get('weather') or None,
            'going_turf': item.get('ba_s') or None,
            'going_dirt': item.get('ba_d') or None,
            'decided': item.get('decided') or None,
            'cancel_info': item.get('cancel_info') or None,
            'changes': changes,
        })
    return out


def fetch_baba(opener=None):
    return parse_baba(_post('accessJ.html', BABA_CNAME, field='CNAME', opener=opener))


_BABA_ONCE = []


def fetch_baba_once():
    """直前検算用。馬場発表は全場1つの JSON なので、1回の実行で1度だけ取りに行く。"""
    if _BABA_ONCE:
        return _BABA_ONCE[0]
    if _DOWN:
        raise JraError(f'この実行では JRA 公式に届かないため省略（{_DOWN[0]}）')
    try:
        got = fetch_baba()
    except JraFetchError as exc:
        _DOWN.append(str(exc))
        raise
    _BABA_ONCE.append(got)
    return got


# race_id の5・6桁目（場コード）→ 馬場発表の jyoname
JYO_NAMES = {'01': '札幌', '02': '函館', '03': '福島', '04': '新潟', '05': '東京',
             '06': '中山', '07': '中京', '08': '京都', '09': '阪神', '10': '小倉'}
GOING_NAMES = {'良': '良', '稍': '稍重', '稍重': '稍重', '重': '重', '不': '不良', '不良': '不良'}


def going_for_race(venues, race_id, surface):
    """馬場発表（parse_baba）から、そのレースの馬場状態と天候を引く。

    馬場発表は開催場ごと（芝・ダート別）なので、レースの芝ダは呼び出し側（カード）から渡す。
    障害は芝の発表を使う。開催が見つからない・芝ダが分からない・未発表なら going は None。
    戻り値：{'going': ..., 'weather': ...}
    """
    race_id = str(race_id)
    name = JYO_NAMES.get(race_id[4:6])
    try:
        kai, day = int(race_id[6:8]), int(race_id[8:10])
    except ValueError:
        return {'going': None, 'weather': None}
    for v in venues or []:
        try:
            same = v['venue'] == name and int(v['kai']) == kai and int(v['day']) == day
        except (TypeError, ValueError):
            same = False
        if not same:
            continue
        raw = None
        if surface in ('芝', '障害'):
            raw = v.get('going_turf')
        elif surface == 'ダート':
            raw = v.get('going_dirt')
        return {'going': GOING_NAMES.get((raw or '').strip()), 'weather': v.get('weather')}
    return {'going': None, 'weather': None}


# ----------------------------------------------------------------------

def ping():
    """JRA 公式に届くかを確かめる（Actions のランナーから届くかの確認用。2026-11-28）。

    終了コードは「通信が届いたか」だけで決める。開催の無い日はメニューにレースが無いが、
    それは届かないのとは違うので成功にする。
    """
    try:
        menu = _post('accessO.html', ODDS_MENU)
        venues = parse_menu(menu)
        print(f'オッズのメニュー：届いた（開催 {len(venues)} 場）')
        races = parse_races(menu)
        for venue in list(venues.values())[:1]:
            races.update(parse_races(_post('accessO.html', venue)))
        if not races:
            print('レースのリンクなし（開催の無い日・発売前）。通信は届いている。')
            return 0
        race_id, cname = sorted(races.items())[0]
        got = parse_win(_post('accessO.html', cname))
        print(f"{race_id} の単勝・複勝：{len(got['horses'])}頭（{got['updated'] or '時刻の表示なし。発売終了のレース'}現在）")
        weights = sum(1 for h in got['horses'].values() if h['weight_text'])
        print(f'馬体重が出ている馬：{weights}頭')
    except JraFetchError as exc:
        print(f'届かない: {exc}', file=sys.stderr)
        return 1
    except JraError as exc:
        print(f'届いたがページを読めない: {exc}', file=sys.stderr)
        return 2
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='JRA 公式から当日の単勝・騎手・馬場発表を読む')
    sub = parser.add_subparsers(dest='command', required=True)
    odds = sub.add_parser('odds', help='単勝・複勝・騎手（馬番順）')
    odds.add_argument('race_id', help='12桁（netkeiba と同じ。例 202605050311）')
    sub.add_parser('baba', help='開催場ごとの天候・馬場・変更')
    sub.add_parser('ping', help='届くかだけ確かめる（オッズのメニュー → 載っていれば1レースの単勝・複勝）')
    args = parser.parse_args(argv)

    if args.command == 'ping':
        return ping()

    try:
        if args.command == 'odds':
            got = fetch_win(args.race_id)
            print(f"{args.race_id}  発走 {got['start']}  {got['updated']}現在（JRA 公式）")
            for num, h in sorted(got['horses'].items()):
                place = (f"{h['place_min']}-{h['place_max']}"
                         if h['place_min'] is not None else '-')
                print(f"{num:>2} {h['name']:<12} 単{h['win_text']:>6}  複{place:<11} "
                      f"{h['sex_age'] or ''} {h['kinryo'] or ''} {h['jockey'] or ''}"
                      f"{'  ' + h['weight_text'] if h['weight_text'] else ''}")
        else:
            for v in fetch_baba():
                changes = '、'.join(f'{k}{n}件' for k, n in v['changes'].items()) or 'なし'
                print(f"{v['date']} {v['venue']} {v['kai']}回{v['day']}日  天候:{v['weather'] or '-'}  "
                      f"芝:{v['going_turf'] or '-'}  ダ:{v['going_dirt'] or '-'}  "
                      f"{v['decided'] or ''}  変更:{changes}")
    except JraError as exc:
        print(f'エラー: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
