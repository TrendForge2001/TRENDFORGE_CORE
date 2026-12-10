const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('../frontend/node_modules/typescript');
const code = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../frontend/src/lib/trading-desk.ts'), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const mod = { exports: {} };
new Function('exports', code)(mod.exports);
const { entryState, explain, jobActive } = mod.exports;
const auto = { enabled: true, worker_running: true, blockers: [] };
const ready = { kill_switch: false, entry_storage_policy: { entry_allowed: true }, automatic_monitor: { running: true } };
const session = { entry_window_open: true, entry_hours: '09:30–14:45 IST' };
test('missing health evidence never appears ready', () => {
  assert.equal(entryState(auto, session, undefined).label, 'Status unavailable');
  assert.equal(entryState(auto, session, { kill_switch: false }).tone, 'danger');
});
test('kill switch, occupied slots and closed entry hours have specific actions', () => {
  assert.equal(entryState(auto, session, { ...ready, kill_switch: true }).label, 'Entries stopped');
  assert.match(entryState({ ...auto, blockers: ['maximum_open_positions_reached'] }, session, ready).detail, /occupied/);
  assert.equal(entryState(auto, { ...session, entry_window_open: false }, ready).label, 'Waiting for market hours');
});
test('enabled is distinguished from ready, and unknown blockers stay visible', () => {
  assert.equal(entryState({ ...auto, enabled: false }, session, ready).label, 'Automation off');
  assert.equal(entryState(auto, session, ready).label, 'Ready for qualifying entries');
  assert.equal(explain('new_guard_reason'), 'new guard reason');
});
test('paused and completed jobs are not shown as actively scanning', () => {
  assert(jobActive({ status: 'running' }));
  assert(!jobActive({ status: 'paused' }));
  assert(!jobActive({ status: 'completed' }));
});
