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
    import RunResults from '/src/components/RunResults.vue';
    import '/src/style.css';
    let app;
    window.mount = async (kind, props) => {
      app?.unmount();
      window.state = reactive(props);
      window.loaded = [];
      const router = createRouter({history:createMemoryHistory(), routes:[{path:'/:pathMatch(.*)*',component:{render:()=>null}}]});
      const component = {card:ResultCard,runs:RunComparison,comparison:ResultComparison,runResults:RunResults}[kind];
      app = createApp({render:()=>h(component,{...window.state,onLoaded:r=>window.loaded.push(r?.id+':'+r?.revision)})});
      app.use(router).mount('#app');
      await nextTick();
    };
  </script></body></html>` }));
  await page.goto(`${base}/__result_reading.html`);
  await page.waitForFunction(() => !!window.mount);
  await page.clock.install();
});
const mount = (kind, props) => page.evaluate(({ kind, props }) => window.mount(kind, props), { kind, props });
const waitResult = title => page.getByText(title, { exact: true }).first().waitFor();
const choose = async (container, revision) => { await container.getByRole('combobox').click(); await page.getByRole('option', { name: new RegExp(`固定 v${revision} ·`) }).click(); };

const note = (revision, id = 'A') => ({
  ...fixture(id, revision), title: `笔记 ${id} v${revision}`, kind: 'text',
  payload: { text: `记录 ${id} v${revision}`, format: 'plain' },
});
const resultsPath = '/projects/synthetic-project/results';
async function mockNotes() {
  const state = { latest: note(7), posts: [], lists: 0 };
  const run = { id: state.latest.run_id, name: '合成运行', status: 'completed' };
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/auth/me') return route.fulfill({ json: {ok:true, id:'tester', username:'tester', display_name:'测试', is_admin:false} });
    if (path === '/api/projects') return route.fulfill({ json: [{id:'synthetic-project',name:'合成项目',role:'editor',external_links:[]}] });
    if (path.startsWith('/api/results/')) return route.fallback();
    return route.fulfill({ json: [] });
  });
  await page.route('**/api/runs?*', route => route.fulfill({ json: [run] }));
  await page.route('**/api/results?*', route => {
    state.lists++;
    return route.fulfill({ json: [state.latest, note(1, 'B')].map(row => ({ ...row, payload: {}, run_name: run.name })) });
  });
  handler = url => {
    if (url.pathname.endsWith('/versions')) return response([state.latest, note(2)]);
    if (url.pathname.endsWith('/B')) return response(note(1, 'B'));
    return response(url.searchParams.has('revision') ? note(Number(url.searchParams.get('revision'))) : state.latest);
  };
  await page.route('**/api/runs/synthetic-run/results', route => {
    const body = route.request().postDataJSON();
    state.posts.push(body);
    if (body.expected_revision !== state.latest.revision) return route.fulfill({ status: 409, json: {detail:'冲突'} });
    state.latest = { ...state.latest, title: body.title, payload: body.payload, revision: state.latest.revision + 1 };
    return route.fulfill({ json: state.latest });
  });
  return state;
}

test('discarding a result draft requires confirmation for Escape, back navigation and close', async () => {
  const state = await mockNotes();
  await page.goto(base + resultsPath);
  await page.locator('.result-title').first().click();
  await page.getByRole('button', { name: '编辑最新版本', exact: true }).click();
  const dialog = page.getByRole('dialog');
  const body = dialog.getByLabel('正文', { exact: true });
  await body.fill('未提交的修改');
  const detailUrl = page.url();
  let prompts = 0;
  page.on('dialog', async event => {
    prompts++;
    if (prompts === 3) await event.accept();
    else await event.dismiss();
  });
  await page.keyboard.press('Escape');
  assert.equal(prompts, 1);
  assert.equal(await body.inputValue(), '未提交的修改');
  await page.goBack();
  await page.waitForURL(detailUrl);
  assert.equal(prompts, 2);
  assert.equal(await body.inputValue(), '未提交的修改');
  await dialog.getByRole('button', { name: '关闭结果编辑' }).click();
  await dialog.waitFor({ state: 'hidden' });
  assert.equal(prompts, 3);
  assert.equal(state.posts.length, 0);
});

test('a denied result refresh clears stale rows, selection and actions, even when related reads finish later', async () => {
  await mockNotes();
  await page.goto(base + resultsPath);
  await page.locator('.select-result input').first().check();
  const add = page.getByRole('button', { name: '添加结果' });
  await page.waitForFunction(() => document.querySelector('.heading-actions .primary:enabled'));
  let release;
  const delayed = new Promise(resolve => { release = resolve; });
  await page.route('**/api/runs?*', async route => {
    await delayed;
    await route.fulfill({ json: [{ id: 'late', name: '旧运行', status: 'completed' }] });
  }, { times: 1 });
  await page.route('**/api/results?*', route => route.fulfill({ status: 404, json: { detail: 'Resource not found' } }), { times: 1 });
  const late = page.waitForResponse(res => res.url().includes('/api/runs?'));
  await page.getByRole('button', { name: '刷新结果' }).click();
  const retry = page.getByRole('button', { name: '重试', exact: true });
  await retry.waitFor();
  release();
  await late;
  assert.equal(await page.locator('.result-row, .comparison-bar').count(), 0);
  assert.equal(await add.isVisible(), false);
  await retry.click();
  await page.locator('.result-row').first().waitFor();
  assert.equal(await page.locator('.select-result input:checked').count(), 0);
  await add.waitFor();
  await page.route('**/api/artifacts?*', route => route.fulfill({ status: 403, json: { detail: 'Permission denied' } }));
  await page.getByRole('button', { name: '刷新结果' }).click();
  await retry.waitFor();
  assert.equal(await page.locator('.result-row').count(), 0);
  assert.equal(await add.isVisible(), false);
});

test('result type changes keep filter geometry and clear the inapplicable empty-summary setting', async () => {
  await mockNotes();
  await page.setViewportSize({width:320,height:720});
  await page.goto(base + resultsPath + '?show_empty=1');
  const run = page.getByRole('combobox', { name: '来源运行' });
  const empty = page.getByRole('checkbox', { name: '显示空摘要' });
  await page.locator('.result-row').first().waitFor();
  const before = await run.boundingBox();
  assert.ok(await empty.isChecked());
  await page.getByRole('combobox', { name: '结果类型' }).click();
  await page.getByRole('option', { name: '图表', exact: true }).click();
  await page.waitForURL(url => url.searchParams.get('kind') === 'chart');
  assert.deepEqual(await run.boundingBox(), before);
  assert.ok(await empty.isDisabled());
  assert.ok(!await empty.isChecked());
  assert.ok(!new URL(page.url()).searchParams.has('show_empty'));
});

for (const size of [12, 20]) {
  test(`failed result pagination retains the page and retries the requested offset (page size ${size})`, async () => {
    await mockNotes();
    const offsets = [];
    let fail = true;
    await page.route('**/api/results?*', route => {
      const offset = Number(new URL(route.request().url()).searchParams.get('offset'));
      offsets.push(offset);
      if (offset && fail) return route.fulfill({ status: 503, json: { detail: '暂时无法加载' } });
      const rows = Array.from({length:size}, (_,i) => note(1, i ? 's'+i : 'A'));
      return route.fulfill({ json: [...rows, note(1, 'B')].slice(offset) });
    });
    const run = size === 12;
    if (run) await mount('runResults', { runId: 'synthetic-run', running: false });
    else await page.goto(base + resultsPath);
    const first = page.locator(run ? '.run-result-list strong' : '.result-title').first();
    await first.waitFor();
    const previous = page.getByRole('button', { name: '上一页', exact: true });
    const next = page.getByRole('button', { name: '下一页', exact: true });
    await next.click();
    const retry = page.getByRole('alert').getByRole('button');
    await retry.waitFor();
    assert.equal(await first.innerText(), '笔记 A v1');
    assert.ok(await previous.isDisabled());
    if (!run) assert.equal(new URL(page.url()).searchParams.has('page'), false);
    fail = false;
    await retry.click();
    if (!run) await page.waitForURL(url => url.searchParams.get('page') === '2');
    await retry.waitFor({state:'hidden'});
    assert.equal(await first.innerText(), '笔记 B v1');
    assert.ok(await next.isDisabled());
    assert.deepEqual(offsets, [0, size, size]);
  });
}

test('run tabs catch up on a final revision only when opened and retain an explicitly selected revision', async () => {
  const state = await mockNotes();
  await mount('runResults', { runId: 'synthetic-run', running: true });
  await waitResult('记录 A v7');
  const tabs = page.getByRole('group', { name: '选择运行结果' });
  await tabs.getByRole('button', { name: /笔记 B/ }).click();
  await waitResult('记录 B v1');
  state.latest = note(8);
  await page.evaluate(() => { window.state.running = false; });
  const first = tabs.getByRole('button', { name: /笔记 A v8/ });
  await first.waitFor();
  assert.equal(requests.filter(path => path === '/api/results/A').length, 1);
  await first.click();
  await waitResult('记录 A v8');
  const visible = page.locator('.result-card:visible');
  await visible.getByText('版本历史').click();
  await choose(visible, 2);
  await waitResult('记录 A v2');
  state.latest = note(9);
  await page.evaluate(() => { window.state.refreshKey = 1; });
  await tabs.getByRole('button', { name: /笔记 A v9/ }).waitFor();
  await page.clock.fastForward(10000);
  assert.equal(await visible.locator('.result-content').innerText(), '记录 A v2');
  assert.equal(requests.filter(path => path === '/api/results/A').length, 2);
});

test('a slow run card finishes its read and defers newer revisions until visible', async () => {
  const state = await mockNotes();
  let release;
  const initial = new Promise(resolve => { release = () => resolve(response(note(7))); });
  handler = url => url.pathname.endsWith('/B') ? response(note(1, 'B')) : requests.length === 1 ? initial : response(state.latest);
  const started = page.waitForRequest('**/api/results/A');
  await mount('runResults', { runId: 'synthetic-run', running: true });
  await started;
  state.latest = note(8);
  await page.clock.fastForward(5000);
  await page.getByRole('button', { name: /笔记 A v8/ }).waitFor();
  state.latest = note(9);
  await page.evaluate(() => { window.state.running = false; });
  const first = page.getByRole('button', { name: /笔记 A v9/ });
  await first.waitFor();
  assert.equal(requests.length, 1);
  await page.getByRole('button', { name: /笔记 B/ }).click();
  await waitResult('记录 B v1');
  release();
  await page.getByText('记录 A v7', { exact: true }).waitFor({ state: 'attached' });
  assert.deepEqual(requests, ['/api/results/A', '/api/results/B']);
  await first.click();
  await waitResult('记录 A v9');
  assert.deepEqual(requests, ['/api/results/A', '/api/results/B', '/api/results/A']);
});

test('list editing pauses refresh and retries against the version reviewed even if a newer version already exists', async () => {
  const state = await mockNotes();
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto(base + resultsPath);
  const edit = page.getByRole('button', { name: '编辑最新版本：笔记 A v7' });
  await edit.waitFor();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await edit.click();
  const dialog = page.getByRole('dialog');
  const body = dialog.getByLabel('正文', { exact: true });
  const save = dialog.getByRole('button', { name: '保存新版本' });
  await body.fill('我的草稿');
  state.latest = note(8);
  await page.clock.fastForward(16000);
  assert.equal(state.lists, 1);
  await save.click();
  await dialog.getByRole('button', { name: '查看最新结果' }).click();
  await dialog.getByText('记录 A v8', { exact: true }).waitFor();
  state.latest = note(9);
  await page.clock.fastForward(8000);
  await dialog.getByRole('button', { name: /基于 v8 继续/ }).click();
  await save.click();
  await dialog.getByRole('alert').waitFor();
  assert.deepEqual(state.posts.map(post => post.expected_revision), [7, 8]);
  assert.equal(await body.inputValue(), '我的草稿');
  await dialog.getByRole('button', { name: '查看最新结果' }).click();
  await dialog.getByRole('button', { name: /基于 v9 继续/ }).click();
  await save.click();
  await page.getByRole('heading', { name: '笔记 A v9' }).waitFor();
  await waitResult('我的草稿');
  assert.equal(state.latest.revision, 10);
});

test('detail refresh and saving from a fixed revision keep route, title, download and body consistent', async () => {
  const state = await mockNotes();
  await page.goto(base + resultsPath + '/A?search=A');
  await waitResult('记录 A v7');
  const refresh = page.getByRole('button', { name: '刷新结果', exact: true });
  state.latest = note(8);
  await refresh.click();
  await waitResult('记录 A v8');
  await page.getByRole('heading', { name: '笔记 A v8' }).waitFor();
  await page.getByText('版本历史').click();
  await choose(page.locator('.result-card'), 2);
  await waitResult('记录 A v2');
  assert.equal(page.url(), base + resultsPath + '/A?search=A&revision=2');
  await page.reload();
  await waitResult('记录 A v2');
  const beforeRefresh = requests.length;
  await refresh.click();
  await page.locator('.result-card[aria-busy="false"]').waitFor();
  await page.clock.fastForward(16000);
  assert.deepEqual(requests.slice(beforeRefresh), ['/api/results/A?revision=2']);
  assert.equal(state.lists, 0);
  await page.getByRole('button', { name: '编辑最新版本', exact: true }).click();
  const dialog = page.getByRole('dialog');
  const body = dialog.getByLabel('正文', { exact: true });
  assert.equal(await body.inputValue(), '记录 A v8');
  await dialog.getByLabel('结果标题', { exact: true }).fill('已修订笔记');
  await body.fill('更新后内容');
  const beforeSave = requests.length;
  await dialog.getByRole('button', { name: '保存新版本' }).click();
  await waitResult('更新后内容');
  await page.getByRole('heading', { name: '已修订笔记' }).waitFor();
  assert.equal(page.url(), base + resultsPath + '/A?search=A');
  assert.deepEqual(requests.slice(beforeSave), []);
  assert.equal(await page.locator('.page-heading [download]').getAttribute('download'), '已修订笔记-v9.json');
  await page.getByRole('button', {name:'返回结果列表'}).click();
  await page.getByRole('link', { name:'已修订笔记', exact:true }).waitFor();
});

test('live detail editing keeps its draft through a poll interval and publishes directly from the save response', async () => {
  await mockNotes();
  await page.goto(base + resultsPath + '/A');
  await page.getByRole('button', { name: '编辑最新版本', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('结果标题', { exact: true }).fill('实时笔记');
  await dialog.getByLabel('正文', { exact: true }).fill('新正文');
  const reads = requests.length;
  await page.clock.fastForward(15000);
  await dialog.getByRole('button', { name: '保存新版本' }).click();
  await waitResult('新正文');
  await page.getByRole('heading', { name: '实时笔记' }).waitFor();
  assert.equal(requests.length, reads);
  assert.equal(await page.locator('.page-heading [download]').getAttribute('download'), '实时笔记-v8.json');
});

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
