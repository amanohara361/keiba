#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""先行力（直近3走の初角位置）が人気以上に効くかを、芝ダ×馬場の重さで数える（観察のみ。決定ログ 2026-12-22）。

使い方: python front_edge.py [YYYYMMDD]   # その日以降のレースだけ数える（過去走は全部使う）
data_jra だけを読む。通信しない。係数は確定オッズの勝率を土台にした値で、0なら人気どおり。
"""
import sys,json,glob,math,collections
import bet_builder
SINCE=sys.argv[1] if len(sys.argv)>1 else '0'
rs=[r for f in glob.glob('data_jra/2026*.json') for r in json.load(open(f))]
rs.sort(key=lambda r:(str(r['日付']),r['R']))
hist=collections.defaultdict(list); X=[]
for r in rs:
  s,g=r['馬場'],r['馬場状態']; n=len(r['horses']); o={}
  for h in r['horses']:
    try:o[h['馬番']]=float(h['単勝'])
    except: pass
  if s in('芝','ダ') and g and o and str(r['日付'])>=SINCE:
    m=bet_builder.market_win_probabilities(o); L=[]
    for h in r['horses']:
      if h['馬番'] not in m: continue
      a=hist[h['馬名']][-3:]            # レース前に分かる直近3走の初角位置（0=先頭 1=最後方）
      L.append([m[h['馬番']],sum(a)/len(a) if a else None,h['着順']])
    k=[l for l in L if l[1] is not None]
    if len(k)>=.6*len(L) and sum(l[2]==1 for l in L)==1:
      mean=sum(l[1] for l in k)/len(k)
      for l in L: l[1]=mean-l[1] if l[1] is not None else 0
      X.append((s,g,str(r['日付']),L,o))
  for h in r['horses']:
    if h.get('_passes') and n>1: hist[h['馬名']].append((h['_passes'][0]-1)/(n-1))
def fit(q):
  bs=[b/10 for b in range(-40,61)]
  v=[sum(math.log(next(l[0]*math.exp(b*l[1]) for l in L if l[2]==1)/sum(l[0]*math.exp(b*l[1]) for l in L)) for *_,L,_ in q) for b in bs]
  k=max(range(len(bs)),key=v.__getitem__); ok=[b for b,y in zip(bs,v) if v[k]-y<1.92]; return bs[k],min(ok),max(ok)
for s in('ダ','芝'):
  for gs in(('良',),('稍重',),('重','不良')):
    q=[x for x in X if x[0]==s and x[1] in gs]
    if len(q)<6: continue
    top=[sorted(x[3],key=lambda l:-l[1])[:3] for x in q]; t=[l for y in top for l in y]
    h=len(q)//2
    print(s,'/'.join(gs),len(q),'R 係数%.1f [%.1f〜%.1f]'%fit(q),'前半%.1f 後半%.1f'%(fit(q[:h])[0],fit(q[h:])[0]),
      '｜先行力上位3頭 %d頭 勝ち%d/見込み%.1f 3着内%.0f%%'%(len(t),sum(l[2]==1 for l in t),sum(l[0] for l in t),100*sum(l[2] in(1,2,3) for l in t)/len(t)))
