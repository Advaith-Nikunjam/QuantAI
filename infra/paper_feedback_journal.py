"""Read-only feedback materialization from a consistent COPY of a paper DB.
Actual closed paper trades and hypothetical rejected/other signal opportunities
are separate data types. No entries, no model promotion or risk modifications.
Run on the existing protected backup or an off-VM copy, not the worker DB.
"""
from __future__ import annotations
import argparse,json,os,sqlite3,time
from collections import Counter
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
from quantai.config import Config
from quantai.market import Candle,dec
from quantai.strategies import features
from quantai.store import Store
from infra.coindcx_candidate_study import outcome,atr_fraction,BAR,HORIZON

VERSION='coindcx-feedback-journal-v1'

def path_observations(c,symbol,first,last,asof):
    rows=list(c.execute("SELECT bar_ts,body,first_received FROM archive WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? ORDER BY bar_ts",(symbol,first,last)))
    required=list(range(first,last+BAR,BAR))
    if [r['bar_ts'] for r in rows]!=required:return None,'missing_candles'
    if any(not r['bar_ts']+BAR<=r['first_received']<=asof for r in rows):return None,'not_observed_as_of_cutoff'
    if c.execute("SELECT 1 FROM ingestion_conflicts WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? AND received<=? LIMIT 1",(symbol,first,last,asof)).fetchone():return None,'revision_known_as_of_cutoff'
    try:
        data=[]
        for r in rows:
            b=json.loads(r['body']);data.append(Candle(r['bar_ts'],*(dec(b[k]) for k in ('open','high','low','close','volume'))))
        return data,None
    except (ValueError,KeyError,TypeError,ArithmeticError):return None,'invalid_ohlcv'

def entry_context(c,symbol,bar,observed):
    if observed is None or not bar+BAR<=observed<=bar+BAR+120:return None,'missing_or_invalid_entry_observation'
    bars,error=path_observations(c,symbol,bar-32*BAR,bar,observed)
    if error:return None,error
    f=features(bars[:-1]);
    if f is None:return None,'invalid_features'
    votes=[dict(v) for v in c.execute('SELECT strategy,version,side,score,reason,observed FROM strategy_signals WHERE symbol=? AND bar=? AND observed<=? ORDER BY strategy',(symbol,bar,observed))]
    if not votes:return None,'missing_logged_signals'
    # Only features known at decision time, including the observed fill-reference bar.
    context={'point_in_time':f,'entry_reference_close':str(bars[-1].close),'entry_bar_return':str(bars[-1].close/bars[-2].close-D(1)),'signal_votes':votes,'observed_at':observed}
    return (context,bars),None

def classify(reason):
    r=reason.lower()
    if 'liquidation' in r:return 'liquidation_proxy'
    if 'protective stop' in r:return 'stop'
    if 'target observed' in r:return 'target'
    if 'time exit' in r or 'holding time' in r or 'horizon reached' in r:return 'time'
    return 'other'

def actual_trade(c,t,run,cutoff):
    symbol=t['symbol'];entry=t['opened'];closed=t['closed']
    d=c.execute('SELECT state,ts,reason,score FROM decisions WHERE event_key=?',(f'entry:{symbol}:{entry}',)).fetchone()
    x=c.execute('SELECT state,ts,reason FROM decisions WHERE event_key=?',(f'exit:{symbol}:{closed}',)).fetchone()
    context,error=entry_context(c,symbol,entry,d['ts'] if d and d['state']=='paper_open' else None)
    available=x['ts'] if x and x['state']=='exit' and closed+BAR<=x['ts']<=cutoff else None
    flags=[error] if error else []
    if available is None:flags.append('missing_mature_exit_observation')
    if 'degraded' in t['reason'].lower():flags.append('degraded_execution_observation')
    # Actual INR net comes directly from the paper ledger trade, not a replay.
    notional=D(t['margin'])*D(t['leverage']) if t['margin'] is not None and t['leverage'] else None
    if notional is None or notional<=0:flags.append('unknown_entry_notional');notional=None
    path,path_error=path_observations(c,symbol,entry+BAR,closed,available) if available and closed>entry else (None,'invalid_path')
    if path_error:flags.append('excursion_'+path_error)
    if c.execute("SELECT 1 FROM ingestion_conflicts WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? AND received<=? LIMIT 1",(symbol,entry-32*BAR,closed,cutoff)).fetchone():flags.append('revision_known_at_export')
    if path:
        side=D(t['side']);px=D(t['entry']);exc=[(v/px-D(1))*side for b in path for v in (b.high,b.low)]
        excursions={'mfe_bps':str(max(D(0),*exc)*10000),'mae_bps':str(min(D(0),*exc)*10000),'source':'first_seen_completed_ohlcv_not_exact_fills'}
    else:excursions=None
    return {'schema':VERSION,'kind':'actual_paper_trade','run_id':run,'event_id':f"{run}:actual:{t['id']}",'symbol':symbol,'decision_bar':entry,'decision_ts':d['ts'] if d else None,'label_available_at':available,'quality_checked_at':cutoff,'eligible_after':cutoff,'features':context[0] if context else None,'decision_reason':d['reason'] if d else None,'side':t['side'],'entry_fill':t['entry'],'exit_fill':t['exit'],'margin_inr':t['margin'],'leverage':t['leverage'],'hold_policy':t['hold_policy'],'exit_reason':t['reason'],'exit_class':classify(t['reason']),'net_inr':t['net'],'net_bps':str(D(t['net'])/notional*10000) if notional else None,'fees_inr':t['fees'],'held_seconds':closed-entry,'excursions':excursions,'quality_flags':flags,'eligible_for_research_training':not flags}

def shadow_labels(c,d,run,cutoff,cfg):
    symbol=d['symbol'];bar=d['bar'];ctx,error=entry_context(c,symbol,bar,d['ts'])
    if error:return [],error
    context,bars=ctx;direction=sorted({v['side'] for v in context['signal_votes'] if v['side'] in (-1,1)})
    if not direction:return [],'no_directional_signal'
    if cfg.funding_rate is None:return [],'missing_cost_assumption'
    instrument=c.execute('SELECT definition FROM instruments WHERE symbol=?',(symbol,)).fetchone()
    if not instrument:return [],'missing_fee_metadata'
    try:fee=dec(json.loads(instrument[0])['taker_fee'])
    except (ValueError,KeyError,TypeError,ArithmeticError):return [],'invalid_fee_metadata'
    if not D(0)<=fee<D('.02'):return [],'invalid_fee_metadata'
    required_end=bar+(HORIZON+1)*BAR
    if cutoff<required_end:return [],'unmatured_horizon'
    post,err=path_observations(c,symbol,bar+BAR,bar+HORIZON*BAR,cutoff)
    if err:return [],'outcome_'+err
    # Label only becomes observable after ALL future candles required for the
    # predefined horizon are received. Use latest actual receipt, not candle time.
    available=c.execute("SELECT MAX(first_received) FROM archive WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ?",(symbol,bar+BAR,bar+HORIZON*BAR)).fetchone()[0]
    if available is None or available<required_end:return [],'invalid_outcome_availability'
    raw=[{k:getattr(b,k) for k in ('open','high','low','close','volume')} for b in bars];future=[{k:getattr(b,k) for k in ('open','high','low','close','volume')} for b in post]
    atr=atr_fraction(raw[:-1]);out=[]
    # Distinct label family: current fee metadata and configured modeled costs;
    # never merge these with actual paper P&L labels as if they were fills.
    for side in direction:
        base,why=outcome(raw[-1],future,side,fee,cfg.slippage,cfg.funding_rate,atr,'fixed',bar)
        stress,_=outcome(raw[-1],future,side,fee,min(D('.05'),cfg.slippage*2),cfg.funding_rate,atr,'fixed',bar)
        out.append({'schema':VERSION,'kind':'hypothetical_signal_outcome','run_id':run,'event_id':f'{run}:shadow:{symbol}:{bar}:{side}','symbol':symbol,'decision_bar':bar,'decision_ts':d['ts'],'label_available_at':available,'quality_checked_at':cutoff,'eligible_after':cutoff,'features':context,'original_decision':d['state'],'original_reason':d['reason'],'side':side,'exit_class':why,'modeled_net_bps':str(base),'modeled_stress_bps':str(stress),'fee_assumption_current_metadata':str(fee),'slip_assumption':str(cfg.slippage),'funding_assumption':str(cfg.funding_rate),'training_label_family':'fixed_30m_proxy_not_actual_execution','eligible_for_research_training':True})
    return out,None

def build_journal(cfg,cutoff,max_candidates=3000):
    if cfg.source!='coindcx' or not 1<=max_candidates<=10000:raise ValueError('Public paper account and bounded candidate count required')
    c=sqlite3.connect(cfg.db.resolve().as_uri()+'?mode=ro',uri=True);c.row_factory=sqlite3.Row
    try:
        c.execute('PRAGMA query_only=ON');c.execute('BEGIN')
        if Store.get(c,'source')!='coindcx':raise ValueError('Source must be public paper CoinDCX')
        initial=c.execute("SELECT ts FROM ledger WHERE event_key='initial'").fetchone()
        if not initial:raise ValueError('Missing original paper deposit')
        run=Store.get(c,'paper_run_id',f'coindcx-original-{initial[0]}');actual=[];shadow=[];reject=Counter()
        for t in c.execute('SELECT * FROM trades WHERE closed+300<=? ORDER BY closed,id',(cutoff,)):
            actual.append(actual_trade(c,t,run,cutoff))
        queries=c.execute("""SELECT d.* FROM decisions d WHERE d.event_key LIKE 'entry:%' AND d.ts BETWEEN d.bar+300 AND d.bar+420
             AND d.bar BETWEEN ? AND ? AND EXISTS(SELECT 1 FROM strategy_signals s WHERE s.symbol=d.symbol AND s.bar=d.bar AND s.side IN (1,-1) AND s.observed<=d.ts)
             ORDER BY d.bar,d.symbol LIMIT ?""",(cutoff-7*86400,cutoff-(HORIZON+1)*BAR,max_candidates))
        for d in queries:
            records,error=shadow_labels(c,d,run,cutoff,cfg)
            if error:reject[error]+=1
            shadow.extend(records)
        return {'version':VERSION,'source':'coindcx_public_paper','run_id':run,'cutoff':cutoff,'actual_paper_trades':actual,'hypothetical_signal_outcomes':shadow,'excluded_counterfactuals':dict(reject),'max_candidate_bars':max_candidates,'limitations':['Offline backup only. First-seen archive reconstruction excludes missing/revised-as-of observations.','Counterfactuals are fixed exit and current fee/funding/slippage proxies; they are not fills or independent trades.','Only train after eligible_after (export-time quality review) and label_available_at; never mix proxy and realized labels or auto-promote.']}
    finally:c.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--db',required=True,type=Path,help='Consistent backup/copy of paper DB (not active DB)');p.add_argument('--out',required=True,type=Path);p.add_argument('--max-candidates',type=int,default=3000);a=p.parse_args();cfg=Config();
    if cfg.db.resolve()==a.db.resolve():p.error('Use an independent backup, not the configured active database')
    journal=build_journal(replace(cfg,db=a.db),int(time.time()),a.max_candidates)
    fd=os.open(a.out,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(journal,f,indent=2,allow_nan=False);f.write('\n')
    print('Actual closed trades:',len(journal['actual_paper_trades']),'clean:',sum(x['eligible_for_research_training'] for x in journal['actual_paper_trades']));print('Hypothetical matured labels:',len(journal['hypothetical_signal_outcomes']),'excluded:',journal['excluded_counterfactuals']);print('Read-only feedback; no model promotion.')
