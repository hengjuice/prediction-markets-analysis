// Transpile a TypeScript module and its relative imports into one vm context.
// The sandbox supplies browser globals (fetch, localStorage, crypto, ...), and
// non-relative imports resolve through `external` (e.g. { react: fakeReact }).
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

function loadTs(entry, sandbox = {}, external = {}) {
  const context = vm.createContext(sandbox);
  const cache = new Map();
  function resolve(from, request) {
    const base = path.resolve(path.dirname(from), request);
    for (const candidate of [base, `${base}.ts`, `${base}.tsx`, path.join(base, 'index.ts')]) {
      if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) return candidate;
    }
    throw new Error(`Cannot resolve ${request} from ${from}`);
  }
  function load(file) {
    if (cache.has(file)) return cache.get(file).exports;
    const module = { exports: {} };
    cache.set(file, module);
    const output = ts.transpileModule(fs.readFileSync(file, 'utf8'), { fileName: file, compilerOptions: {
      module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
    } }).outputText;
    const wrapper = vm.runInContext(`(function (exports, require, module) {${output}\n})`, context, { filename: file });
    wrapper(module.exports, (request) => {
      if (request.startsWith('.')) return load(resolve(file, request));
      if (request in external) return external[request];
      throw new Error(`Unexpected import ${request} in ${file}`);
    }, module);
    return module.exports;
  }
  return load(path.resolve(entry));
}

module.exports = { loadTs };
