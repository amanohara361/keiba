"""キャッシュしたJRA公式の重賞結果ページを1行1頭のJSONにする（コミットしない）。"""
import re, json, sys
PL = '札幌|函館|福島|新潟|東京|中山|中京|京都|阪神|小倉'
def parse_mid(t, fn, name, grade):
    """2017〜2018年の中間形式ページ"""
    d = re.search(r'<h[123]>\s*(\d+)年(\d+)月(\d+)日[^<]*?(\d+)回(' + PL + r')(\d+)日', t)
    c = re.search(r'class="raceKyoriTrack">コース&nbsp;([\d,]+)m　((?:芝|ダート)[^<]*)</div>', t)
    if not (d and c): return None
    detail = c.group(2).strip()
    surf = '芝' if detail.startswith('芝') else 'ダ'
    tail = detail.split('　', 1)[1].strip() if '　' in detail else ''
    inout = tail.replace('２', '2')
    if '直' in detail: inout = '直'
    hs = []
    for tr in re.findall(r'<tr class="(?:odd|even)Row">(.*?)</tr>', t, re.S):
        wk = re.search(r'waku(\d)\.gif', tr)
        pl = re.search(r'class="chakuCol">\s*([^<]*?)\s*</td>', tr)
        um = re.search(r'class="umabanCol">\s*(\d+)', tr)
        nk = re.search(r'class="ninkiCol">\s*(\d+)', tr)
        if not (wk and pl and um and nk): continue
        p = pl.group(1)
        if p.isdigit(): fin = int(p)
        elif '中止' in p: fin = 99
        else: continue
        hs.append(dict(fin=fin, waku=int(wk.group(1)), ban=int(um.group(1)), pop=int(nk.group(1)), c1=None))
    n = len(hs)
    for h in hs:
        h.update(rid=fn.split('/')[-1], date=f'{d.group(1)}{int(d.group(2)):02d}{int(d.group(3)):02d}', year=int(d.group(1)),
                 place=d.group(5), surf=surf, dist=int(c.group(1).replace(',', '')), inout=inout,
                 going='', n=n, race=name, grade=grade)
    return hs

def parse_old(t, fn, name, grade):
    """2016〜2018年の旧形式ページ"""
    d = re.search(r'<strong>\s*(\d+)年(\d+)月(\d+)日[^<]*?(\d+)回(' + PL + r')(\d+)日', t, re.I)
    c = re.search(r'<td width="125" class="gray12">([\d,]+)m</td>\s*<td class="gray12">((?:芝|ダート)[^<]*)</td>', t)
    if not (d and c): return None
    detail = c.group(2).strip()
    surf = '芝' if detail.startswith('芝') else 'ダ'
    tail = detail.split('　', 1)[1].strip() if '　' in detail else ''
    inout = tail.replace('２', '2')
    if '直' in detail: inout = '直'
    hs = []
    for tr in re.findall(r'<tr bgcolor="#[0-9A-Fa-f]+">(.*?)</tr>', t, re.S):
        wk = re.search(r'waku(\d)\.gif', tr)
        if not wk: continue
        tds = re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)
        clean = [re.sub(r'<[^>]+>|\s+', '', x) for x in tds]
        p = clean[0]
        if p.isdigit(): fin = int(p)
        elif '中止' in p: fin = 99
        else: continue
        try:
            ban = int(clean[2]); pop = int(clean[-1])
        except ValueError:
            continue
        hs.append(dict(fin=fin, waku=int(wk.group(1)), ban=ban, pop=pop, c1=None))
    n = len(hs)
    out = []
    for h in hs:
        h.update(rid=fn.split('/')[-1], date=f'{d.group(1)}{int(d.group(2)):02d}{int(d.group(3)):02d}', year=int(d.group(1)),
                 place=d.group(5), surf=surf, dist=int(c.group(1).replace(',', '')), inout=inout,
                 going='', n=n, race=name, grade=grade)
        out.append(h)
    return out

rows = []
seen = set()
for line in [l for f in sorted(__import__('glob').glob('/tmp/jra/cache/index_*.tsv')) for l in open(f, encoding='utf-8')]:
    y, grade, name, fn = line.rstrip('\n').split('\t')
    if fn in seen: continue
    seen.add(fn)
    t = open(fn, encoding='utf-8').read()
    d = re.search(r'class="cell date">\s*(\d+)年(\d+)月(\d+)日.*?(\d+)回(' + PL + r')(\d+)日', t)
    c = re.search(r'class="cell course">.*?([\d,]+)<span class="unit">メートル</span><span class="detail">（([^）]+)）', t, re.S)
    if not (d and c):
        rows_old = parse_old(t, fn, name, grade)
        if rows_old is None:
            rows_old = parse_mid(t, fn, name, grade)
        if rows_old is None:
            print('skip', fn, name, file=sys.stderr)
        else:
            rows.extend(rows_old)
        continue
    detail = c.group(2)
    surf = '芝' if detail.startswith('芝') else ('ダ' if detail.startswith('ダート') else None)
    if surf is None: continue  # 障害
    tail = detail.split(' ', 1)[1] if ' ' in detail else ''
    inout = tail  # 外・内2周・内外・外内・空（内回りのみ／区別なし）
    if '直' in detail: inout = '直'
    going = re.search(r'<li class="(?:turf|durt)"><span class="inner"><span class="cap">[^<]*</span><span class="txt">([^<]+)', t)
    body = t[t.find('<tbody'):t.find('</tbody>')]
    hs = []
    for tr in re.findall(r'<tr>(.*?)</tr>', body, re.S):
        pl = re.search(r'<td class="place">\s*([^<]*?)\s*</td>', tr)
        wk = re.search(r'waku/(\d)\.png', tr)
        num = re.search(r'<td class="num">\s*(\d+)', tr)
        pop = re.search(r'<td class="pop">\s*(\d+)', tr)
        corners = re.findall(r'<li title="(\d)コーナー通過順位">(\d+)</li>', tr)
        if not (pl and wk and num): continue
        p = pl.group(1)
        if not p.isdigit():
            if '中止' in p: fin = 99
            else: continue  # 取消・除外
        else: fin = int(p)
        hs.append(dict(fin=fin, waku=int(wk.group(1)), ban=int(num.group(1)),
                       pop=int(pop.group(1)) if pop else None,
                       c1=int(corners[0][1]) if corners else None))
    n = len(hs)
    for h in hs:
        if h['pop'] is None: continue
        h.update(rid=fn.split('/')[-1], date=f'{d.group(1)}{int(d.group(2)):02d}{int(d.group(3)):02d}', year=int(d.group(1)),
                 place=d.group(5), surf=surf, dist=int(c.group(1).replace(',', '')), inout=inout,
                 going=going.group(1) if going else '', n=n, race=name, grade=grade)
        rows.append(h)
json.dump(rows, open('/tmp/jra/graded_rows.json', 'w'), ensure_ascii=False)
print(len(rows), 'rows', len({r['rid'] for r in rows}), 'races')
