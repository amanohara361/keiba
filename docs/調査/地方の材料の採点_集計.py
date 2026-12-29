"""地方：材料がオッズに上積みするか。python mat.py <zipのフォルダ> [--final]"""
import sys,os,re,math,collections,pickle,datetime
sys.path.insert(0,os.getcwd())
import numpy as np,nar
D=sys.argv[1];FINAL='--final' in sys.argv
num=lambda x:int(x) if (x or '').strip().isdigit() else None
clean=lambda j:re.sub(r'[★▲☆△◇◆\s　]','',j or '')
def fl(x):
    try:return float(x)
    except:return None
def load():
    c=D+'/mat.pkl'
    if os.path.exists(c):return pickle.load(open(c,'rb'))
    out=[]
    for y,m in [(y,m) for y in(2024,2025,2026) for m in range(1,13) if (2024,12)<=(y,m)<=(2026,11)]:
        t=nar.read_zip(open(f'{D}/Race_{y}{m:02d}.zip','rb').read());k=lambda r:(r['競馬場'],r['競走年月日'],int(r['レース番号']))
        O=nar.parse_win_odds(open(f'{D}/Odds_{y}{m:02d}.zip','rb').read()) if (y,m)>=(2026,4) else {}
        hs=collections.defaultdict(list)
        for h in nar._pick(t,'horselist'):
            if num(h['馬番']) and num(h['人気']): hs[k(h)].append(dict(u=num(h['馬番']),id=h['馬名'].strip()+h['生年月日'],j=clean(h['騎手名']),ap=bool(re.search('[★▲☆△◇◆]',h['負担重量']+h['騎手名'])),t=h['調教師'].strip(),r=num(h['着順']),n=num(h['人気']),w=num(h['馬体重']),dw=num(re.sub(r'[+\-±]','',h['馬体重増減'] or '')),sg=-1 if '-' in (h['馬体重増減'] or '') else 1,a=fl(h['上がり3F']),o=O.get(k(h)+(num(h['馬番']),))))
        for r in nar._pick(t,'racelist'):
            if r['競馬場']=='帯広ば' or not hs[k(r)]: continue
            out.append(dict(d=r['競走年月日'],v=r['競馬場'],no=num(r['レース番号']),dist=num(r['距離']),prize=num((r['1着賞金(円)'] or '').replace(',','')) or 0,c1=[int(x) for x in re.findall(r'\d+',r['コーナー通過順1'] or '')],H=hs[k(r)]))
    out.sort(key=lambda r:(r['d'],r['v'],r['no']));pickle.dump(out,open(c,'wb'));return out
R=load()
rate=collections.defaultdict(lambda:[0,0])
for r in R:
    if r['d']<'20260401':
        for h in r['H']:
            z=rate[min(h['n'],14)];z[1]+=1;z[0]+=h['r']==1
E={k:a/b for k,(a,b) in rate.items()}
NM=['乗り替わり','騎手の実績','替わって騎手が強く','調教師の実績','60日以上の休み','中8日以内','馬体重+10kg','馬体重−10kg','内の馬番','距離延長','距離短縮','前走1着','前走が人気より下','初角位置が前','上がりが速い','別の競馬場から','減量騎手']
hist=collections.defaultdict(list);J=collections.defaultdict(lambda:[0.,0.]);T=collections.defaultdict(lambda:[0.,0.]);pend=[];cur=None;races=[];ds=lambda s:datetime.date(int(s[:4]),int(s[4:6]),int(s[6:]))
AE=lambda z:math.log((z[0]+20)/(z[1]+20))
for r in R:
    if r['d']!=cur:
        for f in pend:f()
        pend=[];cur=r['d']
    H=r['H'];n=len(H);pos={u:i/max(1,len(r['c1'])-1) for i,u in enumerate(r['c1'])};ag=sorted(h['a'] for h in H if h['a'])
    def upd(H=H,r=r,pos=pos,ag=ag,n=n):
        for h in H:
            hist[h['id']].append((r['d'],r['v'],r['dist'],h['j'],h['r'],h['n'],n,pos.get(h['u']),ag.index(h['a'])/max(1,len(ag)-1) if h['a'] else None));e=E[min(h['n'],14)];w=h['r']==1
            J[h['j']][0]+=w;J[h['j']][1]+=e;T[h['t']][0]+=w;T[h['t']][1]+=e
    pend.append(upd)
    if r['d']<'20260401' or not all(h['o'] for h in H) or n<5 or sum(h['r']==1 for h in H)!=1: continue
    X=[]
    for h in H:
        p=hist[h['id']][-3:][::-1];l=p[0] if p else None;gap=(ds(r['d'])-ds(l[0])).days if l else None;dd=math.log(r['dist']/l[2]) if l and l[2] and r['dist'] else 0
        jv=AE(J[h['j']]);m=[x[7] for x in p if x[7] is not None];a=[x[8] for x in p if x[8] is not None]
        X.append([bool(l) and l[3]!=h['j'],jv,(jv-AE(J[l[3]])) if l and l[3]!=h['j'] else 0,AE(T[h['t']]),bool(l) and gap>=60,bool(l) and gap<=8,(h['dw'] or 0)*h['sg']>=10,(h['dw'] or 0)*h['sg']<=-10,.5-(h['u']-1)/max(1,n-1),max(dd,0),max(-dd,0),bool(l) and l[4]==1,((l[4] or l[6])-l[5])/l[6] if l else 0,.5-sum(m)/len(m) if m else 0,.5-sum(a)/len(a) if a else 0,bool(l) and l[1]!=r['v'],h['ap']])
    races.append((r['d'],r['v'],r['prize'],[h['r']==1 for h in H].index(True),np.array(X,float),np.array([h['o'] for h in H])))
N=len(races);K=max(len(x[5]) for x in races);G=np.zeros((N,K,len(NM)));M=np.zeros((N,K),bool);od=np.ones((N,K))
for i,x in enumerate(races): k=len(x[5]);G[i,:k]=x[4];M[i,:k]=1;od[i,:k]=x[5]
p=np.where(M,1/od,0);p/=p.sum(1,keepdims=True);lp=np.log(np.where(M,p,1));y=np.array([x[3] for x in races]);dt=np.array([x[0] for x in races]);ven=np.array([x[1] for x in races]);pr=np.array([x[2] for x in races],float)
cl=np.zeros(N,int)
for v in set(ven): s=ven==v;q=np.quantile(pr[s],[1/3,2/3]);cl[s]=np.where(pr[s]<=q[0],0,np.where(pr[s]<=q[1],1,2))
A=dt<'20260901';B=~A
def fit(s,j):
    Z=np.stack([lp[s]]+[G[s][:,:,k] for k in j],2);m=M[s];Y=y[s];i=np.arange(len(Y));b=np.zeros(Z.shape[2]);b[0]=1
    for _ in range(25):
        z=np.where(m,Z@b,-1e9);z-=z.max(1,keepdims=True);q=np.exp(z);q/=q.sum(1,keepdims=True);mm=np.einsum('ij,ijk->ik',q,Z);g=(Z[i,Y]-mm).sum(0);Q=np.einsum('ij,ijk,ijl->kl',q,Z,Z,optimize=True)-mm.T@mm+1e-9*np.eye(len(b));d=np.linalg.solve(Q,g);b+=d
        if abs(d).max()<1e-7:break
    return b,np.diag(np.linalg.inv(Q))**.5
def grp(s,k):   # 材料の値が上位2割（0/1の材料は該当）の馬
    g=G[s][:,:,k][M[s]];th=0.5 if set(np.unique(g))<={0.,1.} else np.quantile(g,.8);f=(G[s][:,:,k]>=th if th!=.5 or set(np.unique(g))<={0.,1.} else G[s][:,:,k]>=th)&M[s]
    w=f[np.arange(s.sum()),y[s]].sum();e=p[s][f].sum();n=f.sum();ret=(od[s][np.arange(s.sum()),y[s]]*f[np.arange(s.sum()),y[s]]).sum();return f'{n:6d}頭 {w}/{e:.0f} {w/e:.2f}倍 単{ret/n:.0%}'
print('使える',N,'R 4〜8月',A.sum(),'9〜11月',B.sum())
keep=[]
for k,nm in enumerate(NM):
    b,se=fit(A,[k]);z=b[1]/se[1];c=[]
    for t in range(3): bb,ss=fit(A&(cl==t),[k]);c.append(f'{bb[1]/ss[1]:+.1f}')
    if abs(z)>=2: keep.append(k)
    print(f'{nm:12} c{b[1]:+.3f}±{se[1]:.3f} z{z:+.1f}{" ★" if abs(z)>=2 else "  "} クラス下/中/上 z {"/".join(c)} | 強い側 {grp(A,k)}')
print('残った',[NM[k] for k in keep]);print('オッズの傾きb',fit(A,[])[0].round(3))
if FINAL:
    print('=== 9〜11月で1回だけ')
    for k in keep:
        a=fit(A,[k])[0];b,se=fit(B,[k]);z=b[1]/se[1]*np.sign(a[1]);c=[]
        for t in range(3): bb,ss=fit(B&(cl==t),[k]);c.append(f'{bb[1]/ss[1]:+.1f}')
        print(f'{NM[k]:12} c{b[1]:+.3f}±{se[1]:.3f} 同じ向きのz{z:+.1f} {"候補" if z>=1.64 else "残らず"} クラス {"/".join(c)} | {grp(B,k)}')
