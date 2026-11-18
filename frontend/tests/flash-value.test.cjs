const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const ts=require('typescript');
const code=ts.transpileModule(fs.readFileSync(path.join(__dirname,'../src/components/FlashValue.tsx'),'utf8'),{
  compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX}
}).outputText;
function cell(){
  let state,initialized=false,dirty=false;
  const react={useState(initial){if(!initialized){state=initial;initialized=true;}return [state,value=>{state=value;dirty=true;}];}};
  const jsx=(type,props,key)=>({type,props,key});
  const scope={exports:{},require:name=>name==='react'?react:{jsx,jsxs:jsx}};
  vm.runInNewContext(code,scope);
  return value=>{let result;let attempts=0;do{dirty=false;result=scope.exports.default({value,children:String(value)});assert.ok(++attempts<5);}while(dirty);return result;};
}
test('first observed value and insignificant displayed rounding do not flash',()=>{
  const render=cell();assert.equal(render(.5).props.className,'value-flash ');
  assert.equal(render(.50000001).props.className,'value-flash ');
});
test('increases and decreases highlight direction and consecutive changes restart the highlight',()=>{
  const render=cell();render(.5);
  const up=render(.51);assert.match(up.props.className,/tick-up/);
  const next=render(.52);assert.match(next.props.className,/tick-up/);assert.notEqual(next.key,up.key);
  assert.match(render(.49).props.className,/tick-down/);
});
test('unavailable or newly restored prices do not imply a rise or fall',()=>{
  const render=cell();render(.5);
  assert.equal(render(null).props.className,'value-flash ');
  assert.equal(render(.6).props.className,'value-flash ');
});
