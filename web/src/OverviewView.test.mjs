import test, { before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../', import.meta.url));

let server, browser, page, base, requests, errors, overviews, heldOverview, overviewFailure;
const created = '2026-12-01T01:00:00+00:00';
const makeProject = (id, name) => ({
  id, name, role: 'owner', description: `${name} 描述`, created_at: created,
  external_links: [{ label: '仓库', url: 'https://example.test/repo' }], budget_usd: 100,
});
const makeRun = (id = 'run-1') => ({
  id, name: '实时训练', status: 'running',
  stage: 'epoch 3', total: 10, completed: 4, cost_usd: 2.5, cost_reported: true, cost_cny: 0,
  heartbeat_at: created, is_stale: false,
});
const makeOverview = (id, name, overrides = {}) => ({
  project: makeProject(id, name),
  documents: [
    { id: 'doc-1', project_id: id, title: `${name} 报告`, kind: 'doc', version: 2, updated_at: created, archived_at: null },
    { id: 'deck-1', project_id: id, title: `${name} 汇报`, kind: 'deck', version: 1, updated_at: created, archived_at: null },
  ],
  task_counts: { total: 4, done: 1 },
  upcoming_tasks: [
    { id: 'task-1', title: `${name} 待办`, status: 'queued', due_at: '2026-12-10T00:00:00Z' },
  ],
  references: [
    { id: 'ref-1', title: `${name} 论文`, authors: 'Author A', year: 2026 },
  ],
  budget: {
    budget_usd: 100, allocated_usd: 40, unallocated_usd: 60, run_cost_usd: 10, expense_cost_usd: 2.5,
    spent_usd: 12.5, remaining_usd: 87.5, unreported_runs: 0, unconverted_items: 0,
    native_costs: { USD: 12.5, CNY: 0 }, task_budgets_set: 1, task_count: 4,
  },
  running_runs: [],
  ...overrides,
});

async function assertSoon(check) {
  for (let i = 0; i < 80 && !check(); i++) await new Promise(resolve => setTimeout(resolve, 25));
  assert(check());
}

before(async () => {
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '0'], {
    cwd: web, stdio: ['ignore', 'pipe', 'pipe'],
  });
  await Promise.race([
    new Promise((resolve, reject) => {
      server.stdout.on('data', data => {
        const match = String(data).match(/http:\/\/127\.0\.0\.1:\d+/);
        if (match) { base = match[0]; resolve(); }
      });
      server.stderr.pipe(process.stderr);
      server.once('exit', code => reject(new Error(`Vite exited ${code}`)));
    }),
    new Promise((_, reject) => setTimeout(() => reject(new Error('Vite did not start')), 20000).unref()),
  ]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome', headless: true });
});

after(async () => {
  await browser?.close();
  if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); }
});

beforeEach(async () => {
  page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
  page.setDefaultTimeout(10000);
  requests = []; errors = []; heldOverview = undefined; overviewFailure = 0;
  overviews = {
    alpha: makeOverview('alpha', '项目甲'),
    beta: makeOverview('beta', '项目乙'),
  };
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/slide-editor/**', route => route.fulfill({ contentType: 'text/html', body: '<!doctype html><html><body></body></html>' }));
  await page.route('**/api/**', async route => {
    const req = route.request();
    const u = new URL(req.url());
    requests.push({ path: u.pathname, search: u.search, method: req.method() });
    if (u.pathname === '/api/auth/me') {
      return route.fulfill({ json: { ok: true, id: 'acct', username: 'synthetic', display_name: '测试员', is_admin: false, version: 1 } });
    }
    if (u.pathname === '/api/projects') {
      return route.fulfill({ json: [overviews.alpha.project, overviews.beta.project] });
    }
    if (u.pathname === '/api/notifications') {
      return route.fulfill({ json: { items: [], unread_count: 0, has_more: false } });
    }
    if (u.pathname === '/api/pins') {
      return route.fulfill({ json: [] });
    }
    const overviewMatch = u.pathname.match(/^\/api\/projects\/([^/]+)\/overview$/);
    if (overviewMatch) {
      const id = overviewMatch[1];
      if (heldOverview === 'next') {
        const snapshot = overviews[id];
        heldOverview = () => route.fulfill({ json: snapshot }).catch(() => {});
        return;
      }
      if (overviewFailure) {
        return route.fulfill({ status: overviewFailure, json: { detail: '概览服务繁忙' } });
      }
      return route.fulfill({ json: overviews[id] });
    }
    const projectMatch = u.pathname.match(/^\/api\/projects\/([^/]+)$/);
    if (projectMatch) return route.fulfill({ json: overviews[projectMatch[1]].project });
    if (u.pathname === '/api/documents') {
      const pid = u.searchParams.get('project_id') || 'alpha';
      return route.fulfill({ json: overviews[pid]?.documents || [] });
    }
    const docMatch = u.pathname.match(/^\/api\/documents\/([^/]+)$/);
    if (docMatch) {
      const id = docMatch[1];
      return route.fulfill({
        json: {
          id, project_id: 'alpha', title: id === 'deck-1' ? '项目甲 汇报' : '项目甲 报告',
          kind: id === 'deck-1' ? 'deck' : 'doc', version: 1, updated_at: created, archived_at: null,
          content: id === 'deck-1' ? { slides: [] } : { type: 'doc', content: [{ type: 'paragraph' }] },
        },
      });
    }
    if (u.pathname === '/api/results') return route.fulfill({ json: [] });
    return route.fulfill({ json: [] });
  });
});

afterEach(async () => {
  assert.deepEqual(errors, []);
  await page.close();
});

const overviewRequests = (id = 'alpha') => requests.filter(r => r.path === `/api/projects/${id}/overview`);

test('booting into overview uses one aggregate request and avoids duplicate /api/projects fetch', async () => {
  await page.goto(`${base}/`);
  await page.getByRole('heading', { name: '项目甲', exact: true }).waitFor();
  await page.getByRole('link', { name: /项目甲 报告/ }).waitFor();
  await page.getByRole('link', { name: /项目甲 待办/ }).waitFor();
  await page.getByRole('link', { name: /项目甲 论文/ }).waitFor();
  await page.getByText('1 / 4 项完成', { exact: true }).waitFor();

  assert.equal(requests.filter(r => r.path === '/api/projects').length, 1);
  assert.equal(overviewRequests('alpha').length, 1);
  for (const legacy of ['/api/documents', '/api/tasks', '/api/runs', '/api/references', '/api/budget', '/api/projects/alpha']) {
    assert.equal(requests.filter(r => r.path === legacy).length, 0, `unexpected legacy overview request: ${legacy}`);
  }
});

test('slow overview requests never overlap when timers elapse', async () => {
  await page.clock.install();
  heldOverview = 'next';
  await page.goto(`${base}/projects/alpha/overview`);
  await assertSoon(() => typeof heldOverview === 'function');
  assert.equal(overviewRequests('alpha').length, 1);

  await page.clock.runFor(20000);
  await new Promise(resolve => setTimeout(resolve, 100));
  assert.equal(overviewRequests('alpha').length, 1);

  heldOverview();
  await page.getByRole('heading', { name: '项目甲', exact: true }).waitFor();
});

test('overview polls slowly when idle, every 5s with running runs, pauses when hidden, and stops on error', async () => {
  await page.clock.install();
  await page.goto(`${base}/projects/alpha/overview`);
  await page.getByRole('heading', { name: '项目甲', exact: true }).waitFor();
  assert.equal(overviewRequests('alpha').length, 1);

  // Idle project must not poll every 5s.
  await page.clock.runFor(15000);
  await new Promise(resolve => setTimeout(resolve, 100));
  assert.equal(overviewRequests('alpha').length, 1);

  // Idle project refreshes once at 30s and transitions to active 5s polling when a run appears.
  overviews.alpha = makeOverview('alpha', '项目甲', { running_runs: [makeRun()] });
  await page.clock.runFor(16000);
  await page.getByRole('link', { name: /实时训练/ }).waitFor();
  assert.equal(overviewRequests('alpha').length, 2);

  // Active run polls again within 5s.
  await page.clock.runFor(5500);
  await assertSoon(() => overviewRequests('alpha').length === 3);

  // Hidden tab clears timer and pauses polling completely.
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await page.clock.runFor(15000);
  await new Promise(resolve => setTimeout(resolve, 100));
  assert.equal(overviewRequests('alpha').length, 3);

  // Transient error preserves data and pauses automatic polling until manual retry recovers.
  overviewFailure = 503;
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => false });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await page.getByRole('alert').filter({ hasText: '概览服务繁忙' }).waitFor();
  const afterError = overviewRequests('alpha').length;
  await page.clock.runFor(15000);
  await new Promise(resolve => setTimeout(resolve, 100));
  assert.equal(overviewRequests('alpha').length, afterError);
  assert.equal(await page.getByRole('heading', { name: '项目甲', exact: true }).count(), 1);

  overviewFailure = 0;
  await page.getByRole('button', { name: '重试', exact: true }).click();
  await page.getByRole('alert').waitFor({ state: 'hidden' });
  const afterRetry = overviewRequests('alpha').length;
  await page.clock.runFor(5500);
  await assertSoon(() => overviewRequests('alpha').length === afterRetry + 1);

  // Access loss clears retained overview data.
  overviewFailure = 403;
  await page.clock.runFor(5500);
  await page.getByRole('alert').filter({ hasText: '无法读取项目。' }).waitFor();
  assert.equal(await page.locator('.overview-layout').count(), 0);
});

test('switching projects ignores late responses from the previous project', async () => {
  heldOverview = 'next';
  await page.goto(`${base}/projects/alpha/overview`);
  await assertSoon(() => typeof heldOverview === 'function');
  const finishAlpha = heldOverview;
  heldOverview = undefined;

  await page.getByRole('button', { name: '收起导航' }).click();
  await page.getByRole('combobox', { name: '切换项目' }).click();
  await page.getByRole('option', { name: '项目乙', exact: true }).click();
  await page.getByRole('heading', { name: '项目乙', exact: true }).waitFor();

  finishAlpha();
  await new Promise(resolve => setTimeout(resolve, 100));
  assert.equal(await page.getByRole('heading', { name: '项目乙', exact: true }).count(), 1);
  assert.equal(await page.getByRole('heading', { name: '项目甲', exact: true }).count(), 0);
});

test('materials, document editor, and slide editor list documents with include_content=false', async () => {
  await page.goto(`${base}/projects/alpha/materials`);
  await page.getByRole('link', { name: '项目甲 报告', exact: true }).waitFor();

  await page.goto(`${base}/projects/alpha/materials/doc/doc-1`);
  await page.getByLabel('文档标题').waitFor();

  await page.goto(`${base}/projects/alpha/materials/deck/deck-1`);
  await page.locator('iframe').waitFor();

  const docLists = requests.filter(r => r.path === '/api/documents');
  assert.ok(docLists.length >= 3, `expected at least 3 document list calls, got ${docLists.length}`);
  for (const call of docLists) {
    assert.equal(new URLSearchParams(call.search).get('include_content'), 'false', `missing include_content=false on ${call.path}${call.search}`);
  }
});

test('history preview and comparison keep their own selection and position', async () => {
  const versions = [2,1].map(version => ({
    version, title:'项目甲 报告', kind:'doc', created_at:created,
    content:{type:'doc',content:Array.from({length:40},(_,i)=>({
      type:'paragraph',content:[{type:'text',text:`第 ${i} 行 · 版本 ${version}`}]
    }))},
  }));
  let reads = 0;
  await page.route('**/api/documents/doc-1/versions', route => route.fulfill({json:versions}));
  await page.route('**/api/documents/doc-1/versions/*', route => {
    reads++;
    return route.fulfill({json:versions.find(item => route.request().url().endsWith('/'+item.version))});
  });
  await page.goto(`${base}/projects/alpha/materials`);
  await page.getByRole('button',{name:'历史版本：项目甲 报告'}).click();
  const dialog = page.getByRole('dialog');
  await dialog.locator('.history-document').waitFor();
  assert.equal(reads,1);
  const compare = dialog.getByRole('button',{name:'版本比较'});
  await compare.click();
  const filter = dialog.getByLabel('仅显示变化');
  await filter.uncheck();
  const diff = dialog.locator('.version-diff');
  await diff.evaluate(el => el.scrollTop = 260);
  const before = reads;
  await dialog.getByRole('button',{name:'版本预览'}).click();
  await compare.click();
  assert.equal(await filter.isChecked(), false);
  assert.equal(await diff.evaluate(el => el.scrollTop),260);
  assert.equal(reads,before);
  await dialog.getByRole('button',{name:'版本预览'}).click();
  await dialog.locator('.history-version').last().click();
  await compare.click();
  await dialog.locator('.diff-metadata').waitFor();
  assert.match(await dialog.getByRole('combobox',{name:'比较版本',exact:true}).innerText(), /v1/);
});

test('material, document and slide actions keep the same typography across editor breakpoints', async () => {
  const typography = locator => locator.first().evaluate(el => {
    const style = getComputedStyle(el);
    return [style.fontFamily, style.fontSize, style.fontWeight, style.lineHeight];
  });
  await page.goto(`${base}/projects/alpha/materials`);
  const standard = await typography(page.getByRole('button',{name:'新建材料'}));
  assert.deepEqual(await typography(page.getByRole('button',{name:/从文档整理演示稿/})), standard);
  for (const path of ['doc/doc-1','deck/deck-1']) {
    await page.goto(`${base}/projects/alpha/materials/${path}`);
    for (const width of [1440,390]) {
      await page.setViewportSize({width,height:860});
      const nav = page.locator('.document-main nav');
      assert.deepEqual(await typography(nav.getByRole('link',{name:'研究材料'})), standard);
      assert.deepEqual(await typography(nav.getByRole('button',{name:/新建文档|专注编辑/})), standard);
      assert.deepEqual(await typography(page.locator('.document-header button.primary')), standard);
    }
  }
});

test('overview creates a task through the guarded task form and respects read-only access', async () => {
  const saved = [];
  await page.route('**/api/tasks', route => {
    saved.push(route.request().postDataJSON());
    return route.fulfill({ json: { id: 'new-task' } });
  });
  await page.goto(`${base}/projects/alpha/overview`);
  await page.getByRole('link', { name: '新建任务' }).click();
  const drawer = page.getByRole('dialog');
  const title = drawer.getByLabel('任务名称');
  await title.fill('检查标注一致性');
  page.once('dialog', dialog => dialog.dismiss());
  await drawer.getByRole('button', { name: '关闭任务表单' }).click();
  assert.equal(await title.inputValue(), '检查标注一致性');
  assert.equal(saved.length, 0);
  await drawer.getByRole('button', { name: '保存任务' }).click();
  await page.waitForURL('**/projects/alpha/tasks');
  await drawer.waitFor({ state: 'hidden' });
  assert.equal(saved.length, 1);
  assert.equal(saved[0].project_id, 'alpha');
  assert.equal(saved[0].title, '检查标注一致性');

  overviews.beta.project.role = 'viewer';
  await page.goto(`${base}/projects/beta/overview`);
  await page.locator('.overview-layout').waitFor();
  assert.equal(await page.getByRole('link', { name: '新建任务' }).count(), 0);
  await page.goto(`${base}/projects/beta/tasks/new`);
  await page.getByRole('alert').waitFor();
  assert.equal(await drawer.count(), 0);
});

test('refreshing the overview keeps the project switcher in sync after a rename', async () => {
  await page.goto(`${base}/projects/alpha/overview`);
  await page.locator('.overview-layout').waitFor();
  overviews.alpha.project.name = '新项目名称';
  await page.getByRole('button', { name: '刷新项目概览' }).click();
  await page.getByRole('heading', { name: '新项目名称' }).waitFor();
  assert.equal(await page.getByRole('combobox', { name: '切换项目' }).innerText(), '新项目名称');
});

test('a refreshed project role reaches the task form and cancelling reuses list history', async () => {
  overviews.alpha.project.role = 'viewer';
  await page.goto(`${base}/projects/alpha/overview`);
  await page.locator('.overview-layout').waitFor();
  const create = page.getByRole('link', {name:'新建任务'});
  assert.equal(await create.count(), 0);
  overviews.alpha.project.role = 'editor';
  await page.getByRole('button', {name:'刷新项目概览'}).click();
  await create.click();
  const drawer = page.getByRole('dialog');
  const close = drawer.getByRole('button', {name:'关闭任务表单'});
  await close.click();
  await page.waitForURL('**/projects/alpha/tasks');
  for (let i = 0; i < 2; i++) {
    await page.getByRole('button', {name:'新建任务', exact:true}).click();
    await close.click();
    await page.waitForURL('**/projects/alpha/tasks');
    await drawer.waitFor({state:'hidden'});
  }
  await page.goBack();
  await page.waitForURL('**/projects/alpha/overview');
  await create.waitFor();
});

test('overview only plots known totals and keeps every active run reachable on narrow screens', async () => {
  overviews.alpha.running_runs = [
    makeRun('known'),
    { ...makeRun('unknown'), total: null },
    { ...makeRun('revised'), total: 2 },
    { ...makeRun('extra'), total: null, is_stale: true },
  ];
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto(`${base}/projects/alpha/overview`);
  const progress = page.locator('.live-run progress');
  await progress.first().waitFor();
  assert.deepEqual(await progress.evaluateAll(nodes => nodes.map(node => node.position)), [0.4]);
  assert.equal(await page.locator('.live-run').first().getAttribute('href'), '/projects/alpha/runs/extra');
  await page.locator('.run-expand').click();
  assert.equal(await page.locator('.live-run').count(), 4);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.locator('.live-run').last().click();
  await page.waitForURL('**/projects/alpha/runs/revised');
});
