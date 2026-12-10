const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const ts = require('../frontend/node_modules/typescript');
const code = ts.transpileModule(fs.readFileSync('frontend/src/lib/net-volume.ts', 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const mod = { exports: {} };
new Function('exports', code)(mod.exports);
const { netVolume } = mod.exports;
test('Net Volume has the same sign convention as the strategy', () => {
  assert.equal(netVolume({open: 10, close: 11, volume: 250}), 250);
  assert.equal(netVolume({open: 11, close: 10, volume: 250}), -250);
  assert.equal(netVolume({open: 10, close: 10, volume: 250}), 0);
});
test('invalid or absent observations stay unavailable', () => {
  for (const volume of [null, undefined, NaN, Infinity, -1]) {
    assert.equal(netVolume({open: 10, close: 11, volume}), undefined);
  }
  assert.equal(netVolume({open: NaN, close: 11, volume: 250}), undefined);
});
