const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const ts=require('typescript');
const code=ts.transpileModule(fs.readFileSync(path.join(__dirname,'../src/components/OpenPositionModal.tsx'),'utf8'),{
 compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX}
}).outputText;
function ticket(){
 let cursor=0;const states=[];let submitted;
 const react={useState(initial){const index=cursor++;if(!(index in states))states[index]=typeof initial==='function'?initial():initial;return[states[index],value=>states[index]=value];},useEffect(){}};
 const jsx=(type,props)=>({type,props});
 const scope={exports:{},require:name=>{
  if(name==='react')return react;
  if(name==='react/jsx-runtime')return {jsx,jsxs:jsx};
  if(name.includes('useDialog'))return {useDialog:()=>({current:null})};
  if(name.includes('useQuote'))return {useQuote:()=>({quote:null,loading:false,error:null})};
  if(name.includes('orderDurationRules'))return {initialExpiry:()=>'',expiryValid:()=>true};
  return {__esModule:true,default:name.split('/').pop(),api:{}};
 }};
 vm.runInNewContext(code,scope);
 const props={market:{question:'Question'},outcome:{question:'Question',outcome:'Yes',token_id:'token',price:.5},defaultStake:5,defaultStopLoss:.2,defaultTakeProfit:.5,busy:false,error:null,onConfirm:value=>submitted=value,onCancel(){}};
 function find(node,predicate){if(!node||typeof node!=='object')return;if(Array.isArray(node)){for(const item of node){const found=find(item,predicate);if(found)return found;}return;}if(predicate(node))return node;return find(node.props?.children,predicate);}
 function render(){cursor=0;const tree=scope.exports.default(props);return{protection:find(tree,n=>n.type==='ProtectionFields').props,submit:find(tree,n=>n.type==='button'&&n.props.className==='btn btn-danger').props};}
 return {render,submitted:()=>submitted};
}
test('all three protections can be off without requiring the hidden numeric fields',()=>{
 const app=ticket();let view=app.render();assert.equal(view.protection.stopEnabled,true);assert.equal(view.protection.profitEnabled,true);assert.equal(view.protection.trail,'');
 view.protection.onStopLoss('');view.protection.onTakeProfit('');view.protection.onStopEnabled(false);view.protection.onProfitEnabled(false);
 view=app.render();assert.equal(view.submit.disabled,false);view.submit.onClick();const result=app.submitted();
 assert.equal(result.stopLossEnabled,false);assert.equal(result.takeProfitEnabled,false);assert.equal(result.stopLoss,undefined);assert.equal(result.takeProfit,undefined);assert.equal(result.trailingStop,undefined);
});
test('a standalone trailing stop sends its percentage while both fixed exits remain disabled',()=>{
 const app=ticket();let view=app.render();view.protection.onStopEnabled(false);view.protection.onProfitEnabled(false);view.protection.onTrail('5');
 view=app.render();assert.equal(view.submit.disabled,false);view.submit.onClick();assert.equal(app.submitted().trailingStop,.05);assert.equal(app.submitted().stopLossEnabled,false);assert.equal(app.submitted().takeProfitEnabled,false);
});
