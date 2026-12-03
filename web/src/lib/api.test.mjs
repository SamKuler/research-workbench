import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';
const source = await readFile(new URL('./api.ts', import.meta.url), 'utf8');
const { outputText } = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } });
const { api, ApiError } = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`);

async function withBrowser(run) {
  const originalFetch = globalThis.fetch, originalWindow = globalThis.window;
  const events = new EventTarget();
  globalThis.window = events;
  try { await run(events); }
  finally { globalThis.fetch = originalFetch; globalThis.window = originalWindow; }
}

test('cancelled error bodies cannot expire a later account session', () => withBrowser(async events => {
  const controller = new AbortController();
  let failBody, reading;
  const bodyStarted = new Promise(resolve => { reading = resolve; });
  let expirations = 0;
  events.addEventListener('session-expired', () => expirations++);
  globalThis.fetch = async () => ({ ok: false, status: 401, json: () => {
    reading();
    return new Promise((_, reject) => { failBody = reject; });
  } });
  const request = api('/projects/example/tokens', { signal: controller.signal });
  await bodyStarted;
  controller.abort();
  failBody(controller.signal.reason);
  await assert.rejects(request, error => error.name === 'AbortError');
  assert.equal(expirations, 0);
}));

test('active private 401 expires the session; public credential failures do not', () => withBrowser(async events => {
  let expirations = 0;
  events.addEventListener('session-expired', () => expirations++);
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: 'Invalid credentials' }), { status: 401 });
  await assert.rejects(api('/account'), error => error instanceof ApiError && error.status === 401);
  assert.equal(expirations, 1);
  await assert.rejects(api('/auth/login'), error => error instanceof ApiError && error.status === 401);
  assert.equal(expirations, 1);
}));
