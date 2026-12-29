import json,glob,math,collections,re
H=collections.defaultdict(dict)
def add(name,d,pos,n):
    if name and pos and n and n>1: H[name].setdefault(d,(pos,n))
R=[]
for f in sorted(glob.glob('data_jra/*.json')):
    d=f.split('/')[-1][:8]
    for r in json.load(open(f)):
        R.append((d,r))
        for h in r['horses']:
            if h.get('_passes'): add(h['馬名'],d,h['_passes'][0],len(r['horses']))
for f in glob.glob('data/cards/2026-*.json')+glob.glob('data/cards/nar/2026-*.json'):
    for r in json.load(open(f)).get('races',[]):
        for e in r.get('entries') or []:
            for x in (e.get('recent') or [])+(e.get('jra_recent_runs') or []):
                m=re.match(r'(\d+)',str(x.get('passing') or ''));dd=re.sub(r'\D','',str(x.get('date') or ''))
                if m and len(dd)==8: add(re.sub(r'\s','',e['name']),dd,int(m[1]),x.get('field_size'))
rows=[];races=0;kind=collections.Counter()
for d,r in R:
    s=r['馬場']
    if s not in('芝','ダ'): continue
    o={}
    for h in r['horses']:
        try:o[h['馬番']]=float(h['単勝'])
        except: pass
    if not o or sum(h['着順']==1 for h in r['horses'])!=1: continue
    T=sum(1/v for v in o.values());hs=[h for h in r['horses'] if h['馬番'] in o]
    past={h['馬番']:[H[h['馬名']][k] for k in sorted((k for k in H[h['馬名']] if k<d),reverse=True)[:3]] for h in hs}
    if sum(bool(v) for v in past.values())<.7*len(hs): continue
    races+=1
    g=r['馬場状態'];g='重・不良' if g in('重','不良') else g or '不明'
    dist=r['距離'];b='〜1400' if dist<=1400 else '1500〜1800' if dist<=1800 else '1900〜'
    for lv in(1,2):
        L=[h for h in hs if sum(p[0]==1 for p in past[h['馬番']])>=lv]
        k='単独' if len(L)==1 else '競合' if L else '無し';kind[lv,k]+=1
        for h in L:
            rows.append(dict(d=d,lv=lv,k=k,s=s,g=g,b=b,p=1/o[h['馬番']]/T,o=o[h['馬番']],w=h['着順']==1,t=isinstance(h['着順'],int) and h['着順']<=3,lead=bool(h.get('_passes')) and h['_passes'][0]==1,hasp=bool(h.get('_passes'))))
def st(x):
    if not x:return '-'
    n=len(x);w=sum(a['w'] for a in x);e=sum(a['p'] for a in x);v=sum(a['p']*(1-a['p']) for a in x);y=[100*a['o']*a['w'] for a in x];q=[a for a in x if a['hasp']]
    return f"{n:3d}頭 {w:2d}/{e:4.1f} {w/e:.2f}倍(±{1.96*v**.5/e:.2f}) z{(w-e)/v**.5:+.1f} 単{sum(y)/n:.0f}%(抜{(sum(y)-max(y))/n:.0f}%) 3内{sum(a['t'] for a in x)/n:.0%} 実際に先頭{sum(a['lead'] for a in q)/max(1,len(q)):.0%}"
print('対象',races,'R',dict(kind))
for lv in(1,2):
    print('=== 先頭',lv,'回以上')
    X=[a for a in rows if a['lv']==lv]
    for k in('単独','競合'):
        x=[a for a in X if a['k']==k];print(k,'全体',st(x))
        ds=sorted(a['d'] for a in x);m=ds[len(ds)//2]
        print('   前半',st([a for a in x if a['d']<m]),'\n   後半',st([a for a in x if a['d']>=m]))
        for s in('芝','ダ'):
            for b in('〜1400','1500〜1800','1900〜'):print('  ',s,b,st([a for a in x if (a['s'],a['b'])==(s,b)]))
            for g in('良','稍重','重・不良'):print('     ',s,g,st([a for a in x if (a['s'],a['g'])==(s,g)]))
print('=== 〜1400 芝ダ合計')
for lv in(1,2):
    for k in('単独','競合'): print(lv,k,st([a for a in rows if a['lv']==lv and a['k']==k and a['b']=='〜1400']))
print('=== 逃げ型で実際に先頭に立った／立てなかった（後からしか分からない）')
for lv in (1,2):
    X=[a for a in rows if a['lv']==lv and a['k']=='単独' and a['hasp']]
    print(lv,'立った',st([a for a in X if a['lead']]));print(lv,'立てず',st([a for a in X if not a['lead']]))
A=[]
for d,r in R:
    if r['馬場'] not in('芝','ダ'): continue
    o={h['馬番']:float(h['単勝']) for h in r['horses'] if re.match(r'[\d.]+$',str(h['単勝']))}
    if not o: continue
    T=sum(1/v for v in o.values())
    for h in r['horses']:
        if h.get('_passes') and h['_passes'][0]==1 and h['馬番'] in o: A.append(dict(p=1/o[h['馬番']]/T,o=o[h['馬番']],w=h['着順']==1,t=isinstance(h['着順'],int) and h['着順']<=3,lead=True,hasp=True,b='s' if r['距離']<=1400 else 'l'))
print('全レースで先頭に立った馬',st(A));print('  うち〜1400',st([a for a in A if a['b']=='s']))
