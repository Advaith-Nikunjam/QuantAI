const assert=require('assert'), fs=require('fs'), path=require('path');
require('../frontend/ml-research.js');
const runs=['wave2-2026','pilot-2025'].map(id=>{
 const base=path.join(__dirname,'../research_lab/results',id),read=s=>JSON.parse(fs.readFileSync(base+s,'utf8'));
 const m=read('-manifest.json'),report=read('-report.json');
 return {id,title:id,report,symbols:m.requested_symbols,months:m.requested_months,archive_count:m.records.length,candles:m.records.reduce((n,r)=>n+r.rows,0),missing_bars:0,manifest_sha256:report.source_manifest_sha256};
});
const data={execution:'research_only',model_order_authority:false,runs,unavailable:[]};
const render=QuantMLResearch.render;
let html=render(data,'wave2-2026');
for(const x of ['No model approved','1,590','-25.97 bps','90','XGBoost','LightGBM','Not passed'])assert(html.includes(x),x);
html=render(data,'pilot-2025');
for(const x of ['2,338','-26.45 bps','Logistic regression','0.600'])assert(html.includes(x),x);
assert(render(data,'', '<script>').includes('&lt;script&gt;'));
assert(render({...data,model_order_authority:true}).includes('Results hidden'));
assert(render({...data,runs:[],unavailable:[{title:'Wave',reason:'Missing report'}]}).includes('Missing report'));
console.log('ML research rendering passed');
