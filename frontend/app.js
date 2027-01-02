const $=id=>document.getElementById(id);
const escape=x=>String(x??'').replace(/[&<>"']/g,s=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[s]));
const money=x=>x==null?'—':'₹'+Number(x).toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
const pair=x=>String(x).replace(/^B-/,'').replace('_','/');
const price=x=>{if(x==null||x===''||!Number.isFinite(Number(x)))return '—';const n=Number(x),digits=n!==0&&Math.abs(n)<1?Math.min(14,Math.max(6,Math.ceil(-Math.log10(Math.abs(n)))+4)):2;return '$'+n.toLocaleString('en-US',{minimumFractionDigits:digits>2?4:2,maximumFractionDigits:digits})};
const time=x=>x?new Date(Number(x)*1000).toLocaleString():'—';
let mlResearch=null,mlResearchError=null,mlSelected="",mlBusy=false,mlRequestVersion=0;
let labs=null,intel=null,validation=null,extraBusy=false,researchBusy=false,annotation=null;let refreshBusy=false,lastChartKey='',chartSymbol='',chartFrame='',state=null,bars=[],currPage='overview',frame='5m',tab='open',levels=true,volume=true,token=sessionStorage.getItem('quantai_token')||'';
const defaultSymbols=['B-BTC_USDT','B-ETH_USDT','B-SOL_USDT','B-XRP_USDT','B-BNB_USDT'];
const marketSymbols=new Set(defaultSymbols);
let marketSymbol=defaultSymbols[0],activeSymbol='',stateFetchedAt=0;
const headers=()=>token?{Authorization:'Bearer '+token}:{};
function apiErrorDetail(detail){
 if(typeof detail==='string')return detail;
 if(Array.isArray(detail))return detail.map(e=>typeof e?.msg==='string'?(Array.isArray(e.loc)?e.loc.join('.')+': ':'')+e.msg:'Invalid request').join('; ');
 return typeof detail?.message==='string'?detail.message:'';
}
async function api(url,options={}){let r=await fetch(url,{...options,headers:{...headers(),...(options.headers||{})},cache:'no-store'});if(!r.ok){let err;try{err=apiErrorDetail((await r.json()).detail)}catch{}throw new Error('HTTP '+r.status+(err?': '+err:''))};return r.json()}
function postJSON(url,body){return api(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})}
function setPaperResearchLossMode(bypass){return postJSON('/api/paper-research/loss-mode',{bypass})}
const pages={overview:'Portfolio overview',terminal:'Trading terminal',opportunities:'Opportunity scanner',positions:'Active trades',history:'Trade history',strategies:'Strategy research',mlresearch:'ML Research',sources:'Market intelligence',validation:'Prospective validation',risk:'Guardian',settings:'Settings'};
function toast(t){$('toast').textContent=t;$('toast').classList.add('show');setTimeout(()=>$('toast').classList.remove('show'),2700)}
function setPnL(id,v){$(id).textContent=money(v);$(id).classList.toggle('green',Number(v)>0);$(id).classList.toggle('red',Number(v)<0)}
function table(rows,columns){if(!rows.length)return '<p class="empty">No records available yet.</p>';return '<table><thead><tr>'+columns.map(c=>'<th>'+escape(c[0])+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+columns.map(c=>'<td>'+escape(c[1](r))+'</td>').join('')+'</tr>').join('')+'</tbody></table>'}
const openCols=[['Pair',r=>pair(r.symbol)],['Side',r=>r.side>0?'LONG':'SHORT'],['Leverage',r=>(r.leverage||1)+'x (paper)'],['Entry',r=>price(r.entry)],['Mark',r=>price(r.mark)],['Stop',r=>price(r.stop)],['Target',r=>price(r.target)],['Mark source',r=>r.mark_source||'Completed candle'],['Observed at',r=>time(r.mark_time||r.last_mark_bar)],['Notional at entry',r=>money(Number(r.qty)*Number(r.entry)*Number(r.fx))],['Margin',r=>money(r.margin)],['P&L',r=>money(r.pnl)]];
function qualityLabel(a){return a&&Number.isFinite(Number(a.quality))?Number(a.quality).toFixed(1)+'/100':'—'}
const scoreFactors={setup:'Setup strength',agreement:'Strategy agreement',trend_momentum:'Trend & momentum',volume:'Volume confirmation',liquidity:'Liquidity and book',cost_reward:'Reward/risk after costs',volatility:'Volatility'};
function allocationEvidence(a){
 if(!a)return '';
 const rows=[['Cohort rank',a.rank+'/'+a.pool_size],['Margin target',money(a.margin_target_inr)],['Modeled risk target',money(a.risk_target_inr)],['Volatility leverage cap',a.volatility_leverage_cap==null?'—':a.volatility_leverage_cap+'x'],['Actual margin',money(a.actual_margin_inr)],['Net reward/risk',Number(a.net_reward_risk).toFixed(2)+':1']];
 const factors=Object.entries(a.components||{}).map(([key,val])=>{const max=a.weights?.[key]||0,pct=max?Math.max(0,Math.min(100,Number(val)/max*100)):0;return '<div class="quality-factor"><span>'+escape(scoreFactors[key]||key)+'</span><b>'+escape(Number(val).toFixed(1)+' / '+max)+'</b><div class="quality-track"><span style="width:'+pct+'%"></span></div></div>'}).join('');
 return '<div class="position-evidence allocation-evidence"><div class="quality-heading"><div><b>Opportunity quality</b><small>Experimental score, not win probability</small></div><strong>'+escape(qualityLabel(a))+'</strong></div><div class="position-detail-grid">'+rows.map(([k,v])=>'<div><span>'+escape(k)+'</span><b>'+escape(v)+'</b></div>').join('')+'</div><div class="quality-factors">'+factors+'</div><p>'+escape(a.correlation_reduced?'Allocation reduced for strongly aligned exposure.':a.signed_exposure_correlation!=null?'Observed signed exposure correlation '+Number(a.signed_exposure_correlation).toFixed(2)+'.':'No verified correlation adjustment.')+'</p><p>'+escape(a.reason||'')+'</p></div>';
}
function rankedCards(rows){
 if(!rows.length)return '<p class="empty">No scored opportunities yet.</p>';
 return '<div class="rank-grid">'+[...rows].sort((a,b)=>b.observed-a.observed||a.rank-b.rank).slice(0,24).map(r=>'<article class="closed-trade-card"><div class="closed-trade-heading"><div><b>#'+escape(r.rank)+' / '+escape(r.pool_size)+' · '+escape(pair(r.symbol))+'</b><small>'+escape(time(r.observed))+'</small></div><b class="'+(Number(r.quality)>=80?'green':'')+'">'+escape(qualityLabel(r))+'</b></div><div class="closed-reason"><span>'+escape(r.status)+'</span><b>'+escape(r.reason||'Recorded score')+'</b></div><div class="position-detail-grid">'+[['Margin target',money(r.margin_target_inr)],['Risk target',money(r.risk_target_inr)],['Reserved',money(r.actual_margin_inr)],['Leverage',r.leverage==null?'—':r.leverage+'x']].map(([k,v])=>'<div><span>'+escape(k)+'</span><b>'+escape(v)+'</b></div>').join('')+'</div></article>').join('')+'</div>';
}
function durationLabel(seconds){if(!Number.isFinite(seconds)||seconds<0)return '—';const m=Math.floor(seconds/60),h=Math.floor(m/60);return h?h+'h '+(m%60)+'m':m+'m'}
function holdPolicyLabel(policy){return policy==='adaptive-horizon-v1'?'Adaptive 30–90m':'Fixed 30m'}
const tradeCols=[['Pair',r=>pair(r.symbol)],['Side',r=>r.side>0?'LONG':'SHORT'],['Held',r=>durationLabel(Number(r.closed)-Number(r.opened))],['Leverage',r=>(r.leverage||1)+'x (paper)'],['Entry',r=>price(r.entry)],['Exit',r=>price(r.exit)],['Fees',r=>money(r.fees)],['Net P&L',r=>money(r.net)],['Reason',r=>r.reason]];
function historyCards(rows){
 if(!rows.length)return '<p class="empty">No closed paper positions yet.</p>';
 return '<div class="closed-trade-grid">'+rows.map(r=>{
 const fields=[['Entry',price(r.entry)],['Exit',price(r.exit)],['Margin',money(r.margin)],['Fees',money(r.fees)],['Policy',holdPolicyLabel(r.hold_policy)],['Quality score',qualityLabel(r.allocation)],['Closed',time(Number(r.closed)+300)]];
 return '<article class="closed-trade-card"><div class="closed-trade-heading"><div><b>'+escape(pair(r.symbol))+'</b><small><span class="'+(r.side>0?'green':'red')+'">'+(r.side>0?'LONG':'SHORT')+'</span> · '+escape(r.leverage||1)+'x · '+escape(durationLabel(Number(r.closed)-Number(r.opened)))+'</small></div><div class="closed-trade-result"><b class="'+pnlClass(r.net)+'">'+escape(pnlLabel(r.net))+'</b><small>Net P&L</small></div></div><div class="closed-reason"><span>Exit reason</span><b>'+escape(r.reason)+'</b></div><div class="position-detail-grid">'+fields.map(([k,v])=>'<div><span>'+escape(k)+'</span><b>'+escape(v)+'</b></div>').join('')+'</div></article>'
 }).join('')+'</div>';
}
function renderTables(){if(!state)return;$('orderTable').innerHTML=table(tab==='open'?state.positions:state.trades,tab==='open'?openCols:tradeCols)}
function feedHTML(){return state?.decisions?.length?state.decisions.slice(0,5).map(d=>'<div class="feeditem"><div class="feedtext"><b>'+escape(pair(d.symbol))+' · '+escape(d.state)+'</b><p>'+escape(d.reason)+'</p></div><span class="feedtime">'+escape(time(d.ts))+'</span></div>').join(''):'<p class="empty">No decisions recorded. Waiting for usable market data.</p>'}
function setMarketTime(id,ts){
 const el=$(id);if(!ts){el.textContent='—';el.removeAttribute('datetime');el.removeAttribute('title');return}
 const d=new Date(Number(ts)*1000),today=new Date();const recent=d.toDateString()===today.toDateString();
 el.textContent=d.toLocaleString(undefined,recent?{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}:{day:'numeric',month:'short',year:d.getFullYear()===today.getFullYear()?undefined:'numeric',hour:'2-digit',minute:'2-digit',hour12:false});
 el.dateTime=d.toISOString();el.title=d.toLocaleString()+' (local time)';
}
function showPrice(){
 const sym=$('symbol').value,q=state?.quotes?.find(q=>q.symbol===sym&&Date.now()/1000-Number(q.ts)<=30),last=chartSymbol===sym&&chartFrame===frame?bars.at(-1):null,end=last?Number(last.ts)+(frame==='5m'?300:frame==='15m'?900:3600):null;
 const asset=pair(sym).split('/')[0];$('coinIcon').textContent=asset==='BTC'?'₿':asset.slice(0,2);$('coinIcon').classList.toggle('bitcoin',asset==='BTC');
 $('marketPrice').textContent=price(q?q.mark:last?.close);$('coinName').textContent=state?.source==='replay'?'Offline fixture':'CoinDCX futures';$('priceType').textContent=q?'Public mark price':last?'Completed candle close':'Awaiting data';
 setMarketTime('markTime',q?.ts);setMarketTime('candleTime',end);
}
function workspaceSelection(active,positions,available,previous){
 const symbols=active?[...new Set(positions.map(p=>p.symbol))]:[...new Set(available)];
 return {symbols,selected:symbols.includes(previous)?previous:symbols[0]||''};
}
function syncSymbolPicker(){
 for(const m of [...(state?.market||[]),...(state?.quotes||[]),...(state?.positions||[])])marketSymbols.add(m.symbol);
 const active=currPage==='positions',sel=$('symbol'),{symbols,selected}=workspaceSelection(active,state?.positions||[],marketSymbols,active?activeSymbol:marketSymbol);
 if(active)activeSymbol=selected;else marketSymbol=selected;
 const old=Array.from(sel.options,o=>o.value);
 if(old.length!==symbols.length||old.some((v,i)=>v!==symbols[i])){
   const opts=symbols.map(sym=>{const o=document.createElement('option');o.value=sym;o.textContent=pair(sym);return o});
   sel.replaceChildren(...opts);
 }
 sel.value=selected;sel.disabled=active&&symbols.length<2;sel.setAttribute('aria-label',active?'Select an open paper position':'Select instrument');
 $('tradingGrid').hidden=active&&!symbols.length;if(active&&!symbols.length)document.querySelector('.chart-panel').classList.remove('expanded');
 return selected;
}
function selectChartSymbol(sym){
 if(currPage==='positions'){
   if(!state?.positions?.some(p=>p.symbol===sym))return;
   activeSymbol=sym;
 }else {marketSymbols.add(sym);marketSymbol=sym}
 syncSymbolPicker();if(currPage==='positions')renderActiveTrades();showPrice();loadChart();
}
function selectedOpenPosition(){return state?.positions?.find(p=>p.symbol===activeSymbol)}
function pnlClass(n){return Number(n)>0?'green':Number(n)<0?'red':''}
function pnlLabel(n){return (Number(n)>0?'+':'')+money(n)}
function renderActiveTrades(){
 if(currPage!=='positions')return;
 const positions=state?.positions||[],pos=selectedOpenPosition();
 $('activeCount').textContent=positions.length+(state?.paper_limits?.max_positions?'/'+state.paper_limits.max_positions:'')+' OPEN';
 $('activeSnapshotStatus').textContent=stateFetchedAt?'Portfolio updated '+time(stateFetchedAt)+(state?.paper_policy_v2?' · '+money(state.paper_limits?.remaining_margin_budget)+' remaining allocation':''):'Waiting for portfolio data';
 $('activePositionList').innerHTML=positions.length?positions.map(p=>'<button type="button" class="active-position-card '+(p.symbol===activeSymbol?'selected':'')+'" data-position-symbol="'+escape(p.symbol)+'" aria-pressed="'+(p.symbol===activeSymbol)+'"><span class="position-pair"><b>'+escape(pair(p.symbol))+'</b><span><span class="direction '+(Number(p.side)>0?'green':'red')+'">'+(Number(p.side)>0?'LONG':'SHORT')+'</span> · '+escape(p.leverage||1)+'x paper</span><span>Margin '+escape(money(p.margin))+(p.allocation?' · Quality '+escape(qualityLabel(p.allocation)):'')+'</span></span><span class="position-pnl"><b class="'+pnlClass(p.pnl)+'">'+escape(pnlLabel(p.pnl))+'</b><small>Unrealized P&L</small></span></button>').join(''):'<p class="empty">'+(state?'No open paper positions. New positions will appear here automatically.':'Waiting for portfolio data.')+'</p>';
 $('activePositionList').querySelectorAll('[data-position-symbol]').forEach(b=>b.onclick=()=>selectChartSymbol(b.dataset.positionSymbol));
 $('positionLevels').hidden=!pos;$('positionProjection').hidden=!pos;$('setupPanel').hidden=!pos;$('selectedPositionDetails').hidden=!pos;
 if(pos){
   $('levelEntry').textContent=price(pos.entry);$('levelStop').textContent=price(pos.stop);$('levelTarget').textContent=price(pos.target);
   $('tradeMargin').textContent=money(pos.margin);$('tradeLeverage').textContent=(pos.leverage||1)+'x';
   const outcome=pos.outcome_projection;
   for(const [id,key] of [['tradeTP','tp_net_inr'],['tradeSL','sl_net_inr']]){
     const value=outcome?.[key];$(id).textContent=value==null?'—':pnlLabel(value);$(id).className=value==null?'':pnlClass(value);
   }
   $('projectionNote').textContent=outcome?'At the displayed levels, including modeled slippage, both fees and funding accrued so far. Actual paper exits may differ.':'Modeled outcome data unavailable.';
   const setup=pos.entry_setup;
   $('setupTitle').textContent=setup?.status==='verified'?setup.label:'Entry setup';
   $('setupExplanation').textContent=setup?.status==='verified'?setup.explanation:(setup?.reason||'Recorded entry setup unavailable.');
   $('setupLegend').textContent=setup?.status==='verified'?[setup.range?'Range boundaries':null,...(setup.series||[]).map(s=>s.label),setup.momentum?'6-bar momentum':null,'Signal candle (circle)','Entry fill (square)'].filter(Boolean).join(' · '):'';
   $('setupStatus').textContent=setup?.status==='verified'?'Archived signal · '+time(setup.signal_ts+300):'No unverified pattern drawn.';
   const fields=[['Side & leverage',(pos.side>0?'LONG':'SHORT')+' · '+(pos.leverage||1)+'x paper'],['Mark',price(pos.mark)],['Quantity',String(pos.qty)],['Entry notional',money(Number(pos.qty)*Number(pos.entry)*Number(pos.fx))],['Margin reserved',money(pos.margin)],['Modeled entry fee',money(pos.entry_fee)],['Entry',price(pos.entry)],['Stop loss',price(pos.stop)],['Target',price(pos.target)],['Unrealized P&L',pnlLabel(pos.pnl),pnlClass(pos.pnl)],['Held',durationLabel(Math.max(0,stateFetchedAt-Number(pos.opened)-300))],['Holding policy',holdPolicyLabel(pos.hold_policy)],['Entry candle',time(pos.opened)],['Mark observed',time(pos.mark_time||pos.last_mark_bar)]];
   const entry=(state.orders||[]).find(o=>o.symbol===pos.symbol&&o.state==='paper_open'&&Number(o.bar)===Number(pos.opened));
   const source=pos.mark_source||'completed candle';
   $('selectedPositionDetails').innerHTML='<h2>'+escape(pair(pos.symbol))+' position details</h2><p class="position-mark-note">Mark source: '+escape(source)+'</p><div class="position-detail-grid">'+fields.map(([k,v,c])=>'<div><span>'+escape(k)+'</span><b class="'+(c||'')+'">'+escape(v)+'</b></div>').join('')+'</div>'+allocationEvidence(pos.allocation)+(entry||setup?.decision_reason?'<div class="position-evidence"><b>Entry decision</b><p>'+escape(entry?.reason||setup.decision_reason)+'</p>'+(entry?'<small>Recorded '+escape(time(entry.ts))+'</small>':'')+'</div>':'');
 }
 $('activeOrderTable').innerHTML=table(state?.orders||[],[['Pair',d=>pair(d.symbol)],['State',d=>d.state],['Reason',d=>d.reason],['Time',d=>time(d.ts)]]);
}
function guardianNotice(s){
 const g=s.guardian_status;
 if(!g)return '';
 if(g.drawdown_blocked)return 'NEW PAPER ENTRIES BLOCKED · Guardian drawdown '+(Number(g.drawdown)*100).toFixed(2)+'% / '+(Number(g.drawdown_limit)*100).toFixed(2)+'%. Existing exits remain monitored. A separate paused paper experiment is required to restart testing.';
 if(!s.entry_enabled)return 'NEW PAPER ENTRIES DISABLED by server configuration.';
 if(s.paused==='true')return 'NEW PAPER ENTRIES PAUSED · existing exits remain monitored.';
 if(g.utc_day_loss_blocked??g.utc_day_loss_limit_reached)return 'UTC-day loss limit reached ('+money(g.utc_day_ledger)+'). Candidate-day risk gate applies.';
 if(g.entry_window_seconds!=null&&g.seconds_since_candle_boundary>g.entry_window_seconds)return 'Outside the '+g.entry_window_seconds+'s new-entry window for the current completed candle. Waiting for the next candle.';
 return '';
}
function overviewEngineHTML(s){
 const positions=s.positions||[];
 if(!positions.length)return '<p class="empty">No open paper positions. '+(s.guardian_status?.drawdown_blocked?'Guardian drawdown protection is active.':'Waiting for eligible opportunities.')+'</p>';
 return positions.map(p=>'<button type="button" class="overview-position" data-open-position="'+escape(p.symbol)+'"><div><b>'+escape(pair(p.symbol))+'</b><small><span class="'+(p.side>0?'green':'red')+'">'+(p.side>0?'LONG':'SHORT')+'</span> · '+escape(p.leverage||1)+'x · '+escape(money(p.margin))+' margin</small></div><div><b class="'+pnlClass(p.pnl)+'">'+escape(pnlLabel(p.pnl))+'</b><small>View chart &amp; levels ›</small></div></button>').join('');
}
function learningSummary(s){const l=s.learning;if(!l?.enabled)return 'Current policy: '+s.strategy+' · Experimental only; learning not enabled.';const active=l.gate&&l.approved&&l.qualified&&!l.error&&l.last_cycle&&Date.now()/1000-l.last_cycle<300;return 'Current policy: '+s.strategy+' · '+(active?'Reviewed paper ML veto':l.gate?'ML veto blocking unverified entries':l.error?'Learning unavailable · '+l.error:l.last_cycle?'Shadow learning · no ML order authority':'Learning starting')+' · '+l.candidates+' signals recorded · '+l.mature_outcomes+' proxy outcomes reviewed · '+l.actual_outcomes+' actual exits recorded'+(l.latest_proxy?' · Daily model trained':' · Gathering evidence')+(l.adaptive?.proxy?' · Adaptive labels '+l.adaptive.proxy.eligible_distinct+'/'+l.adaptive.proxy.minimum+' proxy, '+(l.adaptive.actual?.eligible_distinct??0)+'/'+(l.adaptive.actual?.minimum??60)+' actual'+(l.adaptive.proxy.model_id||l.adaptive.actual?.model_id?' · Adaptive model trained (shadow)':''):'')+(l.exit_reviews!=null?' · '+l.exit_reviews+' post-exit reviews':'');}
function renderOverviewEngine(s){
 $('enginePolicyStatus').textContent=learningSummary(s)+(s.paper_run_started?' · Run started '+time(s.paper_run_started):'');
 $('overviewOpenPositions').innerHTML=overviewEngineHTML(s);
 $('overviewOpenPositions').querySelectorAll('[data-open-position]').forEach(b=>b.onclick=()=>{if(!state?.positions?.some(p=>p.symbol===b.dataset.openPosition))return;activeSymbol=b.dataset.openPosition;navigate('positions')});
}
function render(){
 const s=state;if(!s)return;const now=Date.now()/1000,workerFresh=s.worker&&now-Number(s.worker)<300,marketFresh=s.market.some(m=>now-Number(m.retrieved)<900),connected=workerFresh&&marketFresh&&['connected','partial'].includes(s.feed);
 $('mode').textContent=s.source==='replay'?'OFFLINE REPLAY':'PAPER TRADING';$('connection').textContent=connected?'Market data available':workerFresh?'Feed unavailable':'Worker offline';$('statusDot').className='status-dot '+(connected?'':workerFresh?'pending':'offline');$('sourceLabel').textContent=s.source==='replay'?'Offline deterministic fixture':'CoinDCX public data';$('banner').textContent=s.source==='replay'?'OFFLINE REPLAY · deterministic synthetic data in a separate paper account.':connected?'PAPER TRADING · actual public market candles, simulated fills. Real-money execution unavailable.':'MARKET DATA UNAVAILABLE · no automatic replacement with demo prices. '+(s.last_error||'Waiting for worker.');$('equity').textContent=money(s.equity);$('initial').textContent='Starting capital '+money(s.initial);setPnL('realized',s.realized);setPnL('unrealized',s.unrealized);$('available').textContent=money(s.free);$('margin').textContent='Reserved margin '+money(s.margin);$('activeNavCount').textContent=s.positions.length;$('openCount').textContent=s.positions.length+' open · View trades';$('openCount').classList.toggle('has-positions',s.positions.length>0);$('positionBadge').textContent=s.positions.length+' OPEN';$('engine').disabled=!s.entry_enabled||(s.paused==='true'&&s.guardian_status?.drawdown_blocked);$('engine').textContent=!s.entry_enabled?'Entries disabled':s.paused==='true'?(s.guardian_status?.drawdown_blocked?'Drawdown blocked':'Resume paper entries'):'Pause paper entries';$('engine').classList.toggle('paused',s.paused==='true');
 renderOverviewEngine(s);
 const selected=syncSymbolPicker();
 const drawdown=Number(s.drawdown)*100,util=Number(s.equity)>0?Number(s.margin)/Number(s.equity)*100:0;$('dd').textContent=drawdown.toFixed(2)+'%';$('ddbar').style.width=Math.min(100,drawdown/5*100)+'%';$('util').textContent=util.toFixed(1)+'%';$('utilbar').style.width=Math.min(100,Math.max(0,util))+'%';
 const quotes=s.quotes||[],qsort=[...quotes].sort((a,b)=>Number(b.volume)-Number(a.volume)),watch=s.bulk_scanner?([...qsort.slice(0,30),...quotes.filter(q=>q.symbol===selected||s.positions.some(p=>p.symbol===q.symbol))].filter((q,i,a)=>a.findIndex(x=>x.symbol===q.symbol)===i)):s.market;
 if(s.bulk_scanner&&connected)$('banner').textContent='PAPER TRADING · '+quotes.length+' fresh public mark prices · '+s.scan_count+' candle scans/cycle. '+(quotes.length?'Completed candles control simulated fills.':'Price feed unavailable; new entries blocked.');
 const guardNotice=guardianNotice(s);if(guardNotice)$('banner').textContent=guardNotice+' · '+$('banner').textContent;
 if(s.guardian_status?.research_loss_bypass)$('banner').textContent='EXPLORATORY PAPER RESEARCH · Account drawdown and daily loss stops OFF. All losses still recorded; per-trade safeguards active. '+$('banner').textContent;
 $('scannerPriceLabel').textContent=s.bulk_scanner?'MARK PRICE':'LAST CLOSE';$('scannerInfo').textContent=s.bulk_scanner?quotes.length+' fresh prices · top activity shown':'Available instrument data';
 $('watchlist').innerHTML=watch.length?watch.map(m=>'<button class="watchrow" data-symbol="'+escape(m.symbol)+'"><span><b>'+escape(pair(m.symbol))+'</b><small>'+escape(time(m.ts))+'</small></span><span class="watchprice"><b>'+escape(price(s.bulk_scanner?m.mark:m.price))+'</b><small>'+(m.change===''?'24h change unavailable':escape(Number(m.change).toFixed(2))+(s.bulk_scanner?'% · 24h':'% over stored window'))+'</small></span></button>').join(''):'<p class="empty">No fresh market observations. Check worker and source status.</p>';showPrice();document.querySelectorAll('[data-symbol]').forEach(b=>b.onclick=()=>selectChartSymbol(b.dataset.symbol));renderTables();$('feed').innerHTML=feedHTML();drawEquity();if(currPage==='positions')renderActiveTrades();else if(!['overview','terminal','settings','mlresearch'].includes(currPage))renderDetails()
}
async function refresh(){if(refreshBusy)return;refreshBusy=true;try{state=await api('/api/state');stateFetchedAt=Math.floor(Date.now()/1000);render();await Promise.all([loadChart(),loadExtra()])}catch(e){$('banner').textContent=e.message.startsWith('HTTP 401')?'Authentication required. Open Settings and enter your server token.':'Application API is unavailable: '+e.message;$('connection').textContent='API unavailable';$('statusDot').className='status-dot offline';$('engine').disabled=true;if(currPage==='positions')$('activeSnapshotStatus').textContent=stateFetchedAt?'API unavailable · last portfolio update '+time(stateFetchedAt):'API unavailable'}finally{refreshBusy=false}}
function aggregate(xs,minutes){if(minutes===5)return xs;let interval=minutes*60,m=new Map;for(let x of xs){let t=Math.floor(x.ts/interval)*interval;if(!m.has(t))m.set(t,[]);m.get(t).push(x)}return [...m].filter(([t,a])=>a.length===minutes/5 && a.every((v,j)=>v.ts===t+j*300)).map(([t,a])=>({ts:t,open:a[0].open,close:a.at(-1).close,high:Math.max(...a.map(x=>+x.high)),low:Math.min(...a.map(x=>+x.low)),volume:a.reduce((v,x)=>v+ +x.volume,0)}))}
async function loadChart(){if(!['overview','terminal','positions'].includes(currPage)||!$('symbol').value)return;let sym=$('symbol').value, f=frame,key=sym+'|'+f+'|'+(state?.market?.find(m=>m.symbol===sym)?.retrieved||'none');if(chartSymbol!==sym||chartFrame!==f){bars=[];annotation=null;lastChartKey='';chartSymbol='';chartFrame='';showPrice();drawCandles()}if(key===lastChartKey){showPrice();drawCandles();return}try{let r=await api('/api/candles/'+encodeURIComponent(sym)+'?frame=5m');if(sym!==$('symbol').value||f!==frame)return;bars=aggregate(r.data,f==='5m'?5:f==='15m'?15:60);$('chartSource').textContent=(r.source==='replay'?'Offline fixture':'CoinDCX public candles')+(r.retrieved?' · received '+time(r.retrieved):' · no data');$('chartRange').textContent=f+' interval';lastChartKey=key;chartSymbol=sym;chartFrame=f;showPrice();drawCandles();try{let a=await api('/api/annotations/'+encodeURIComponent(sym));if(sym!==$('symbol').value||f!==frame)return;annotation=a;$('patternInfo').textContent=a.regime?'5m '+a.regime.replaceAll('_',' ')+' · '+(a.historical_analogs?.length||0)+' historical analogs':'No qualified pattern';drawCandles()}catch(e){annotation=null;$('patternInfo').textContent='Annotations unavailable'}}catch(e){if(sym!==$('symbol').value||f!==frame)return;bars=[];chartSymbol='';chartFrame='';annotation=null;$('patternInfo').textContent='Annotations unavailable';;lastChartKey='';showPrice();drawCandles()}}
function canvas(id){let a=$(id),r=a.getBoundingClientRect();if(!r.width||!r.height)return;let dpi=devicePixelRatio||1;a.width=r.width*dpi;a.height=r.height*dpi;let ctx=a.getContext('2d');ctx.scale(dpi,dpi);return{ctx,w:r.width,h:r.height}}
function line(ctx,x,y,x2,y2,color,dash=[]){ctx.beginPath();ctx.strokeStyle=color;ctx.setLineDash(dash);ctx.moveTo(x,y);ctx.lineTo(x2,y2);ctx.stroke();ctx.setLineDash([])}
function positionPlotLevels(p){return p?[[+p.entry,'Entry','#d2d8e4'],[+p.stop,'SL','#fa7d8f'],[+p.target,'TP','#55dab0']].filter(([v])=>Number.isFinite(v)&&v>0):[]}
function visibleEntrySetup(pos,f,data,enabled,active){
 const s=pos?.entry_setup;
 return active&&enabled&&f==='5m'&&s?.status==='verified'&&data.some(d=>Number(d.ts)===Number(s.signal_ts))?s:null;
}
function drawEntrySetup(ctx,s,data,x,y,p,pw,pos){
 const index=t=>data.findIndex(d=>Number(d.ts)===Number(t));
 const signalIndex=index(s.signal_ts),signalX=x(signalIndex),signalY=y(+s.signal_close);
 if(s.range){
   const from=index(s.range.start),left=Math.max(p,from<0?p:x(from)-pw/data.length/2);
   for(const [val,label] of [[s.range.high,'Setup high'],[s.range.low,'Setup low']]){
     line(ctx,left,y(+val),signalX,y(+val),'#7dbbff',[4,4]);
     ctx.fillStyle='#9fcbff';ctx.font='10px system-ui';ctx.fillText(label,label==='Setup low'?Math.max(p+3,left-58):left+3,y(+val)-4);
   }
 }
 (s.series||[]).forEach((serie,n)=>{
   const color=n===0?'#f2c66d':'#aa9cff';let last=null;
   for(const pt of serie.points){const i=index(pt.ts);if(i<0){last=null;continue}if(last)line(ctx,last[0],last[1],x(i),y(+pt.value),color);last=[x(i),y(+pt.value)];}
 });
 if(s.momentum){const i=index(s.momentum.start_ts);if(i>=0)line(ctx,x(i),y(+s.momentum.start_close),signalX,signalY,'#f2c66d',[3,3]);}
 ctx.beginPath();ctx.arc(signalX,signalY,4,0,Math.PI*2);ctx.strokeStyle='#7dbbff';ctx.lineWidth=2;ctx.stroke();ctx.lineWidth=1;
 ctx.fillStyle='#9fcbff';ctx.font='bold 10px system-ui';ctx.fillText('Signal',Math.max(p+3,Math.min(signalX-29,p+pw-38)),signalY+16);
 const fillIndex=index(s.entry_bar);
 if(fillIndex>=0){const xx=x(fillIndex),yy=y(+pos.entry);ctx.fillStyle='#d2d8e4';ctx.fillRect(xx-3,yy-3,6,6);}

}
function drawCandles(){let s=canvas('candleChart');if(!s)return;let{ctx,w,h}=s;ctx.font='12px system-ui';ctx.fillStyle='#94a4bb';if(!bars.length){ctx.textAlign='center';ctx.fillText('No market data available',w/2,h/2);if(currPage==='positions'&&selectedOpenPosition()?.entry_setup?.status==='verified')$('setupStatus').textContent='Waiting for chart candles to draw recorded setup.';return}
 let data=bars.slice(-80),pos=state?.positions?.find(p=>p.symbol===$('symbol').value),posLevels=positionPlotLevels(pos),setup=visibleEntrySetup(pos,frame,data,levels,currPage==='positions'),include=currPage==='positions'&&levels?posLevels.map(v=>v[0]):[];
 if(currPage==='positions'&&pos?.entry_setup?.status==='verified')$('setupStatus').textContent=setup?'Archived signal · '+time(setup.signal_ts+300):!levels?'Enable Levels to draw the recorded setup.':frame!=='5m'?'Switch to 5m for the original entry drawings.':'Recorded signal is outside the visible candle window.';
 if(setup){include.push(+setup.signal_close);if(setup.range)include.push(+setup.range.high,+setup.range.low);for(const serie of setup.series||[])for(const pt of serie.points)if(data.some(d=>Number(d.ts)===Number(pt.ts)))include.push(+pt.value)}
 let hi=Math.max(...data.map(c=>+c.high),...include),lo=Math.min(...data.map(c=>+c.low),...include),range=Math.max(hi-lo,hi*.001);lo-=range*.08;hi+=range*.08;let p=15,right=78,top=35,bottom=22,ph=h-top-bottom-(volume?45:0),pw=w-p-right;let y=v=>top+(hi-v)/(hi-lo)*ph,x=i=>p+(i+.5)*pw/data.length;
 for(let i=0;i<=5;i++){let v=hi-(hi-lo)*i/5;line(ctx,p,y(v),w-right,y(v),'#293240');ctx.fillStyle='#8793a8';ctx.font='10px system-ui';ctx.fillText(v.toPrecision(5),w-right+6,y(v)+3)}
 if(setup?.range){const start=data.findIndex(d=>Number(d.ts)===Number(setup.range.start)),end=data.findIndex(d=>Number(d.ts)===Number(setup.signal_ts)),left=start<0?p:Math.max(p,x(start)-pw/data.length/2);ctx.fillStyle='rgba(125,187,255,.07)';ctx.fillRect(left,y(+setup.range.high),Math.max(0,x(end)-left),y(+setup.range.low)-y(+setup.range.high))}
 const mv=Math.max(...data.map(d=>+d.volume),1);data.forEach((d,i)=>{let col=+d.close>=+d.open?'#55dab0':'#fa7d8f',xx=x(i);line(ctx,xx,y(d.high),xx,y(d.low),col);ctx.fillStyle=col;ctx.fillRect(xx-Math.max(1,pw/data.length*.3),y(Math.max(+d.open,+d.close)),Math.max(2,pw/data.length*.6),Math.max(1,Math.abs(y(d.open)-y(d.close))));if(volume){ctx.globalAlpha=.35;let vh=+d.volume/mv*38;ctx.fillRect(xx-Math.max(1,pw/data.length*.3),h-bottom-vh,Math.max(2,pw/data.length*.6),vh);ctx.globalAlpha=1}if(i%Math.ceil(data.length/5)===0){ctx.fillStyle='#8793a8';ctx.font='10px system-ui';ctx.fillText(new Date(d.ts*1000).toISOString().slice(11,16),xx-7,h-6)}})
 if(setup)drawEntrySetup(ctx,setup,data,x,y,p,pw,pos);
 if(levels && data.length>=20 && currPage!=='positions'){let ref=data.slice(-21,-1);let hi2=Math.max(...ref.map(d=>+d.high)),lo2=Math.min(...ref.map(d=>+d.low));for(let [v,l] of [[hi2,'Prior range high'],[lo2,'Prior range low']]){line(ctx,x(data.length-ref.length-1),y(v),w-right,y(v),'#7dbbff',[4,4]);ctx.fillStyle='#9fcbff';ctx.font='10px system-ui';ctx.fillText(l,p+5,y(v)-5)}}if(levels){const visible=posLevels.filter(([v])=>v>=lo&&v<=hi).sort((a,b)=>y(a[0])-y(b[0]));let labels=visible.map(([v])=>y(v)-3);for(let i=1;i<labels.length;i++)labels[i]=Math.max(labels[i],labels[i-1]+13);if(labels.length&&labels.at(-1)>top+ph-2){const offset=labels.at(-1)-(top+ph-2);labels=labels.map(t=>t-offset)}visible.forEach(([v,l,c],i)=>{line(ctx,p,y(v),w-right,y(v),c,[6,3]);ctx.font='10px system-ui';ctx.fillStyle='#10151e';const labelWidth=ctx.measureText(l).width+8;ctx.fillRect(w-right-labelWidth-4,labels[i]-10,labelWidth,13);ctx.fillStyle=c;ctx.fillText(l,w-right-labelWidth,labels[i])})}}
function drawEquity(){let c=canvas('equityChart');if(!c)return;let{ctx,w,h}=c,pts=state?.equity_history||[];ctx.fillStyle='#8793a8';ctx.font='12px system-ui';if(pts.length<2){ctx.textAlign='center';ctx.fillText('Waiting for portfolio snapshots',w/2,h/2);return}let a=pts.map(p=>+p.value),lo=Math.min(...a),hi=Math.max(...a),r=Math.max(hi-lo,1),x=i=>16+i*(w-88)/(pts.length-1),y=v=>h-20-(v-lo)/r*(h-45);ctx.beginPath();a.forEach((v,i)=>i?ctx.lineTo(x(i),y(v)):ctx.moveTo(x(i),y(v)));ctx.strokeStyle='#55dab0';ctx.lineWidth=2;ctx.stroke();ctx.fillText(money(hi),w-70,18);ctx.fillText(money(lo),w-70,h-20)}
function panel(h,body){return '<article class="panel detail-panel"><h2>'+escape(h)+'</h2>'+body+'</article>'}
function renderDetails(){let s=$('details');if(currPage==='mlresearch'){renderMLResearch();return}if(currPage==='settings'){s.innerHTML=panel('Access and execution','<div class="setting"><div><b>Server token</b><small>Only needed if configured on your server. Held in this browser tab’s session storage.</small></div><input type="password" id="token" autocomplete="off" placeholder="Enter server token"></div><button class="primary" id="saveToken">Connect</button><p>Paper execution only. No exchange credential entry or live trading toggle is available in this build.</p>')+panel('Advanced diagnostics','<p>Optional research and system reports. They do not control the paper account or require daily monitoring.</p><div class="diagnostic-links"><button class="secondary" data-diagnostic="opportunities">Scanner audit</button><button class="secondary" data-diagnostic="strategies">Strategy audit</button><button class="secondary" data-diagnostic="mlresearch">Model evidence</button><button class="secondary" data-diagnostic="validation">Validation</button><button class="secondary" data-diagnostic="sources">Data sources</button></div>');s.querySelectorAll('[data-diagnostic]').forEach(b=>b.onclick=()=>navigate(b.dataset.diagnostic));$('saveToken').onclick=()=>{token=$('token').value;sessionStorage.setItem('quantai_token',token);mlResearch=null;mlResearchError=null;mlRequestVersion++;mlBusy=false;refresh();toast('Connecting to server')};return}
 if(!state){s.innerHTML=panel('Awaiting server','<p>No portfolio state available.</p>');return}
 if(currPage==='history'){s.innerHTML=panel('Current paper run','<p>Started '+escape(time(state.paper_run_started))+' · '+escape(state.paper_run_reason||'Original paper experiment')+'</p>'+historyCards(state.trades||[]))+(state.completed_paper_runs?.length?panel('Previous paper runs','<p>Stopped experiments are retained separately; a new virtual starting balance does not erase prior losses.</p><div class="table-scroll">'+table(state.completed_paper_runs,[['Ended',r=>time(r.ended)],['Trades',r=>r.closed_trades],['Net P&L',r=>money(r.net)],['Final equity',r=>money(r.equity)],['Drawdown',r=>(Number(r.drawdown)*100).toFixed(2)+'%'],['Status',r=>'Drawdown stopped']])+'</div>'):'')}
 else if(currPage==='opportunities'){s.innerHTML=(state.paper_policy_v2?panel('Latest scanner cycle','<div class="position-detail-grid">'+[['Fresh at cycle end',state.scan_fresh],['Outside entry window',state.scan_stale],['Entry data ready',state.scan_ready],['Metadata requests skipped',state.scan_skipped],['Cycle duration',state.scan_duration==null?'—':state.scan_duration+'s'],['Scanned',state.scan_count],['Deferred to protect freshness',state.scan_deferred]].map(([k,v])=>'<div><span>'+escape(k)+'</span><b>'+escape(v??'—')+'</b></div>').join('')+'</div><p>Freshness is measured against the unchanged 120-second entry window. Bulk mark prices are not execution candles.</p>'):'')+(state.adaptive_allocator?panel('Ranked paper opportunities','<p>Scores compare eligible signals in each bounded scan cohort, not all quoted instruments or winning probabilities.</p>'+rankedCards(state.opportunity_ranks||[])):'')+panel('Rejections in the last 30 minutes',table(state.recent_rejections||[],[['Reason',d=>d.reason],['Count',d=>d.count]]))+panel('Decision audit log','<div class="table-scroll">'+table(state.decisions,[['Instrument',d=>pair(d.symbol)],['Decision',d=>d.state],['Evidence',d=>d.reason],['Recorded',d=>time(d.ts)]])+'</div>')}
 else if(currPage==='strategies'){
 const r=labs?.reports?.[0],rs=r?.report,ml=rs?.ml;
 s.innerHTML=panel('Strategy arena','<p>Active paper strategy: '+escape(state.strategy)+' · '+escape(state.archive_count)+' archived observations. Scores are not probabilities. No automatic promotion.</p><button class="primary" id="runResearch" '+(researchBusy?'disabled':'')+'>'+(researchBusy?'Running…':'Run archived holdout')+'</button><p id="researchMessage">'+escape(r?'Last report '+time(r.created)+' · '+r.manifest.source:'No completed research report')+'</p>')+
 panel('Latest shadow votes','<div class="table-scroll">'+table(state.strategy_signals||[],[['Pair',d=>pair(d.symbol)],['Strategy',d=>d.version],['Signal',d=>d.side===1?'LONG':d.side===-1?'SHORT':'WAIT'],['Reason',d=>d.reason],['Bar',d=>time(d.bar)]])+'</div>')+panel('Frozen candidates',labs?'<div class="table-scroll">'+table(Object.entries(labs.versions),[['Strategy',r=>r[0]],['Version',r=>r[1]]])+'</div>':'<p>Loading candidate registry…</p>')+
 (rs?panel('Chronological holdout · simulated fills','<div class="table-scroll">'+table(Object.entries(rs.strategies),[['Candidate',x=>x[0]],['Trades',x=>x[1].holdout.trades],['Net equity change',x=>money(x[1].holdout.net_pnl)],['Win rate',x=>x[1].holdout.win_rate==null?'—':(x[1].holdout.win_rate*100).toFixed(1)+'%'],['Max drawdown',x=>(x[1].holdout.max_drawdown*100).toFixed(1)+'%']])+'</div><p>Holdout: '+escape(time(rs.holdout_start))+' — '+escape(time(rs.holdout_end))+'; baseline doubled slippage: '+escape(money(rs.cost_stress.net_pnl))+'</p><p>Data fingerprint: <code>'+escape(r.manifest.sha256)+'</code></p>')+
 panel('ML experiment','<p>'+escape(ml?.status||'Not available')+' · '+escape(ml?.test??0)+' held-out samples. '+(ml?.directional_accuracy!=null?'Direction accuracy '+(ml.directional_accuracy*100).toFixed(1)+'%; Brier '+ml.brier.toFixed(4):'')+' Research only; no deployment approval.</p>'):'');
 $('runResearch').onclick=runResearch
 }
 else if(currPage==='sources'){
 s.innerHTML=panel('Source status','<div class="case-list"><div class="case"><div><b>'+escape(state.source)+'</b><small>'+escape(state.last_error||'No worker error recorded')+'</small></div><span>'+escape(state.feed)+'</span></div>'+((intel?.statuses||[]).length?intel.statuses.map(a=>'<div class="case"><div><b>'+escape(a.source)+'</b><small>'+escape(a.detail)+'</small></div><span>'+escape(a.status)+'</span></div>').join(''):'<div class="case">Telegram and RSS not connected</div>')+'</div><p>Authorized Telegram and configured RSS only. Calls cannot execute trades.</p>')+
 panel('Observed call evidence','<div class="table-scroll">'+table(Object.entries(intel?.outcomes||{}).flatMap(([src,counts])=>Object.entries(counts).map(([out,n])=>({src,out,n}))),[['Source',x=>x.src],['Outcome',x=>x.out],['Count',x=>x.n]])+'</div>')+
 panel('Recent headlines and calls','<div class="table-scroll">'+table(intel?.events||[],[['Source',x=>x.source],['First received',x=>time(x.observed)],['Content',x=>x.excerpt],['Event tags',x=>x.tags?.join(', ')||'—'],['Outcome',x=>x.outcome]])+'</div>')
 }
 else if(currPage==='validation'){
 const v=validation;
 s.innerHTML=panel('Prospective paper experiment','<p>'+escape(v?.status||'Loading…')+' · Live execution remains unavailable.</p>'+(v?.started?'<p>Started '+escape(time(v.started))+' · '+escape(v.days.toFixed(1))+' days · '+escape(v.closed_trades)+' trades · '+escape(money(v.closed_net))+'</p>':'<button class="primary" id="freeze">Freeze paper configuration</button>')+'<ul>'+((v?.blockers||v?.requirements||[]).map(x=>'<li>'+escape(x)+'</li>').join(''))+'</ul>');if($('freeze'))$('freeze').onclick=async()=>{if(!confirm('Freeze the current paper experiment configuration? It cannot be overwritten in this database.'))return;try{validation=await api('/api/validation/start',{method:'POST'});renderDetails()}catch(e){toast(e.message)}}
 }
 else if(currPage==='risk'){const g=state.guardian_status;const notice=guardianNotice(state);s.innerHTML=panel('Entry safeguards',(notice?'<p class="banner">'+escape(notice)+'</p>':'')+'<div class="case-list">'+(g?'<div class="case"><b>Execution drawdown / limit</b><span>'+escape((Number(g.drawdown)*100).toFixed(2)+'% / '+(Number(g.drawdown_limit)*100).toFixed(2)+'%'+(g.research_loss_bypass?' (off)':''))+'</span></div><div class="case"><b>UTC-day ledger / loss limit</b><span>'+escape(money(g.utc_day_ledger)+' / '+money(g.utc_day_loss_limit)+(g.research_loss_bypass?' (off)':''))+'</span></div>':'')+'<div class="case"><b>Execution mode</b><span>PAPER</span></div><div class="case"><b>Entry engine configuration</b><span>'+escape(state.entry_enabled?'Enabled':'Disabled')+'</span></div><div class="case"><b>Paper leverage cap</b><span>' +escape(state.max_paper_leverage||1)+'x</span></div><div class="case"><b>Current drawdown</b><span>'+escape((Number(state.drawdown)*100).toFixed(2))+'%</span></div><div class="case"><b>Margin reserved</b><span>'+escape(money(state.margin))+'</span></div>'+ (state.paper_policy_v2?'<div class="case"><b>Parallel positions</b><span>'+escape(state.positions.length)+' / '+escape(state.paper_limits.max_positions)+'</span></div><div class="case"><b>Per-position margin target</b><span>'+escape(state.adaptive_allocator?'Dynamic · up to 18% target':money(state.paper_limits.per_position_margin_target))+'</span></div><div class="case"><b>Remaining margin allocation</b><span>'+escape(money(state.paper_limits.remaining_margin_budget))+'</span></div><div class="case"><b>Holding policy</b><span>Adaptive 30–90m</span></div>':'')+'</div><p>Paper pause prohibits new entries; existing simulated exits continue when fresh data arrives. Real-money execution does not exist.</p><button id="riskPause" class="secondary danger">Pause paper entries</button>')+panel('Paper research loss limits','<p>'+escape(g?.research_loss_bypass?'OFF — exploratory data collection only. Restore limits before formal validation.':'ON — 5% drawdown and 2% UTC-day loss circuit breakers.')+'</p><p>Changing this setting requires a paused, flat paper account. It never resets equity or removes per-trade safeguards.</p><button type="button" id="researchLossMode" class="secondary" '+(state.paused!=='true'||state.positions.length?'disabled':'')+'>'+(g?.research_loss_bypass?'Restore account loss limits':'Disable account loss limits for paper research')+'</button>');$('riskPause').onclick=()=>control(true);$('researchLossMode').onclick=async()=>{const bypass=!g?.research_loss_bypass;if(!confirm(bypass?'Temporarily disable the two account-level simulated loss stops? All losses remain recorded; formal validation is blocked.':'Restore both account loss limits? A drawdown-stopped account will remain blocked.'))return;try{await setPaperResearchLossMode(bypass);await refresh();toast(bypass?'Exploratory paper loss limits off; entries still paused':'Account loss limits restored; entries still paused')}catch(e){toast(e.message)}}}
}
function renderMLResearch(){
 $('details').innerHTML=QuantMLResearch.render(mlResearch,mlSelected,mlResearchError);
 const selector=$('mlRun');if(selector)selector.onchange=()=>{mlSelected=selector.value;renderMLResearch()};
 const reload=$('mlRefresh');if(reload){reload.disabled=mlBusy;reload.onclick=()=>loadMLResearch(true)}
}
async function loadMLResearch(force=false){
 if(mlBusy||(!force&&(mlResearch||mlResearchError)))return;
 mlBusy=true;const version=++mlRequestVersion;
 if(currPage==='mlresearch')renderMLResearch();
 try{const data=await api('/api/ml-research');if(version!==mlRequestVersion)return;mlResearch=data;mlResearchError=null}
 catch(e){if(version!==mlRequestVersion)return;mlResearch=null;mlResearchError=e.message}
 finally{if(version===mlRequestVersion){mlBusy=false;if(currPage==='mlresearch')renderMLResearch()}}
}
async function loadExtra(){if(currPage==='mlresearch'){await loadMLResearch();return}if(extraBusy)return;let page=currPage;extraBusy=true;try{if(page==='strategies')labs=await api('/api/research');else if(page==='sources')intel=await api('/api/intelligence');else if(page==='validation')validation=await api('/api/validation');if(page===currPage&&['strategies','sources','validation'].includes(page))renderDetails()}catch(e){toast(e.message)}finally{extraBusy=false}}
async function runResearch(){if(researchBusy)return;researchBusy=true;renderDetails();try{await api('/api/research/run',{method:'POST'});labs=await api('/api/research');toast('Research report saved')}catch(e){toast(e.message)}finally{researchBusy=false;if(currPage==='strategies')renderDetails()}}
function navigate(p){
 if(!pages[p])return;
 document.querySelector('.chart-panel').classList.remove('expanded');currPage=p;$('pageTitle').textContent=pages[p];$('breadcrumb').textContent=pages[p];$('subtitle').textContent=p==='positions'?'Monitor open paper positions, risk levels and charts in one place.':p==='terminal'?'Explore market prices and completed candles.':p==='mlresearch'?'Completed offline studies and model validation evidence.':'Account performance, market data and portfolio activity.';
 $('sidebar').classList.remove('open');document.querySelectorAll('[data-page]').forEach(e=>e.classList.toggle('active',e.dataset.page===p));
 const chartPage=['overview','terminal','positions'].includes(p),active=p==='positions';
 $('dashboard').hidden=!chartPage;$('details').hidden=chartPage;
 document.querySelectorAll('.stats-grid,.lower-grid,.bottom-grid,#overviewEngine').forEach(x=>x.hidden=p!=='overview');
 $('activeWorkspace').hidden=!active;$('activeTradeDetails').hidden=!active;$('marketPanel').hidden=active;
 $('tradingGrid').classList.toggle('active-trade-grid',active);$('positionLevels').hidden=!active;$('positionProjection').hidden=!active;$('setupPanel').hidden=!active;
 if(!chartPage){renderDetails();loadExtra();return}
 syncSymbolPicker();if(active)renderActiveTrades();else $('positionLevels').hidden=true;
 showPrice();loadChart();requestAnimationFrame(()=>{drawCandles();drawEquity()});
}

async function control(paused){try{await postJSON('/api/control',{paused});await refresh();toast(paused?'New paper entries paused':'Paper entries resumed')}catch(e){toast('Control rejected: '+e.message)}}
document.querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>navigate(b.dataset.page));document.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>navigate(b.dataset.go));document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;document.querySelectorAll('[data-tab]').forEach(x=>x.classList.toggle('active',x===b));renderTables()});document.querySelectorAll('[data-tf]').forEach(b=>b.onclick=()=>{frame=b.dataset.tf;document.querySelectorAll('[data-tf]').forEach(x=>x.classList.toggle('selected',x===b));loadChart()});$('symbol').onchange=()=>selectChartSymbol($('symbol').value);$('refresh').onclick=refresh;$('overlay').onclick=()=>{levels=!levels;$('overlay').classList.toggle('active',levels);$('overlay').setAttribute('aria-pressed',levels);drawCandles()};$('volume').onclick=()=>{volume=!volume;$('volume').classList.toggle('active',volume);$('volume').setAttribute('aria-pressed',volume);drawCandles()};$('fullscreen').onclick=()=>{document.querySelector('.chart-panel').classList.toggle('expanded');requestAnimationFrame(drawCandles)};$('menu').onclick=()=>$('sidebar').classList.toggle('open');$('engine').onclick=()=>control(state?.paused!=='true');new ResizeObserver(()=>{drawCandles();drawEquity()}).observe($('dashboard'));refresh();setInterval(refresh,10000)
