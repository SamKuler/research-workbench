import test from 'node:test';
import assert from 'node:assert/strict';
import { createAutosaveQueue } from './autosaveQueue.ts';

const turn = () => new Promise(resolve => setImmediate(resolve));
function deferred() { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; }

test('debounces input and serializes the newest snapshot behind an in-flight save', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let value = 0, saved = 0;
  const calls = [];
  const first = deferred();
  const queue = createAutosaveQueue({ hasChanges: () => value !== saved, save: async () => {
    const snapshot = value; calls.push(snapshot);
    if (calls.length === 1) await first.promise;
    saved = snapshot; return true;
  }});
  value = 1; queue.changed(); t.mock.timers.tick(1100);
  value = 2; queue.changed(); t.mock.timers.tick(1199);
  assert.deepEqual(calls, []);
  t.mock.timers.tick(1); assert.deepEqual(calls, [2]);
  value = 3; queue.changed(); value = 4; queue.changed(); t.mock.timers.tick(1200);
  assert.deepEqual(calls, [2]); first.resolve(); await turn();
  assert.deepEqual(calls, [2, 4]); assert.equal(saved, 4);
  queue.cancel();
});

test('failed save pauses automatic retries until an explicit retry', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let calls = 0, succeeds = false;
  const queue = createAutosaveQueue({ hasChanges: () => true, save: async () => { calls++; return succeeds; } });
  assert.equal(await queue.flush(), false);
  queue.changed(); t.mock.timers.tick(1200); await turn();
  assert.equal(calls, 1); assert.equal(await queue.flush(), false);
  succeeds = true; assert.equal(await queue.flush(true), true); assert.equal(calls, 2);
  queue.cancel();
});

test('cancelled document sessions do not send queued saves', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let calls = 0;
  const queue = createAutosaveQueue({ hasChanges: () => true, save: async () => { calls++; return true; } });
  queue.changed(); queue.cancel(); t.mock.timers.tick(1200); await turn();
  assert.equal(calls, 0); assert.equal(await queue.flush(true), false);
});
