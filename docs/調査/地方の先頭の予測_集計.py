"""地方：先頭に立つ馬の予測。使い方: python narlead.py <Race_YYYYMM.zip のあるフォルダ> [--final] [--odds]"""
import sys,os,re,glob,math,collections,pickle,time,datetime
sys.path.insert(0,os.getcwd())
import numpy as np, nar
D=sys.argv[1];FINAL='--final' in sys.argv
clean=lambda j:re.sub(r'[★▲☆△◇◆\s　]','',j or '')
def num(x):
    x=(x or '').strip();return int(x) if x.isdigit() else None
def sec(t): t=(t or '').strip();return int(t[:-3] or 0)*60+int(t[-3:-1])+int(t[-1])/10 if t.isdigit() and len(t)>=3 else None
def load():
    c=D+'/parsed.pkl'
    if os.path.exists(c): return pickle.load(open(c,'rb'))
    out=[]
    ym=[(y,m) for y in range(2021,2027) for m in range(1,13) if (2021,12)<=(y,m)<=(2026,11)]
    for y,m in ym:
        t=nar.read_zip(open(f'{D}/Race_{y}{m:02d}.zip','rb').read());key=lambda r:(r['競馬場'],r['競走年月日'],r['レース番号'])
        hs=collections.defaultdict(list)
        for h in nar._pick(t,'horselist'): hs[key(h)].append(h)
        pay={key(p):p for p in nar._pick(t,'payback')}
        for r in nar._pick(t,'racelist'):
            if r['競馬場']=='帯広ば': continue
            c1=[int(x) for x in re.findall(r'\d+',r['コーナー通過順1'] or '')]
            L=[(num(h['馬番']),h['馬名'].strip()+h['生年月日'],clean(h['騎手名']),num(h['着順']),num(h['人気']),sec(h['タイム'])) for h in hs[key(r)] if num(h['人気']) and num(h['馬番'])]
            p=pay.get(key(r)) or {};win={num(p.get('単勝組番')):num((p.get('単勝払戻金（円）') or '').replace(',',''))}
            wt=min((x[5] for x in L if x[3]==1 and x[5]),default=None);a=r['上がり3F'].strip()
            out.append(dict(d=r['競走年月日'],v=r['競馬場'],no=num(r['レース番号']),dist=num(r['距離']),turf=r['芝ダート区分'].strip()=='芝',going=r['馬場'].strip(),c1=c1,H=L,pay=win,early=wt-float(a) if wt and re.match(r'[\d.]+$',a) else None))
    out.sort(key=lambda r:(r['d'],r['v'],r['no']));pickle.dump(out,open(c,'wb'));return out
R=load();print('平地',len(R),'R',R[0]['d'],'〜',R[-1]['d'])
hist=collections.defaultdict(list);jock=collections.defaultdict(lambda:[0.,0]);par=collections.defaultdict(lambda:[0.,0.,0])
NAMES=['位置3:2:1','先頭率(3走)','最良位置','過去走なし','距離延長','距離短縮','前走が別の競馬場','馬番','馬番×短距離','騎手の先行度','位置×相手の逃げ型数','位置×距離延長','前半が速い中で前','騎手×位置']
K=16;races=[];pend=[];cur=None;skip=collections.Counter()
def flush():
    for f in pend: f()
    pend.clear()
for r in R:
    if r['d']!=cur: flush();cur=r['d']
    H=[h for h in r['H'] if h[0] in r['c1']];n=len(r['c1'])
    if not r['c1'] or n<5 or not r['dist']: skip['通過順なし・少頭数']+=1;continue
    pos={u:i for i,u in enumerate(r['c1'])};pk=(r['v'],r['dist'],r['going'] in('重','不良'));s,q2,c=par[pk]
    dev=0.
    if r['early'] and c>=20: sd=max((q2/c-(s/c)**2),.01)**.5;dev=max(-2,min(2,(s/c-r['early'])/sd))
    recs=[(h,(pos[h[0]]/(n-1),pos[h[0]]==0,r['dist'],r['v'],dev)) for h in H]
    def upd(recs=recs,pk=pk,e=r['early']):
        for h,x in recs:
            hist[h[1]].append(x);j=jock[h[2]];j[0]+=x[0];j[1]+=1
        if e: p=par[pk];p[0]+=e;p[1]+=e*e;p[2]+=1
    past=[hist[h[1]][-3:][::-1] for h in H]
    pend.append(upd)
    if r['d']<'20220601': continue
    if sum(map(bool,past))<.7*len(H): skip['過去走不足']+=1;continue
    w=[i for i,h in enumerate(H) if h[3]==1];l=[i for i,h in enumerate(H) if pos[h[0]]==0]
    if len(w)!=1 or len(l)!=1: skip['同着など']+=1;continue
    fr=[any(x[1] for x in p) for p in past];X=[];B=[]
    for i,(h,p) in enumerate(zip(H,past)):
        wt=[3,2,1][:len(p)];ps=sum(a*x[0] for a,x in zip(wt,p))/sum(wt) if p else .5;B.append(ps if p else 9)
        dd=math.log(r['dist']/p[0][2]) if p else 0;j=jock[h[2]];jv=(j[0]+10)/(j[1]+20)
        u=(h[0]-1)/max(1,n-1)-.5;sp=sum(x[4]*max(0,.4-x[0]) for x in p)/len(p) if p else 0
        X.append([ps,sum(x[1] for x in p)/len(p) if p else 0,min(x[0] for x in p) if p else .5,not p,max(dd,0),max(-dd,0),bool(p) and p[0][3]!=r['v'],u,u*(r['dist']<=1200),jv,(ps-.5)*(sum(fr)-fr[i]-3)/3,(ps-.5)*max(dd,0),sp,(ps-.5)*(jv-.5)])
    races.append((r['d'],r['v'],r['dist'],r['no'],w[0],l[0],np.array(X,float),np.array(B),[h[4] for h in H],[h[0] for h in H],r['pay'].get(H[w[0]][0]) or 0))
N=len(races);nh=np.array([len(x[8]) for x in races]);K=nh.max();F=np.zeros((N,K,len(NAMES)));mask=np.zeros((N,K),bool);base=np.full((N,K),99.);pop=np.zeros((N,K),int);um=np.zeros((N,K),int)
for i,x in enumerate(races):
    k=nh[i];F[i,:k]=x[6];mask[i,:k]=1;base[i,:k]=x[7];pop[i,:k]=x[8];um[i,:k]=x[9]
dt=np.array([x[0] for x in races]);ven=np.array([x[1] for x in races]);win=np.array([x[4] for x in races]);lead=np.array([x[5] for x in races]);pay=np.array([x[10] for x in races],float);I=np.arange(N)
tr=dt<'20251201';te=~tr;t1=dt<'20240301';t2=tr&~t1
fb=np.digitize(nh,[9,11,13]);rate=np.zeros((4,20))
for b in range(4):
    for k in range(1,20):
        s=tr[:,None]&(fb==b)[:,None]&(pop==k);c=s.sum();rate[b,k]=(s[I,win].sum()+.02*20)/(c+20) if c else .005
q=np.where(mask,rate[fb][I[:,None],pop.clip(0,19)],0);q/=q.sum(1,keepdims=True);lq=np.log(np.where(mask,q,1))
def soft(z): z=np.where(mask[:len(z)] if len(z)==N else z>-1e8,z,-1e9);z=z-z.max(1,keepdims=True);e=np.exp(z);return e/e.sum(1,keepdims=True)
def fit(G,y,sel,lam):
    G=G[sel];m=mask[sel];y=y[sel];A=G[m];mu,sd=(A.mean(0),A.std(0)+1e-9) if G.shape[2]>1 else (np.zeros(1),np.ones(1));Z=(G-mu)/sd*m[:,:,None];b=np.zeros(G.shape[2]);a=np.arange(len(y))
    for _ in range(30):
        z=np.where(m,Z@b,-1e9);z-=z.max(1,keepdims=True);p=np.exp(z);p/=p.sum(1,keepdims=True);mm=np.einsum('ij,ijk->ik',p,Z)
        g=(Z[a,y]-mm).sum(0)-lam*b;Q=np.einsum('ij,ijk,ijl->kl',p,Z,Z,optimize=True)-mm.T@mm+lam*np.eye(len(b));s=np.linalg.solve(Q,g);b+=s
        if abs(s).max()<1e-6:break
    return b,mu,sd
def pred(m,G): return soft(((G-m[1])/m[2])@m[0])
lg=lq[:,:,None];ms=lambda x:f'{x.mean():+.5f}±{x.std(ddof=1)/len(x)**.5:.5f}'
def ratio(sel): a=fit(F,lead,sel,10);b=fit(lg,lead,sel,1e-6);pa=pred(a,F);return a,b,pa,np.where(mask,np.log(pa+1e-12)-np.log(pred(b,lg)+1e-12),0)
def fitg(z,base_l,sel):
    f=lambda g:np.log(soft(base_l+g*z)[I,win][sel]).sum();gs=np.arange(-.5,1.001,.01);v=[f(g) for g in gs];return gs[int(np.argmax(v))]
def rep(sel,P,t,full=True):
    n=sel.sum();a=np.where(mask,P,-1).argmax(1);b=base.argmin(1);ha=(a==lead)[sel].astype(float);hb=(b==lead)[sel].astype(float);d=ha-hb
    s=f'{t:5} {n:6d}R 先頭的中 新{ha.mean():.1%} 今{hb.mean():.1%} 差{100*d.mean():+.1f}±{100*d.std()/n**.5:.1f}pt'
    for nm,i in(('新1位',a),('今1位',b),('1人気',np.where(mask,q,-1).argmax(1)),('実際の先頭',lead)):
        h=(i==win)[sel];e=q[I,i][sel];v=(e*(1-e)).sum()**.5
        s+=f' | {nm} {h.sum()}/{e.sum():.0f} {h.sum()/e.sum():.2f}倍(±{1.96*v/e.sum():.2f}) 単{(pay[sel]*h).sum()/100/n:.0%}'
    print(s)
print('使える',N,'作る',tr.sum(),'答え合わせ',te.sum(),dict(skip))
m1=ratio(t1);g=fitg(m1[3],lq,t2);print('γ(作る期間の後半)',round(g,2),'増え方',ms((np.log(soft(lq+g*m1[3])[I,win])-lq[I,win])[t2]));rep(t2,m1[2],'作る後半')
M=ratio(tr);print('係数',dict(zip(NAMES,M[0][0].round(2).tolist())),'人気だけのk',M[1][0].round(2))
if FINAL:
    rep(te,M[2],'答え');L=np.log(soft(lq+g*M[3])[I,win])-lq[I,win];print('  人気への上積み',ms(L[te]),'新 上位3頭に先頭',round(float((np.argsort(np.argsort(-np.where(mask,M[2],-1),1),1)[I,lead]<3)[te].mean()),3),'今',round(float((np.argsort(np.argsort(base,1,kind='stable'),1)[I,lead]<3)[te].mean()),3))
    for v in sorted(set(ven)): 
        s=te&(ven==v);rep(s,M[2],v);print('       上積み',ms(L[s]))
if '--odds' in sys.argv:
    O={}
    for m in(9,10,11): O.update(nar.parse_win_odds(open(f'{D}/Odds_2026{m:02d}.zip','rb').read()))
    od=np.zeros((N,K))
    for i in np.where(te&(dt>='20260901'))[0]:
        for k in range(nh[i]): od[i,k]=O.get((races[i][1],races[i][0],races[i][3],um[i,k]),0)
    ok=te&(dt>='20260901')&((od>0)==mask).all(1);p=np.where(od>0,1/np.where(od>0,od,1),0);p/=np.where(p.sum(1,keepdims=True)>0,p.sum(1,keepdims=True),1);lo=np.log(np.where(p>0,p,1))
    b=fit(lo[:,:,None],lead,ok,1e-6);zo=np.where(mask,np.log(M[2]+1e-12)-np.log(pred(b,lo[:,:,None])+1e-12),0)
    L=(np.log(soft(lo+g*zo)[I,win])-lo[I,win])[ok];print('オッズへの上積み',ok.sum(),'R',ms(L))
    for nm,i in(('新1位',np.where(mask,M[2],-1).argmax(1)),('実際の先頭',lead)):
        h=(i==win)[ok];e=p[I,i][ok];print('  ',nm,h.sum(),'/',e.sum().round(1),f'{h.sum()/e.sum():.2f}倍±{1.96*(e*(1-e)).sum()**.5/e.sum():.2f} 単{(od[I,i][ok]*h).mean():.0%}')
