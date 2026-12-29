// Browser-independent rendering-logic smoke test. Run: node tests/test_frontend_header.js
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const src=fs.readFileSync(path.join(__dirname,'../frontend/app.js'),'utf8');
const snippet=src.slice(src.indexOf('function setMarketTime('),src.indexOf('function render(){'));
const ids=['symbol','coinIcon','marketPrice','coinName','priceType','markTime','candleTime'];
const el=Object.fromEntries(ids.map(id=>[id,{textContent:'',value:'',classList:{toggle(){}},removeAttribute(k){delete this[k]}}]));
el.symbol.value='B-BTC_USDT';
const now=Math.floor(Date.now()/1000),bar=now-300;
const ctx={Date,Number,$:id=>el[id],pair:s=>s.replace(/^B-/,'').replace('_','/'),price:x=>x==null?'—':'$'+x,chartSymbol:'B-BTC_USDT',chartFrame:'5m',frame:'5m',bars:[{ts:bar,close:'48600'}],state:{source:'coindcx',quotes:[{symbol:'B-BTC_USDT',mark:'48740.70',ts:now}]}};
vm.createContext(ctx);vm.runInContext(snippet+'\nshowPrice();',ctx);
assert.equal(el.marketPrice.textContent,'$48740.70');assert.equal(el.priceType.textContent,'Public mark price');assert.notEqual(el.markTime.textContent,'—');assert.notEqual(el.candleTime.textContent,'—');
assert.equal(el.markTime.dateTime,new Date(now*1000).toISOString());
ctx.state.quotes[0].ts-=31;vm.runInContext('showPrice()',ctx);assert.equal(el.priceType.textContent,'Completed candle close');assert.equal(el.markTime.textContent,'—');assert.equal(el.marketPrice.textContent,'$48600');
ctx.frame='15m';vm.runInContext('showPrice()',ctx);assert.equal(el.candleTime.textContent,'—');assert.equal(el.marketPrice.textContent,'—');
el.symbol.value='B-ETH_USDT';ctx.state.quotes=[{symbol:'B-ETH_USDT',mark:'3000',ts:now}];vm.runInContext('showPrice()',ctx);assert.equal(el.marketPrice.textContent,'$3000');assert.equal(el.coinIcon.textContent,'ET');assert.equal(el.candleTime.textContent,'—');
console.log('PASS fresh mark, stale mark fallback, separate candle timestamps, symbol/timeframe change');
