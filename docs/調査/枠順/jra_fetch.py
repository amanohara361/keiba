"""JRA公式の重賞レース一覧→各レース結果ページを取得してキャッシュする（コミットしない）。"""
import re, os, sys, time, subprocess
C = '/tmp/jra/cache'
def get(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return open(path, encoding='utf-8').read()
    r = subprocess.run(['curl', '-sS', '--max-time', '30', url], capture_output=True)
    t = r.stdout.decode('shift_jis', 'ignore')
    open(path, 'w', encoding='utf-8').write(t)
    time.sleep(0.4)
    return t
years = range(int(sys.argv[1]), int(sys.argv[2]) + 1)
pass
for y in years:
    out = open(f'{C}/index_{y}.tsv', 'w')
    t = get(f'https://www.jra.go.jp/datafile/seiseki/replay/{y}/jyusyo.html', f'{C}/list{y}.html')
    body = t[t.find('重賞レース一覧'):]
    n = 0
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', body, re.S):
        m = re.search(r'class="race">(.*?)</td>', tr, re.S)
        lk = re.search(r'href="(/datafile/seiseki/(?:replay/\d+/\d+|g1/\w+/result/\w+)\.html)"', tr)
        if not (m and lk):
            continue
        name = re.sub(r'<[^>]+>|\s+', '', m.group(1)).replace('G&#8544;', '').replace('G&#8545;', '').replace('G&#8546;', '')
        grade = re.search(r'grade_icon (\w+)', m.group(1))
        url = 'https://www.jra.go.jp' + lk.group(1)
        fn = f'{C}/{y}_' + lk.group(1).split('/')[-1]
        get(url, fn)
        out.write(f"{y}\t{grade.group(1) if grade else ''}\t{name}\t{fn}\n"); n += 1
    print(y, n, flush=True)
