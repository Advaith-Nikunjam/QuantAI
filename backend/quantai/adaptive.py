"""Bounded, research-only adaptive feedback. Never reads or mutates order policy."""
from __future__ import annotations
import hashlib,json,math
from collections import Counter
from decimal import Decimal as D
from statistics import mean
from . import learning as L
from .market import Candle

SCHEMA="""
CREATE TABLE IF NOT EXISTS learning_exit_reviews(actual_id TEXT PRIMARY KEY,available INTEGER NOT NULL,body TEXT NOT NULL);
"""
COPY_TABLES={'learning_exit_reviews':('actual_id','available','body')}
FOLLOW=12  # 60 minutes after the exit
MAX_WAIT=86400  # allow the rotating scanner to backfill; then mark missing
HALF_LIFE=3*86400
MIN_INTERVAL=3600
MIN_NEW={'proxy':20,'actual':5}
FAMILIES=('proxy','actual')

def path(c,symbol,start,end,now):
    if L.revised(c,symbol,start,end,now):return None,'revision'
    rows=list(c.execute("SELECT * FROM archive WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? ORDER BY bar_ts",(symbol,start,end)))
    if [r['bar_ts'] for r in rows]!=list(range(start,end+L.BAR,L.BAR)) or any(not r['bar_ts']+L.BAR<=r['first_received']<=now for r in rows):return None,'missing_path'
    try:
        bars=[Candle(r['bar_ts'],*(D(json.loads(r['body'])[k]) for k in ('open','high','low','close','volume'))) for r in rows]
        if any(not (0<b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high) for b in bars):return None,'invalid_path'
        return bars,None
    except (KeyError,ArithmeticError,ValueError,TypeError):return None,'invalid_path'

def simulate(bars,entry,stop,target,side,ctx,entry_bar,stress=False):
    """Fixed-level price return per notional, not adaptive execution or fills."""
    fee=D(ctx['fee']);slip=min(D('.05'),D(ctx['slip'])*(2 if stress else 1)+D(ctx['spread'])/2)
    if not (0<entry and 0<stop and 0<target and side in (-1,1) and (entry-stop)*side>0 and (target-entry)*side>0):raise ValueError('invalid plan')
    reason='time';raw=bars[-1].close;end=bars[-1].ts
    for b in bars:
        if (side==1 and b.low<=stop) or (side==-1 and b.high>=stop):
            reason='stop';raw=min(b.open,b.close,stop) if side==1 else max(b.open,b.close,stop)
        elif (side==1 and b.high>=target) or (side==-1 and b.low<=target):
            reason='target';raw=min(b.close,target) if side==1 else max(b.close,target)
        else:continue
        end=b.ts;break
    fill=raw*(1-D(side)*slip)
    funding=abs(D(ctx['funding']))*((end+L.BAR)//28800-(entry_bar+L.BAR)//28800)
    net=((fill/entry-1)*side-fee*(1+fill/entry)-funding)*10000
    return {'net_bps':float(net),'exit':reason}

def review_exit(c,row,now):
    o=json.loads(row['body']);start=o['closed']+L.BAR;end=o['closed']+FOLLOW*L.BAR
    # Only complete bars strictly AFTER the exit bar; never infer intrabar order.
    if now<end+L.BAR+L.REVIEW_DELAY:return None
    base={'symbol':o['symbol'],'side':o['side'],'closed':o['closed'],'opened':o['opened'],'exit_reason':o['reason'],'net_inr':o['net_inr'],'pre_exit_mfe_bps':o.get('mfe_bps'),'pre_exit_mae_bps':o.get('mae_bps'),'research_loss_bypass':o.get('research_loss_bypass',False),'window_end':end}
    if 'degraded' in o['reason'].lower():return {**base,'eligible':False,'reason':'degraded_exit'}
    if L.revised(c,o['symbol'],o['opened']+L.BAR,end,now):return {**base,'eligible':False,'reason':'revision'}
    bs,why=path(c,o['symbol'],start,end,now)
    if not bs:
        if why=='missing_path' and now<end+L.BAR+MAX_WAIT:return None
        return {**base,'eligible':False,'reason':why}
    try:
        entry=D(o['entry']);side=o['side'];tp=D(o['target']);stop=D(o['stop_at_exit'])
        exc=[(v/entry-1)*side*10000 for b in bs for v in (b.high,b.low)]
        touched=next((b.ts for b in bs if (b.high>=tp if side==1 else b.low<=tp)),None)
        adverse=any((b.low<stop if side==1 else b.high>stop) for b in bs)
        stopped='protective stop' in o['reason'].lower()
        tag=('target_later_observed' if touched is not None else 'further_stop_cross_without_target' if adverse else 'no_target_or_further_stop_cross') if stopped else ('target_later_observed' if touched is not None else 'no_later_target')
        result={**base,'eligible':True,'classification':tag,'later_target_bar':touched,'further_stop_cross':adverse,'post_exit_mfe_bps':float(max(exc)),'post_exit_mae_bps':float(min(exc)),'post_exit_close_bps':float((bs[-1].close/entry-1)*side*10000),'counterfactuals':None}
        # Compare only exact captured entry plans, on the SAME complete 65m
        # price path. Fixed-level tests ignore dynamic trails/account/liquidation;
        # not a replay of the actual stop or a policy recommendation.
        ctx=c.execute('SELECT s.body,p.body AS plan FROM learning_candidates s JOIN learning_plans p ON p.candidate_id=s.id WHERE s.id=?',(row['candidate_id'],)).fetchone()
        if not ctx:return result
        x=json.loads(ctx['body']);p=json.loads(ctx['plan']);bar=o['opened']
        if L.revised(c,o['symbol'],x['lookback_start'],bar+13*L.BAR,now):return result
        pb,_=path(c,o['symbol'],bar+L.BAR,bar+13*L.BAR,now)
        if not pb:return result
        e=D(p['entry']);s=D(p['stop']);t=D(p['target']);slip=min(D('.05'),D(x['slip'])+D(x['spread'])/2)
        delayed=pb[0].close*(1+D(side)*slip)
        levels={
            'fixed_30m':(pb[:6],e,s,t,bar),
            'fixed_60m':(pb[:12],e,s,t,bar),
            'tighter_stop_30m':(pb[:6],e,e+(s-e)*D('.75'),t,bar),
            'one_bar_delayed_30m':(pb[1:7],delayed,delayed*s/e,delayed*t/e,bar+L.BAR),
        }
        result['counterfactual_lookback']=x['lookback_start'];result['counterfactual_end']=bar+13*L.BAR
        result['counterfactuals']={k:{**simulate(b,en,sl,ta,side,x,eb),'stress_bps':simulate(b,en,sl,ta,side,x,eb,True)['net_bps']} for k,(b,en,sl,ta,eb) in levels.items()}
        return result
    except (KeyError,ArithmeticError,ValueError,TypeError):return {**base,'eligible':False,'reason':'invalid_plan_or_path'}

def pending_reviews(c,now):
    rows=c.execute("""SELECT a.* FROM learning_actual a LEFT JOIN learning_exit_reviews r ON r.actual_id=a.id
        WHERE r.actual_id IS NULL AND a.available<=? ORDER BY a.available DESC LIMIT 120""",(now-(FOLLOW+1)*L.BAR-L.REVIEW_DELAY,))
    return [(r['id'],now,L.dumps(o)) for r in rows if (o:=review_exit(c,r,now)) is not None]

def observations(c,family,now):
    return L.training_examples(c,family,now)

def train(c,now):
    updates=[];progress={}
    for family in FAMILIES:
        rows=observations(c,family,now);minimum=L.MIN_PROXY if family=='proxy' else L.MIN_ACTUAL
        for objective in ('net','stop'):
            name=family if objective=='net' else 'stop_'+family
            key='adaptive_'+name
            mid=L.get(c,key);old=L.model(c,mid)
            newer=sum(r[2]>=old['created'] for r in rows) if old else len(rows)
            ready=len(rows)>=minimum
            due=not old or (now-old['created']>=MIN_INTERVAL and newer>=MIN_NEW[family])
            progress[name]={'eligible_distinct':len(rows),'minimum':minimum,'new_since_fit':newer,'minimum_new':MIN_NEW[family],'model_id':mid,'trained_at':old['created'] if old else None,'effective_n':old.get('effective_n') if old else None,'state':'gathering' if not ready else 'waiting_for_new_labels' if not due else 'fit_attempted'}
            if not ready or not due:continue
            # Recency weighting retains older regimes while adapting to new ones.
            weights=[max(.2,2**(-max(0,now-r[3])/HALF_LIFE)) for r in rows]
            ess=sum(weights)**2/sum(w*w for w in weights)
            if ess<minimum*.65:
                progress[name]['state']='insufficient_effective_sample';continue
            # Signed binary target permits existing ridge fitter to require both
            # classes. Raw stop score is not a calibrated probability.
            ys=[r[1] if objective=='net' else (1. if r[4] else -1.) for r in rows]
            m=L.fit([(r[0],y) for r,y in zip(rows,ys)],family,now,weights=weights)
            if not m:
                progress[name]['state']='insufficient_outcome_variation';continue
            m.pop('id');m.update(family=key,objective=objective,effective_n=round(ess,1),half_life_seconds=HALF_LIFE,training_cutoff=now)
            if objective=='stop':m['training_stop_rate']=sum(w*r[4] for r,w in zip(rows,weights))/sum(weights)
            m['id']=hashlib.sha256(L.dumps(m).encode()).hexdigest()[:24]
            updates.append(m);progress[name].update(model_id=m['id'],trained_at=now,effective_n=m['effective_n'],new_since_fit=0,state='trained')
    return updates,progress

def paired_review(c,family,now):
    """Compare only contemporaneously scored versions on identical eligible examples."""
    table='learning_labels' if family=='proxy' else 'learning_actual'
    q=f"""SELECT s.*,l.body AS label,l.available,p.score AS adaptive_score,b.score AS reference_score
        FROM learning_candidates s JOIN {table} l ON l.candidate_id=s.id
        JOIN learning_predictions p ON p.candidate_id=s.id AND p.observed=s.observed
        JOIN learning_models pm ON p.model_id=pm.id AND pm.family=? AND pm.created<=s.observed
        JOIN learning_predictions b ON b.candidate_id=s.id AND b.observed=s.observed
        JOIN learning_models bm ON b.model_id=bm.id AND bm.family=? AND bm.created<=s.observed
        WHERE l.available<=? AND s.observed>=? ORDER BY s.observed,s.id LIMIT 10000"""
    rows=[];seen=set()
    for r in c.execute(q,('adaptive_'+family,family,now,now-14*86400)):
        x=json.loads(r['body']);o=json.loads(r['label']);k=(r['symbol'],r['bar']//3600)
        if k in seen or r['observed']>=r['available'] or not o['eligible'] or x['baseline_side']!=r['side'] or L.revised(c,r['symbol'],x['lookback_start'],o.get('closed',r['bar']+L.HORIZON*L.BAR),now):continue
        seen.add(k);rows.append((r['adaptive_score'],r['reference_score'],o['net_bps'],o.get('stress_bps'),r['observed']))
    def stats(i):
        chosen=[r for r in rows if r[i]>0]
        return {'selected':len(chosen),'mean_selected_bps':mean(r[2] for r in chosen) if chosen else None,'mean_per_opportunity_bps':sum(r[2] for r in chosen)/len(rows) if rows else None,'mean_stress_per_opportunity_bps':sum(r[3] for r in chosen)/len(rows) if family=='proxy' and rows else None}
    return {'paired':len(rows),'days':len({r[4]//86400 for r in rows}),'adaptive':stats(0),'daily_reference':stats(1),'note':'Shadow only; abstentions count zero per opportunity. Not portfolio P&L or approval evidence.'}

def stop_score_review(c,family,now):
    """Prospective squared-error diagnostic against each model's training prevalence."""
    table='learning_labels' if family=='proxy' else 'learning_actual'
    q=f"""SELECT s.*,l.body AS label,l.available,p.score,m.body AS model_body
        FROM learning_candidates s JOIN {table} l ON l.candidate_id=s.id
        JOIN learning_predictions p ON p.candidate_id=s.id AND p.observed=s.observed
        JOIN learning_models m ON p.model_id=m.id AND m.family=? AND m.created<=s.observed
        WHERE l.available<=? AND s.observed>=? ORDER BY s.observed,s.id LIMIT 10000"""
    scores=[];refs=[];seen=set()
    for r in c.execute(q,('adaptive_stop_'+family,now,now-14*86400)):
        x=json.loads(r['body']);o=json.loads(r['label']);m=json.loads(r['model_body']);k=(r['symbol'],r['bar']//3600)
        if k in seen or r['observed']>=r['available'] or not o['eligible'] or x['baseline_side']!=r['side'] or L.revised(c,r['symbol'],x['lookback_start'],o.get('closed',r['bar']+L.HORIZON*L.BAR),now):continue
        seen.add(k);y=float(o.get('exit')=='stop' if family=='proxy' else 'protective stop' in o.get('reason','').lower())
        # Normalized clipped signed score, for error diagnostics ONLY.
        score=max(0.,min(1.,(r['score']+1)/2))
        scores.append((score-y)**2);refs.append((m['training_stop_rate']-y)**2)
    return {'evaluated':len(scores),'squared_error':mean(scores) if scores else None,'prevalence_error':mean(refs) if refs else None,'note':'Uncalibrated stop score; not a probability or entry rule.'}

def report(c,now):
    raw=list(c.execute('SELECT body FROM learning_exit_reviews ORDER BY available DESC LIMIT 1000'));eligible=[];excluded=Counter();tags=Counter();alternatives={}
    for r in raw:
        o=json.loads(r[0])
        if not o['eligible']:excluded[o['reason']]+=1;continue
        if L.revised(c,o['symbol'],o['opened']+L.BAR,o['window_end'],now):excluded['late_revision']+=1;continue
        eligible.append(o)
        if 'protective stop' in o['exit_reason'].lower():tags[o['classification']]+=1
        if o['counterfactuals'] and not L.revised(c,o['symbol'],o['counterfactual_lookback'],o['counterfactual_end'],now):
            # Late lookback revisions also invalidate the counterfactual sample.
            # The price path itself is still a valid descriptive exit audit.
            for k,v in o['counterfactuals'].items():alternatives.setdefault(k,[]).append(v)
    return {'reviewed_recent':len(raw),'eligible_recent':len(eligible),'excluded':dict(excluded),'stop_followups':dict(tags),'pending':c.execute('SELECT COUNT(*) FROM learning_actual a LEFT JOIN learning_exit_reviews r ON a.id=r.actual_id WHERE r.actual_id IS NULL').fetchone()[0],'alternatives':{k:{'n':len(v),'mean_net_bps':mean(x['net_bps'] for x in v),'mean_stress_bps':mean(x['stress_bps'] for x in v)} for k,v in alternatives.items()},'recent':[{k:o[k] for k in ('symbol','exit_reason','net_inr','classification','post_exit_mfe_bps','post_exit_mae_bps')} for o in eligible[:5]],'note':'Target later observed does not prove the stop was wrong; fixed-level alternatives are matched hypothetical research, not account fills; stress increases modeled exit slippage with the same entry anchor.'}
