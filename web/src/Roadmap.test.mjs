import test, { before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url), { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../', import.meta.url));
let server, browser, page, base, rows, role, requests, errors, conflict, listStatus;
const makeMilestone = (id, extra = {}) => ({ id, project_id: 'project-a', title: `合成里程碑 ${id}`, description: '核对数据与完成评测', deliverable: '复核表与实验结果', start_date: '2026-01-05', due_date: '2026-01-20', created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z', version: 3, deleted_at: null, status: 'running', overdue: false, progress: { total: 2, done: 1, running: 1, failed: 0, percent: 50 }, ...extra });
const linkedTasks = () => [{ id: 'task-a', project_id: 'project-a', title: '合成验证任务', description: '完成指定评测并保留结果', milestone_id: 'first', status: 'running', priority: 'p1', due_at: null, budget_usd: null, created_at: '', updated_at: '', runs: [{ id: 'run-a', name: '合成运行', status: 'completed', completed: 2, total: 2, cost_usd: 0, cost_cny: 0, created_at: '', finished_at: '', results: [{ id: 'result-a', title: '合成数据表', revision: 4, kind: 'table', status: 'final', key: 'table' }] }] }, { id: 'task-b', project_id: 'project-a', title: '合成准备任务', description: '', milestone_id: 'first', status: 'done', priority: 'p1', due_at: null, budget_usd: null, created_at: '', updated_at: '', runs: [] }];
before(async () => {
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '0'], { cwd: web, stdio: ['ignore', 'pipe', 'pipe'] });
  await Promise.race([new Promise((resolve, reject) => { server.stdout.on('data', chunk => { const match = String(chunk).match(/http:\/\/127\.0\.0\.1:\d+/); if (match) { base = match[0]; resolve(); } }); server.stderr.pipe(process.stderr); server.once('exit', code => reject(new Error(`Vite exited ${code}`))); }), new Promise((_, reject) => setTimeout(() => reject(new Error('Vite did not start')), 20000).unref())]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL, headless: true });
});
after(async () => { await browser?.close(); if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); } });
beforeEach(async () => {
  page = await browser.newPage({ viewport: { width: 1440, height: 950 } }); page.setDefaultTimeout(8000);
  requests = []; errors = []; conflict = false; listStatus = 200; role = 'owner';
  rows = [makeMilestone('first'), makeMilestone('later', { start_date: '2026-02-01', due_date: '2026-02-28', status: 'done', progress: { total: 1, done: 1, running: 0, failed: 0, percent: 100 } }), makeMilestone('unscheduled', { start_date: null, due_date: null, status: 'todo', progress: { total: 0, done: 0, running: 0, failed: 0, percent: null } })];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/**', route => {
    const req = route.request(), url = new URL(req.url()); requests.push({ method: req.method(), path: url.pathname, search: url.search, body: req.postDataJSON() }); let result;
    if (url.pathname === '/api/auth/me') result = { ok: true, id: 'synthetic-account', username: 'synthetic', display_name: '合成账号', is_admin: false, version: 1, last_login_at: null };
    else if (url.pathname === '/api/projects') result = [{ id: 'project-a', name: '合成项目', role, description: '', external_links: [] }];
    else if (url.pathname === '/api/milestones') {
      if (req.method() === 'GET' && listStatus !== 200) return route.fulfill({ status: listStatus, json: { detail: 'Synthetic read failure' } });
      if (req.method() === 'POST') { result = makeMilestone('created', { ...req.postDataJSON(), version: 1, status: 'todo', progress: { total: 0, done: 0, running: 0, failed: 0, percent: null } }); rows.push(result); }
      else result = rows;
    } else if (url.pathname.startsWith('/api/milestones/')) {
      const id = url.pathname.split('/').at(-1), item = rows.find(row => row.id === id);
      if (!item) return route.fulfill({ status: 404, json: { detail: 'Resource not found' } });
      if (req.method() === 'PATCH') { if (conflict) return route.fulfill({ status: 409, json: { detail: 'Version changed' } }); Object.assign(item, req.postDataJSON(), { version: item.version + 1 }); result = item; }
      else if (req.method() === 'DELETE') { rows = rows.filter(row => row.id !== id); return route.fulfill({ status: 204 }); }
      else result = { ...item, tasks: id === 'first' ? linkedTasks() : [] };
    } else result = [];
    return route.fulfill({ json: result });
  });
});
afterEach(async () => { assert.deepEqual(errors, []); await page.close(); });
const goList = () => page.goto(`${base}/projects/project-a/roadmap`);
const goDetail = async () => { await page.goto(`${base}/projects/project-a/roadmap/first`); await page.getByRole('heading', { name: '合成里程碑 first', exact: true }).waitFor(); };

test('roadmap groups planned and unplanned milestones and links tasks, runs and exact result revisions', async () => {
  await goList(); await page.getByRole('link', { name: '合成里程碑 first', exact: true }).waitFor();
  assert.equal(await page.locator('.roadmap-month').count(), 3);
  assert.equal(await page.locator('progress').count(), 2);
  assert.equal(await page.locator('.milestone-row').filter({ hasText: '合成里程碑 unscheduled' }).getByText('尚未关联任务', { exact: true }).count(), 1);
  if (process.env.ROADMAP_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.ROADMAP_SCREENSHOT_DIR}/roadmap-desktop.png`, fullPage: true });
  await page.getByRole('searchbox', { name: '搜索里程碑' }).fill('first'); assert.equal(await page.locator('.milestone-row').count(), 1);
  await page.getByRole('link', { name: '合成里程碑 first', exact: true }).click();
  assert.equal(await page.getByRole('link', { name: '管理关联任务', exact: true }).getAttribute('href'), '/projects/project-a/tasks?milestone=first');
  assert.equal(await page.getByRole('link', { name: '合成验证任务', exact: true }).getAttribute('href'), '/projects/project-a/tasks/task-a');
  await page.locator('.task-evidence summary').click();
  assert.equal(await page.getByRole('link', { name: '合成运行', exact: true }).getAttribute('href'), '/projects/project-a/runs/run-a');
  assert.equal(await page.getByRole('link', { name: '合成数据表 v4', exact: true }).getAttribute('href'), '/projects/project-a/results/result-a?revision=4');
  if (process.env.ROADMAP_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.ROADMAP_SCREENSHOT_DIR}/roadmap-detail-desktop.png`, fullPage: true });
});

test('create saves date-only values and editing preserves a conflicting draft', async () => {
  await goList(); await page.getByRole('button', { name: '新建里程碑', exact: true }).click();
  await page.getByLabel('名称', { exact: true }).fill('合成新增阶段');
  await page.getByLabel('阶段目标', { exact: true }).fill('核对两组结果');
  await page.getByLabel('交付物', { exact: true }).fill('结果表');
  await page.getByLabel('开始日期').fill('2026-03-01'); await page.getByLabel('截止日期').fill('2026-03-20');
  await page.getByRole('button', { name: '保存里程碑', exact: true }).click(); await page.waitForURL('**/roadmap/created');
  const created = requests.find(req => req.method === 'POST'); assert.equal(created.body.start_date, '2026-03-01'); assert.equal(created.body.due_date, '2026-03-20');
  await page.getByRole('button', { name: '编辑', exact: true }).click(); await page.getByLabel('名称', { exact: true }).fill('保留草稿'); conflict = true;
  await page.getByRole('button', { name: '保存里程碑', exact: true }).click(); await page.getByRole('alert').getByText('里程碑已被其他成员修改。请关闭表单并刷新后重试。', { exact: true }).waitFor();
  assert.equal(await page.getByLabel('名称', { exact: true }).inputValue(), '保留草稿'); assert.equal(requests.find(req => req.method === 'PATCH').body.version, 1);
  page.once('dialog', dialog => dialog.dismiss()); await page.getByRole('button', { name: '取消', exact: true }).click(); assert.equal(await page.getByRole('dialog').count(), 1);
});

test('moving a milestone to trash uses the displayed version and cancellation leaves it intact', async () => {
  await goDetail(); page.once('dialog', dialog => dialog.dismiss()); await page.getByRole('button', { name: '移入回收站', exact: true }).click(); assert.equal(requests.filter(req => req.method === 'DELETE').length, 0);
  page.once('dialog', dialog => dialog.accept()); await page.getByRole('button', { name: '移入回收站', exact: true }).click(); await page.waitForURL('**/projects/project-a/roadmap');
  assert.equal(requests.find(req => req.method === 'DELETE').search, '?version=3');
  assert.equal(await page.getByRole('link', { name: '合成里程碑 first', exact: true }).count(), 0);
});

test('read-only membership hides writes and mobile roadmap remains within the viewport', async () => {
  role = 'viewer'; await goList(); await page.getByRole('link', { name: '合成里程碑 first', exact: true }).waitFor(); assert.equal(await page.getByRole('button', { name: '新建里程碑', exact: true }).count(), 0);
  await page.setViewportSize({ width: 390, height: 844 }); assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  if (process.env.ROADMAP_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.ROADMAP_SCREENSHOT_DIR}/roadmap-mobile.png`, fullPage: true });
  await page.getByRole('link', { name: '合成里程碑 first', exact: true }).click(); await page.getByRole('heading', { name: '合成里程碑 first', exact: true }).waitFor();
  assert.equal(await page.getByRole('button', { name: '编辑', exact: true }).count(), 0); assert.equal(await page.getByRole('button', { name: '移入回收站', exact: true }).count(), 0);
  await page.locator('.task-evidence summary').click(); assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  if (process.env.ROADMAP_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.ROADMAP_SCREENSHOT_DIR}/roadmap-detail-mobile.png`, fullPage: true });
});

test('milestone picker retains unavailable links and ignores responses from the previous project', async () => {
  let releaseOld; const gate = new Promise(resolve => { releaseOld = resolve; }); let fail = false;
  await page.route('**/api/milestones?project_id=*', async route => { const id = new URL(route.request().url()).searchParams.get('project_id'); if (id === 'old') await gate; if (fail) return route.fulfill({ status: 503, json: { detail: '暂时不可用' } }); return route.fulfill({ json: [makeMilestone(id, { title: id === 'new' ? '当前项目阶段' : '旧项目阶段' })] }); });
  await page.route('**/__picker_test.html', route => route.fulfill({ contentType: 'text/html', body: `<html><body><div id="app"></div><script type="module">import{createApp,h,reactive}from'/node_modules/.vite/deps/vue.js';import Picker from'/src/components/MilestonePicker.vue';import'/src/style.css';window.state=reactive({projectId:'old',modelValue:'missing'});window.changes=[];createApp({render:()=>h(Picker,{...window.state,'onUpdate:modelValue':value=>{window.state.modelValue=value;window.changes.push(value)}})}).mount('#app');</script></body></html>` }));
  await page.goto(`${base}/__picker_test.html`); await page.waitForFunction(() => !!window.state); await page.evaluate(() => { window.state.projectId = 'new'; }); await page.getByRole('combobox', { name: '所属里程碑' }).filter({ hasText: '当前关联（不可用）' }).waitFor(); releaseOld();
  await page.getByRole('combobox', { name: '所属里程碑' }).click(); await page.getByRole('option', { name: '当前项目阶段', exact: true }).waitFor(); assert.equal(await page.getByRole('option', { name: '旧项目阶段', exact: true }).count(), 0); await page.keyboard.press('Escape');
  assert.deepEqual(await page.evaluate(() => window.changes), []); fail = true; await page.evaluate(() => { window.state.projectId = 'broken'; }); await page.getByRole('alert').waitFor(); assert.equal(await page.getByRole('combobox', { name: '所属里程碑' }).isDisabled(), true); assert.equal(await page.evaluate(() => window.state.modelValue), 'missing'); fail = false; await page.getByRole('button', { name: '重试', exact: true }).click(); await page.waitForFunction(() => !document.querySelector('[role=combobox]').disabled);
});


test('failed reads show retry without an empty-state claim and access loss clears previous milestones', async () => {
  listStatus = 503; await goList(); await page.getByRole('alert').waitFor();
  assert.equal(await page.getByRole('heading', { name: '安排第一个里程碑', exact: true }).count(), 0);
  listStatus = 200; await page.getByRole('button', { name: '重试', exact: true }).click();
  await page.getByRole('link', { name: '合成里程碑 first', exact: true }).waitFor();
  listStatus = 403; await page.getByRole('button', { name: '刷新路线图', exact: true }).click();
  await page.getByRole('alert').waitFor();
  assert.equal(await page.locator('.milestone-row').count(), 0);
  assert.equal(await page.getByRole('heading', { name: '安排第一个里程碑', exact: true }).count(), 0);
});


for (const detail of [false, true]) {
  test(`slow ${detail ? 'milestone' : 'roadmap'} reads survive multiple polling intervals`, async () => {
    await page.clock.install();
    const { promise: gate, resolve: release } = Promise.withResolvers();
    const target = detail ? '**/api/milestones/first' : '**/api/milestones?project_id=project-a';
    const started = page.waitForRequest(target);
    let reads = 0;
    await page.route(target, async route => {
      reads++;
      await gate;
      await route.fulfill({ json: detail ? { ...rows[0], tasks: [] } : rows });
    });
    await page.goto(`${base}/projects/project-a/roadmap${detail ? '/first' : ''}`);
    await started;
    await page.clock.runFor(21000);
    release();
    await page.getByRole(detail ? 'heading' : 'link', { name: rows[0].title, exact: true }).waitFor();
    assert.equal(reads, 1);
    const nextRead = page.waitForResponse(target);
    await page.clock.runFor(10000);
    await nextRead;
    assert.equal(reads, 2);
  });
}

test('returning from a milestone reads the latest roadmap immediately', async () => {
  await goList();
  await page.getByRole('link', { name: rows[0].title, exact: true }).click();
  await page.getByRole('heading', { name: rows[0].title, exact: true }).waitFor();
  rows[0].title = '协作者已调整里程碑';
  await page.getByRole('button', { name: '刷新里程碑' }).click();
  await page.getByRole('heading', { name: rows[0].title, exact: true }).waitFor();
  await page.getByRole('link', { name: '返回路线图' }).click();
  await page.getByRole('link', { name: rows[0].title, exact: true }).waitFor({ timeout: 2500 });
});

test('leaving during the post-save list refresh cannot navigate back into the saved milestone', async () => {
  await goList(); await page.getByRole('link', { name: '合成里程碑 first', exact: true }).waitFor();
  let releaseRefresh, refreshRequested; const gate = new Promise(resolve => { releaseRefresh = resolve; }); const requested = new Promise(resolve => { refreshRequested = resolve; });
  await page.route('**/api/milestones?project_id=project-a', async route => { refreshRequested(); await gate; await route.fulfill({ json: rows }); });
  await page.getByRole('button', { name: '新建里程碑', exact: true }).click();
  await page.getByLabel('名称', { exact: true }).fill('异步保存阶段');
  await page.getByRole('button', { name: '保存里程碑', exact: true }).click(); await requested;
  await page.getByRole('link', { name: '任务看板', exact: true }).click(); await page.waitForURL('**/projects/project-a/tasks');
  const response = page.waitForResponse(r => r.url().endsWith('/api/milestones?project_id=project-a')); releaseRefresh(); await response;
  await page.getByRole('heading', { name: '任务', exact: true }).waitFor();
  await page.waitForFunction(() => !document.querySelector('.roadmap-page'));
  assert.equal(new URL(page.url()).pathname, '/projects/project-a/tasks');
});
