#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中央のカードの1番目の取り先：JRA 公式の出馬表と馬のページ（2026-12-16〜）。

netkeiba（db.netkeiba）が 12-08 から Actions を CloudFront で遮断していた。ユーザーと話して、
「元の発表である JRA 公式が取れるなら、そちらを上にする」と決めた（docs/決定ログ.md 2026-12-16）。
取り先の順番は JRA 公式 → スポーツナビ → netkeiba。netkeiba にしか無いもの（追い切り・前走の装備・
前走の相手のその後）だけを netkeiba から読む。

たどり方（JRADB は cname を POST して開く。cname の末尾2桁はページごとの検査用の値で、
こちらでは作れない。必ず1つ前のページのリンクから拾う）
  1. 出馬表の開催選択（accessD.html・cname=pw01dli00/F3）。今週の開催だけが載る
  2. 開催場ごとのレース選択（pw01drl10 / 走る前の日は drl00 {場}{年}{回}{日}{年月日}/xx）。発走時刻・レース名・格・コース・距離・頭数
  3. 出馬表（pw01dde10 / 走る前の日は dde01 {場}{年}{回}{日}{R}{年月日}/xx）。馬番・馬の番号・性齢・斤量・騎手・所属・
     ブリンカー・血統・競走条件（斤量の決め方・牝馬限定・回り・内外）と、近4走（通過順・上がり3F・着差つき）
  4. 馬のページ（accessU.html・pw01dud00{馬の番号}/xx）。全成績（地方・海外を含む）と母の母

馬の番号・race_id は netkeiba と同じ（馬は10桁の登録番号、レースは 年＋場＋回＋日＋R）。

JRA 公式に無いもの：追い切り・前走のブリンカー・前走の相手のその後。馬のページの成績は
「毎週月曜に更新」（ページの注記）なので、金土のカードには前の週末までが入る。

外部ライブラリは使わない。
"""

import re
import urllib.parse
import urllib.request

import form
from form import FormError
from jra_official import UA   # 名乗りは検算と同じ（docs/決定ログ.md 2026-12-12）

BASE = 'https://www.jra.go.jp/JRADB/'
MENU_CNAME = 'pw01dli00/F3'
# 外字（髙・﨑など）が入るので shift_jis ではなく cp932 で読む（2026-12-16、12R の出馬表で落ちた）。
ENCODING = 'cp932'

VENUES = {
    '01': '札幌', '02': '函館', '03': '福島', '04': '新潟', '05': '東京',
    '06': '中山', '07': '中京', '08': '京都', '09': '阪神', '10': '小倉',
}
VENUE_CODES = {name: code for code, name in VENUES.items()}
GRADE_LABELS = {'g1': 'G1', 'g2': 'G2', 'g3': 'G3', 'jg1': 'G1', 'jg2': 'G2', 'jg3': 'G3',
                'l': 'L', 'listed': 'L'}
WEIGHT_RULES = ('ハンデ', '別定', '定量', '馬齢')
GOING_SHORT = {'良': '良', '稍重': '稍', '重': '重', '不良': '不'}
GOING_FULL = {'良': '良', '稍': '稍重', '重': '重', '不': '不良'}
NOT_RUN = ('取消', '除外')

# 1回の実行の中で、リンクから拾った cname と読んだ出馬表を覚えておく。
# 一覧 → 競走条件 → 出馬表 → 馬のページの順に同じページを読み直さないため。
_RACE_CNAMES = {}     # race_id -> 出馬表の cname
_HORSE_CNAMES = {}    # horse_id -> 馬のページの cname
_SHUTUBA = {}         # race_id -> parse_shutuba の結果
_PAST = {}            # horse_id -> 出馬表に載っていた近4走


def reset():
    for cache in (_RACE_CNAMES, _HORSE_CNAMES, _SHUTUBA, _PAST):
        cache.clear()


def _post(cname, page='accessD.html', opener=None, timeout=20):
    data = urllib.parse.urlencode({'cname': cname}).encode('ascii')
    request = urllib.request.Request(BASE + page, data=data, headers={'User-Agent': UA})
    try:
        with (opener or urllib.request.build_opener()).open(request, timeout=timeout) as response:
            html = response.read().decode(ENCODING, errors='replace')
    except Exception as exc:
        raise FormError(f'JRA公式 {page} {cname}: {exc}') from exc
    if 'パラメータエラー' in html[:3000]:
        raise FormError(f'JRA公式 {page} {cname}: パラメータエラー')
    return html


def _text(html):
    text = re.sub(r'<[^>]+>', ' ', html or '')
    text = text.replace('&nbsp;', ' ').replace('&amp;', '&')
    return re.sub(r'\s+', ' ', text).strip()


def _int(text):
    m = re.search(r'\d+', text or '')
    return int(m.group(0)) if m else None


def _float(text):
    m = re.search(r'\d+(?:\.\d+)?', text or '')
    return float(m.group(0)) if m else None


def _jockey(html, keep_mark=False):
    """騎手名。姓名の間の空白は詰める（netkeiba・data_jra にそろえる）。

    減量の印（☆▲△◇★）は、過去走では外す。今回の騎手は keep_mark=True で頭に残す
    （netkeiba の出馬表は「▲騎手名」で、unmarked_check.APPRENTICE がそれを見て減量騎手を拾う）。
    """
    text = _text(html)
    mark = re.search(r'[☆▲△◇★]', text)
    name = re.sub(r'[\s☆▲△◇★]+', '', text)
    if not name:
        return None
    return (mark.group(0) + name) if keep_mark and mark else name


def _grade(block):
    icon = re.search(r'icon_grade_s_(\w+)\.png', block or '')
    return GRADE_LABELS.get(icon.group(1).lower()) if icon else None


def _klass(text):
    """「3歳以上2勝クラス」「2歳オープン」「2歳新馬」からクラスを読む。

    新馬は JRA 公式では「メイクデビュー中京」という名前で載り、名前から読めない（netkeiba は「2歳新馬」）。
    1次スクリーニングの除外（新馬）が効くように、ここで '新馬' を返す。未勝利は名前に入るので None。
    """
    if '新馬' in (text or ''):
        return '新馬'
    m = re.search(r'(\d)勝クラス', text or '')
    if m:
        return f'{m.group(1)}勝'
    if 'オープン' in (text or ''):
        return 'OP'
    return None


def _race_id_from(cname):
    """出馬表・結果の cname（pw01dde10 / pw01dde01 / pw01sde10 ＋ 場・年・回・日・R・年月日）から race_id。

    走る前の日は出馬表が pw01dde01、走り終えた日は pw01dde10（2026-12-20 朝の実物で、12-19 が dde10・12-20 が dde01）。
    """
    m = re.match(r'pw01[ds]de(?:10|01)(\d{2})(\d{4})(\d{2})(\d{2})(\d{2})(\d{8})/', cname or '')
    if not m:
        return None
    venue, year, kai, nichi, race_no, _ = m.groups()
    return f'{year}{venue}{kai}{nichi}{race_no}'


# ----------------------------------------------------------------------
# レース一覧
# ----------------------------------------------------------------------

def parse_menu(html):
    """開催選択から {年月日(YYYYMMDD): [開催場のレース選択の cname, ...]}。

    走る前の日は pw01drl00、走り終えた日は pw01drl10。drl10 だけを拾っていたため、
    金曜の card.yml では翌日の開催が見つからず、全レースがスポーツナビに回っていた（2026-12-19）。
    """
    days = {}
    for cname in re.findall(r"pw01drl(?:10|00)\d{2}\d{4}\d{2}\d{2}\d{8}/[0-9A-F]{2}", html):
        ymd = cname[-11:-3]
        if cname not in days.setdefault(ymd, []):
            days[ymd].append(cname)
    return days


def parse_venue(html):
    """開催場1つ分のレース。card.parse_race_list と同じキー。出馬表の cname は覚えておく。"""
    races = []
    body = html[html.find('<tbody'):] if '<tbody' in html else ''
    for row in re.findall(r'<tr>(.*?)</tr>', body, re.S):
        link = re.search(r'(pw01dde(?:10|01)\d{20}/[0-9A-F]{2})', row)
        race_id = _race_id_from(link.group(1)) if link else None
        if not race_id:
            continue
        _RACE_CNAMES[race_id] = link.group(1)
        # 発走時刻が変わったレースは <td class="time on"><strong>15時11分</strong> になる
        time_cell = re.search(r'class="time[^"]*">\s*(?:<strong>)?\s*(\d{1,2})時(\d{2})分', row)
        name_cell = re.search(r'class="race_name">(.*?)</td>', row, re.S)
        divs = re.findall(r'<div[^>]*>([^<]*(?:<span[^>]*>.*?</span>)?[^<]*)</div>', name_cell.group(1), re.S) \
            if name_cell else []
        texts = [t for t in (_text(d) for d in divs) if t]
        title = texts[0] if texts else ''
        terms = texts[1] if len(texts) > 1 else title
        # 「2歳未勝利牝［指定］」の［指定］（混合）は netkeiba のレース名に無い。外す。
        name = re.sub(r'[［\[（(][^］\]）)]*[］\]）)]', '', title).strip()
        course = re.search(r'class="course">([^<]+)<', row)
        dist = re.search(r'class="dist">([\d,]+)', row)
        num = re.search(r'class="num">(\d+)', row)
        surface = _text(course.group(1)) if course else None
        surface = {'ダ': 'ダート', '障害': '障'}.get(surface, surface)
        # 障害のコースは「芝→ダート」のように書かれる。名前（「障害3歳以上未勝利」）でも分かる。
        if '障害' in title or '障害' in terms or (surface and '→' in surface):
            surface = '障'
        races.append({
            'race_id': race_id,
            'venue': VENUES.get(race_id[4:6], race_id[4:6]),
            'race_no': int(race_id[10:12]),
            'name': name,
            'start_time': f'{int(time_cell.group(1)):02d}:{time_cell.group(2)}' if time_cell else None,
            'surface': surface,
            'distance': int(dist.group(1).replace(',', '')) if dist else None,
            'turn': None,           # 一覧には無い。出馬表の競走条件で埋める
            'field_size': int(num.group(1)) if num else None,
            'grade': _grade(name_cell.group(1) if name_cell else '') or _klass(terms),
            'source': 'jra',
        })
    return races


def fetch_race_list(day, opener=None):
    """その日の全レース。JRA 公式の出馬表に載るのは今週の開催だけ（過去の日は FormError）。"""
    days = parse_menu(_post(MENU_CNAME, opener=opener))
    cnames = days.get(day.strftime('%Y%m%d'))
    if not cnames:
        raise FormError(f'{day} の開催が JRA公式の出馬表に見つかりません（載るのは今週の開催だけ）')
    races = []
    for cname in cnames:
        races += parse_venue(_post(cname, opener=opener))
    if not races:
        raise FormError(f'{day} のレース選択を JRA公式で読めませんでした')
    races.sort(key=lambda r: (r['venue'], r['race_no']))
    return races


# ----------------------------------------------------------------------
# 出馬表
# ----------------------------------------------------------------------

def parse_conditions(html):
    """出馬表の上の競走条件。conditions.fetch と同じキー（馬場・天候・コース区分は無いので None）。"""
    type_block = re.search(r'<div class="type">(.*?)</div>\s*</div>', html, re.S)
    block = type_block.group(1) if type_block else ''

    def cell(name):
        m = re.search(rf'class="cell {name}">(.*?)</div>', block, re.S)
        return _text(m.group(1)) if m else ''

    category, klass, rule, weight = cell('category'), cell('class'), cell('rule'), cell('weight')
    # 型の塊は course のセルの閉じタグの手前で切れる（</div></div> が続くため）。残り全部を読む。
    course = re.search(r'class="cell course">(.*)', block, re.S)
    course_text = _text(course.group(1)) if course else ''
    detail = re.search(r'[（(]([^）)]*)[）)]', course_text)
    note = detail.group(1) if detail else ''
    parts = re.split(r'[・\s]+', note)
    surface = {'ダート': 'ダート', '芝': '芝', '障害': '障'}.get(parts[0]) if parts and parts[0] else None
    if '障害' in category:      # 障害のコースも「（芝）」「（芝→ダート）」と書かれる
        surface = '障'
    distance = re.search(r'([\d,]{3,6})\s*メートル', course_text)
    turn = next((p for p in parts if p in ('右', '左')), None) or ('直線' if '直線' in note else None)
    loop = next((p for p in parts if p in ('内', '外', '外-内', '内2周')), None)
    if not block:
        return {}
    return {
        'going': None, 'weather': None,
        'surface': surface,
        'distance': int(distance.group(1).replace(',', '')) if distance else None,
        # 「牝（指定）」は牝馬限定。「牡・牝」は混合戦なので数えない。
        'female_only': bool(re.search(r'(?<!・)牝', rule)) and '牡' not in rule,
        'weight_rule': next((w for w in WEIGHT_RULES if w in weight), None),
        'race_terms': ' '.join(t for t in (category, klass, rule, weight) if t) or None,
        'turn': turn, 'loop': loop, 'rail': None,
        'course_note': note or None,
        'source': 'jra',
    }


# 平地の芝で2,700m以上は、JRA ではこの4つの距離だけ。それ以外の長い芝は障害。
FLAT_LONG_TURF = (3000, 3200, 3400, 3600)


def _run_surface(course, distance, run):
    """近走の芝ダ障。JRA 公式は、芝だけを走る障害（新潟・中京・福島・小倉と多くの重賞）を「芝2860」と平地と同じに書く。

    「芝ダ2970」のように両方書かれた障害しか見分けておらず、残りが芝の成績に混ざっていた（2026-12-30）。
    レース名と、平地に無い距離の両方で見分ける。race_id の無い地方・海外の走りには使わない（海外の芝4000mなどは平地）。
    """
    surface = {'ダ': 'ダート', '芝': '芝'}.get(course, '障')
    if surface == '芝' and run.get('race_id'):
        if re.search(r'障害|ジャンプ|JS$', run.get('race') or '') or (distance >= 2700 and distance not in FLAT_LONG_TURF):
            return '障'
    return surface


def _past_run(cell):
    """出馬表の近4走の1つ。form.parse_recent_runs と同じキー。走っていなければ None。"""
    date = re.search(r'class="date">(\d{4})年(\d{1,2})月(\d{1,2})日', cell)
    if not date:
        return None
    run = {'date': f'{date.group(1)}/{int(date.group(2)):02d}/{int(date.group(3)):02d}', 'source': 'jra'}
    venue = re.search(r'class="rc">([^<]+)<', cell)
    link = re.search(r'(pw01sde10\d{20}/[0-9A-F]{2})', cell)
    race_id = _race_id_from(link.group(1)) if link else None
    if race_id:
        run['race_id'] = race_id
        run['race_no'] = int(race_id[10:12])
        run['meeting'] = f'{int(race_id[6:8])}{VENUES.get(race_id[4:6], "")}{int(race_id[8:10])}'
    elif venue:
        run['meeting'] = _text(venue.group(1))
    name = re.search(r'class="name">(.*?)</div>', cell, re.S)
    if name:
        run['race'] = _text(name.group(1))
    place = re.search(r'class="place">(.*?)</div>', cell, re.S)
    rank = _text(place.group(1)).replace('着', '').strip() if place else ''
    if rank in NOT_RUN:
        return None
    run['rank'] = int(rank) if rank.isdigit() else rank
    if rank == '中止':
        run['rank'], run['status'] = '中', '中止'   # netkeiba の着順欄は「中」
    for key, cls in (('field_size', 'max'), ('umaban', 'gate'), ('ninki', 'pop')):
        m = re.search(rf'class="{cls}">(\d+)', cell)
        if m:
            run[key] = int(m.group(1))
    jockey = re.search(r'class="info_line1">\s*<div class="jockey">(.*?)</div>', cell, re.S)
    if jockey:
        run['jockey'] = _jockey(jockey.group(1))
    kinryo = re.search(r'class="info_line1">.*?class="weight">([\d.]+)', cell, re.S)
    if kinryo:
        run['kinryo'] = float(kinryo.group(1))
    dist = re.search(r'class="dist">(\d{3,4})(芝ダ|ダ芝|芝|ダ|障)', cell)
    if dist:
        run['distance'] = int(dist.group(1))
        run['surface'] = _run_surface(dist.group(2), run['distance'], run)
    time_cell = re.search(r'<p class="time">([\d:.]+)</p>', cell)
    if time_cell:
        run['time'] = time_cell.group(1)
    going = re.search(r'class="condition">([^<]+)<', cell)
    going = GOING_SHORT.get(going.group(1).split('/')[0].strip()) if going else None
    if going:
        run['going'] = going
    weight = re.search(r'class="h_weight">(\d{3})', cell)
    if weight:
        run['weight'] = int(weight.group(1))
    corners = re.findall(r'<li title="\d+コーナー通過順位">(\d+)</li>', cell)
    if corners:
        run['passing'] = '-'.join(corners)
    f3 = re.search(r'class="f3">3F\s*([\d.]+)', cell)
    if f3:
        run['last3f'] = float(f3.group(1))
    fin = re.search(r'class="fin">([^<]*)<span class="time">\(([\d.]+)\)', cell)
    if fin:
        run['winner'] = _text(fin.group(1))
        # 勝った馬の欄には2着馬と、2着馬との差が入る。netkeiba の着差（勝ち馬はマイナス）にそろえる。
        gap = fin.group(2)
        run['margin'] = f'-{gap}' if run.get('rank') == 1 and float(gap) > 0 else gap
    return run


def parse_shutuba(html):
    """出馬表。{'conditions': {...}, 'entries': {馬番: {...}}}。

    entries は form.parse_entries と同じキーに、血統（pedigree）とブリンカー（blinker）を足す。
    近4走は馬の番号ごとに覚えておき、馬のページを読んだときに通過順・上がり3F・着差を足す。
    """
    entries = {}
    body = html[html.find('<tbody'):] if '<tbody' in html else ''
    for row in re.findall(r'<tr[^>]*>(.*?)</tr>', body, re.S):
        num = re.search(r'<td class="num">\s*(\d+)', row)
        # 馬名の前にマル外・マル地などの印（<span class="horse_icon">）が付く馬がいる（2026-12-26 阪神7R で3頭落ちた）
        horse = re.search(r'class="name">(?:\s*<span class="horse_icon">.*?</span>)?\s*'
                          r'<a href="[^"]*CNAME=(pw01dud00(\d{10})/[0-9A-F]{2})">([^<]+)</a>', row, re.S)
        if not num or not horse:
            continue
        horse_id = horse.group(2)
        _HORSE_CNAMES[horse_id] = horse.group(1)
        sexage = re.search(r'class="age">(牡|牝|せん|セ)(\d+)', row)
        trainer = re.search(r'class="trainer">.*?class="division">\(([^)]+)\)', row, re.S)
        weight = re.search(r'class="cell weight">(\d{3})kg(?:<span class="transition">\(([-+±]?\d+)\))?', row)
        kinryo = re.search(r'<td class="jockey">.*?<p class="weight">\s*([\d.]+)', row, re.S)
        jockey = re.search(r'<p class="jockey">(.*?)</p>', row, re.S)
        sire = re.search(r'class="sire"><span>父：</span>([^<]*)<', row)
        dam = re.search(r'class="mare"><span>母：</span>([^<]*)<', row)
        bms = re.search(r'class="bloodmare">\(母の父：([^)<]*)\)', row)
        past = [_past_run(cell) for cell in re.findall(r'<td class="past[^"]*"[^>]*>(.*?)</td>', row, re.S)]
        _PAST[horse_id] = [run for run in past if run]
        entries[int(num.group(1))] = {
            'horse_id': horse_id,
            'age': int(sexage.group(2)) if sexage else None,
            'sex': {'せん': 'セ'}.get(sexage.group(1), sexage.group(1)) if sexage else None,
            'affiliation': trainer.group(1) if trainer else None,
            'name': _text(horse.group(3)),
            'weight': int(weight.group(1)) if weight else None,
            'weight_diff': (int(weight.group(2).replace('±', '').replace('+', ''))
                            if weight and weight.group(2) else None),
            'kinryo': float(kinryo.group(1)) if kinryo else None,
            'jockey': _jockey(jockey.group(1), keep_mark=True) if jockey else None,
            'blinker': 'horse_icon blinker' in row,
            'pedigree': {
                'sire': _text(sire.group(1)) if sire else None,
                'dam': _text(dam.group(1)) if dam else None,
                'broodmare_sire': _text(bms.group(1)) if bms else None,
            },
        }
    return {'conditions': parse_conditions(html), 'entries': entries}


def fetch_shutuba(race_id, opener=None):
    """出馬表（1回の実行で1レース1回だけ読む）。先に fetch_race_list で cname を拾っておくこと。"""
    race_id = str(race_id)
    if race_id not in _SHUTUBA:
        cname = _RACE_CNAMES.get(race_id)
        if not cname:
            raise FormError(f'{race_id} の出馬表のリンクを JRA公式のレース選択で拾えていません')
        _SHUTUBA[race_id] = parse_shutuba(_post(cname, opener=opener))
    return _SHUTUBA[race_id]


def fetch_conditions(race_id, opener=None):
    conditions = fetch_shutuba(race_id, opener=opener)['conditions']
    if not conditions:
        raise FormError(f'{race_id} の競走条件を JRA公式の出馬表で読めませんでした')
    return dict(conditions)


def fetch_entries(race_id, opener=None):
    """出馬表（form.fetch_entries の代わり）。"""
    entries = fetch_shutuba(race_id, opener=opener)['entries']
    return {umaban: dict(entry) for umaban, entry in entries.items()}


# ----------------------------------------------------------------------
# 馬のページ
# ----------------------------------------------------------------------

def parse_horse(html):
    """馬のページ。{'runs': [新しい順], 'pedigree': {...}}。取消・除外は数えない（中止は残す）。"""
    def profile(label):
        m = re.search(rf'<dt>{label}</dt>\s*<dd>(.*?)</dd>', html, re.S)
        if not m:
            return None
        return _text(re.sub(r'<span class="sanku">.*?</span>', '', m.group(1), flags=re.S)) or None

    runs = []
    start = html.find('class="date">年月日')
    table = html[start:html.find('</table>', start)] if start >= 0 else ''
    for row in re.findall(r'<tr>(.*?)</tr>', table, re.S):
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)
        if len(cells) < 14:
            continue
        date = re.match(r'(\d{4})年(\d{1,2})月(\d{1,2})日', _text(cells[0]))
        rank = _text(cells[7])
        if not date or rank in NOT_RUN:
            continue
        run = {'date': f'{date.group(1)}/{int(date.group(2)):02d}/{int(date.group(3)):02d}', 'source': 'jra'}
        link = re.search(r'(pw01sde10\d{20}/[0-9A-F]{2})', cells[2])
        race_id = _race_id_from(link.group(1)) if link else None
        venue = _text(cells[1])
        if race_id:
            run['race_id'] = race_id
            run['race_no'] = int(race_id[10:12])
            run['meeting'] = f'{int(race_id[6:8])}{venue}{int(race_id[8:10])}'
        else:
            run['meeting'] = venue
        run['race'] = _text(re.sub(r'<span class="grade_icon">.*?</span>', '', cells[2], flags=re.S))
        # 芝とダートの両方を走る障害は「芝ダ2970」「良/良」と書かれる（netkeiba は「障2970」「良」）。芝だけの障害は _run_surface。
        dist = re.match(r'(芝ダ|ダ芝|芝|ダ|障)\s*(\d{3,4})', _text(cells[3]))
        if dist:
            run['distance'] = int(dist.group(2))
            run['surface'] = _run_surface(dist.group(1), run['distance'], run)
        going = GOING_SHORT.get(_text(cells[4]).split('/')[0].strip())
        if going:
            run['going'] = going
        for key, index in (('field_size', 5), ('ninki', 6)):
            value = _int(_text(cells[index]))
            if value is not None:
                run[key] = value
        run['rank'] = int(rank) if rank.isdigit() else rank
        if rank == '中止':
            run['rank'], run['status'] = '中', '中止'
        run['jockey'] = _jockey(cells[8])
        kinryo = _float(_text(cells[9]))
        if kinryo is not None:
            run['kinryo'] = kinryo
        weight = _int(_text(cells[10]))
        if weight is not None:
            run['weight'] = weight
        if _text(cells[11]):
            run['time'] = _text(cells[11])
        winner = _text(cells[13]).strip('()（）')
        if winner:
            run['winner'] = winner
        runs.append(run)
    return {
        'runs': runs,
        'pedigree': {
            'sire': profile('父'), 'dam': profile('母'), 'broodmare_sire': profile('母の父'),
            'broodmare_dam': profile('母の母'),
        },
    }


def going_record(runs):
    """近走から馬場状態別の着別度数（form.parse_going_record と同じ形）。"""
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


def merge_past(runs, past):
    """馬のページの走りに、出馬表の近4走だけにある項目（通過順・上がり3F・着差・馬番・場名つき）を足す。"""
    by_date = {run['date']: run for run in past}
    out = []
    for run in runs:
        extra = by_date.get(run['date'])
        if extra:
            merged = dict(extra)
            merged.update({k: v for k, v in run.items() if v is not None})
            for key in ('passing', 'last3f', 'margin', 'umaban'):
                if key in extra:
                    merged[key] = extra[key]
            run = merged
        out.append(run)
    return out


def card_horse(horse_id, day, opener=None, limit=5):
    """中央のカードの1頭分（近走・馬場別・血統）。出馬表を読んだあとで呼ぶ（馬のページの cname がそこにある）。

    対象日以降の走りは落とす（作り直したカードに、その日より後の結果が混ざらないように）。
    """
    cname = _HORSE_CNAMES.get(horse_id)
    if not cname:
        raise FormError(f'{horse_id} の馬のページのリンクを JRA公式の出馬表で拾えていません')
    parsed = parse_horse(_post(cname, page='accessU.html', opener=opener))
    before = day.strftime('%Y/%m/%d')
    runs = [run for run in merge_past(parsed['runs'], _PAST.get(horse_id, [])) if run['date'] < before]
    pedigree = {k: v for k, v in parsed['pedigree'].items() if v}
    return {
        'recent': runs[:limit],
        'going_record': going_record(runs),
        'going_record_by_surface': going_by_surface(runs),
        'pedigree': {'sire': pedigree.get('sire'), 'dam': pedigree.get('dam'),
                     'broodmare_sire': pedigree.get('broodmare_sire'),
                     **({'broodmare_dam': pedigree['broodmare_dam']} if 'broodmare_dam' in pedigree else {})},
    }
