// UI selection and actual-state monitoring smoke test (no network or execution calls).
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const src=fs.readFileSync(path.join(__dirname,'../frontend/app.js'),'utf8');
const functions=src.slice(src.indexOf('function workspaceSelection('),src.indexOf('function render(){'));
const nav=src.slice(src.indexOf('function navigate('),src.indexOf('async function control('));
const plot=src.slice(src.indexOf('function positionPlotLevels('),src.indexOf('function drawCandles(){'));
const cls=()=>({remove(){},toggle(){}});
const nodes={};
function el(id){
 if(!nodes[id])nodes[id]={id,value:'',hidden:false,disabled:false,options:[],textContent:'',innerHTML:'',style:{},classList:cls(),setAttribute(k,v){this[k]=v},replaceChildren(...opts){this.options=opts},querySelectorAll(){return []}};
 return nodes[id];
}
const ctx={
 $:el, Set, Number, String, Date,
 escape:s=>String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'),
 pair:s=>String(s).replace(/^B-/,'').replace('_','/'),
 money:x=>'₹'+x,price:x=>'$'+x,time:t=>String(t),
 document:{createElement:()=>({value:'',textContent:''}),querySelector:()=>el('chartPanel'),querySelectorAll:()=>[]},
 marketSymbols:new Set(['B-BTC_USDT','B-ETH_USDT','B-UNHELD_USDT']),marketSymbol:'B-ETH_USDT',activeSymbol:'',
 currPage:'overview',state:null,stateFetchedAt:1800000000,
 table:rows=>'rows:'+rows.length,pages:{overview:'Overview',terminal:'Terminal',positions:'Active trades',history:'History'},
 showPrice(){},loadChart(){ctx.loaded=(ctx.loaded||0)+1},drawCandles(){},drawEquity(){},requestAnimationFrame:f=>f(),renderDetails(){},loadExtra(){},
};
vm.createContext(ctx);vm.runInContext(src.slice(src.indexOf('function qualityLabel('),src.indexOf('const tradeCols='))+src.slice(src.indexOf('function historyCards('),src.indexOf('function renderTables('))+functions+nav+plot,ctx);
const p1={symbol:'B-GUN_USDT',side:1,leverage:4,entry:'0.00105',stop:'0.00104',target:'0.00107',mark:'0.00106',qty:'180',fx:'100',margin:'200',entry_fee:'0.65',pnl:'1.23',opened:1790000000,mark_time:1790000300,mark_source:'public mark price'};
p1.allocation={quality:'84.4',rank:1,pool_size:3,margin_target_inr:'170',risk_target_inr:'9',actual_margin_inr:'140',net_reward_risk:'1.6',volatility_leverage_cap:4,components:{setup:'20'},weights:{setup:25},status:'paper_open',reason:'Guardian approved'};
p1.outcome_projection={tp_net_inr:'12.40',sl_net_inr:'-8.80'};
p1.entry_setup={status:'verified',label:'Range breakout',explanation:'Recorded range break',signal_ts:p1.opened-300,signal_close:'0.00104',entry_bar:p1.opened,range:{start:p1.opened-6300,end:p1.opened-300,high:'0.00103',low:'0.001'},series:[]};
const p2={...p1,allocation:null,outcome_projection:{tp_net_inr:'10.2',sl_net_inr:'2.1'},entry_setup:{status:'unavailable',reason:'Missing original lookback'},symbol:'B-AZTEC_USDT',side:-1,pnl:'-0.30',entry:'0.0081',stop:'0.0082',target:'0.0079'};
ctx.state={paper_policy_v2:true,paper_limits:{max_positions:2,remaining_margin_budget:'0'},positions:[p1,p2],market:[{symbol:'B-BTC_USDT'}],quotes:[{symbol:'B-UNHELD_USDT'}],orders:[{symbol:p1.symbol,state:'paper_open',bar:p1.opened,ts:p1.opened+300,reason:'Research signal <test>'}]};
vm.runInContext("navigate('positions')",ctx);
assert.equal(el('dashboard').hidden,false);
assert.equal(el('activeCount').textContent,'2/2 OPEN');
assert(el('activeSnapshotStatus').textContent.includes('remaining allocation'));
assert.equal(el('marketPanel').hidden,true);
assert.equal(el('activeWorkspace').hidden,false);
assert.deepEqual(el('symbol').options.map(o=>o.value),[p1.symbol,p2.symbol]);
assert.equal(el('symbol').value,p1.symbol);
assert.equal(el('symbol').disabled,false);
assert.equal(el('levelEntry').textContent,'$'+p1.entry);
assert.equal(el('tradeMargin').textContent,'₹200');
assert(el('selectedPositionDetails').innerHTML.includes('84.4/100')&&el('selectedPositionDetails').innerHTML.includes('20.0 / 25'));
assert(el('activePositionList').innerHTML.includes('Quality 84.4/100'));
assert.equal(el('tradeLeverage').textContent,'4x');
assert.equal(el('tradeTP').textContent,'+₹12.40');
assert.equal(el('tradeSL').textContent,'₹-8.80');
assert.equal(el('tradeSL').className,'red');
assert.equal(el('setupTitle').textContent,'Range breakout');
assert(el('setupLegend').textContent.includes('Range boundaries'));
assert(el('selectedPositionDetails').innerHTML.includes('Research signal &lt;test&gt;'));
assert(el('activePositionList').innerHTML.includes('LONG')&&el('activePositionList').innerHTML.includes('SHORT'));
assert(el('activePositionList').innerHTML.includes('Unrealized P&L'));
vm.runInContext("selectChartSymbol('B-AZTEC_USDT')",ctx);
assert.equal(el('symbol').value,p2.symbol);
assert.equal(el('levelTarget').textContent,'$'+p2.target);
assert.equal(el('tradeSL').className,'green');
assert.equal(el('setupExplanation').textContent,'Missing original lookback');
assert.equal(el('setupLegend').textContent,'');
assert(el('selectedPositionDetails').innerHTML.includes('SHORT'));
const loaded=ctx.loaded;
vm.runInContext("selectChartSymbol('B-UNHELD_USDT')",ctx);
assert.equal(el('symbol').value,p2.symbol);assert.equal(ctx.loaded,loaded);
ctx.state.positions=[p1];
vm.runInContext("syncSymbolPicker();renderActiveTrades()",ctx);
assert.equal(el('symbol').value,p1.symbol);assert.equal(el('symbol').disabled,true);
assert.equal(el('levelStop').textContent,'$'+p1.stop);
ctx.state.positions=[];
vm.runInContext("syncSymbolPicker();renderActiveTrades()",ctx);
assert.equal(el('tradingGrid').hidden,true);assert.equal(el('positionLevels').hidden,true);assert.equal(el('selectedPositionDetails').hidden,true);
assert(el('activePositionList').innerHTML.includes('No open paper positions'));
ctx.state.positions=[p2];
vm.runInContext("syncSymbolPicker();renderActiveTrades()",ctx);
assert.equal(el('tradingGrid').hidden,false);assert.equal(el('symbol').value,p2.symbol);
vm.runInContext("navigate('terminal')",ctx);
assert.equal(el('symbol').value,'B-ETH_USDT');assert(el('symbol').options.some(o=>o.value==='B-UNHELD_USDT'));
assert.equal(el('positionProjection').hidden,true);assert.equal(el('setupPanel').hidden,true);assert.equal(el('activeWorkspace').hidden,true);assert.equal(el('marketPanel').hidden,false);
vm.runInContext("navigate('positions')",ctx);
assert.equal(el('symbol').value,p2.symbol);assert.equal(el('symbol').options.length,1);
const lv=vm.runInContext("positionPlotLevels(state.positions[0])",ctx);
assert.equal(lv.length,3);
assert.equal(lv[2][0],0.0079);
ctx.p1=p1;ctx.p2=p2;ctx.candles=[{ts:p1.opened-300},{ts:p1.opened}];
assert(vm.runInContext("visibleEntrySetup(p1,'5m',candles,true,true)",ctx));
assert.equal(vm.runInContext("visibleEntrySetup(p1,'15m',candles,true,true)",ctx),null);
assert.equal(vm.runInContext("visibleEntrySetup(p2,'5m',candles,true,true)",ctx),null);
assert.equal(vm.runInContext("visibleEntrySetup(p1,'5m',[],true,true)",ctx),null);
assert.equal(vm.runInContext("visibleEntrySetup(p1,'5m',candles,false,true)",ctx),null);
const drawn=[];
ctx.line=(c,x,y,x2,y2,color,dash)=>drawn.push({color,y});
ctx.mockCanvas={beginPath(){},arc(){drawn.push('signal')},stroke(){},fillRect(){drawn.push('fill')},fillText(t){drawn.push(t)}};
vm.runInContext("drawEntrySetup(mockCanvas,p1.entry_setup,candles,i=>50+i*5,v=>100-v*10000,10,100,p1)",ctx);
assert(drawn.includes('Setup high')&&drawn.includes('Setup low')&&drawn.includes('Signal')&&drawn.includes('fill'));
ctx.trade={...p1,closed:p1.opened+2100,net:'-1.57',fees:'1.2',exit:'0.00104',reason:'Adaptive time exit <test>',hold_policy:'adaptive-horizon-v1'};
const cards=vm.runInContext("historyCards([trade])",ctx);
assert(cards.includes('35m')&&cards.includes('Adaptive time exit &lt;test&gt;')&&cards.includes('Adaptive 30–90m')&&cards.includes('₹-1.57'));
console.log('PASS: active-only selection, position switching, closure/reopening fallback, P&L/levels, escaped evidence, full-market restoration');
