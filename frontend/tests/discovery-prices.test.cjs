const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const ts=require('typescript');
const code=ts.transpileModule(fs.readFileSync(path.join(__dirname,'../src/hooks/discoveryQuotes.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const scope={exports:{}};vm.runInNewContext(code,scope);
const {mergeDiscoveryQuotes:merge,markDiscoveryMarket:mark}=scope.exports;
const now=Date.now(),allowed=new Set(['111','222']);
const quote=(token_id,price,age=0,source='websocket')=>({token_id,price,price_basis:'midpoint',source,fetched_at:new Date(now-age).toISOString(),best_bid:price-.01,best_ask:price+.01});
const market={id:'market',outcomes:[{token_id:'111',condition_id:'condition',outcome:'Yes',price:.1},{token_id:'222',condition_id:'condition',outcome:'No',price:.9}]};
test('both displayed outcomes use their exact current token, and ticket terms receive those prices',()=>{
 const rows=merge({},[quote('111',.45),quote('222',.54),quote('333',.8)],allowed,undefined,now);
 const result=mark(market,rows,now);assert.equal(result.outcomes[0].price,.45);assert.equal(result.outcomes[1].price,.54);assert.equal(result.outcomes[1].token_id,'222');assert.equal(result.outcomes[1].condition_id,'condition');assert.equal(result.outcomes[1].price_source,'websocket');assert.equal(market.outcomes[0].price,.1);
});
test('late REST and old/out-of-order or invalid stream values cannot overwrite newer prices',()=>{
 let rows=merge({},[quote('111',.5)],allowed,undefined,now);
 rows=merge(rows,[quote('111',.3,1000),quote('111',NaN),quote('333',.9),quote('111',.2,60000)],allowed,undefined,now);
 rows=merge(rows,[quote('111',.4,-100,'rest')],allowed,now-1000,now+100);
 assert.equal(rows['111'].price,.5);
});
test('quiet-stream outcomes accept current polling quotes after the freshness window',()=>{
 let rows=merge({},[quote('111',.5)],allowed,undefined,now);
 rows=merge(rows,[quote('111',.4,-16000,'rest')],allowed,now+15000,now+16000);
 assert.equal(rows['111'].price,.4);assert.equal(rows['111'].source,'rest');
});
test('old prices and initial estimates are labelled rather than pretending to be live',()=>{
 assert.equal(mark(market,{},now).outcomes[0].price_source,'estimate');
 const rows=merge({},[quote('111',.5)],allowed,undefined,now);
 assert.equal(mark(market,rows,now+21000).outcomes[0].price_source,'stale');
});
test('an explicitly unavailable order book does not resurrect the initial Gamma price',()=>{
 const row={...quote('111',.5),price:null,price_basis:'unavailable'};
 const marked=mark(market,merge({},[row],allowed,undefined,now),now);
 assert.equal(marked.outcomes[0].price,null);assert.equal(marked.outcomes[0].price_source,'unavailable');
});

test('a delayed stream event does not suppress a more recent polling result',()=>{
 let rows=merge({},[quote('111',.5,22000)],allowed,undefined,now);
 rows=merge(rows,[quote('111',.6,0,'rest')],allowed,now-1000,now);
 assert.equal(rows['111'].price,.6);assert.equal(rows['111'].source,'rest');
});
