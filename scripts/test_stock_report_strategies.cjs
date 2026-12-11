const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const ts = require('../frontend/node_modules/typescript');
const code = ts.transpileModule(fs.readFileSync('frontend/src/lib/stock-report-strategies.ts', 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const mod = { exports: {} }; new Function('exports', code)(mod.exports);
const { reportStrategies, reportStrategy } = mod.exports;
const short = 'tf_netvol_ema_rsi_pivot', long = 'tf_netvol_long_term';
const catalog = {version:'current',stock_report_defaults:{short_term:short,long_term:long},strategies:[{strategy_id:short,scanner:true,horizons:['short_term']},{strategy_id:long,scanner:true,horizons:['long_term']}]};
test('each horizon exposes and selects its own Net Volume strategy', () => {
  assert.equal(reportStrategy(catalog,'short_term'),short);
  assert.equal(reportStrategy(catalog,'long_term'),long);
  assert.deepEqual(reportStrategies(catalog,'long_term').map(r=>r.strategy_id),[long]);
});
test('a stale short-term selection or default cannot win in the long-term horizon', () => {
  const stale={...catalog,stock_report_defaults:{short_term:short,long_term:short}};
  assert.equal(reportStrategy(stale,'long_term',short),long);
});
test('legacy single-strategy catalogs never advertise the short strategy as long term', () => {
  const legacy={...catalog,strategies:[{strategy_id:short,scanner:true,horizons:['short_term','long_term']}]};
  assert.deepEqual(reportStrategies(legacy,'long_term'),[]);
  assert.equal(reportStrategy(legacy,'long_term'), '');
});
