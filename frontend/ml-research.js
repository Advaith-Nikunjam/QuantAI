/* Offline reports only. This module has no order or training actions. */
(function(root){
'use strict';
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=x=>x!=null&&Number.isFinite(Number(x))?Number(x).toLocaleString('en-IN'):'—';
const fixed=(x,d=2)=>x!=null&&Number.isFinite(Number(x))?Number(x).toFixed(d):'—';
const pct=x=>x!=null&&Number.isFinite(Number(x))?fixed(x*100)+'%':'—';
const bps=x=>x!=null&&Number.isFinite(Number(x))?fixed(x)+' bps':'—';
const labels={logistic:'Logistic regression',random_forest:'Random forest',hist_gradient_boosting:'Histogram gradient boosting',ridge:'Ridge regression',xgboost:'XGBoost',lightgbm:'LightGBM',rf:'Random forest',hgb:'Histogram gradient boosting',v2_proxy:'V2 exit proxy',atr_60:'ATR · 60 min',atr_180:'ATR · 180 min'};
const name=x=>labels[x]||x;
const grid=items=>'<div class="ml-stat-grid">'+items.map(([k,v])=>'<div class="ml-stat"><span>'+esc(k)+'</span><strong>'+esc(v)+'</strong></div>').join('')+'</div>';
const table=(head,rows)=>'<div class="ml-table-wrap"><table><thead><tr>'+head.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(c=>'<td>'+esc(c)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
const section=(title,body)=>'<section class="panel ml-panel"><h2>'+esc(title)+'</h2>'+body+'</section>';
const details=(title,body)=>'<details class="ml-details"><summary>'+esc(title)+'</summary>'+body+'</details>';
function render(data,selected,error){
 const action='<div class="ml-toolbar"><button class="primary" id="mlRefresh">Refresh reports</button></div>';
 if(error)return section('ML research',action+'<p class="empty">Unable to load reports: '+esc(error)+'</p>');
 if(!data)return section('ML research',action+'<p class="empty">Loading completed studies…</p>');
 if(data.execution!=='research_only'||data.model_order_authority!==false)return section('ML research',action+'<p class="empty">Unexpected report permissions. Results hidden.</p>');
 const u=data.unified_pilot;
 const pilot=u?.approved_for_trading===false?section('Kronos + regime pilot · not approved','<p class="ml-muted">'+esc(u.days[0]+' – '+u.days.at(-1))+' · '+num(u.candles)+' verified Binance 5-minute candles. Short feasibility test, not CoinDCX account performance.</p>'+grid([['Regime-aligned candidates',num(u.eligible_candidates)],['Finite forecasts',num(u.finite_forecasts)],['Forecast-filtered trades',num(u.unified_pilot.trades)],['Mean net per entry',bps(u.unified_pilot.mean_net_bps)],['Cost-stress mean',bps(u.unified_pilot.mean_stress_bps)],['Reference mean net',bps(u.regime_reference.mean_net_bps)]])+'<p class="ml-warning">No model activated. The sample is not sufficient for promotion; this configuration did not establish a positive net edge.</p>'+details('Pilot limitations','<ul>'+u.limitations.map(l=>'<li>'+esc(l)+'</li>').join('')+'</ul>')):'';
 const unavailable=(data.unavailable||[]).map(r=>'<p class="ml-warning">'+esc(r.title+': '+r.reason)+'</p>').join('');
 const runs=data.runs||[],run=runs.find(r=>r.id===selected)||runs[0];
 if(!run)return section('ML research',action+unavailable+'<p class="empty">No verified reports available.</p>');
 const r=run.report,wave=run.id==='wave2-2026',baseline=wave?r.v2_baseline_holdout:r.holdout_baseline;
 const policies=wave?Object.entries(r.experiments):[];
 const models=wave?[...new Set(policies.flatMap(([,p])=>Object.keys(p.models)))]:Object.keys(r.experiments);
 const comparisons=wave?policies.reduce((n,[,p])=>n+Object.values(p.models).reduce((a,m)=>a+Object.keys(m.thresholds).length,0),0):models.reduce((n,m)=>n+Object.keys(r.experiments[m].thresholds).length,0);
 const selector='<div class="ml-toolbar"><label for="mlRun">Historical study<select id="mlRun">'+runs.map(s=>'<option value="'+esc(s.id)+'"'+(s.id===run.id?' selected':'')+'>'+esc(s.title)+'</option>').join('')+'</select></label><button class="primary" id="mlRefresh">Refresh reports</button></div>';
 const status=section('Study status',selector+unavailable+'<div class="ml-warning"><b>No model approved</b><p>'+esc(r.decision||r.selection_decision)+'</p>Paper trading still uses its independently configured strategy. This page cannot train, allocate margin, or place trades.</div>'+grid([['Source','Binance USD-M futures'],['Period',run.months[0]+' – '+run.months.at(-1)],['Assets',num(run.symbols.length)],['5-minute candles',num(run.candles)],['Source archives',num(run.archive_count)],['Missing candle slots',num(run.missing_bars)],['Candidate outcomes',num(wave?r.candidate_rows:r.sample_count)],['Model / threshold tests',num(comparisons)]]));
 const holdout=section('Independent final holdout · baseline only','<p class="ml-muted">Unfiltered proxy entries, not a trained-model result, CoinDCX fills or account returns. No selected model was evaluated on this holdout.</p>'+grid([['Nonoverlapping trades',num(baseline.trades)],['Modeled win rate',pct(baseline.win_rate)],['Mean net per entry',bps(baseline.mean_net_bps)],['Cost-stress mean',bps(baseline.mean_stress_bps)],['Target exits',pct(baseline.target_rate)],['Stop exits',pct(baseline.stop_rate)],['Time exits',pct(wave?baseline.time_rate:baseline.time_exit_rate)],['Model selected','None']]));
 let comparisonsHtml;
 if(wave){
  const policyRows=policies.map(([id,p])=>[name(id),bps(p.unfiltered_selection[0].mean_net_bps),bps(p.unfiltered_selection[1].mean_net_bps)]);
  const modelSections=policies.map(([id,p])=>details(name(id)+' · '+Object.keys(p.models).length+' models',Object.entries(p.models).map(([model,m])=>details(name(model),'<p class="ml-muted">Threshold is predicted net risk units (R), not win probability.</p>'+table(['Threshold','A trades','A net','A stress','B trades','B net','B stress','Gate'],Object.entries(m.thresholds).map(([t,s])=>[t,num(s.selection_a.trades),bps(s.selection_a.mean_net_bps),bps(s.selection_a.mean_stress_bps),num(s.selection_b.trades),bps(s.selection_b.mean_net_bps),bps(s.selection_b.mean_stress_bps),s.passes?'Pass':'Not passed'])))).join(''))).join('');
  comparisonsHtml=section('Selection results','<p class="ml-muted">Window A: July–August 2026 · Window B: September 2026. No model passed both windows.</p>'+table(['Exit proxy','A mean net','B mean net'],policyRows)+'<p class="ml-muted">'+esc('Gate: '+r.selection_gate.min_trades_each+' trades per window, at least '+r.selection_gate.min_symbols+' symbols, max '+pct(r.selection_gate.max_symbol_fraction)+' from one symbol; '+r.selection_gate.requires)+'.</p>'+modelSections);
 }else{
  comparisonsHtml=section('Selection results','<p class="ml-muted">ROC-AUC measures discrimination, not trading accuracy or probability of success.</p>'+table(['Classifier','Selection ROC-AUC'],models.map(m=>[name(m),fixed(r.experiments[m].selection_classifier.roc_auc,3)]))+models.map(m=>details(name(m)+' · thresholds',table(['Probability cutoff','Trades','Win rate','Mean net','Stress net'],Object.entries(r.experiments[m].thresholds).map(([t,s])=>[t,num(s.trades),pct(s.win_rate),bps(s.mean_net_bps),bps(s.mean_stress_bps)])))).join(''));
 }
 const provenance=section('Data and methodology',details('Source, report and limitations','<p>Assets: '+esc(run.symbols.join(', '))+'</p><p>Report version: '+esc(r.version)+'</p><p>Source manifest SHA-256: <code>'+esc(run.manifest_sha256)+'</code></p><p>Report SHA-256: <code>'+esc(run.report_sha256)+'</code></p><ul>'+r.limits.map(l=>'<li>'+esc(l)+'</li>').join('')+'</ul><p>Training runs offline. Refresh retrieves the packaged reports, not a new training run.</p>'));
 return '<div class="ml-research">'+pilot+status+holdout+comparisonsHtml+provenance+'</div>';
}
root.QuantMLResearch={render};
})(typeof globalThis!=='undefined'?globalThis:this);
