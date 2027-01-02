"""Small CPU-only, paper research feedback loop. No order authority by default.

Immutable decision-time features and forecasts; labels arrive later. Distinct
actual and hypothetical targets. Only a frozen, explicitly reviewed model can
veto an existing paper signal; it cannot create a signal or change Guardian.
"""
from __future__ import annotations
import hashlib,json,math,sqlite3,time
from decimal import Decimal as D
from statistics import mean
from .strategies import features,VERSIONS
from .market import Candle
from .store import Store
from .paper_loss_mode import bypassed,KEY

VERSION='feedback-v1'
BAR=300
HORIZON=6
REVIEW_DELAY=1800
MIN_PROXY=300
MIN_ACTUAL=60
FEATURES=('trend','momentum','deviation','atr','volume_ratio','breakout','entry_return','side','votes_for','votes_against','baseline','trend_vote','momentum_vote','reversion_vote','ensemble_vote','spread','fee')
SCHEMA="""
CREATE TABLE IF NOT EXISTS learning_candidates(id TEXT PRIMARY KEY,run_id TEXT NOT NULL,symbol TEXT NOT NULL,bar INTEGER NOT NULL,observed INTEGER NOT NULL,side INTEGER NOT NULL,body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS learning_candidates_time ON learning_candidates(observed);
CREATE INDEX IF NOT EXISTS learning_candidates_bar ON learning_candidates(symbol,bar);
CREATE TABLE IF NOT EXISTS learning_decisions(candidate_id TEXT PRIMARY KEY,observed INTEGER NOT NULL,state TEXT NOT NULL,reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learning_plans(candidate_id TEXT PRIMARY KEY,body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learning_labels(candidate_id TEXT PRIMARY KEY,available INTEGER NOT NULL,body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learning_actual(id TEXT PRIMARY KEY,candidate_id TEXT,available INTEGER NOT NULL,body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learning_models(id TEXT PRIMARY KEY,family TEXT NOT NULL,created INTEGER NOT NULL,body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learning_predictions(candidate_id TEXT NOT NULL,model_id TEXT NOT NULL,observed INTEGER NOT NULL,score REAL NOT NULL,PRIMARY KEY(candidate_id,model_id));
CREATE TABLE IF NOT EXISTS learning_state(key TEXT PRIMARY KEY,value TEXT NOT NULL);
"""
COPY_TABLES={
'learning_candidates':('id','run_id','symbol','bar','observed','side','body'),
'learning_decisions':('candidate_id','observed','state','reason'),
'learning_plans':('candidate_id','body'),
'learning_labels':('candidate_id','available','body'),
'learning_actual':('id','candidate_id','available','body'),
'learning_models':('id','family','created','body'),
'learning_predictions':('candidate_id','model_id','observed','score'),
}
# Imported only after core declarations, to avoid a module-level cycle.
def dumps(o):return json.dumps(o,allow_nan=False,sort_keys=True,separators=(',',':'))
def get(c,k,default=None):
    r=c.execute('SELECT value FROM learning_state WHERE key=?',(k,)).fetchone()
    return json.loads(r[0]) if r else default
def put(c,k,v):c.execute('INSERT OR REPLACE INTO learning_state VALUES(?,?)',(k,dumps(v)))
def run_id(c):
    return Store.get(c,'paper_run_id') or 'coindcx-original-'+str(c.execute("SELECT ts FROM ledger WHERE event_key='initial'").fetchone()[0])
def key(c,symbol,bar,side):return f'{run_id(c)}:{symbol}:{bar}:{side}'
def model(c,mid):
    if not mid:return None
    r=c.execute('SELECT body FROM learning_models WHERE id=?',(mid,)).fetchone()
    return json.loads(r[0]) if r else None

def vector(bars,votes,side,spread,fee):
    f=features(bars[:-1])
    if not f:return None
    vs={k:int(v[0]) for k,v in votes.items()}
    x=[f[k] for k in FEATURES[:6]]+[float(bars[-1].close/bars[-2].close-1),side,
      sum(v==side for v in vs.values()),sum(v==-side for v in vs.values())]+[vs.get(k,0) for k in ('baseline','trend','momentum','reversion','ensemble')]+[float(spread),float(fee)]
    return x if len(x)==len(FEATURES) and all(math.isfinite(v) for v in x) else None

def score(m,x):
    if not m or m.get('version')!=VERSION or len(x)!=len(FEATURES):return None
    try:
        y=m['intercept']+sum(a*(v-b)/s for a,v,b,s in zip(m['weights'],x,m['center'],m['scale'],strict=True))
        return y if math.isfinite(y) else None
    except (ValueError,KeyError,TypeError,ZeroDivisionError):return None

def capture(c,cfg,symbol,bars,votes,now):
    """Only worker's point-in-time observed context; same txn as its decision."""
    if not cfg.learning_enabled or cfg.source!='coindcx' or cfg.funding_rate is None:return
    bar=bars[-1];obs=c.execute('SELECT definition FROM instruments WHERE symbol=?',(symbol,)).fetchone()
    book=c.execute('SELECT body,retrieved FROM books WHERE symbol=?',(symbol,)).fetchone()
    if not obs or not book or not 0<=now-book['retrieved']<=120:return
    try:
        fee=D(json.loads(obs[0])['taker_fee']);b=json.loads(book[0]);spread=D(b['spread'])
        if not 0<=now-int(b['ts'])<=120 or not D(0)<=fee<D('.02') or not D(0)<=spread<=D('.003'):return
        # Not allowed to learn a snapshot from a known revision.
        if c.execute("SELECT 1 FROM ingestion_conflicts WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? AND received<=? LIMIT 1",(symbol,bars[-33].ts if len(bars)>=33 else bars[0].ts,bar.ts,now)).fetchone():return
        mids={get(c,k) for k in ('daily_proxy','daily_actual','adaptive_proxy','adaptive_actual','adaptive_stop_proxy','adaptive_stop_actual','trial','approved')}-{None}
        models={mid:model(c,mid) for mid in mids}
        for side in sorted({v[0] for v in votes.values()} & {-1,1}):
            x=vector(bars,votes,side,spread,fee)
            if x is None:continue
            cid=key(c,symbol,bar.ts,side)
            body={'research_loss_bypass':bypassed(c,cfg),'version':VERSION,'x':x,'entry_close':str(bar.close),'lookback_start':bars[-33].ts if len(bars)>=33 else bars[0].ts,'fee':str(fee),'spread':str(spread),'slip':str(cfg.slippage),'funding':str(cfg.funding_rate),'votes':{k:{'version':VERSIONS[k],'side':v[0],'score':str(v[1]),'reason':v[2]} for k,v in votes.items()},'baseline_side':votes[cfg.strategy][0],'policy':cfg.strategy,'hold_policy':'adaptive' if cfg.paper_policy_v2 else 'fixed'}
            n=c.execute('INSERT OR IGNORE INTO learning_candidates VALUES(?,?,?,?,?,?,?)',(cid,run_id(c),symbol,bar.ts,now,side,dumps(body))).rowcount
            if not n:continue
            for mid,m in models.items():
                if not m or m['created']>now:continue
                y=score(m,x)
                if y is not None:c.execute('INSERT OR IGNORE INTO learning_predictions VALUES(?,?,?,?)',(cid,mid,now,y))
    except (KeyError,ValueError,ArithmeticError,TypeError):return

def record_decision(c,symbol,bar,state,reason,now):
    # Match exact snapshots from this decision timestamp; don't attach a new
    # run's decision to an earlier copied run's candidate.
    c.execute("""INSERT OR IGNORE INTO learning_decisions
        SELECT id,?, ?, ? FROM learning_candidates WHERE symbol=? AND bar=? AND observed=?""",(now,state,reason,symbol,bar,now))

def record_plan(c,cfg,symbol,bar,side,price,stop,target,qty,margin,leverage,fee,hold):
    if not cfg.learning_enabled:return
    cid=key(c,symbol,bar,side)
    if c.execute('SELECT 1 FROM learning_candidates WHERE id=?',(cid,)).fetchone():
        c.execute('INSERT OR IGNORE INTO learning_plans VALUES(?,?)',(cid,dumps({'entry':str(price),'stop':str(stop),'target':str(target),'qty':str(qty),'margin':str(margin),'leverage':leverage,'entry_fee':str(fee),'fx':str(cfg.fx_inr),'hold_policy':hold})))

def record_actual(c,cfg,p,trade_id,reason,net,fees,px,closed,now):
    if not cfg.learning_enabled or cfg.source!='coindcx':return
    cid=key(c,p['symbol'],p['opened'],p['side'])
    exists=c.execute('SELECT 1 FROM learning_candidates WHERE id=?',(cid,)).fetchone()
    try:
        notional=D(p['margin'])*D(p['leverage'])
        # Retain actual ledger result even if the path is unsuitable for learning.
        path=list(c.execute("SELECT * FROM archive WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? ORDER BY bar_ts",(p['symbol'],p['opened']+BAR,closed)))
        complete=[r['bar_ts'] for r in path]==list(range(p['opened']+BAR,closed+BAR,BAR)) and all(r['bar_ts']+BAR<=r['first_received']<=now for r in path)
        entry=D(p['entry']);exc=[]
        if complete:
            for r in path:
                b=json.loads(r['body']);exc.extend((D(b[k])/entry-1)*D(p['side'])*10000 for k in ('high','low'))
        body={'research_loss_bypass':bypassed(c,cfg),'mfe_bps':float(max(D(0),*exc)) if exc else None,'mae_bps':float(min(D(0),*exc)) if exc else None,'version':VERSION,'symbol':p['symbol'],'side':p['side'],'opened':p['opened'],'closed':closed,'entry':p['entry'],'exit':str(px),'stop_at_exit':p['stop'],'target':p['target'],'margin':p['margin'],'leverage':p['leverage'],'net_inr':str(net),'fees_inr':str(fees),'net_bps':float(net/notional*10000),'reason':reason,'eligible':bool(exists and complete and exc and 'degraded' not in reason.lower()),'hold_policy':p['hold_policy']}
        c.execute('INSERT OR IGNORE INTO learning_actual VALUES(?,?,?,?)',(f'{run_id(c)}:trade:{trade_id}',cid if exists else None,now,dumps(body)))
    except (ArithmeticError,ValueError,TypeError,KeyError):return

def proxy(body,side,bars,bar,stress=False):
    # Fixed 30m counterfactual only, not a replay of adaptive actual execution.
    fee=D(body['fee']);slip=min(D('.05'),D(body['slip'])*(2 if stress else 1)+D(body['spread'])/2)
    entry=D(body['entry_close'])*(1+D(side)*slip);stop=entry*(1-D(side)*D('.008'));tp=entry*(1+D(side)*D('.018'))
    reason='time';raw=bars[-1].close;end=bars[-1].ts
    for b in bars:
        if (side==1 and b.low<=stop) or (side==-1 and b.high>=stop):
            reason='stop';raw=min(b.close,b.open,stop) if side==1 else max(b.close,b.open,stop)
        elif (side==1 and b.high>=tp) or (side==-1 and b.low<=tp):
            reason='target';raw=min(b.close,tp) if side==1 else max(b.close,tp)
        else:continue
        end=b.ts;break
    fill=raw*(1-D(side)*slip);funding=abs(D(body['funding']))*((end+BAR)//28800-(bar+BAR)//28800)
    net=((fill/entry-1)*side-fee*(1+fill/entry)-funding)*10000
    exc=[(v/entry-1)*side*10000 for b in bars for v in (b.high,b.low)]
    return float(net),reason,float(max(D(0),*exc)),float(min(D(0),*exc))

def revised(c,symbol,start,end,now):
    return c.execute("SELECT 1 FROM ingestion_conflicts WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? AND received<=? LIMIT 1",(symbol,start,end,now)).fetchone() is not None

def mature(c,row,now):
    body=json.loads(row['body']);bar=row['bar'];end=bar+HORIZON*BAR
    if now<end+BAR+REVIEW_DELAY:return None
    if revised(c,row['symbol'],body['lookback_start'],end,now):return {'eligible':False,'reason':'revision'}
    rows=list(c.execute("SELECT * FROM archive WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? ORDER BY bar_ts",(row['symbol'],bar+BAR,end)))
    if [r['bar_ts'] for r in rows]!=list(range(bar+BAR,end+BAR,BAR)) or any(not r['bar_ts']+BAR<=r['first_received']<=now for r in rows):
        return {'eligible':False,'reason':'missing_or_invalid_future'}
    try:
        bs=[Candle(r['bar_ts'],*(D(json.loads(r['body'])[k]) for k in ('open','high','low','close','volume'))) for r in rows]
        base,why,mfe,mae=proxy(body,row['side'],bs,bar);stress,*_=proxy(body,row['side'],bs,bar,True)
        return {'eligible':True,'net_bps':base,'stress_bps':stress,'exit':why,'mfe_bps':mfe,'mae_bps':mae,'family':'fixed_30m_proxy'}
    except (ValueError,ArithmeticError,TypeError,KeyError):return {'eligible':False,'reason':'invalid_future'}

def solve(a,b):
    """Pivoted Gaussian elimination for small regularized linear model."""
    n=len(b);a=[list(row)+[y] for row,y in zip(a,b)]
    for i in range(n):
        p=max(range(i,n),key=lambda k:abs(a[k][i]));a[i],a[p]=a[p],a[i]
        z=a[i][i]
        if abs(z)<1e-12:raise ValueError('singular model')
        a[i]=[v/z for v in a[i]]
        for k in range(n):
            if k!=i:
                z=a[k][i];a[k]=[x-z*y for x,y in zip(a[k],a[i])]
    return [r[-1] for r in a]

def fit(rows,family,now,weights=None):
    xs=[x for x,y in rows];ys=[y for x,y in rows];n=len(xs);p=len(FEATURES)
    if n<(MIN_PROXY if family=='proxy' else MIN_ACTUAL):return None
    if not all(math.isfinite(y) for y in ys) or min(ys)>=0 or max(ys)<=0:return None
    weights=[1.]*n if weights is None else weights
    if len(weights)!=n or not all(math.isfinite(w) and w>0 for w in weights):return None
    total=sum(weights)
    weighted=lambda values:sum(w*v for w,v in zip(weights,values,strict=True))/total
    avg=[weighted(v) for v in zip(*xs)];scale=[max(1e-8,math.sqrt(weighted([(v-m)**2 for v in col]))) for col,m in zip(zip(*xs),avg)];ym=weighted(ys)
    a=[[0.]*p for _ in range(p)];b=[0.]*p
    for (x,y),w in zip(rows,weights,strict=True):
        z=[(v-m)/s for v,m,s in zip(x,avg,scale)]
        for j in range(p):
            b[j]+=w*z[j]*(y-ym)
            for k in range(j,p):a[j][k]+=w*z[j]*z[k]
    for j in range(p):
        a[j][j]+=20.
        for k in range(j+1,p):a[k][j]=a[j][k]
    m={'version':VERSION,'family':family,'created':now,'training_n':n,'features':list(FEATURES),'center':avg,'scale':scale,'intercept':ym,'weights':solve(a,b)}
    m['id']=hashlib.sha256(dumps(m).encode()).hexdigest()[:24]
    return m

def training_examples(c,family,cutoff):
    # Chronological availability and revision checks at CURRENT fitting cutoff.
    # One example per side/symbol/hour to reduce overlapping training paths.
    q=("SELECT s.*,l.available,l.body AS label FROM learning_candidates s JOIN learning_labels l ON l.candidate_id=s.id WHERE l.available<? AND s.observed<? ORDER BY s.observed DESC,s.id LIMIT 10000" if family=='proxy' else
       "SELECT s.*,l.available,l.body AS label FROM learning_candidates s JOIN learning_actual l ON l.candidate_id=s.id WHERE l.available<? AND s.observed<? ORDER BY s.observed DESC,s.id LIMIT 10000")
    out=[];seen=set()
    for r in c.execute(q,(cutoff,cutoff)):
        o=json.loads(r['label']);x=json.loads(r['body'])
        k=(r['symbol'],r['side'],r['bar']//3600)
        if k in seen or not o['eligible'] or revised(c,r['symbol'],x['lookback_start'],o.get('closed',r['bar']+HORIZON*BAR),cutoff):continue
        if r['observed']>=r['available']:continue
        stopped=(o.get('exit')=='stop' if family=='proxy' else 'protective stop' in o.get('reason','').lower())
        seen.add(k);out.append((x['x'],o['net_bps'],r['available'],r['observed'],stopped))
        if len(out)>=3000:break
    return out

def training_rows(c,family,cutoff):
    return [(x,y) for x,y,_,_,_ in training_examples(c,family,cutoff)]

def trial_review(c,mid,now):
    m=model(c,mid)
    if not m:return {'qualified':False,'reason':'No frozen trial'}
    # Prospective predictions only, baseline-direction proxy opportunities.
    # Deterministic non-overlap: first scored bar per symbol/hour, not hindsight rank.
    rows=[];seen=set();actual=[];bad=0
    for r in c.execute("""SELECT s.*,p.score,p.observed AS scored_at,l.available,l.body AS label
      FROM learning_predictions p JOIN learning_candidates s ON s.id=p.candidate_id
      JOIN learning_labels l ON l.candidate_id=s.id WHERE p.model_id=? AND l.available<=?
      ORDER BY s.observed,s.id LIMIT 20000""",(mid,now)):
        x=json.loads(r['body']);o=json.loads(r['label']);k=(r['symbol'],r['bar']//3600)
        if x.get('research_loss_bypass',False) or r['scored_at']<m['created'] or r['scored_at']!=r['observed'] or r['scored_at']>=r['available'] or x['baseline_side']!=r['side'] or k in seen:continue
        seen.add(k)
        if not o['eligible'] or revised(c,r['symbol'],x['lookback_start'],r['bar']+HORIZON*BAR,now):bad+=1;continue
        rows.append((r['score'],o['net_bps'],o['stress_bps'],r['symbol'],r['observed']))
    for r in c.execute("""SELECT a.body,c.body AS context,c.symbol,p.score,p.observed,a.available
      FROM learning_actual a JOIN learning_candidates c ON a.candidate_id=c.id
      JOIN learning_predictions p ON p.candidate_id=c.id WHERE p.model_id=? AND a.available<=?""",(mid,now)):
        o=json.loads(r['body']);x=json.loads(r['context'])
        if not x.get('research_loss_bypass',False) and not o.get('research_loss_bypass',False) and o['eligible'] and r['score']>0 and m['created']<=r['observed']<r['available'] and not revised(c,r['symbol'],x['lookback_start'],o['closed'],now):actual.append(o['net_bps'])
    pick=[r for r in rows if r[0]>0];days=len({r[4]//86400 for r in pick})
    base=mean([r[1] for r in rows]) if rows else None
    def avg(i):return mean([r[i] for r in pick]) if pick else None
    def lower(index):
        # Conservative day-block diagnostic, not an IID confidence guarantee.
        d={}
        for r in pick:d.setdefault(r[4]//86400,[]).append(r[index])
        vals=[mean(v) for v in d.values()]
        if len(vals)<7:return None
        mu=mean(vals);se=math.sqrt(sum((v-mu)**2 for v in vals)/(len(vals)-1)/len(vals))
        return mu-2.5*se
    lower_net=lower(1);lower_stress=lower(2)
    qualified=bool(now-m['created']>=7*86400 and len(pick)>=100 and days>=7 and len({r[3] for r in pick})>=5 and bad<=max(1,len(rows)//10) and avg(1)>max(0,base) and avg(2)>0 and lower_net is not None and lower_net>0 and lower_stress is not None and lower_stress>0 and len(actual)>=30 and mean(actual)>0)
    return {'qualified':qualified,'model_id':mid,'created':m['created'],'evaluated':len(rows),'selected':len(pick),'days':days,'symbols':len({r[3] for r in pick}),'excluded':bad,'mean_net_bps':avg(1),'mean_stress_bps':avg(2),'baseline_net_bps':base,'day_block_lower_net_bps':lower_net,'day_block_lower_stress_bps':lower_stress,'forward_actual_n':len(actual),'forward_actual_mean_bps':mean(actual) if actual else None,'note':'Proxy comparison, not account-level backtest; explicit paper-only review required.'}

def cycle(store,now=None):
    """Bounded read snapshot; train outside trading transaction, commit briefly."""
    now=int(time.time()) if now is None else now
    if not store.cfg.learning_enabled or store.cfg.source!='coindcx':return
    from . import adaptive
    conn=sqlite3.connect(store.cfg.db.resolve().as_uri()+'?mode=ro',uri=True);conn.row_factory=sqlite3.Row
    try:
        conn.execute('BEGIN');pending=list(conn.execute("""SELECT s.* FROM learning_candidates s LEFT JOIN learning_labels l ON l.candidate_id=s.id
            WHERE l.candidate_id IS NULL AND s.bar<=? ORDER BY s.bar LIMIT 250""",(now-(HORIZON+1)*BAR-REVIEW_DELAY,)))
        labels=[(r['id'],now,dumps(o)) for r in pending if (o:=mature(conn,r,now)) is not None]
        exit_reviews=adaptive.pending_reviews(conn,now)
        # Fit against only previously committed labels. A newly matured batch is
        # visible on the next cycle, and no model sees its own future outcomes.
        adaptive_due=now-get(conn,'adaptive_checked_at',0)>=300 or not get(conn,'adaptive_progress')
        adaptive_models,progress=adaptive.train(conn,now) if adaptive_due else ([],None)
        last_report=get(conn,'adaptive_review_at',0)
        paired={f:{**adaptive.paired_review(conn,f,now),'stop_risk':adaptive.stop_score_review(conn,f,now)} for f in adaptive.FAMILIES} if now-last_report>=300 else None
        day=now//86400;last=get(conn,'trained_day',-1);models=[]
        if day>last:
            for family in ('proxy','actual'):
                m=fit(training_rows(conn,family,now),family,now)
                if m:models.append(m)
        trial=get(conn,'trial');review=trial_review(conn,trial,now)
    finally:conn.close()
    with store.tx() as c:
        c.executemany('INSERT OR IGNORE INTO learning_labels VALUES(?,?,?)',labels)
        c.executemany('INSERT OR IGNORE INTO learning_exit_reviews VALUES(?,?,?)',exit_reviews)
        for m in adaptive_models:
            c.execute('INSERT OR IGNORE INTO learning_models VALUES(?,?,?,?)',(m['id'],m['family'],now,dumps(m)))
            put(c,m['family'],m['id'])
        if progress is not None:
            put(c,'adaptive_progress',progress);put(c,'adaptive_checked_at',now)
        if paired is not None:
            put(c,'adaptive_comparison',paired);put(c,'adaptive_review_at',now)
        for m in models:
            c.execute('INSERT OR IGNORE INTO learning_models VALUES(?,?,?,?)',(m['id'],m['family'],now,dumps(m)))
            put(c,'daily_'+m['family'],m['id'])
            if m['family']=='proxy' and not get(c,'trial'):put(c,'trial',m['id'])
        if day>last:put(c,'trained_day',day)
        # A failed frozen trial rotates only after 14 days, not every fit.
        if trial and not review['qualified'] and not get(c,'approved') and now-review.get('created',now)>=14*86400:
            replacement=get(c,'daily_proxy')
            if replacement and replacement!=trial:
                put(c,'trial',replacement);review={'qualified':False,'reason':'New prospective trial'}
        put(c,'review',review);put(c,'last_cycle',now);put(c,'error',None)
        approved=get(c,'approved')
        if approved and (approved!=trial or not review['qualified']):
            put(c,'approved',None);put(c,'approval_revoked_at',now)

def status(store):
    from . import adaptive
    with store.tx() as c:
        actual=[json.loads(r[0]) for r in c.execute('SELECT body FROM learning_actual ORDER BY available DESC LIMIT 1000')]
        exits={}
        for o in actual:
            k=o['reason'];v=exits.setdefault(k,{'count':0,'net_inr':D(0)});v['count']+=1;v['net_inr']+=D(o['net_inr'])
        return {'enabled':store.cfg.learning_enabled,'mode':'paper_veto' if store.cfg.learning_gate else 'shadow_only','candidates':c.execute('SELECT COUNT(*) FROM learning_candidates').fetchone()[0],'mature_outcomes':c.execute('SELECT COUNT(*) FROM learning_labels').fetchone()[0],'actual_outcomes':c.execute('SELECT COUNT(*) FROM learning_actual').fetchone()[0],'last_cycle':get(c,'last_cycle'),'error':get(c,'error'),'latest_proxy':get(c,'daily_proxy'),'latest_actual':get(c,'daily_actual'),'trial':get(c,'trial'),'approved':get(c,'approved'),'review':get(c,'review',{'qualified':False}),'recorded_decisions':{r[0]:r[1] for r in c.execute('SELECT state,COUNT(*) FROM learning_decisions GROUP BY state')},'actual_plans':c.execute('SELECT COUNT(*) FROM learning_plans').fetchone()[0],'recent_actual_exit_analysis':{k:{'count':v['count'],'net_inr':str(v['net_inr'])} for k,v in exits.items()},'adaptive':get(c,'adaptive_progress',{}),'adaptive_forward_comparison':get(c,'adaptive_comparison',{}),'post_trade_review':adaptive.report(c,int(time.time())),'note':'Daily and adaptive research models do not control orders unless a separate frozen model is reviewed and explicitly enabled; adaptive models cannot be promoted by this loop.'}

def veto(c,cfg,symbol,bar,side,now):
    if not cfg.learning_gate:return False
    mid=get(c,'approved');last=get(c,'last_cycle',0)
    from .validation import config_hash
    if get(c,'approved_config')!=config_hash(cfg):return True
    if not mid or get(c,'error') or not 0<=now-last<=300 or not get(c,'review',{}).get('qualified'):return True
    r=c.execute('SELECT score,observed FROM learning_predictions WHERE candidate_id=? AND model_id=?',(key(c,symbol,bar,side),mid)).fetchone()
    return not r or r['observed']!=now or r['score']<=0

def approve(store,mid,now=None):
    now=int(time.time()) if now is None else now
    with store.tx() as c:
        if not store.cfg.learning_enabled or store.cfg.source!='coindcx' or Store.get(c,'paused')!='true' or c.execute('SELECT 1 FROM positions').fetchone():raise ValueError('Flat paused paper account required')
        if Store.get(c,KEY,'false')=='true':raise ValueError('Restore account loss limits before model approval')
        if c.execute('SELECT 1 FROM validation').fetchone():raise ValueError('Frozen experiment cannot change policy')
        if mid!=get(c,'trial') or not trial_review(c,mid,now)['qualified']:raise ValueError('Frozen model does not meet forward evidence requirements')
        from dataclasses import replace
        from .validation import config_hash
        put(c,'approved',mid);put(c,'approved_config',config_hash(replace(store.cfg,learning_gate=True)));put(c,'review',trial_review(c,mid,now))

if __name__=='__main__':
    import argparse
    from .config import Config
    p=argparse.ArgumentParser();p.add_argument('--approve',help='Explicit frozen trial ID; requires forward evidence');a=p.parse_args()
    store=Store(Config())
    if a.approve:approve(store,a.approve)
    else:cycle(store)
    print(json.dumps(status(store),indent=2))
