const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { webcrypto } = require('node:crypto');
const ts = require('typescript');

const source = fs.readFileSync(path.join(__dirname, '../src/api/client.ts'), 'utf8');
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
} }).outputText;

function load(fetch, values = new Map(), failWrite = false) {
  const sandbox = {
    exports: {}, fetch, AbortController, setTimeout, clearTimeout,
    // Deliberately omit randomUUID, matching LAN HTTP browser contexts.
    crypto: { getRandomValues: (bytes) => webcrypto.getRandomValues(bytes) },
    localStorage: {
      getItem: (key) => values.get(key) ?? null,
      setItem: (key, value) => { if (failWrite) throw new Error('Storage unavailable'); values.set(key, String(value)); },
    },
  };
  vm.runInNewContext(code, sandbox);
  return { ...sandbox.exports, values };
}
const response = (status, value) => ({ status, ok: status >= 200 && status < 300, json: async () => value });
const order = { side: 'buy', condition_id: 'condition', token_id: 'token', question: 'Question',
  outcome: 'Yes', order_type: 'limit', shares: 5, limit_price: 0.4, confirm: true };

test('LAN HTTP generates a secure ID before sending a submission', async () => {
  let sent;
  const app = load(async (url, options) => {
    sent = JSON.parse(options.body);
    assert.ok(app.values.size > 0);
    return response(200, { pending: true, id: 1, submission_status: 'COMPLETED' });
  });
  await app.api.openPosition(order);
  assert.match(sent.request_id, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
});

test('storage failure prevents any request from being sent', async () => {
  let calls = 0;
  const app = load(async () => { calls++; }, new Map(), true);
  await assert.rejects(app.api.openPosition(order), /No order was sent/);
  assert.equal(calls, 0);
});

test('rapid duplicate calls share one identity and do not submit while checking', async () => {
  let release;
  let posts = 0;
  const app = load(async (url, options = {}) => {
    if (!options.method) return response(200, { status: 'SUBMITTING' });
    posts++;
    return new Promise((resolve) => { release = () => resolve(response(200, { pending: true, id: 1, submission_status: 'COMPLETED' })); });
  });
  const first = app.api.openPosition(order);
  await assert.rejects(app.api.openPosition(order), (error) => error instanceof app.SubmissionPendingError);
  assert.equal(posts, 1);
  release();
  await first;
});

test('lost response survives browser reload and retries the same saved identity', async () => {
  const values = new Map();
  const ids = [];
  const completed = new Map();
  let exchangeWrites = 0;
  const backend = async (url, options = {}) => {
    if (!options.method) return response(200, { status: 'COMPLETED' });
    const input = JSON.parse(options.body);
    ids.push(input.request_id);
    if (completed.has(input.request_id)) return response(200, completed.get(input.request_id));
    exchangeWrites++;
    completed.set(input.request_id, { pending: true, id: 1, submission_status: 'COMPLETED' });
    throw new Error('Response lost after the exchange accepted');
  };
  const first = load(backend, values);
  await assert.rejects(first.api.openPosition(order), (error) => error instanceof first.SubmissionPendingError);
  const restarted = load(backend, values);
  const result = await restarted.api.openPosition(order);
  assert.equal(result.id, 1);
  assert.equal(ids.length, 2);
  assert.equal(ids[0], ids[1]);
  assert.equal(exchangeWrites, 1);
});

test('uncertain outcome is checked without sending another submission', async () => {
  let posts = 0;
  const app = load(async (url, options = {}) => {
    if (!options.method) return response(200, { status: 'UNCERTAIN' });
    posts++;
    return response(202, { submission_status: 'CHECKING' });
  });
  for (let i = 0; i < 2; i++) {
    await assert.rejects(app.api.openPosition(order), (error) => error instanceof app.SubmissionPendingError);
  }
  assert.equal(posts, 1);
});

test('separate confirmed submissions get distinct identities', async () => {
  const ids = [];
  const app = load(async (url, options) => {
    ids.push(JSON.parse(options.body).request_id);
    return response(200, { pending: true, id: ids.length, submission_status: 'COMPLETED' });
  });
  await app.api.openPosition(order);
  await app.api.openPosition(order);
  assert.notEqual(ids[0], ids[1]);
});

test('read-only reference checking never invokes a write', async () => {
  const methods = [];
  const app = load(async (url, options = {}) => {
    methods.push(options.method ?? 'GET');
    return response(200, { request_id: 'test-reference', status: 'UNCERTAIN' });
  });
  await app.api.submission('test-reference');
  assert.deepEqual(methods, ['GET']);
});


test('a lost request remains visible after reload even before the server records it', async () => {
  const values = new Map();
  const first = load(async () => { throw new Error('Network unavailable'); }, values);
  await assert.rejects(first.api.openPosition(order), (error) => error instanceof first.SubmissionPendingError);
  const restarted = load(async () => response(404, { detail: 'Not found' }), values);
  const references = restarted.api.savedSubmissionReferences();
  assert.equal(references.length, 1);
  assert.equal(references[0].status, 'CHECKING');
  assert.equal(references[0].question, 'Question');
  assert.ok(references[0].request_id);
});

test('execution history uses paginated reads and safely encodes order references', async () => {
  const calls = [];
  const app = load(async (url, options = {}) => {
    calls.push({ url, method: options.method ?? 'GET' });
    return response(200, {});
  });
  await app.api.executions(50);
  await app.api.executionFills('order/reference');
  assert.ok(calls[0].url.endsWith('/api/executions?limit=50&offset=50'));
  assert.ok(calls[1].url.endsWith('/api/executions/order%2Freference/fills'));
  assert.deepEqual(calls.map((call) => call.method), ['GET', 'GET']);
});

test('fill refresh cannot submit an order or create a saved submission identity', async () => {
  const calls = [];
  const app = load(async (url, options = {}) => {
    calls.push({ url, method: options.method, body: options.body });
    return response(200, { status: 'requested' });
  });
  await app.api.syncExecutions();
  assert.equal(calls.length, 1);
  assert.ok(calls[0].url.endsWith('/api/executions/sync'));
  assert.equal(calls[0].method, 'POST');
  assert.deepEqual(JSON.parse(calls[0].body), {});
  assert.equal(app.values.size, 0);
});
