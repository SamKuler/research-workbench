import test, { before, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../../', import.meta.url));
let server, browser, page, base;
let handler, requests;
const fixture = (id, revision = 7, unit = 'ms') => ({
  id, project_id: 'synthetic-project', run_id: 'synthetic-run', key: `synthetic-${id}`,
  title: `合成结果 ${id}`, kind: 'metrics', revision, status: 'completed', created_at: '2026-01-02T12:00:00Z',
  payload: { values: { latency: revision, zero: 0, missing: null }, units: { latency: unit }, directions: { latency: 'minimize' } },
  metrics: {}, counts: {}, source_config: { metadata: { description: '合成测量说明', limitations: ['合成样本范围有限'], case_notes: ['合成案例单独记录'], sources: [{ title: '合成汇报', date: '2026-01-02', slides: [5, 6] }] } },
});
const response = data => ({ status: 200, contentType: 'application/json', body: JSON.stringify(data) });
before(async () => {
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '0'], { cwd: web, stdio: ['ignore', 'pipe', 'pipe'] });
  await Promise.race([new Promise((resolve, reject) => { server.stdout.on('data', data => { const match = String(data).match(/http:\/\/127\.0\.0\.1:\d+/); if (match) { base = match[0]; resolve(); } }); server.stderr.pipe(process.stderr); server.once('exit', code => reject(new Error(`Vite exited ${code}`))); }), new Promise((_, reject) => setTimeout(() => reject(new Error('Vite did not start')), 20000).unref())]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL, headless: true });
});
after(async () => { await page?.close(); await browser?.close(); if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); } });
beforeEach(async () => {
  await page?.close();
  page = await browser.newPage({ viewport: { width: 1100, height: 850 } });
  page.setDefaultTimeout(8000);
  requests = [];
  handler = url => response(url.pathname.endsWith('/versions') ? [7, 3, 2].map(revision => ({ revision, created_at: '2026-01-02T12:00:00Z', status: 'completed' })) : fixture(url.pathname.split('/').at(-1), Number(url.searchParams.get('revision') || 7)));
  await page.route('**/api/results/**', async route => { const url = new URL(route.request().url()); requests.push(url.pathname + url.search); await route.fulfill(await handler(url)); });
  await page.route('**/__result_reading.html', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app" style="padding:24px;max-width:1000px;margin:auto"></div><script type="module">
    import {createApp,h,reactive,nextTick} from '/node_modules/.vite/deps/vue.js';
    import {createRouter,createMemoryHistory} from '/node_modules/.vite/deps/vue-router.js';
    import ResultCard from '/src/components/ResultCard.vue';
    import ResultComparison from '/src/components/ResultComparison.vue';
    import RunComparison from '/src/components/RunComparison.vue';
    import '/src/style.css';
    let app;
    window.mount = async (kind, props) => { app?.unmount(); window.state = reactive(props); window.loaded=[]; const router=createRouter({history:createMemoryHistory(), routes:[{path:'/:pathMatch(.*)*',component:{render:()=>null}}]}); app=createApp({render:()=>h(kind==='card'?ResultCard:kind==='runs'?RunComparison:ResultComparison,{...window.state,onLoaded:r=>window.loaded.push(r?.id+':'+r?.revision)})}); app.use(router).mount('#app'); await nextTick(); };
  </script></body></html>` }));
  await page.goto(`${base}/__result_reading.html`);
  await page.waitForFunction(() => !!window.mount);
  await page.clock.install();
});
const mount = (kind, props) => page.evaluate(({ kind, props }) => window.mount(kind, props), { kind, props });
const waitResult = title => page.getByText(title, { exact: true }).first().waitFor();
const choose = async (container, revision) => { await container.getByRole('combobox').click(); await page.getByRole('option', { name: new RegExp(`固定 v${revision} ·`) }).click(); };

test('embedded fixed results retain provenance and export the displayed revision without polling', async () => {
  await mount('card', { resultId: 'A', revision: 3, embedded: true, allowVersionSelection: false });
  await waitResult('合成结果 A');
  assert.equal(await page.locator('.result-card').evaluate(el => getComputedStyle(el).borderWidth), '0px');
  assert.equal(await page.getByRole('link', { name: '打开详情' }).getAttribute('href'), '/projects/synthetic-project/results/A?revision=3');
  await page.getByText('来源与导出', { exact: true }).click();
  assert.ok((await page.getByRole('link', { name: '导出 JSON' }).getAttribute('href')).endsWith('revision=3'));
  await page.locator('.result-sources').getByText('合成汇报', { exact: true }).waitFor();
  assert.match(await page.locator('.result-sources').textContent(), /第 5、6 页/);
  await page.getByText('结果说明', { exact: true }).click();
  await page.locator('.result-notes').getByText('合成样本范围有限', { exact: true }).waitFor();
  await page.locator('.result-notes').getByText('合成案例单独记录', { exact: true }).waitFor();
  if (process.env.RESULTS_SCREENSHOT_DIR) {
    await page.screenshot({path: `${process.env.RESULTS_SCREENSHOT_DIR}/shell-embedded-desktop.png`, fullPage: true});
    await page.setViewportSize({width:390,height:844});
    await page.screenshot({path: `${process.env.RESULTS_SCREENSHOT_DIR}/shell-embedded-mobile.png`, fullPage: true});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }
  await page.clock.fastForward(15000);
  assert.equal(requests.filter(path => path.startsWith('/api/results/A?')).length, 1);
});

test('live refresh preserves displayed data on transient failure, and clears inaccessible data', async () => {
  await mount('card', { resultId: 'A' });
  await waitResult('合成结果 A');
  handler = () => ({ status: 503, contentType: 'application/json', body: '{"detail":"合成短暂故障"}' });
  await page.clock.fastForward(5000);
  await page.getByRole('status').filter({ hasText: '更新失败' }).waitFor();
  assert.equal(await page.locator('.result-content').count(), 1);
  handler = () => ({ status: 404, contentType: 'application/json', body: '{"detail":"Not found"}' });
  await page.clock.fastForward(5000);
  await page.getByRole('alert').filter({ hasText: '已删除或当前不可用' }).waitFor();
  assert.equal(await page.locator('.result-content').count(), 0);
  assert.equal(await page.locator('.result-card').getAttribute('aria-busy'), 'false');
});

test('result identity switches isolate late responses and enforce project scope', async () => {
  let release;
  handler = url => url.pathname.endsWith('/A') ? new Promise(resolve => { release = () => resolve(response(fixture('A'))); }) : response(fixture('B'));
  const requested = page.waitForRequest('**/api/results/A');
  await mount('card', { resultId: 'A' });
  await requested;
  await page.evaluate(() => { window.state.resultId = 'B'; });
  await waitResult('合成结果 B');
  const responded = page.waitForResponse('**/api/results/A');
  release();
  await responded;
  assert.equal(await page.getByText('合成结果 A', { exact: true }).count(), 0);
  assert.equal(await page.locator('.result-card > header strong').textContent(), '合成结果 B');
  await page.evaluate(() => { window.state.projectId = 'different-project'; });
  await page.getByRole('alert').filter({ hasText: '此结果不属于当前项目' }).waitFor();
  assert.equal(await page.locator('.result-content').count(), 0);
});

test('card version selection and exports use the same revision and reset on a new result', async () => {
  await mount('card', { resultId: 'A' });
  await waitResult('合成结果 A');
  await page.getByText('版本历史', { exact: true }).click();
  await page.locator('select option[value="2"]').first().waitFor({ state: 'attached' });
  await choose(page.locator('.result-card'), 2);
  await page.getByText('固定 v2', { exact: true }).waitFor();
  await page.getByText('来源与导出', { exact: true }).click();
  assert.ok((await page.getByRole('link', { name: '导出 JSON' }).getAttribute('href')).endsWith('revision=2'));
  await page.evaluate(() => { window.state.resultId = 'B'; });
  await waitResult('合成结果 B');
  assert.ok(requests.includes('/api/results/B'));
  assert.ok(!requests.some(path => path.startsWith('/api/results/B?')));
  await page.getByText('来源与导出', { exact: true }).click();
  assert.ok((await page.getByRole('link', { name: '导出 JSON' }).getAttribute('href')).endsWith('revision=7'));
});

test('comparison loads independently, aligns key and unit, and shares selected data with expanded content', async () => {
  handler = url => response(url.pathname.endsWith('/versions') ? [7, 2].map(revision => ({ revision, created_at: '2026-01-02T12:00:00Z', status: 'completed' })) : fixture(url.pathname.split('/').at(-1), Number(url.searchParams.get('revision') || 7), url.pathname.endsWith('/B') ? 's' : 'ms'));
  await mount('comparison', { resultIds: ['A', 'B'] });
  await page.locator('.comparison-table thead th').filter({ hasText: '合成结果 B' }).waitFor();
  assert.equal(await page.locator('.result-content').count(), 0);
  const latencyRows = await page.locator('.comparison-table tbody tr').filter({ hasText: 'latency' }).allTextContents();
  assert.equal(latencyRows.length, 2);
  assert.ok(latencyRows.some(text => text.includes('ms')));
  assert.ok(latencyRows.some(text => text.includes('s')));
  const first = page.locator('.comparison-result').first();
  await first.getByText('选择版本', { exact: true }).click();
  await page.locator('select option[value="2"]').first().waitFor({ state: 'attached' });
  await choose(first, 2);
  await first.locator('header').filter({ hasText: '固定 v2' }).waitFor();
  const fetched = requests.length;
  await first.getByRole('button', { name: '展开内容' }).click();
  await first.locator('.result-content').waitFor();
  assert.equal(requests.length, fetched);
  assert.ok((await first.getByRole('link', { name: '导出 JSON' }).getAttribute('href')).endsWith('revision=2'));
  assert.match(await page.locator('.comparison-table thead').textContent(), /固定 v2/);
  const fixedCalls = requests.filter(path => path === '/api/results/A?revision=2').length;
  await page.clock.fastForward(5000);
  assert.equal(requests.filter(path => path === '/api/results/A?revision=2').length, fixedCalls);
  if (process.env.RESULTS_SCREENSHOT_DIR) await page.screenshot({path: `${process.env.RESULTS_SCREENSHOT_DIR}/shell-comparison-desktop.png`, fullPage: true});
  await page.setViewportSize({ width: 390, height: 844 });
  await page.clock.runFor(50);
  if (process.env.RESULTS_SCREENSHOT_DIR) await page.screenshot({path: `${process.env.RESULTS_SCREENSHOT_DIR}/shell-comparison-mobile.png`, fullPage: true});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
});


test('historical run comparison treats removed summaries as empty and recovers on explicit refresh', async () => {
  let missing = true;
  handler = url => missing ? { status: 404, contentType: 'application/json', body: '{"detail":"Not found"}' } : response(fixture(url.pathname.split('/').at(-1)));
  const runs = ['A', 'B'].map(id => ({ id, name: `合成运行 ${id}`, status: 'completed', result_id: id, config: {} }));
  await mount('runs', { runs, currentId: 'A' });
  await page.getByRole('status').filter({ hasText: '此运行当前没有可用汇总' }).first().waitFor();
  assert.equal(await page.getByRole('alert').count(), 0);
  assert.equal(await page.getByRole('button', { name: '固定当前版本' }).first().isDisabled(), true);
  missing = false;
  const count = requests.length;
  await page.clock.fastForward(10000);
  assert.equal(requests.length, count);
  await page.evaluate(() => { window.state.refreshKey = 1; });
  await page.locator('.result-version').first().waitFor();
  assert.equal(await page.getByRole('button', { name: '固定当前版本' }).first().isEnabled(), true);
});


test('comparison discards removed-result responses and retains the latest data after refresh errors', async () => {
  let release;
  handler = url => url.pathname.endsWith('/A') ? new Promise(resolve => { release = () => resolve(response(fixture('A'))); }) : response(fixture('B'));
  const requested = page.waitForRequest('**/api/results/A');
  await mount('comparison', { resultIds: ['A'] });
  await requested;
  await page.evaluate(() => { window.state.resultIds = ['B']; });
  await page.locator('.comparison-table thead th').filter({ hasText: '合成结果 B' }).waitFor();
  const responded = page.waitForResponse('**/api/results/A');
  release();
  await responded;
  assert.equal(await page.locator('.comparison-result').count(), 1);
  assert.doesNotMatch(await page.locator('.result-comparison').textContent(), /合成结果 A/);
  handler = () => ({ status: 503, contentType: 'application/json', body: '{"detail":"合成短暂故障"}' });
  await page.clock.fastForward(5000);
  await page.getByRole('status').filter({ hasText: '更新失败，保留 v7' }).waitFor();
  assert.match(await page.locator('.comparison-table thead').textContent(), /实时 v7/);
  handler = () => ({ status: 403, contentType: 'application/json', body: '{"detail":"合成权限变更"}' });
  await page.clock.fastForward(5000);
  await page.getByRole('status').filter({ hasText: '合成权限变更' }).waitFor();
  assert.equal(await page.locator('.comparison-table').count(), 0);
});
