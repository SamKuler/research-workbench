import test, { before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../', import.meta.url));
let server, browser, page, base, rows, tasks, experiments, requests, errors, listFailure, detailFailure, held, role;
const created = '2026-12-01T01:00:00+00:00';
const runStatuses = ['running', 'completed', 'failed', 'cancelled'];
const makeRun = index => ({ id: `run-${index}`, project_id: 'alpha', name: `实验 ${String(index).padStart(3, '0')}`, task_id: index % 2 ? 'task-b' : 'task-a', parent_run_id: index === 1 ? 'run-0' : null, status: 'completed', stage: '完成', completed: 100, total: 100, cost_usd: 1.25, cost_cny: 3, cost_reported: true, cny_usd_rate: null, input_tokens: 300, output_tokens: 200, config: { seed: index }, created_at: created, heartbeat_at: created, finished_at: created, result_id: `result-${index}`, is_stale: false, error: null });
const makeResult = index => ({ id: `result-${index}`, project_id: 'alpha', run_id: `run-${index}`, title: `实验汇总 ${index}`, kind: 'classification', key: 'summary', revision: 1, status: 'final', metrics: { f1: 0.9, cost_usd: 1.25 }, counts: { records: 100 }, source_config: { cost_cny: 3, run_status: rows[index]?.status || 'completed', cost_reported: true }, payload: {}, created_at: created });
before(async () => {
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '0'], { cwd: web, stdio: ['ignore', 'pipe', 'pipe'] });
  await Promise.race([new Promise((resolve, reject) => { server.stdout.on('data', data => { const match = String(data).match(/http:\/\/127\.0\.0\.1:\d+/); if (match) { base = match[0]; resolve(); } }); server.stderr.pipe(process.stderr); server.once('exit', code => reject(new Error(`Vite exited ${code}`))); }), new Promise((_, reject) => setTimeout(() => reject(new Error('Vite did not start')), 20000).unref())]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome', headless: true });
});
after(async () => { await browser?.close(); if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); } });
beforeEach(async () => {
  page = await browser.newPage({ viewport: { width: 1440, height: 950 } }); page.setDefaultTimeout(10000);
  rows = Array.from({ length: 126 }, (_, index) => makeRun(index)); requests = []; errors = []; listFailure = 0; detailFailure = 0; held = undefined; role = 'owner';
  tasks = [{ id: 'task-a', title: '任务甲' }, { id: 'task-b', title: '任务乙' }];
  experiments = [{ id: 'root', title: '评测' }, { id: 'first', parent_id: 'root', title: '条件甲' }, { id: 'second', parent_id: 'root', title: '条件乙' }];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/**', async route => {
    const req = route.request(), u = new URL(req.url()); requests.push({ path: u.pathname, search: u.search, method: req.method() });
    if (u.pathname === '/api/auth/me') return route.fulfill({ json: { ok: true, id: 'account', username: 'synthetic', display_name: '合成账号', is_admin: false, version: 1 } });
    if (u.pathname === '/api/projects') return route.fulfill({ json: ['alpha', 'beta'].map(id => ({ id, name: `合成项目 ${id}`, role, description: '', external_links: [], created_at: created, budget_usd: null })) });
    if (u.pathname === '/api/tasks') return route.fulfill({ json: tasks });
    if (u.pathname.startsWith('/api/tasks/')) {
      const task = tasks.find(item => item.id === u.pathname.split('/')[3]);
      return task ? route.fulfill({ json: task }) : route.fulfill({ status: 404, json: { detail: '任务不存在' } });
    }
    if (u.pathname === '/api/experiments') return route.fulfill({ json: experiments });
    if (u.pathname === '/api/runs') {
      const status = u.searchParams.get('status');
      if (status && !runStatuses.includes(status)) return route.fulfill({ status: 422, json: { detail: '运行状态必须为 running、completed、failed 或 cancelled' } });
      if (u.searchParams.get('search') === '迟到') { held = () => route.fulfill({ json: [makeRun(999)] }).catch(() => {}); return; }
      if (listFailure) return route.fulfill({ status: listFailure, json: { detail: '列表暂时不可用' } });
      let data = rows.filter(run => run.project_id === u.searchParams.get('project_id'));
      if (u.searchParams.get('unassigned') === 'true') data = data.filter(run => !run.experiment_id);
      for (const key of ['status', 'task_id']) if (u.searchParams.get(key)) data = data.filter(run => run[key] === u.searchParams.get(key));
      if (u.searchParams.get('search')) data = data.filter(run => run.name.includes(u.searchParams.get('search')));
      const offset = Number(u.searchParams.get('offset') || 0), limit = Number(u.searchParams.get('limit') || data.length);
      return route.fulfill({ json: data.slice(offset, offset + limit) });
    }
    if (/\/api\/runs\/[^/]+\/related$/.test(u.pathname)) {
      const offset = Number(u.searchParams.get('offset') || 0), limit = Number(u.searchParams.get('limit') || 100);
      return route.fulfill({ json: rows.slice(offset, offset + limit) });
    }
    if (/\/api\/runs\/[^/]+$/.test(u.pathname)) {
      if (detailFailure) return route.fulfill({ status: detailFailure, json: { detail: '运行权限已变更' } });
      const run = rows.find(run => run.id === u.pathname.split('/')[3]);
      return run ? route.fulfill({ json: run }) : route.fulfill({ status: 404, json: { detail: '运行不存在' } });
    }
    if (u.pathname === '/api/results') { const index = Number((u.searchParams.get('run_id') || '').split('-')[1]); return route.fulfill({ json: [makeResult(index)] }); }
    if (/\/api\/results\/[^/]+$/.test(u.pathname)) return route.fulfill({ json: makeResult(Number(u.pathname.split('/')[3].split('-')[1])) });
    return route.fulfill({ json: [] });
  });
});
afterEach(async () => { assert.deepEqual(errors, []); await page.close(); });
const open = async (path = '') => { await page.goto(`${base}/projects/alpha/runs${path}`); await page.getByRole('button', { name: '刷新运行', exact: true }).waitFor(); };
const listRequests = () => requests.filter(r => r.path === '/api/runs');
const runRequests = () => requests.filter(r => /^\/api\/(runs|results)(\/|$)/.test(r.path));
async function select(name, option) { await page.getByRole('combobox', { name, exact: true }).click(); await page.getByRole('option', { name: option, exact: true }).click(); }
async function assertSoon(check) { for (let i = 0; i < 80 && !check(); i++) await new Promise(resolve => setTimeout(resolve, 25)); assert(check()); }

test('server pagination, filters and route history preserve a concrete page', async () => {
  rows[70].status = 'failed'; await open(); await page.locator('.run-table tbody tr').nth(49).waitFor(); assert.equal(await page.locator('.run-table tbody tr').count(), 50);
  assert.equal(new URLSearchParams(listRequests()[0].search).get('limit'), '51');
  await page.getByRole('button', { name: '下一页', exact: true }).click(); await page.getByRole('link', { name: '实验 050', exact: true }).waitFor();
  assert.equal(new URL(page.url()).searchParams.get('page'), '2'); assert.equal(new URLSearchParams(listRequests().at(-1).search).get('offset'), '50');
  await page.evaluate(() => window.scrollTo(0, 800)); await page.getByRole('link', { name: '实验 060', exact: true }).click(); await page.getByRole('heading', { name: '实验 060', exact: true }).waitFor();
  await page.getByRole('button', { name: '全部运行', exact: true }).click(); await page.getByRole('link', { name: '实验 050', exact: true }).waitFor();
  await page.waitForFunction(() => window.scrollY > 500); assert.equal(new URL(page.url()).searchParams.get('page'), '2');
  await select('运行状态', '失败'); await page.getByRole('link', { name: '实验 070', exact: true }).waitFor(); assert.equal(await page.locator('.run-table tbody tr').count(), 1); assert.equal(new URL(page.url()).searchParams.get('page'), null); await page.waitForFunction(() => window.scrollY === 0);
  await select('关联任务', '任务乙'); await page.getByRole('heading', { name: '没有匹配的运行' }).waitFor();
  await page.getByRole('button', { name: '清除筛选' }).click(); await page.locator('.run-table tbody tr').nth(49).waitFor();
  await page.getByRole('searchbox', { name: '搜索运行', exact: true }).fill('实验 12'); await page.getByRole('button', { name: '应用运行搜索' }).click(); await page.getByRole('link', { name: '实验 125', exact: true }).waitFor(); assert.equal(await page.locator('.run-table tbody tr').count(), 6);
  await page.reload(); await page.getByRole('link', { name: '实验 125', exact: true }).waitFor(); assert.equal(await page.getByRole('searchbox', { name: '搜索运行' }).inputValue(), '实验 12');
});

test('historical detail uses one run and bounded related pages; polls stop, manual refresh remains available', async () => {
  await page.clock.install(); await open('/run-1'); await page.locator('.result-card').waitFor(); await page.getByRole('combobox', { name: '基准运行', exact: true }).waitFor();
  assert.equal(listRequests().length, 0); assert.equal(await page.getByRole('link', { name: '实验 000', exact: true }).count(), 1);
  assert.match(await page.getByRole('combobox', { name: '基准运行', exact: true }).innerText(), /实验 001/);
  await page.getByRole('button', { name: '加载更多关联运行' }).click(); await assertSoon(() => requests.some(r => r.path.endsWith('/related') && new URLSearchParams(r.search).get('offset') === '50'));
  const count = requests.filter(r => /\/runs|\/results/.test(r.path)).length;
  await page.clock.runFor(16000); await new Promise(resolve => setTimeout(resolve, 100)); assert.equal(requests.filter(r => /\/runs|\/results/.test(r.path)).length, count);
  await page.getByRole('button', { name: '刷新运行' }).click(); await assertSoon(() => requests.filter(r => r.path === '/api/runs/run-1').length === 2); assert.equal(listRequests().length, 0);
  await page.getByRole('button', { name: '准备重跑' }).click(); assert.match(await page.locator('.rerun-panel code').innerText(), /parent_run_id="run-1"/);
});

test('manual list refresh updates task choices without changing the filter', async () => {
  await open('?task_id=task-b');
  const filter = page.getByRole('combobox', { name: '关联任务' });
  await filter.filter({ hasText: '任务乙' }).waitFor();
  tasks[1].title = '新版任务乙';
  tasks.push({ id: 'task-c', title: '任务丙' });
  await page.getByRole('button', { name: '刷新运行' }).click();
  await filter.filter({ hasText: '新版任务乙' }).waitFor();
  assert.equal(new URLSearchParams(listRequests().at(-1).search).get('task_id'), 'task-b');
  await filter.click();
  await page.getByRole('option', { name: '任务丙' }).waitFor();
});

test('manual detail refresh updates relations and retains a pinned comparison from a later page', async () => {
  rows[0].status = rows[90].status = 'running';
  rows[1].experiment_id = 'first';
  await open('/run-1');
  await page.getByRole('link', { name: '任务乙', exact: true }).waitFor();
  await page.getByRole('link', { name: '条件甲', exact: true }).waitFor();
  await page.getByRole('link', { name: '实验 000', exact: true }).waitFor();
  await page.getByRole('button', { name: '加载更多关联运行' }).click();
  await select('对照运行', '实验 090 · 运行中');
  const side = page.locator('.comparison-side').last();
  await side.getByRole('button', { name: '固定当前版本' }).click();
  await side.getByRole('spinbutton', { name: '对照结果版本' }).waitFor();
  tasks[1].title = '复核任务';
  experiments[0].title = '复核实验';
  experiments[1].title = '复核条件';
  rows[0].status = 'failed';
  rows[90].status = 'cancelled';
  await page.getByRole('button', { name: '刷新运行' }).click();
  for (const name of ['复核任务', '复核实验', '复核条件']) await page.getByRole('link', { name, exact: true }).waitFor();
  const comparison = side.getByRole('combobox');
  await comparison.filter({ hasText: '实验 090 · 已取消' }).waitFor();
  assert.equal(await side.getByRole('spinbutton', { name: '对照结果版本' }).inputValue(), '1');
  await comparison.click();
  await page.getByRole('option', { name: '实验 000 · 失败', exact: true }).waitFor();
  assert.equal(requests.filter(r => r.path === '/api/tasks').length, 0);
});

test('polling accepts a slow parent and manual refresh preserves drafts and an in-flight assignment', async () => {
  rows[1].experiment_id = 'first';
  rows[1].status = 'running';
  let releaseParent, releaseSave;
  await page.route('**/api/runs/run-0', route => { releaseParent = () => route.fulfill({ json: rows[0] }); }, { times: 1 });
  await page.route('**/api/runs/run-1/experiment', route => {
    releaseSave = () => {
      rows[1].experiment_id = route.request().postDataJSON().experiment_id;
      return route.fulfill({ json: rows[1] });
    };
  });
  await page.clock.install();
  await open('/run-1');
  await page.getByRole('button', { name: '设置归属' }).click();
  await select('运行所属子实验', '评测 / 条件乙');
  await page.getByRole('button', { name: '记录汇率' }).click();
  const rate = page.getByRole('spinbutton', { name: /汇率/ });
  await rate.fill('0.138');
  rows[1].stage = '上报进度';
  await page.clock.runFor(4500);
  await page.getByText('上报进度', { exact: true }).waitFor();
  await releaseParent();
  await page.locator('.run-origin').getByRole('link', { name: '实验 000' }).waitFor();
  assert.equal(requests.filter(r => r.path === '/api/experiments').length, 1);
  experiments[1].title = '调整条件甲';
  await page.getByRole('button', { name: '刷新运行' }).click();
  await page.getByRole('link', { name: '调整条件甲' }).waitFor();
  assert.equal(await page.getByRole('combobox', { name: '运行所属子实验' }).innerText(), '评测 / 条件乙');
  await page.getByRole('button', { name: '保存归属' }).click();
  await assertSoon(() => releaseSave);
  experiments[1].title = '再次调整条件甲';
  await page.getByRole('button', { name: '刷新运行' }).click();
  await page.getByRole('link', { name: '再次调整条件甲' }).waitFor();
  await releaseSave();
  await page.getByRole('link', { name: '条件乙', exact: true }).waitFor();
  assert.equal(await rate.inputValue(), '0.138');
  assert.equal(rows[1].experiment_id, 'second');
});

test('refresh removes unavailable links, keeps a recoverable selection and drops drafts on loss of run access', async () => {
  rows[1].experiment_id = 'first';
  await open('/run-1');
  const refresh = page.getByRole('button', { name: '刷新运行' });
  const task = page.getByRole('link', { name: '任务乙', exact: true });
  await task.waitFor();
  await page.getByRole('button', { name: '设置归属' }).click();
  await select('运行所属子实验', '评测 / 条件乙');
  const removedTask = tasks.pop(), removedExperiment = experiments.pop();
  await refresh.click();
  await page.getByRole('alert').filter({ hasText: '任务不存在' }).waitFor();
  assert.equal(await task.count(), 0);
  const choice = page.getByRole('combobox', { name: '运行所属子实验' });
  await choice.filter({ hasText: '子实验已移至回收站' }).waitFor();
  const save = page.getByRole('button', { name: '保存归属' });
  assert(await save.isDisabled());
  tasks.push(removedTask);
  experiments.push(removedExperiment);
  await refresh.click();
  await task.waitFor();
  await choice.filter({ hasText: '条件乙' }).waitFor();
  assert(await save.isEnabled());
  await page.getByRole('button', { name: '记录汇率' }).click();
  await page.getByRole('spinbutton', { name: /汇率/ }).fill('0.138');
  detailFailure = 403;
  await refresh.click();
  await page.getByRole('alert').filter({ hasText: '运行权限已变更' }).waitFor();
  detailFailure = 0;
  await refresh.click();
  await task.waitFor();
  await page.getByRole('button', { name: '设置归属' }).waitFor();
  await page.getByRole('button', { name: '记录汇率' }).waitFor();
});

test('run result switches keep the selector steady and restore the previous table without refetching', async () => {
  rows = [{ ...makeRun(0), task_id:null, result_id:null }];
  const table = { ...makeResult(0), title:'模型数据', id:'table', key:'table', kind:'table', payload:{
    columns:[{key:'name',label:'模型',type:'string'}],
    rows:Array.from({length:100}, (_,i)=>({name:'Model '+i})),
  }};
  const summary = { ...makeResult(0), id:'score', title:'评测分数', kind:'metrics', key:'accuracy', payload:{values:{accuracy:0.8}} };
  let tableReads = 0, release;
  const pending = new Promise(resolve => { release = resolve; });
  await page.route('**/api/results?*', route => route.fulfill({json:[table,summary]}));
  await page.route('**/api/results/table', route => { tableReads++; return route.fulfill({json:table}); });
  await page.route('**/api/results/score', async route => { await pending; return route.fulfill({json:summary}); });
  await page.setViewportSize({width:390,height:780});
  await open('/run-0');
  const choices = page.getByRole('group',{name:'选择运行结果'});
  const search = page.getByRole('searchbox',{name:'搜索表格内容'});
  const scroll = page.locator('.run-results .table-scroll');
  await search.fill('Model');
  await scroll.evaluate(el => el.scrollTop = 230);
  await choices.evaluate(el => window.scrollBy(0,el.getBoundingClientRect().top - 48));
  const top = () => choices.evaluate(el => el.getBoundingClientRect().top);
  const anchor = await top();
  assert(Math.abs(anchor - 48) <= 1);
  await choices.getByRole('button',{name:/评测分数/}).click();
  await page.locator('.run-results .page-loading').waitFor();
  assert(Math.abs(await top() - anchor) <= 1);
  release();
  await page.locator('.run-results .result-card:visible header strong').filter({hasText:'评测分数'}).waitFor();
  assert(Math.abs(await top() - anchor) <= 1);
  await choices.getByRole('button',{name:/模型数据/}).click();
  assert.equal(await search.inputValue(),'Model');
  assert.equal(await scroll.evaluate(el => el.scrollTop),230);
  assert.equal(tableReads,1);
  assert(Math.abs(await top() - anchor) <= 1);
});

test('only the visible result polls and a hidden result catches up on refresh when shown', async () => {
  rows = [{ ...makeRun(0), status:'running', task_id:null, result_id:null }];
  const results = ['first','second'].map(id => ({ ...makeResult(0), id, title:id, key:id }));
  const reads = {first:0, second:0};
  await page.route('**/api/results?*', route => route.fulfill({json:results}));
  for (const item of results) {
    await page.route('**/api/results/'+item.id, route => {
      reads[item.id]++;
      return route.fulfill({json:item});
    });
  }
  await page.clock.install();
  await open('/run-0');
  const choices = page.getByRole('group',{name:'选择运行结果'});
  const heading = page.locator('.run-results .result-card:visible header strong');
  await heading.filter({hasText:'first'}).waitFor();
  assert.equal(reads.second,0);
  await choices.getByRole('button',{name:/second/}).click();
  await heading.filter({hasText:'second'}).waitFor();
  await page.clock.runFor(5500);
  await assertSoon(() => reads.second >= 2);
  assert.equal(reads.first,1);
  const before = reads.second;
  await page.getByRole('button',{name:'刷新运行'}).click();
  await assertSoon(() => reads.second > before);
  assert.equal(reads.first,1);
  await choices.getByRole('button',{name:/first/}).click();
  await assertSoon(() => reads.first === 2);
});

test('active run polling is scoped, pauses while hidden and stops after completion', async () => {
  rows[2].status = 'running'; await page.clock.install(); await open('/run-2'); await page.locator('.result-card').waitFor();
  await page.clock.runFor(4500); await assertSoon(() => requests.filter(r => r.path === '/api/runs/run-2').length >= 2); assert.equal(listRequests().length, 0);
  await page.evaluate(() => Object.defineProperty(document, 'hidden', { configurable: true, get: () => true })); const count = runRequests().length; await page.clock.runFor(12000); assert.equal(runRequests().length, count);
  rows[2].status = 'completed'; await page.evaluate(() => Object.defineProperty(document, 'hidden', { configurable: true, get: () => false })); await page.clock.runFor(4500); await page.locator('.run-state .status').filter({ hasText: '已完成' }).waitFor();
  await new Promise(resolve => setTimeout(resolve, 150)); const complete = runRequests().length; await page.clock.runFor(15000); await new Promise(resolve => setTimeout(resolve, 100)); assert.equal(runRequests().length, complete, JSON.stringify(runRequests().slice(complete)));
});

test('historical lists stay still; active filtered lists refresh only when visible', async () => {
  await page.clock.install(); await open(); await page.locator('.run-table tbody tr').nth(49).waitFor(); const count = listRequests().length; await page.clock.runFor(12000); assert.equal(listRequests().length, count);
  await select('运行状态', '运行中'); await page.getByRole('heading', { name: '没有匹配的运行' }).waitFor(); rows[2].status = 'running'; await page.clock.runFor(4500); await page.getByRole('link', { name: '实验 002', exact: true }).waitFor();
  await page.evaluate(() => Object.defineProperty(document, 'hidden', { configurable: true, get: () => true })); const hiddenCount = listRequests().length; await page.clock.runFor(12000); assert.equal(listRequests().length, hiddenCount);
});

test('stale search responses cannot replace newer results; errors never look like empty lists', async () => {
  await open(); await page.locator('.run-table tbody tr').nth(49).waitFor();
  await page.getByRole('searchbox', { name: '搜索运行' }).fill('迟到'); await page.getByRole('button', { name: '应用运行搜索' }).click(); await assertSoon(() => held);
  await page.getByRole('searchbox', { name: '搜索运行' }).fill('实验 125'); await page.getByRole('button', { name: '应用运行搜索' }).click(); await page.getByRole('link', { name: '实验 125', exact: true }).waitFor(); await held(); assert.equal(await page.getByRole('link', { name: '实验 999', exact: true }).count(), 0);
  listFailure = 500; await page.getByRole('button', { name: '刷新运行' }).click(); await page.getByRole('alert').filter({ hasText: '列表暂时不可用' }).waitFor(); assert.equal(await page.getByRole('link', { name: '实验 125', exact: true }).count(), 1);
  listFailure = 403; await page.getByRole('button', { name: '刷新运行' }).click(); await page.getByRole('link', { name: '实验 125', exact: true }).waitFor({ state: 'hidden' }); assert.equal(await page.getByRole('heading', { name: '没有匹配的运行' }).count(), 0);
  await page.reload(); await page.getByRole('alert').filter({ hasText: '列表暂时不可用' }).waitFor(); assert.equal(await page.getByRole('heading', { name: '暂无实验运行' }).count(), 0);
});

test('access loss clears detail and comparison data, viewer actions and mobile long names remain usable', async () => {
  role = 'viewer'; rows[1].name = '实验名称很长'.repeat(30); await open('/run-1'); await page.locator('.result-card').waitFor(); assert.equal(await page.getByRole('button', { name: '记录汇率', exact: true }).count(), 0);
  await page.setViewportSize({ width: 390, height: 844 }); assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.waitForFunction(() => document.querySelectorAll('.workspace-header').length === 1);
  await page.screenshot({ path: new URL('../../.local/runs-mobile.png', import.meta.url).pathname });
  await page.getByRole('button', { name: '准备重跑' }).click();
  await page.locator('.rerun-panel code').waitFor();
  detailFailure = 403; await page.getByRole('button', { name: '刷新运行' }).click(); await page.getByRole('alert').filter({ hasText: '运行权限已变更' }).waitFor(); assert.equal(await page.locator('.run-detail,.run-comparison,.run-results').count(), 0);
  assert.equal(await page.getByRole('button', { name: '复制 SDK 片段' }).count(), 0);
  detailFailure = 0; await open(); await page.locator('.run-table tbody tr').nth(49).waitFor(); assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({ path: new URL('../../.local/runs-list-mobile.png', import.meta.url).pathname });
  await page.setViewportSize({ width: 1440, height: 950 }); await page.screenshot({ path: new URL('../../.local/runs-desktop.png', import.meta.url).pathname });
});

test('long costs fit the medium run table and copying the last ID gives visible feedback', async () => {
  rows = [makeRun(1), { ...makeRun(0), cost_usd: 1234.56, cost_cny: 8912.34, estimated_cost_usd: 456.78, unpriced_usage_items: 3 }];
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async text => {
      if (text === 'run-1') throw new Error('Clipboard access denied');
      window.copied = text;
    } } });
  });
  await open();
  const cell = page.locator('.run-table td.run-cost-col').last();
  await cell.waitFor();
  for (const width of [1440, 960]) {
    await page.setViewportSize({width, height:800});
    const box = await cell.boundingBox();
    assert(box.width > 150 && box.height < 120, JSON.stringify(box));
    assert(await page.locator('.run-table').evaluate(el => el.scrollWidth <= el.clientWidth));
  }
  await page.getByRole('button', { name:'复制运行 ID：实验 001' }).click();
  await page.getByRole('status').filter({hasText:'复制失败'}).waitFor();
  await page.getByRole('button', { name:'复制运行 ID：实验 000' }).click();
  const notice = page.getByRole('status').filter({hasText:'已复制'});
  await notice.waitFor();
  assert.equal(await page.evaluate(() => window.copied), rows.at(-1).id);
  assert.equal(await page.getByRole('status').filter({hasText:'复制失败'}).count(), 0);
  assert(await notice.evaluate(el => new Promise(resolve => {
    const observer = new IntersectionObserver(([entry]) => {
      observer.disconnect();
      resolve(entry.intersectionRatio > 0.99);
    });
    observer.observe(el);
  })));
});

test('sidebar reentry restores the saved query and scroll; explicit URLs and clearing filters take precedence', async () => {
  rows[5].status = 'failed';
  rows[102].experiment_id = 'child';
  const query = { search: '实验', status: 'completed', task_id: 'task-a', page: '2', unassigned: 'true' };
  await open(`?${new URLSearchParams(query)}`);
  await page.getByRole('link', { name: '实验 100', exact: true }).waitFor();
  // Initial list restoration completes on the next animation frame.
  await page.evaluate(() => new Promise(requestAnimationFrame));
  const savedTop = await page.evaluate(() => Math.floor((document.documentElement.scrollHeight - innerHeight) / 2));
  assert.ok(savedTop > 0);
  await page.evaluate(top => window.scrollTo(0, top), savedTop);
  assert.equal(await page.evaluate(() => window.scrollY), savedTop);
  await page.getByRole('link', { name: '研究材料', exact: true }).click();
  await page.getByRole('heading', { name: '研究材料', exact: true }).waitFor();
  assert.equal(await page.evaluate(() => JSON.parse(sessionStorage.getItem('workbench:list:alpha:runs')).scrollTop), savedTop);
  const beforeReturn = listRequests().length;
  await page.getByRole('link', { name: '实验运行', exact: true }).click();
  await page.getByRole('link', { name: '实验 100', exact: true }).waitFor();
  await page.waitForFunction(top => window.scrollY === top, savedTop);
  assert.deepEqual(Object.fromEntries(new URL(page.url()).searchParams), query);
  assert.equal(listRequests().length, beforeReturn + 1);
  assert.equal(await page.getByRole('link', { name:'实验 102', exact:true }).count(), 0);
  assert.equal(new URLSearchParams(listRequests().at(-1).search).get('offset'), '50');
  await open('?unassigned=true');
  await page.getByRole('link', { name:'实验 005', exact:true }).waitFor();
  assert.equal(new URL(page.url()).search, '?unassigned=true');
  assert.equal(new URLSearchParams(listRequests().at(-1).search).get('unassigned'), 'true');
  await open('?status=failed');
  await page.getByRole('link', { name: '实验 005', exact: true }).waitFor();
  assert.equal(await page.locator('.run-table tbody tr').count(), 1);
  assert.equal(await page.getByRole('searchbox', { name: '搜索运行', exact: true }).inputValue(), '');
  const explicit = new URLSearchParams(listRequests().at(-1).search);
  assert.equal(explicit.get('status'), 'failed'); assert.equal(explicit.get('task_id'), null); assert.equal(explicit.get('search'), null); assert.equal(explicit.get('offset'), '0');
  await page.getByRole('button', { name: '清除筛选', exact: true }).click();
  await page.locator('.run-table tbody tr').nth(49).waitFor();
  await page.getByRole('link', { name: '研究材料', exact: true }).click();
  await page.getByRole('heading', { name: '研究材料', exact: true }).waitFor();
  await page.getByRole('link', { name: '实验运行', exact: true }).click();
  await page.getByRole('link', { name: '实验 000', exact: true }).waitFor();
  assert.equal(await page.locator('.run-table tbody tr').count(), 50);
  assert.equal(new URL(page.url()).search, '');
  assert.equal(await page.getByRole('button', { name: '清除筛选', exact: true }).count(), 0);
});


test('every offered run status filters within the four-state run domain', async () => {
  runStatuses.forEach((status, index) => { rows[index].status = status; });
  await open(); await page.locator('.run-table tbody tr').nth(49).waitFor();
  const labels = ['运行中', '已完成', '失败', '已取消'];
  await page.getByRole('combobox', { name: '运行状态', exact: true }).click();
  assert.deepEqual(await page.getByRole('option').allTextContents(), ['全部状态', ...labels]);
  await page.keyboard.press('Escape');
  for (const [index, label] of labels.entries()) {
    await select('运行状态', label);
    await page.getByRole('link', { name: `实验 ${String(index).padStart(3, '0')}`, exact: true }).waitFor();
    assert.equal(new URLSearchParams(listRequests().at(-1).search).get('status'), runStatuses[index]);
    assert((await page.locator('.run-table tbody .status').allTextContents()).every(text => text.trim() === label));
    assert.equal(await page.getByRole('alert').count(), 0);
  }
});
