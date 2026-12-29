import json,glob,math,collections,re,sys
import numpy as np
FINAL='--final' in sys.argv
H=collections.defaultdict(dict)
def add(name,d,pos,n,dist,surf):
    if name and pos and n and n>1 and pos<=n: H[name].setdefault(d,(pos,n,dist,(surf or '')[:1]))
R=[]
for f in sorted(glob.glob('data_jra/*.json')):
    d=f.split('/')[-1][:8]
    for r in json.load(open(f)):
        R.append((d,r))
        for h in r['horses']:
            if h.get('_passes'): add(h['馬名'],d,h['_passes'][0],len(r['horses']),r['距離'],r['馬場'])
for f in glob.glob('data/cards/2026-*.json')+glob.glob('data/cards/nar/2026-*.json'):
    for r in json.load(open(f)).get('races',[]):
        for e in r.get('entries') or []:
            for x in (e.get('recent') or [])+(e.get('jra_recent_runs') or []):
                m=re.match(r'(\d+)',str(x.get('passing') or ''));dd=re.sub(r'\D','',str(x.get('date') or ''))
                if m and len(dd)==8: add(re.sub(r'\s','',e['name']),dd,int(m[1]),x.get('field_size'),x.get('distance'),x.get('surface'))
R.sort(key=lambda t:(t[0],t[1]['race_id']))
jock=collections.defaultdict(lambda:[0.,0]);pend=[];cur=None;races=[]
NAMES=['位置3:2:1','先頭率(3走)','最良位置','過去走なし','距離延長','距離短縮','芝ダ替わり','馬番','馬番×ダ','馬番×短距離','騎手の先行度','位置×相手の逃げ型数','位置×距離延長']
for d,r in R:
    if d!=cur:
        for j,v in pend: jock[j][0]+=v;jock[j][1]+=1
        pend=[];cur=d
    hs0=r['horses'];n=len(hs0)
    for h in hs0:
        if h.get('_passes') and n>1: pend.append((re.sub(r'[★▲☆△◇]','',h['騎手']),(h['_passes'][0]-1)/(n-1)))
    if r['馬場'] not in('芝','ダ') or d>'20261228': continue
    hs=[h for h in hs0 if re.match(r'[\d.]+$',str(h['単勝']))]
    lead=[i for i,h in enumerate(hs) if h.get('_passes') and h['_passes'][0]==1];win=[i for i,h in enumerate(hs) if h['着順']==1]
    if len(lead)!=1 or len(win)!=1: continue
    past=[[H[h['馬名']][k] for k in sorted((k for k in H[h['馬名']] if k<d),reverse=True)[:3]] for h in hs]
    if sum(map(bool,past))<.7*len(hs): continue
    q=np.array([1/float(h['単勝']) for h in hs]);q/=q.sum()
    front=[any(x[0]==1 for x in p) for p in past];X=[];base=[]
    for i,(h,p) in enumerate(zip(hs,past)):
        w=[3,2,1][:len(p)];rel=[(x[0]-1)/(x[1]-1) for x in p]
        pos=sum(a*b for a,b in zip(w,rel))/sum(w) if p else .5
        base.append(pos if p else 9)
        dd=math.log(r['距離']/p[0][2]) if p and p[0][2] else 0
        jn=jock[re.sub(r'[★▲☆△◇]','',h['騎手'])];jv=(jn[0]+.5*20)/(jn[1]+20)
        u=(h['馬番']-1)/max(1,n-1)-.5;riv=sum(front)-front[i]
        X.append([pos,sum(x[0]==1 for x in p)/len(p) if p else 0,min(rel) if p else .5,not p,max(dd,0),max(-dd,0),bool(p) and p[0][3]!=r['馬場'],u,u*(r['馬場']=='ダ'),u*(r['距離']<=1400),jv,(pos-.5)*(riv-3)/3,(pos-.5)*max(dd,0)])
    races.append(dict(d=d,s=r['馬場'],b='〜1400' if r['距離']<=1400 else '1500〜',X=np.array(X,float),q=q,lead=lead[0],win=win[0],base=np.array(base),o=np.array([float(h['単勝']) for h in hs]),u=[h['馬番'] for h in hs]))
def soft(z): z=z-z.max();e=np.exp(z);return e/e.sum()
def fit(rs,key,lam,scale=True):
    A=np.vstack([r['F'] for r in rs]);mu=A.mean(0) if scale else 0*A[0];sd=A.std(0)+1e-9 if scale else 1+0*A[0]
    b=np.zeros(A.shape[1])
    for _ in range(30):
        g=-lam*b;Q=lam*np.eye(len(b))
        for r in rs:
            Z=(r['F']-mu)/sd;p=soft(Z@b);m=p@Z;g+=Z[r[key]]-m;Q+=(Z*p[:,None]).T@Z-np.outer(m,m)
        st=np.linalg.solve(Q,g);b+=st
        if abs(st).max()<1e-7: break
    return b,mu,sd
def P(m,F): return soft(((F-m[1])/m[2])@m[0])
def setF(rs,k):
    for r in rs: r['F']=r['X'] if k=='X' else np.log(r['q'])[:,None]
def ll(ps,rs,key): return np.array([math.log(p[r[key]]) for p,r in zip(ps,rs)])
def ms(x): return f"{x.mean():+.4f}±{x.std(ddof=1)/len(x)**.5:.4f}"
def pickstat(rs,idx):
    n=len(rs);w=sum(i==r['win'] for i,r in zip(idx,rs));e=sum(r['q'][i] for i,r in zip(idx,rs));v=sum(r['q'][i]*(1-r['q'][i]) for i,r in zip(idx,rs));y=[100*r['o'][i]*(i==r['win']) for i,r in zip(idx,rs)]
    return f"勝ち{w}/{e:.1f} {w/e:.2f}倍(±{1.96*v**.5/e:.2f}) 単{sum(y)/n:.0f}%(抜{(sum(y)-max(y))/n:.0f}%)"
def models(tr,lam):
    setF(tr,'X');A=fit(tr,'lead',lam);setF(tr,'q');M=fit(tr,'lead',1e-6,False);return A,M
def ratio(ms_,r): return np.log(P(ms_[0],r['X']))-np.log(P(ms_[1],np.log(r['q'])[:,None]))
def gam(pairs):
    best=max((sum(math.log(soft(np.log(r['q'])+g*z)[r['win']]) for r,z in pairs),g) for g in np.arange(-1,1.0001,.01));return best[1]
def report(rs,pl,t):
    print(f'-- {t} {len(rs)}R')
    a=[int(p.argmax()) for p in pl];b=[int(r['base'].argmin()) for r in rs]
    ha=np.array([i==r['lead'] for i,r in zip(a,rs)],float);hb=np.array([i==r['lead'] for i,r in zip(b,rs)],float);f=[int(r['q'].argmax()) for r in rs]
    print(f"  先頭的中 新{ha.mean():.1%} 今{hb.mean():.1%} 差{ms(ha-hb)}  1番人気が先頭{np.mean([i==r['lead'] for i,r in zip(f,rs)]):.1%} 上位3頭に入る 新{np.mean([r['lead'] in np.argsort(-p)[:3] for p,r in zip(pl,rs)]):.1%} 今{np.mean([r['lead'] in np.argsort(r['base'],kind='stable')[:3] for r in rs]):.1%}")
    print('  新の1位',pickstat(rs,a),'| 今の1位',pickstat(rs,b))
dev=[r for r in races if r['d']<='20261130'];test=[r for r in races if '20261201'<=r['d']<='20261228']
print('作る',len(dev),'答え合わせ',len(test))
ds=[r['d'] for r in dev];cut=[ds[int(len(ds)*x)] for x in(.5,.625,.75,.875)]+['99999999']
def oof(lam):
    out=[]
    for a,b in zip(cut,cut[1:]):
        tr=[r for r in dev if r['d']<a];m=models(tr,lam);out+=[(r,m) for r in dev if a<=r['d']<b]
    return out
res={}
for lam in(1,3,10,30,100):
    o=oof(lam);res[lam]=sum(math.log(P(m[0],r['X'])[r['lead']]) for r,m in o)/len(o);print('lam',lam,round(res[lam],4))
lam=max(res,key=res.get);o=oof(lam);rs=[r for r,_ in o];pl=[P(m[0],r['X']) for r,m in o]
print('採用lam',lam);report(rs,pl,'作る期間の後半（日付順の分割）')
pairs=[(r,ratio(m,r)) for r,m in o];g=gam(pairs);print('γ',round(g,2),'その期間での増え方',ms(np.array([math.log(soft(np.log(r['q'])+g*z)[r['win']])-math.log(r['q'][r['win']]) for r,z in pairs])))
# 入力が正しいかの確認：先頭を当てた場合の上積み（後知恵）
M=models(dev,lam);print('係数',{k:round(v,2) for k,v in zip(NAMES,M[0][0])});print('市場だけのk',M[1][0].round(2))
if FINAL:
    pl=[P(M[0],r['X']) for r in test];report(test,pl,'答え合わせ')
    dl=np.array([math.log(soft(np.log(r['q'])+g*ratio(M,r))[r['win']])-math.log(r['q'][r['win']]) for r in test]);print('  上積み',ms(dl),'合計',round(dl.sum(),2))
    for s in('芝','ダ'):
        k=[i for i,r in enumerate(test) if r['s']==s];report([test[i] for i in k],[pl[i] for i in k],s);print('  上積み',ms(dl[k]))
