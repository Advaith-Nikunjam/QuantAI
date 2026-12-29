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
vm.createContext(ctx);vm.runInContext(functions+nav+plot,ctx);
const p1={symbol:'B-GUN_USDT',side:1,leverage:4,entry:'0.00105',stop:'0.00104',target:'0.00107',mark:'0.00106',qty:'180',fx:'100',margin:'200',entry_fee:'0.65',pnl:'1.23',opened:1790000000,mark_time:1790000300,mark_source:'public mark price'};
const p2={...p1,symbol:'B-AZTEC_USDT',side:-1,pnl:'-0.30',entry:'0.0081',stop:'0.0082',target:'0.0079'};
ctx.state={positions:[p1,p2],market:[{symbol:'B-BTC_USDT'}],quotes:[{symbol:'B-UNHELD_USDT'}],orders:[{symbol:p1.symbol,state:'paper_open',bar:p1.opened,ts:p1.opened+300,reason:'Research signal <test>'}]};
vm.runInContext("navigate('positions')",ctx);
assert.equal(el('dashboard').hidden,false);
assert.equal(el('marketPanel').hidden,true);
assert.equal(el('activeWorkspace').hidden,false);
assert.deepEqual(el('symbol').options.map(o=>o.value),[p1.symbol,p2.symbol]);
assert.equal(el('symbol').value,p1.symbol);
assert.equal(el('symbol').disabled,false);
assert.equal(el('levelEntry').textContent,'$'+p1.entry);
assert(el('selectedPositionDetails').innerHTML.includes('Research signal &lt;test&gt;'));
assert(el('activePositionList').innerHTML.includes('LONG')&&el('activePositionList').innerHTML.includes('SHORT'));
assert(el('activePositionList').innerHTML.includes('Unrealized P&L'));
vm.runInContext("selectChartSymbol('B-AZTEC_USDT')",ctx);
assert.equal(el('symbol').value,p2.symbol);
assert.equal(el('levelTarget').textContent,'$'+p2.target);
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
assert.equal(el('activeWorkspace').hidden,true);assert.equal(el('marketPanel').hidden,false);
vm.runInContext("navigate('positions')",ctx);
assert.equal(el('symbol').value,p2.symbol);assert.equal(el('symbol').options.length,1);
const lv=vm.runInContext("positionPlotLevels(state.positions[0])",ctx);
assert.equal(lv.length,3);
assert.equal(lv[2][0],0.0079);
console.log('PASS: active-only selection, position switching, closure/reopening fallback, P&L/levels, escaped evidence, full-market restoration');
