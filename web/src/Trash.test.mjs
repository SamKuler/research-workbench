import test, { before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../', import.meta.url));
let server, browser, page, base, role, rows, requests, errors, failPurge, holdList, holdAction, held, tasks, documents, milestones;
const deletedAt = '2026-01-02T03:04:00.123456+00:00';
const makeRow = (id, kind, title, document_kind) => ({ id, kind, title, deleted_at: deletedAt, ...(document_kind ? { document_kind } : {}) });
before(async () => {
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '0'], { cwd: web, stdio: ['ignore', 'pipe', 'pipe'] });
  await Promise.race([new Promise((resolve, reject) => { server.stdout.on('data', data => { const match = String(data).match(/http:\/\/127\.0\.0\.1:\d+/); if (match) { base = match[0]; resolve(); } }); server.stderr.pipe(process.stderr); server.once('exit', code => reject(new Error(`Vite exited ${code}`))); }), new Promise((_, reject) => setTimeout(() => reject(new Error('Vite did not start')), 20000).unref())]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL, headless: true });
});
after(async () => { await browser?.close(); if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); } });
beforeEach(async () => {
  page = await browser.newPage({ viewport: { width: 1440, height: 950 } }); page.setDefaultTimeout(8000);
  role = 'owner'; requests = []; errors = []; failPurge = false; holdList = false; holdAction = false; held = undefined;
  rows = { alpha: [makeRow('t', 'task', '合成任务'), makeRow('r', 'reference', '合成文献'), makeRow('e', 'expense', '合成支出'), makeRow('d', 'document', '合成文档', 'doc'), makeRow('s', 'document', '合成演示稿', 'deck'), makeRow('m', 'milestone', '合成里程碑')], beta: [makeRow('other', 'task', '另一个项目的任务')] };
  tasks = ['one', 'two'].map((id, index) => ({ id, project_id: 'alpha', title: `合成任务${index + 1}`, description: '', status: 'todo', priority: 'p1', due_at: null, budget_usd: null, milestone_id: index ? null : 'mile-one', created_at: deletedAt, updated_at: deletedAt }));
  documents = [{ id: 'doc-one', project_id: 'alpha', title: '活动文档', kind: 'doc', version: 3, content: { type: 'doc', content: [] }, archived_at: null, updated_at: deletedAt }];
  milestones = [{ id: 'mile-one', project_id: 'alpha', title: '第一里程碑', description: '', status: 'planned', position: 0, due_at: null, completed_at: null, version: 1, created_at: deletedAt, updated_at: deletedAt }];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/**', async route => {
    const req = route.request(), u = new URL(req.url()), method = req.method();
    requests.push({ path: u.pathname, search: u.search, method, body: req.postData() ? req.postDataJSON() : undefined });
    if (u.pathname === '/api/auth/me') return route.fulfill({ json: { ok: true, id: 'account', username: 'synthetic', display_name: '合成账号', is_admin: true, version: 1 } });
    if (u.pathname === '/api/projects') return route.fulfill({ json: ['alpha', 'beta'].map(id => ({ id, name: `合成项目 ${id}`, role, description: '', external_links: [], created_at: deletedAt, budget_usd: null })) });
    if (u.pathname === '/api/trash') {
      const selected = rows[u.searchParams.get('project_id')] || [];
      if (holdList && u.searchParams.get('project_id') === 'alpha') { held = () => route.fulfill({ json: selected }).catch(() => {}); return; }
      return route.fulfill({ json: selected });
    }
    if (u.pathname.startsWith('/api/trash/')) {
      const id = u.pathname.split('/')[4];
      if (holdAction) { held = () => route.fulfill({ status: 204 }).catch(() => {}); return; }
      if (method === 'DELETE' && failPurge) return route.fulfill({ status: 409, json: { detail: 'Changed deletion instance' } });
      rows.alpha = rows.alpha.filter(row => row.id !== id);
      return route.fulfill({ status: 204 });
    }
    if (u.pathname === '/api/tasks' && method === 'POST') { const item = { ...req.postDataJSON(), id: 'created', created_at: deletedAt, updated_at: deletedAt }; tasks.push(item); return route.fulfill({ json: item }); }
    if (u.pathname === '/api/tasks') return route.fulfill({ json: tasks });
    if (u.pathname.startsWith('/api/tasks/') && method === 'DELETE') { tasks = tasks.filter(row => row.id !== u.pathname.split('/')[3]); return route.fulfill({ status: 204 }); }
    if (u.pathname === '/api/documents') return route.fulfill({ json: documents });
    if (u.pathname.startsWith('/api/documents/') && method === 'DELETE') { documents = []; return route.fulfill({ status: 204 }); }
    if (u.pathname === '/api/milestones') return route.fulfill({ json: milestones });
    if (u.pathname === '/api/admin/users') return route.fulfill({ json: [] });
    if (u.pathname === '/api/budget') return route.fulfill({ json: { budget_usd: null, allocated_usd: 0, spent_usd: 0, remaining_usd: null, unreported_runs: 0, unconverted_items: 0, native_costs: { USD: 0, CNY: 0 }, tasks: [], expenses: [] } });
    return route.fulfill({ json: [] });
  });
});
afterEach(async () => { assert.deepEqual(errors, []); await page.close(); });
const openTrash = async (project = 'alpha') => { await page.goto(`${base}/projects/${project}/trash`); await page.getByRole('heading', { name: '回收站', exact: true }).waitFor(); await page.locator('.trash-row').first().waitFor(); };
const switchRoute = path => page.evaluate(path => { history.pushState({}, '', path); dispatchEvent(new PopStateEvent('popstate')); }, path);

test('trash filters resources and restores using the exact deletion instance', async () => {
  await openTrash(); assert.equal(await page.locator('.trash-row').count(), 6);
  await page.getByRole('combobox', { name: '回收站类型' }).click(); await page.getByRole('option', { name: '研究材料', exact: true }).click(); assert.equal(await page.locator('.trash-row').count(), 2);
  await page.getByRole('searchbox', { name: '搜索回收站' }).fill('演示稿'); assert.equal(await page.locator('.trash-row').count(), 1);
  await page.getByRole('button', { name: '恢复：合成演示稿', exact: true }).click(); await page.getByRole('link', { name: '查看恢复内容' }).waitFor();
  assert.equal(await page.getByRole('link', { name: '查看恢复内容' }).getAttribute('href'), '/projects/alpha/materials/deck/s');
  const restore = requests.find(r => r.method === 'POST' && r.path === '/api/trash/document/s/restore'); assert.deepEqual(restore.body, { deleted_at: deletedAt });
  assert.equal(rows.alpha.length, 5);
});

test('purge cancellation and stale failure retain rows, refresh supplies the latest token', async () => {
  await openTrash(); page.once('dialog', dialog => dialog.dismiss()); await page.getByRole('button', { name: '彻底删除：合成任务', exact: true }).click(); assert.equal(requests.filter(r => r.method === 'DELETE').length, 0);
  failPurge = true; page.once('dialog', dialog => dialog.accept()); await page.getByRole('button', { name: '彻底删除：合成任务', exact: true }).click(); await page.getByRole('alert').waitFor(); assert.equal(await page.locator('.trash-row').count(), 6);
  rows.alpha[0].deleted_at = '2026-01-03T04:05:00.654321+00:00'; await page.getByRole('button', { name: '刷新回收站' }).click(); await page.getByRole('alert').waitFor({ state: 'hidden' });
  failPurge = false; page.once('dialog', dialog => dialog.accept()); await page.getByRole('button', { name: '彻底删除：合成任务', exact: true }).click(); await page.getByRole('button', { name: '彻底删除：合成任务', exact: true }).waitFor({ state: 'hidden' });
  const removed = requests.filter(r => r.method === 'DELETE').at(-1); assert.equal(new URLSearchParams(removed.search).get('deleted_at'), '2026-01-03T04:05:00.654321+00:00');
  assert.equal(await page.locator('.trash-row').count(), 5);
});

test('project permissions control actions independently of site admin status, including mobile', async () => {
  role = 'editor'; await openTrash(); assert.equal(await page.getByRole('button', { name: /^恢复：/ }).count(), 6); assert.equal(await page.getByRole('button', { name: /^彻底删除：/ }).count(), 0);
  role = 'viewer'; await page.reload(); await page.locator('.trash-row').first().waitFor(); assert.equal(await page.locator('.trash-actions button').count(), 0);
  role = 'owner'; await page.reload(); await page.locator('.trash-row').first().waitFor();
  await page.screenshot({ path: new URL('../../.local/trash-desktop.png', import.meta.url).pathname });
  await page.setViewportSize({ width: 390, height: 844 }); await page.getByRole('button', { name: '打开导航', exact: true }).waitFor(); await page.waitForFunction(() => document.querySelectorAll('.workspace-header').length === 1); assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({ path: new URL('../../.local/trash-mobile.png', import.meta.url).pathname });
  await page.goto(base + '/admin/users'); await page.getByRole('heading', { name: '账号管理', exact: true }).waitFor(); await page.getByRole('button', { name: '打开导航' }).click(); assert.equal(await page.getByRole('link', { name: '回收站', exact: true }).count(), 0);
});

test('switching projects isolates pending list and restore responses', async () => {
  await openTrash(); holdList = true; await page.getByRole('button', { name: '刷新回收站' }).click(); await assertSoon(() => held);
  const resolveList = held; await switchRoute('/projects/beta/trash'); await page.getByText('另一个项目的任务', { exact: true }).waitFor(); await resolveList(); assert.equal(await page.getByText('合成任务', { exact: true }).count(), 0);
  holdList = false; held = undefined; await switchRoute('/projects/alpha/trash'); await page.getByText('合成任务', { exact: true }).waitFor(); holdAction = true; await page.getByRole('button', { name: '恢复：合成任务', exact: true }).click(); await assertSoon(() => held);
  const resolveAction = held; await switchRoute('/projects/beta/trash'); await page.getByText('另一个项目的任务', { exact: true }).waitFor(); await resolveAction(); assert.equal(await page.locator('.trash-notice').count(), 0);
});
async function assertSoon(check) { for (let i = 0; i < 40 && !check(); i++) await new Promise(resolve => setTimeout(resolve, 25)); assert(check()); }

test('tasks keep milestone filtering when opened, preselect new tasks and move to trash', async () => {
  await page.goto(base + '/projects/alpha/tasks?milestone=mile-one'); await page.getByRole('button', { name: '合成任务1', exact: true }).waitFor(); assert.equal(await page.locator('.task-table tbody tr').count(), 1);
  await page.getByRole('button', { name: '合成任务1', exact: true }).click(); await page.getByRole('dialog').waitFor(); assert.equal(new URL(page.url()).searchParams.get('milestone'), 'mile-one');
  await page.getByRole('button', { name: '关闭任务表单' }).click(); await page.getByRole('dialog').waitFor({ state: 'hidden' }); assert.equal(new URL(page.url()).searchParams.get('milestone'), 'mile-one');
  await page.getByRole('button', { name: '新建任务', exact: true }).click(); await page.getByRole('combobox', { name: '所属里程碑', exact: true }).filter({ hasText: '第一里程碑' }).waitFor(); assert.match(await page.getByRole('combobox', { name: '所属里程碑', exact: true }).textContent(), /第一里程碑/);
  await page.getByLabel('任务名称', { exact: true }).fill('新建关联任务'); await page.getByRole('button', { name: '保存任务', exact: true }).click(); await page.getByRole('dialog').waitFor({ state: 'hidden' }); assert.equal(requests.find(r => r.method === 'POST' && r.path === '/api/tasks').body.milestone_id, 'mile-one');
  await page.getByRole('button', { name: '合成任务1', exact: true }).click(); page.once('dialog', dialog => { assert.match(dialog.message(), /移入回收站/); return dialog.accept(); }); await page.getByRole('button', { name: '移入回收站', exact: true }).click(); await page.getByRole('dialog').waitFor({ state: 'hidden' }); assert(tasks.every(task => task.id !== 'one')); assert.equal(new URL(page.url()).searchParams.get('milestone'), 'mile-one');
});

test('materials expose archive and trash as separate actions and pass the current version', async () => {
  await page.goto(base + '/projects/alpha/materials'); await page.getByRole('link', { name: '活动文档', exact: true }).waitFor(); await page.getByRole('button', { name: '更多操作：活动文档', exact: true }).click();
  await page.getByRole('menuitem', { name: '归档', exact: true }).waitFor(); await page.getByRole('menuitem', { name: '移入回收站', exact: true }).waitFor();
  const appearance = await page.locator('.material-row-menu').evaluate(el => ({ width: el.getBoundingClientRect().width, background: getComputedStyle(el).backgroundColor })); assert(appearance.width >= 170); assert.equal(appearance.background, 'rgb(255, 255, 255)');
  page.once('dialog', dialog => dialog.accept()); await page.getByRole('menuitem', { name: '移入回收站', exact: true }).click(); await page.getByRole('link', { name: '活动文档', exact: true }).waitFor({ state: 'hidden' });
  const removed = requests.find(r => r.method === 'DELETE' && r.path === '/api/documents/doc-one'); assert.equal(new URLSearchParams(removed.search).get('version'), '3');
});
