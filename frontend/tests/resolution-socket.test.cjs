const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const code = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../src/hooks/usePositionsSocket.ts'), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;

function socketHook() {
  let cursor = 0, socket, cleanup;
  const values = [];
  const react = {
    useState(initial) { const index = cursor++; values[index] = initial; return [initial, value => { values[index] = typeof value === 'function' ? value(values[index]) : value; }]; },
    useRef(initial) { return {current:initial}; },
    useEffect(effect) { cleanup = effect(); },
  };
  class WebSocket {
    constructor() { socket = this; }
    close() {}
  }
  const sandbox = { exports: {}, require: name => name === 'react' ? react : { MARKET_WS_BASE: 'ws://test' },
    WebSocket, setTimeout: () => 1, clearTimeout: () => {} };
  vm.runInNewContext(code, sandbox);
  const api=sandbox.exports.usePositionsSocket();
  return { api, receive: data => socket.onmessage({ data: JSON.stringify(data) }), snapshot: () => values[0], cleanup: () => cleanup() };
}
const position = (id, opened_at = '2026-11-17T00:00:00') => ({ id, opened_at });

test('resolution immediately removes the position and rejects a stale in-flight snapshot', () => {
  const hook = socketHook();
  hook.receive({ type: 'snapshot', positions: [position(1), position(2)] });
  hook.receive({ type: 'positions_resolved', position_ids: [1], closed_at: '2026-11-18T01:00:00+00:00' });
  assert.equal(hook.snapshot().positions.length, 1);
  assert.equal(hook.snapshot().positions[0].id, 2);
  hook.receive({ type: 'snapshot', positions: [position(1), position(2)] });
  assert.equal(hook.snapshot().positions.length, 1);
  hook.cleanup();
});

test('resolution before the initial snapshot is remembered without blocking a later re-entry', () => {
  const hook = socketHook();
  hook.receive({ type: 'positions_resolved', position_ids: [1], closed_at: '2026-11-18T01:00:00Z' });
  hook.receive({ type: 'snapshot', positions: [position(1)] });
  assert.equal(hook.snapshot().positions.length, 0);
  hook.receive({ type: 'snapshot', positions: [position(1, '2026-11-18T02:00:00')] });
  assert.equal(hook.snapshot().positions.length, 1);
  hook.cleanup();
});

const livePosition = (id=1, token_id='held') => ({...position(id),token_id,entry_price:.4,shares:10,current_price:.4,pnl:0,pnl_pct:0});
const priceTick = (best_bid, seconds=0) => ({token_id:'held',best_bid,best_ask:best_bid+.01,spread:.01,fetched_at:new Date(Date.now()+seconds*1000).toISOString()});
test('fresh stream ticks update held-token marks and profit without altering quantities or creating positions',()=>{
  const hook=socketHook();hook.receive({type:'snapshot',positions:[livePosition()],pending_orders:[]});
  hook.receive({type:'position_prices',prices:[priceTick(.5),{...priceTick(.9),token_id:'not-owned'}]});
  const row=hook.snapshot().positions[0];assert.equal(row.current_price,.5);assert.ok(Math.abs(row.pnl-1)<1e-9);assert.ok(Math.abs(row.pnl_pct-.25)<1e-9);
  assert.equal(row.shares,10);assert.equal(hook.snapshot().positions.length,1);assert.equal(row.price_basis,'best_bid');hook.cleanup();
});
test('stale and out-of-order ticks cannot overwrite fresh prices; slow snapshots retain the stream mark',()=>{
  const hook=socketHook();hook.receive({type:'snapshot',positions:[livePosition()],pending_orders:[]});
  hook.receive({type:'position_prices',prices:[priceTick(.6)]});
  hook.receive({type:'position_prices',prices:[priceTick(.3,-2),priceTick(.2,-60)]});
  assert.equal(hook.snapshot().positions[0].current_price,.6);
  hook.receive({type:'snapshot',positions:[livePosition()],pending_orders:[]});assert.equal(hook.snapshot().positions[0].current_price,.6);hook.cleanup();
});
test('ticks arriving before first snapshot are retained, and resolved positions are never recreated by prices',()=>{
  const hook=socketHook();hook.receive({type:'position_prices',prices:[priceTick(.5)]});
  hook.receive({type:'snapshot',positions:[livePosition()],pending_orders:[]});assert.equal(hook.snapshot().positions[0].current_price,.5);
  hook.receive({type:'positions_resolved',position_ids:[1],closed_at:'2026-11-18T01:00:00Z'});
  hook.receive({type:'position_prices',prices:[priceTick(.6)]});assert.equal(hook.snapshot().positions.length,0);hook.cleanup();
});
test('confirmed replacement appears immediately and a delayed snapshot cannot restore the original order',()=>{
  const hook=socketHook();const old={id:1,status:'OPEN',current_price:.6};
  hook.receive({type:'snapshot',positions:[],pending_orders:[old]});
  hook.api.acknowledgeOrder(1,{id:2,status:'OPEN',price:.5,size:5});
  assert.equal(hook.snapshot().pending_orders[0].id,2);assert.equal(hook.snapshot().pending_orders[0].current_price,.6);
  hook.receive({type:'snapshot',positions:[],pending_orders:[old,{id:2,status:'OPEN'}]});assert.equal(hook.snapshot().pending_orders.length,1);assert.equal(hook.snapshot().pending_orders[0].id,2);hook.cleanup();
});
