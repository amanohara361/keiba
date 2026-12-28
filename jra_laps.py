#!/usr/bin/env python3
"""JRA公式「各馬ラップタイム（PDF）」を読み取り、data/jra_laps/{race_id}.json に保存する。

対象は平地GⅠだけ（JRAの掲載は 2026-11-29 のジャパンCから。原則レース翌日に掲載）。
一覧: https://www.jra.go.jp/datafile/seiseki/laptime/{年}.html

PDFは文字を持たない画像（2ページ）。1ページ目の表だけを読む。2ページ目のポジションマップ
（各ハロン棒での先頭との差）は、1ページ目の区間ラップを積み上げれば計算で出せるので読まない。

読み方:
  1. 表の罫線を画像から見つけ、マスを1つずつ切り出して数字だけを OCR（tesseract）する。
  2. 検算する。各馬の区間ラップの合計＝走破、先頭3区間＝前半3F、5区間＝1000m通過、
     末尾4/3/2区間＝上がり4F/3F/2F。さらに data_jra/ の公式結果（着順・馬番・走破・上がり3F）と照合する。
  3. 区間ラップが1つだけ読めない・読み違えたときは、合計と部分和から場所と値を特定して直す。
     直せない行は usable: false にして保存し、予想では使わない。

有馬記念など2500mは最初の区間だけ100m（ハロン棒が 100・300・500m…にある）。600m・1000m は区間の途中に
来るので、公表の前半3F・1000m通過は前後のハロン棒の通過の中間になっている（端数の丸めで0.1秒ずれることがある）。

公式記録は走破・上がり3F・ハロンタイムだけ。各馬の区間・最高速度はトラッキングによる参考値
（JRAの注記どおり誤差がある。0.1〜0.2秒の差は差と見ない）。

OCR の部分だけは tesseract・pdfimages（poppler）・numpy・Pillow が要る（jra_laps.yml が入れる）。
検算・保存・カードへの付与（attach）は標準ライブラリだけで動く（テストもこちらだけ）。

使い方:
  python jra_laps.py fetch [年]        # 一覧を読み、まだ無いPDFを取り込む（Actions の定時）
  python jra_laps.py recheck           # 公式結果が後から入ったレースを照合し直す
  python jra_laps.py read <pdf>        # 1本だけ読んで結果を表示（保存しない）
"""
from __future__ import annotations

import glob
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import urllib.request

BASE = 'https://www.jra.go.jp/datafile/seiseki/laptime/'
LAP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'jra_laps')
DATA_JRA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data_jra')
UA = 'Mozilla/5.0'          # jra_official.py と同じ（ほかの名乗りは JRA が 403 で弾く）

VENUE_ROMAJI = {'sapporo': '01', 'hakodate': '02', 'fukushima': '03', 'niigata': '04', 'tokyo': '05',
                'nakayama': '06', 'chukyo': '07', 'kyoto': '08', 'hanshin': '09', 'kokura': '10'}
VENUE_KANJI = {'札幌': '01', '函館': '02', '福島': '03', '新潟': '04', '東京': '05',
               '中山': '06', '中京': '07', '京都': '08', '阪神': '09', '小倉': '10'}

LAP_MIN, LAP_MAX = 90, 170          # 1区間（200m）の値の範囲（0.1秒単位）
FIRST100_MIN, FIRST100_MAX = 55, 89  # 最初の区間が100mのとき（2026年の有馬記念は7.1〜7.9秒）
SPEED_MIN, SPEED_MAX = 500, 760     # 最高速度の範囲（0.1km/h単位）
FIELDS = ('time', 'first3', 't1000', 'last4', 'last3', 'last2')


# ----------------------------------------------------------------------
# 名前・番号
# ----------------------------------------------------------------------
def race_id_from_pdf(name):
    """lap_2026-05hanshin04_11.pdf → 202609050411（年・場・回・日・R）。読めなければ None。"""
    m = re.search(r'lap_(\d{4})-(\d{2})([a-z]+)(\d{2})_(\d{2})', name)
    if not m or m.group(3) not in VENUE_ROMAJI:
        return None
    return m.group(1) + VENUE_ROMAJI[m.group(3)] + m.group(2) + m.group(4) + m.group(5)


def race_id_of_run(run):
    """カードの近走1件から race_id を得る。無ければ日付・場名（例「4東京8」）・R から組み立てる。"""
    if run.get('race_id'):
        return str(run['race_id'])
    date, meeting, race_no = run.get('date'), run.get('meeting') or '', run.get('race_no')
    m = re.fullmatch(r'(\d{1,2})(\D+?)(\d{1,2})', meeting.strip())
    if not (date and m and race_no and m.group(2) in VENUE_KANJI):
        return None
    return f'{str(date)[:4]}{VENUE_KANJI[m.group(2)]}{int(m.group(1)):02d}{int(m.group(3)):02d}{int(race_no):02d}'


def list_pdfs(html):
    """一覧ページから PDF の相対パス（例 2026/lap_2026-05hanshin04_11.pdf）を、出てくる順に返す。"""
    seen, out = set(), []
    for href in re.findall(r'href="([^"]*lap_\d{4}-[^"]+\.pdf)"', html):
        if href not in seen:
            seen.add(href)
            out.append(href)
    return out


# ----------------------------------------------------------------------
# 数字の読み替え（OCR の文字列 → 0.1秒単位の整数）
# ----------------------------------------------------------------------
def to_tenths(text, kind='t'):
    """'12.8'→128、'1:33.3'→933（kind='mmss'）、'0:59.9'→599。数字以外は捨てる。読めなければ None。

    kind='lap1'（最初の区間）は、100m のときの2桁（'7.1'→71）も読む。
    kind='t' は 3桁（10.0〜99.9）を想定する。4桁以上は「.」を数字と読み違えたものとして
    None にし、検算側で区間ラップから出し直す（例: 「38.0」を「3380」と読んだ）。
    """
    digits = re.sub(r'\D', '', text or '')
    if not digits:
        return None
    if kind == 'mmss':
        if len(digits) < 3 or len(digits) > 4:
            return None
        minutes = int(digits[:-3]) if len(digits) > 3 else 0
        return minutes * 600 + int(digits[-3:])
    if kind == 'int':
        return int(digits) if len(digits) <= 2 else None
    if len(digits) != 3 and not (kind == 'lap1' and len(digits) == 2):
        return None
    return int(digits)


# ----------------------------------------------------------------------
# 検算と修正（標準ライブラリだけ）
# ----------------------------------------------------------------------
def first_is_100m(rows, distance=None):
    """最初の区間が100mか。距離が分かればそれで、無ければ読めた最初の区間の過半が100mの範囲かで決める。"""
    if isinstance(distance, int):
        return distance % 200 == 100
    firsts = [row['laps'][0] for row in rows if row.get('laps') and row['laps'][0] is not None]
    return sum(FIRST100_MIN <= v <= FIRST100_MAX for v in firsts) * 2 > len(firsts)


def _sums(laps, first100=False):
    if first100:      # 600m・1000m は区間の真ん中。前後のハロン棒の通過の中間
        first3, t1000 = (sum(laps[:3]) + sum(laps[:4])) // 2, (sum(laps[:5]) + sum(laps[:6])) // 2
    else:
        first3, t1000 = sum(laps[:3]), sum(laps[:5])
    return {'time': sum(laps), 'first3': first3, 't1000': t1000,
            'last4': sum(laps[-4:]), 'last3': sum(laps[-3:]), 'last2': sum(laps[-2:])}


def _same(key, read, calc, first100=False):
    """公表の値と計算が合うか。最初が100mのとき、中間で出す2項目だけは丸めの0.1秒を許す。"""
    return abs(read - calc) <= (1 if first100 and key in ('first3', 't1000') else 0)


def _agree(laps, row, first100=False):
    """OCR で読めた部分和のうち、区間ラップの合計と一致した数と、読めた数。"""
    sums = _sums(laps, first100)
    read = [k for k in FIELDS if row.get(k) is not None]
    return sum(1 for k in read if _same(k, row[k], sums[k], first100)), len(read)


def repair_laps(row, total=None, first100=False):
    """区間ラップを検算し、1つだけ欠け・読み違いなら直す。

    row: {'laps': [int|None], 'time', 'first3', 't1000', 'last4', 'last3', 'last2'}（0.1秒単位。読めなければ None）
    total: 公式の走破（0.1秒単位）。無ければ OCR の走破を使う。
    first100: 最初の区間が100m（2500m など）
    返り値: (laps or None, notes)。laps が None なら直せなかった。
    """
    notes = []

    def in_range(i, v):
        low, high = (FIRST100_MIN, FIRST100_MAX) if first100 and i == 0 else (LAP_MIN, LAP_MAX)
        return low <= v <= high

    laps = [v if v is not None and in_range(i, v) else None for i, v in enumerate(row['laps'])]
    total = total if total is not None else row.get('time')
    if total is None:
        return None, ['走破が読めない']
    missing = [i for i, v in enumerate(laps) if v is None]
    if len(missing) > 1:
        return None, [f'区間が{len(missing)}つ読めない']
    if len(missing) == 1:
        i = missing[0]
        laps[i] = total - sum(v for v in laps if v is not None)
        if not in_range(i, laps[i]):
            return None, ['欠けた区間を合計から出すと範囲外']
        notes.append(f'区間{i + 1}を合計から補った')
    if sum(laps) != total:
        # どれか1区間の読み違い。走破との差をその区間に足したとき、読めた部分和がすべて合う場所を探す。
        diff = total - sum(laps)
        fits = []
        for i in range(len(laps)):
            cand = laps[:i] + [laps[i] + diff] + laps[i + 1:]
            if not in_range(i, cand[i]):
                continue
            ok, read = _agree(cand, {k: row.get(k) for k in FIELDS if k != 'time'}, first100)
            if read and ok == read:
                fits.append((i, cand))
        if len(fits) != 1:
            return None, ['区間の合計が走破と合わず、直す場所が決まらない']
        i, laps = fits[0]
        notes.append(f'区間{i + 1}を部分和から直した')
    if not missing and not notes:
        # 欠けも直しも無いときでも、部分和の過半が合わなければ区間の読みを信用しない。
        ok, read = _agree(laps, row, first100)
        if read and ok * 2 < read:
            return None, ['部分和の過半が区間ラップと合わない']
    sums = _sums(laps, first100)
    for k in FIELDS:
        if row.get(k) is not None and not _same(k, row[k], sums[k], first100):
            notes.append(f'{k}の読み{row[k]}を区間の合計{sums[k]}に置き換えた')
        elif row.get(k) is None:
            notes.append(f'{k}は読めず区間の合計から出した')
    return laps, notes


def _tsec(text):
    m = re.match(r'(\d+):(\d+)\.(\d)', str(text or ''))
    if not m:
        return None
    return int(m.group(1)) * 600 + int(m.group(2)) * 10 + int(m.group(3))


def find_official(race_id, data_dir=DATA_JRA):
    """data_jra/ から race_id のレース（jra_bias.py の形）を探す。無ければ None。"""
    for path in sorted(glob.glob(os.path.join(data_dir, f'{race_id[:4]}*.json'))):
        try:
            with open(path, encoding='utf-8') as f:
                races = json.load(f)
        except (OSError, ValueError):
            continue
        for race in races if isinstance(races, list) else []:
            if str(race.get('race_id')) == race_id:
                return race
    return None


def build_race(race_id, rows, official=None, source=None, official_laps_ocr=None):
    """OCR の行（着順順）を検算し、保存する形にする。

    rows: [{'rank', 'umaban', 'laps', 'time', ..., 'vmax_first', 'vmax_last'}]（0.1単位の整数か None）
    official: data_jra のレース（無ければ None。照合は後から recheck で行う）
    """
    off_horses = list((official or {}).get('horses') or [])
    by_umaban = {h.get('馬番'): h for h in off_horses}
    used = set()
    horses = []
    first100 = first_is_100m(rows, (official or {}).get('距離'))
    for index, row in enumerate(rows):
        checks = []
        rank = row.get('rank') or index + 1        # 行は着順順。着順が読めなければ行の順
        off = by_umaban.get(row.get('umaban'))
        if off is not None and (off.get('馬番') in used or str(off.get('着順')) != str(rank)):
            # 馬番の読み違いを疑う（同タイムの馬が多いので、走破だけでは取り違えに気づけない）。
            checks.append(f"読んだ馬番{row.get('umaban')}は公式の着順と合わない")
            off = None
        if off is None and off_horses:
            # 馬番を読めなかった行。着順が合う公式の馬を当てる（同着で2頭以上なら当てない）。
            cands = [h for h in off_horses if h.get('馬番') not in used and str(h.get('着順')) == str(rank)]
            if len(cands) == 1:
                off = cands[0]
                checks.append('馬番は公式の着順から補った')
        if off is not None:
            used.add(off.get('馬番'))
        total = _tsec(off.get('タイム')) if off else None
        laps, notes = repair_laps(row, total, first100)
        checks.extend(notes)
        horse = {'umaban': off.get('馬番') if off else row.get('umaban'),
                 'rank': (off.get('着順') if off else None) or row.get('rank'),
                 'name': off.get('馬名') if off else None}
        usable = laps is not None and horse['umaban'] is not None
        if laps is not None:
            sums = _sums(laps, first100)
            for k in ('first3', 't1000'):          # 丸めの差だけなら公表の値を残す
                if row.get(k) is not None and _same(k, row[k], sums[k], first100):
                    sums[k] = row[k]
            horse['laps'] = [v / 10 for v in laps]
            horse.update({k: round(sums[k] / 10, 1) for k in FIELDS})
            if off and off.get('上り'):
                try:
                    if abs(round(float(off['上り']) * 10) - sums['last3']) > 1:
                        checks.append(f"上がり3Fが公式（{off['上り']}）と合わない")
                        usable = False
                except ValueError:
                    pass
        for key in ('vmax_first', 'vmax_last'):
            v = row.get(key)
            horse[key] = v / 10 if v is not None and SPEED_MIN <= v <= SPEED_MAX else None
        horse['usable'] = usable
        if checks:
            horse['checks'] = checks
        horses.append(horse)
    if not off_horses and horses:
        # 公式結果が無いときは、読めた馬番が 1..頭数 の並べ替えになっているかだけを見る。
        nums = [h['umaban'] for h in horses]
        if None in nums or sorted(nums) != list(range(1, len(nums) + 1)):
            missing = sorted(set(range(1, len(nums) + 1)) - {n for n in nums if n})
            blanks = [h for h in horses if h['umaban'] is None]
            if len(blanks) == 1 and len(missing) == 1:
                blanks[0]['umaban'] = missing[0]
                blanks[0]['usable'] = 'laps' in blanks[0]
                blanks[0].setdefault('checks', []).append('馬番は残りの番号から補った')
    race = {
        'race_id': race_id,
        'race': (official or {}).get('レース名'),
        'surface': (official or {}).get('馬場'),
        'distance': (official or {}).get('距離'),
        'going': (official or {}).get('馬場状態'),
        'source': source,
        'first_section': 100 if first100 else 200,
        'official_check': 'ok' if official else 'missing',
        'official_laps': (official or {}).get('ラップ') or official_laps_ocr,
        'horses': horses,
    }
    if official and official.get('ラップ') and official_laps_ocr and \
            [round(x, 1) for x in official['ラップ']] != [round(x, 1) for x in official_laps_ocr]:
        race['official_check'] = 'halon_mismatch'
    return race


def recheck_race(race, official):
    """公式結果が後から入ったとき、保存済みの値を照合し直す（OCR はやり直さない）。"""
    rows = []
    for h in race['horses']:
        laps = [round(x * 10) for x in h['laps']] if h.get('laps') else []
        row = {'rank': h.get('rank'), 'umaban': h.get('umaban'), 'laps': laps or [None],
               'vmax_first': round(h['vmax_first'] * 10) if h.get('vmax_first') else None,
               'vmax_last': round(h['vmax_last'] * 10) if h.get('vmax_last') else None}
        row.update({k: round(h[k] * 10) if h.get(k) is not None else None for k in FIELDS})
        rows.append(row)
    return build_race(race['race_id'], rows, official, source=race.get('source'),
                      official_laps_ocr=race.get('official_laps'))


# ----------------------------------------------------------------------
# カードへの付与（card.py から呼ぶ）
# ----------------------------------------------------------------------
_CACHE = {}


def load_race(race_id, lap_dir=LAP_DIR):
    key = (lap_dir, race_id)
    if key not in _CACHE:
        path = os.path.join(lap_dir, f'{race_id}.json')
        try:
            with open(path, encoding='utf-8') as f:
                _CACHE[key] = json.load(f)
        except (OSError, ValueError):
            _CACHE[key] = None
    return _CACHE[key]


def _rank(value, values, reverse=False):
    """同じ値は同じ順位（小さい方が1位。reverse なら大きい方が1位）。"""
    better = [v for v in values if (v > value if reverse else v < value)]
    return len(better) + 1


def summarize(race, umaban=None, rank=None):
    """そのレースの中での相対値にして返す。該当する馬が無い・使えない行なら None。

    start200: 最初の200m（秒）。最初の区間が100mのレース（有馬記念など2500m）は start100 という名前で入れる
    start_loss: 最初の区間の、出走馬（使える行）の中央値との差。0.5秒以上は出遅れの目安
    gap1000: 1000m通過で最も前にいた馬との差（秒）。通過順では見えない実際の離れ方
    last4・last2・vmax_last: 上がり4F・2F・後半最高速度と、出走馬の中の順位（_rank）
    """
    ok = [h for h in race.get('horses') or [] if h.get('usable') and h.get('laps')]
    me = None
    for h in ok:
        if umaban is not None and h.get('umaban') == umaban:
            me = h
    if me is None and umaban is None and rank is not None:
        cands = [h for h in ok if h.get('rank') == rank]
        me = cands[0] if len(cands) == 1 else None
    if me is None:
        return None
    firsts = [h['laps'][0] for h in ok]
    t1000s = [h['t1000'] for h in ok]
    out = {
        'start100' if race.get('first_section') == 100 else 'start200': me['laps'][0],
        'start_loss': round(me['laps'][0] - statistics.median(firsts), 1),
        'gap1000': round(me['t1000'] - min(t1000s), 1),
        'last4': me['last4'], 'last4_rank': _rank(me['last4'], [h['last4'] for h in ok]),
        'last2': me['last2'], 'last2_rank': _rank(me['last2'], [h['last2'] for h in ok]),
        'field': len(ok),
    }
    speeds = [h['vmax_last'] for h in ok if h.get('vmax_last')]
    if me.get('vmax_last'):
        out['vmax_last'] = me['vmax_last']
        out['vmax_last_rank'] = _rank(me['vmax_last'], speeds, reverse=True)
    return out


def attach(entries, lap_dir=LAP_DIR):
    """各馬の近走のうち、各馬ラップがあるレース（GⅠ）に lap を付ける。付けた数を返す。"""
    count = 0
    for entry in entries or []:
        for run in entry.get('recent') or []:
            race_id = race_id_of_run(run)
            if not race_id:
                continue
            race = load_race(race_id, lap_dir)
            if not race:
                continue
            rank = run.get('rank') if isinstance(run.get('rank'), int) else None
            lap = summarize(race, umaban=run.get('umaban'), rank=rank)
            if lap:
                run['lap'] = lap
                count += 1
    return count


# ----------------------------------------------------------------------
# 画像の読み取り（Actions でだけ動く。numpy・Pillow・tesseract・pdfimages が要る）
# ----------------------------------------------------------------------
def _groups(values, gap=2):
    out, start, prev = [], None, None
    for v in values:
        if start is None:
            start = prev = v
        elif v <= prev + gap:
            prev = v
        else:
            out.append((start, prev))
            start = prev = v
    if start is not None:
        out.append((start, prev))
    return out


def find_grid(rgb):
    """表の行と列（マスの境界）を罫線から見つける。"""
    import numpy as np
    a = np.asarray(rgb).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    height, width = r.shape
    green = ((g > r + 40) & (g > b + 10) & (g < 140)).sum(1) > width * 0.5
    bands = _groups([y for y in range(height) if green[y]])
    header_end, below = None, []
    for (s1, e1), (s2, e2) in zip(bands, bands[1:]):
        if s2 - e1 < 10 and e2 - s1 > 80:         # 2段の見出し（区間ラップ／距離）
            header_end = e2
            below = [band for band in bands if band[0] > e2 + 50]
            break
    if header_end is None:
        raise ValueError('表の見出しが見つからない')
    bottom = below[0][0] if below else height
    gray = np.asarray(rgb.convert('L')).astype(int)
    body = gray[header_end:bottom]
    dark = (body[:, int(width * .05):int(width * .95)] < 235).mean(1)
    hlines = _groups([header_end + y for y, v in enumerate(dark) if v > 0.9])
    rows = [(a1 + 1, b0) for (_, a1), (b0, _) in zip(hlines, hlines[1:])]
    if not rows:
        raise ValueError('表の行が見つからない')
    median = sorted(b - a for a, b in rows)[len(rows) // 2]
    kept = []
    for a0, b0 in rows:                            # 表の下（ハロンタイムの見出しなど）は高さが違う
        if abs((b0 - a0) - median) > median * 0.2:
            break
        kept.append((a0, b0))
    top, bot = kept[0][0], kept[-1][1]
    dv = (gray[top:bot] < 235).mean(0)
    vlines = _groups([x for x in range(width) if dv[x] > 0.9])
    cols = [(a1 + 1, b0) for (_, a1), (b0, _) in zip(vlines, vlines[1:])]
    return kept, cols


def _otsu_binary(img):
    import numpy as np
    from PIL import Image
    arr = np.asarray(img.convert('L')).astype(int)
    hist = np.bincount(arr.ravel(), minlength=256)
    total, sum_all = arr.size, (np.arange(256) * hist).sum()
    best, wb, sb = (0, 128), 0, 0
    for t in range(256):
        wb += hist[t]
        if wb == 0 or wb == total:
            continue
        sb += t * hist[t]
        mb, mf = sb / wb, (sum_all - sb) / (total - wb)
        v = wb * (total - wb) * (mb - mf) ** 2
        if v > best[0]:
            best = (v, t)
    dark = arr <= best[1]
    if dark.mean() > 0.5:                          # 少ない側を文字とみなす（白抜きの馬番）
        dark = ~dark
    return Image.fromarray(np.where(dark, 0, 255).astype('uint8'))


def ocr_cell(img):
    from PIL import Image
    im = _otsu_binary(img)
    pad = Image.new('L', (im.width + 40, im.height + 40), 255)
    pad.paste(im, (20, 20))
    with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as f:
        path = f.name
    try:
        pad.save(path)
        for psm in ('7', '8', '10'):
            out = subprocess.run(['tesseract', path, '-', '--psm', psm,
                                  '-c', 'tessedit_char_whitelist=0123456789.:'],
                                 capture_output=True, text=True,
                                 env=dict(os.environ, OMP_THREAD_LIMIT='1')).stdout.strip()
            if out:
                return out
        return ''
    finally:
        os.unlink(path)


def read_table(image_path):
    """1ページ目の画像から行（着順順）を読む。返り値は build_race に渡す rows。"""
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image
    rgb = Image.open(image_path).convert('RGB')
    rows, cols = find_grid(rgb)
    n_lap = len(cols) - 3 - 8                      # 着順・馬番・馬名 ＋ 区間 ＋ 走破〜後半最高速度の8列
    if n_lap < 5:
        raise ValueError(f'区間の列が少なすぎる（{n_lap}）')
    jobs = []
    for ri, (y0, y1) in enumerate(rows):
        for ci, (x0, x1) in enumerate(cols):
            if ci == 2:                            # 馬名は読まない（馬番と公式結果で引く）
                continue
            y_end = y0 + int((y1 - y0) * 0.62) if ci >= len(cols) - 2 else y1   # 速度は下の km/h を切る
            jobs.append((ri, ci, rgb.crop((x0 + 6, y0 + 6, x1 - 6, y_end - 4))))
    with ThreadPoolExecutor(4) as ex:
        texts = list(ex.map(lambda j: (j[0], j[1], ocr_cell(j[2])), jobs))
    raw = {}
    for ri, ci, text in texts:
        raw.setdefault(ri, {})[ci] = text
    # 距離より区間の枠が多いとき（例 1800m で10枠）の空き列、頭数より行が多いときの空き行を落とす。
    lap_cols = [3 + i for i in range(n_lap) if any(raw[ri].get(3 + i) for ri in raw)]
    tail = [len(cols) - 8 + i for i in range(8)]
    out = []
    for ri in sorted(raw):
        cells = raw[ri]
        if not any(cells.values()):
            continue
        k = {name: cells.get(col) for name, col in zip(
            ('time', 'first3', 't1000', 'last4', 'last3', 'last2', 'vmax_first', 'vmax_last'), tail)}
        out.append({
            'rank': to_tenths(cells.get(0), 'int'), 'umaban': to_tenths(cells.get(1), 'int'),
            'laps': [to_tenths(cells.get(c), 'lap1' if i == 0 else 't') for i, c in enumerate(lap_cols)],
            'time': to_tenths(k['time'], 'mmss'), 'first3': to_tenths(k['first3']),
            't1000': to_tenths(k['t1000'], 'mmss'), 'last4': to_tenths(k['last4']),
            'last3': to_tenths(k['last3']), 'last2': to_tenths(k['last2']),
            'vmax_first': to_tenths(k['vmax_first']), 'vmax_last': to_tenths(k['vmax_last']),
        })
    return out


def read_pdf(pdf_path):
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(['pdfimages', '-f', '1', '-l', '1', '-j', pdf_path, os.path.join(tmp, 'p')], check=True)
        images = sorted(glob.glob(os.path.join(tmp, 'p-*')))
        if not images:
            raise ValueError('PDFに画像が無い')
        return read_table(images[0])


# ----------------------------------------------------------------------
# 取得・保存
# ----------------------------------------------------------------------
def _get(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=60) as res:
        return res.read()


def save_race(race, lap_dir=LAP_DIR):
    os.makedirs(lap_dir, exist_ok=True)
    path = os.path.join(lap_dir, f"{race['race_id']}.json")
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(race, f, ensure_ascii=False, indent=1)
        f.write('\n')
    return path


def problems_of(race):
    bad = [h for h in race['horses'] if not h.get('usable')]
    lines = []
    if race.get('official_check') == 'halon_mismatch':
        lines.append(f"{race['race_id']} {race.get('race') or ''}: 下段の公式ハロンタイムが data_jra と合わない")
    for h in bad:
        lines.append(f"{race['race_id']} {race.get('race') or ''} 馬番{h.get('umaban')}: "
                     + '・'.join(h.get('checks') or ['読めない']))
    return lines


def fetch(year, lap_dir=LAP_DIR, data_dir=DATA_JRA):
    """一覧を読み、まだ保存していないPDFを読み取って保存する。問題の行（文字列）のリストを返す。"""
    html = _get(f'{BASE}{year}.html').decode('shift_jis', errors='replace')
    problems = []
    for href in list_pdfs(html):
        race_id = race_id_from_pdf(href)
        if not race_id:
            problems.append(f'{href}: ファイル名から race_id が読めない')
            continue
        if os.path.exists(os.path.join(lap_dir, f'{race_id}.json')):
            continue
        url = href if href.startswith('http') else BASE + href
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, 'lap.pdf')
            with open(pdf, 'wb') as f:
                f.write(_get(url))
            try:
                rows = read_pdf(pdf)
            except Exception as exc:
                problems.append(f'{race_id}: 読み取れない（{exc}）')
                continue
        race = build_race(race_id, rows, find_official(race_id, data_dir), source=url)
        save_race(race, lap_dir)
        n_ok = sum(1 for h in race['horses'] if h.get('usable'))
        print(f"{race_id} {race.get('race') or ''}: {n_ok}/{len(race['horses'])}頭を保存"
              f"（公式結果との照合: {race['official_check']}）")
        problems.extend(problems_of(race))
    return problems


def recheck(lap_dir=LAP_DIR, data_dir=DATA_JRA):
    problems = []
    for path in sorted(glob.glob(os.path.join(lap_dir, '*.json'))):
        with open(path, encoding='utf-8') as f:
            race = json.load(f)
        if race.get('official_check') != 'missing':
            continue
        official = find_official(race['race_id'], data_dir)
        if not official:
            continue
        race = recheck_race(race, official)
        save_race(race, lap_dir)
        print(f"{race['race_id']} {race.get('race') or ''}: 公式結果と照合し直した")
        problems.extend(problems_of(race))
    return problems


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else 'fetch'
    if cmd == 'read':
        race_id = race_id_from_pdf(argv[1]) or 'unknown'
        race = build_race(race_id, read_pdf(argv[1]), find_official(race_id), source=argv[1])
        print(json.dumps(race, ensure_ascii=False, indent=1))
        return 0
    if cmd == 'recheck':
        problems = recheck()
    elif cmd == 'fetch':
        year = argv[1] if len(argv) > 1 else None
        years = [year] if year else None
        if not years:
            import datetime
            now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=9)
            # 1月は前年の一覧も見る（年末のGⅠは翌日掲載で、年をまたぐことがある）
            years = [str(now.year - 1), str(now.year)] if now.month == 1 else [str(now.year)]
        problems = recheck()
        for y in years:
            problems += fetch(y)
    else:
        print(__doc__)
        return 2
    if problems:
        out = os.environ.get('JRA_LAPS_PROBLEMS')
        if out:
            with open(out, 'w', encoding='utf-8') as f:
                f.write('\n'.join(problems) + '\n')
        print('\n'.join(['問題:'] + problems))
    return 0


if __name__ == '__main__':
    sys.exit(main())
