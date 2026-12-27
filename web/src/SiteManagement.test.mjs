import test, { before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../', import.meta.url));
let server, browser, page, base, account, listedProjects, requests, errors;
const makeProject = (id, role) => ({ id, role, name: `Synthetic ${id}`, description: '', created_at: '2026-01-01', external_links: [], budget_usd: null });
before(async () => {
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '0'], { cwd: web, stdio: ['ignore', 'pipe', 'pipe'] });
  await Promise.race([new Promise((resolve, reject) => { server.stdout.on('data', data => { const match = String(data).match(/http:\/\/127\.0\.0\.1:\d+/); if (match) { base = match[0]; resolve(); } }); server.stderr.pipe(process.stderr); server.once('exit', code => reject(new Error(`Vite exited ${code}`))); }), new Promise((_, reject) => setTimeout(() => reject(new Error('Vite did not start')), 20000).unref())]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL, headless: true });
});
after(async () => { await browser?.close(); if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); } });
beforeEach(async () => {
  page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
  page.setDefaultTimeout(8000);
  errors = []; requests = [];
  page.on('pageerror', error => errors.push(error.message));
  account = { ok: true, id: 'synthetic-account', username: 'synthetic', display_name: '合成账号', is_admin: true, version: 1, last_login_at: null };
  listedProjects = [makeProject('alpha', 'owner'), makeProject('beta', 'viewer')];
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url()); requests.push(url.pathname);
    if (route.request().method() !== 'GET') return route.fulfill({ status: 405, json: { detail: 'Synthetic fixture is read-only' } });
    let result;
    if (url.pathname === '/api/auth/me' || url.pathname === '/api/account') result = account;
    else if (url.pathname === '/api/projects') result = listedProjects;
    else if (url.pathname === '/api/admin/users') {
      if (!account.is_admin) return route.fulfill({ status: 403, json: { detail: 'Permission denied' } });
      result = [{ ...account, disabled_at: null, project_count: listedProjects.length }, { ...account, id: 'ordinary-account', username: 'ordinary', display_name: '普通用户', is_admin: false, disabled_at: null, project_count: 0 }];
    } else if (/^\/api\/projects\/[^/]+\/overview$/.test(url.pathname)) {
      const project = listedProjects.find(item => item.id === url.pathname.split('/')[3]);
      result = {
        project,
        documents: [],
        task_counts: { total: 0, done: 0 },
        upcoming_tasks: [],
        references: [],
        budget: {
          budget_usd: null, allocated_usd: 0, unallocated_usd: null, run_cost_usd: 0, expense_cost_usd: 0,
          spent_usd: 0, remaining_usd: null, unreported_runs: 0, unconverted_items: 0,
          native_costs: { USD: 0, CNY: 0 }, task_budgets_set: 0, task_count: 0,
        },
        running_runs: [],
      };
    } else if (url.pathname.startsWith('/api/projects/')) result = listedProjects.find(project => project.id === url.pathname.split('/')[3]);
    else if (url.pathname === '/api/budget') result = { tasks: [], expenses: [], unallocated_usd: null, budget_usd: null, allocated_usd: 0, spent_usd: 0, remaining_usd: null, unreported_runs: 0, unconverted_items: 0, native_costs: { USD: 0, CNY: 0 } };
    else result = [];
    return route.fulfill({ json: result });
  });
});
afterEach(async () => { assert.deepEqual(errors, []); await page.close(); });
const openAdminMenu = async () => { await page.getByRole('button', { name: '账号菜单：合成账号' }).click(); await page.getByRole('menuitem', { name: '站点管理', exact: true }).click(); await page.getByRole('heading', { name: '账号管理', exact: true }).waitFor(); };

test('team refresh preserves active forms and one-time credentials while reflecting membership and permission changes', async () => {
  let teammate = '研究员甲';
  let invites = [], tokens = [];
  await page.route('**/api/projects/alpha/*', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname.split('/').at(-1);
    const project = listedProjects.find(item => item.id === 'alpha');
    if (!project) return route.fulfill({ status: 404, json: { detail: 'Resource not found' } });
    if (path === 'members') return route.fulfill({ json: [
      { user_id: account.id, display_name: account.display_name, username: account.username, role: project.role },
      { user_id: 'other', display_name: teammate, username: 'other', role: 'editor' },
    ] });
    if (path === 'invites') {
      if (request.method() === 'POST') {
        invites = [{ id: 'invite-1', role: 'viewer', expires_at: '2099-01-01' }];
        return route.fulfill({ json: { invite_token: 'synthetic-invitation' } });
      }
      return route.fulfill({ json: invites });
    }
    if (path === 'tokens') {
      if (request.method() === 'POST') {
        tokens = [{ id: 'token-1', prefix: 'synthetic', ...request.postDataJSON() }];
        return route.fulfill({ json: { token: 'synthetic-project-token' } });
      }
      return route.fulfill({ json: tokens });
    }
    return route.fallback();
  });
  await page.goto(`${base}/projects/alpha/team`);
  await page.getByRole('button', { name: '生成邀请链接' }).click();
  const invite = page.getByRole('textbox', { name: '邀请链接', exact: true });
  const inviteValue = await invite.inputValue();
  const name = page.getByRole('textbox', { name: '名称', exact: true });
  await name.fill('研究项目');
  const personal = page.getByRole('checkbox', { name: '绑定我的账号（个人凭证）' });
  assert.equal(await personal.isChecked(), false);
  await personal.check();
  await page.getByRole('button', { name: '生成 Token' }).click();
  const token = page.getByRole('textbox', { name: '新 Token', exact: true });
  await page.getByRole('button', { name: '撤销 Token' }).waitFor();
  assert.equal(tokens[0].personal, true);
  const refresh = page.getByRole('button', { name: '刷新成员与访问' });
  await name.fill('下一个凭证的名称');
  teammate = '研究员乙';
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  assert.equal(await refresh.isEnabled(), true);
  await refresh.click();
  await page.getByText(teammate, { exact: true }).waitFor();
  assert.equal(await name.inputValue(), '下一个凭证的名称');
  await name.clear();
  invites[0].consumed_at = '2026-03-05';
  tokens[0].revoked_at = '2026-03-05';
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await page.getByRole('cell', { name: '已使用' }).waitFor();
  await page.getByRole('cell', { name: '已撤销' }).waitFor();
  assert.equal(await invite.inputValue(), inviteValue);
  assert.equal(await token.inputValue(), 'synthetic-project-token');

  listedProjects[0].role = 'viewer';
  await refresh.click();
  await page.locator('.workspace-header .quiet-tag').filter({ hasText: '查看者' }).waitFor();
  assert.equal(await invite.count(), 0);
  assert.equal(await token.count(), 0);
  assert.equal(await page.getByRole('button', { name: '生成 Token' }).count(), 0);
  listedProjects[0].role = 'editor';
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.getByRole('heading', { name: '我的实验凭证' }).waitFor();
  assert.equal(await page.getByRole('button', { name: '生成邀请链接' }).count(), 0);
  listedProjects.shift();
  await refresh.click();
  await page.getByRole('heading', { name: '项目不可访问' }).waitFor();
  assert.equal(await page.getByText(teammate, { exact: true }).count(), 0);
});

test('site administration uses its own navigation and returns to the actual previous project', async () => {
  await page.goto(`${base}/projects/beta/tasks`);
  await page.getByRole('heading', { name: '任务', exact: true }).waitFor();
  assert.equal(await page.locator('.workspace-header .quiet-tag').innerText(), '查看者');
  assert.equal(await page.getByRole('button', { name: '新建任务', exact: true }).count(), 0);
  await openAdminMenu();
  await page.getByRole('navigation', { name: '站点管理导航', exact: true }).waitFor();
  assert.equal(await page.getByRole('navigation', { name: '项目导航', exact: true }).count(), 0);
  assert.equal(await page.getByRole('combobox', { name: '切换项目' }).count(), 0);
  assert.equal(await page.getByRole('button', { name: '新建项目', exact: true }).count(), 0);
  assert.equal(await page.locator('.workspace-header .quiet-tag').innerText(), '站点管理员');
  assert.equal(await page.getByRole('link', { name: '返回项目工作区', exact: true }).getAttribute('href'), '/projects/beta/overview');
  const reads = requests.filter(path => path === '/api/projects').length;
  listedProjects = [makeProject('alpha', 'owner'), makeProject('beta', 'editor')];
  await page.getByRole('link', { name: '返回项目工作区', exact: true }).click();
  await page.waitForURL('**/projects/beta/overview');
  await page.locator('.workspace-header .quiet-tag').getByText('研究协作者', { exact: true }).waitFor();
  assert.ok(requests.filter(path => path === '/api/projects').length > reads);
});

test('an administrator with no project membership can use the site panel and return to project onboarding', async () => {
  listedProjects = [];
  await page.goto(`${base}/admin/users`);
  await page.getByRole('heading', { name: '账号管理', exact: true }).waitFor();
  await page.getByRole('article', { name: 'ordinary', exact: true }).getByText('普通账号', { exact: true }).waitFor();
  assert.equal(await page.getByRole('heading', { name: '开始一个研究项目', exact: true }).count(), 0);
  assert.equal(await page.getByRole('link', { name: '返回项目工作区', exact: true }).getAttribute('href'), '/');
  await page.getByRole('link', { name: '返回项目工作区', exact: true }).click();
  await page.getByRole('heading', { name: '开始一个研究项目', exact: true }).waitFor();
  assert.equal(await page.getByRole('navigation', { name: '站点管理导航', exact: true }).count(), 0);
});

test('ordinary users and a freshly demoted administrator receive no site controls or account list', async () => {
  await page.goto(`${base}/projects/alpha/tasks`);
  await page.getByRole('heading', { name: '任务', exact: true }).waitFor();
  account = { ...account, is_admin: false };
  await openAdminMenu();
  await page.getByText('账号管理由站点管理员操作。', { exact: true }).waitFor();
  assert.equal(await page.getByRole('navigation', { name: '站点管理导航', exact: true }).count(), 0);
  assert.equal(await page.locator('.workspace-header .quiet-tag').count(), 0);
  assert.equal(requests.filter(path => path === '/api/admin/users').length, 0);
  await page.getByRole('button', { name: '账号菜单：合成账号' }).click();
  assert.equal(await page.getByRole('menuitem', { name: '站点管理', exact: true }).count(), 0);
  await page.keyboard.press('Escape');
  await page.reload();
  await page.getByText('账号管理由站点管理员操作。', { exact: true }).waitFor();
  assert.equal(requests.filter(path => path === '/api/admin/users').length, 0);
});

test('compact and mobile site navigation retain readable controls without project navigation', async () => {
  await page.goto(`${base}/admin/users`);
  await page.getByRole('article', { name: 'ordinary', exact: true }).waitFor();
  if (process.env.SITE_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.SITE_SCREENSHOT_DIR}/site-admin-desktop.png` });
  await page.getByRole('button', { name: '收起导航', exact: true }).click();
  await page.getByRole('link', { name: '返回项目工作区', exact: true }).waitFor();
  assert.equal(await page.locator('.app-shell').evaluate(element => element.classList.contains('is-compact')), true);
  assert.equal(await page.getByRole('navigation', { name: '项目导航', exact: true }).count(), 0);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '打开导航', exact: true }).waitFor();
  assert.equal(await page.getByRole('navigation', { name: '站点管理导航', exact: true }).count(), 0);
  if (process.env.SITE_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.SITE_SCREENSHOT_DIR}/site-admin-mobile.png` });
  await page.getByRole('button', { name: '打开导航', exact: true }).click();
  await page.getByRole('navigation', { name: '站点管理导航', exact: true }).waitFor();
  assert.equal(await page.getByRole('navigation', { name: '项目导航', exact: true }).count(), 0);
  assert.equal(await page.getByRole('combobox', { name: '切换项目' }).count(), 0);
  assert.equal(await page.getByRole('button', { name: '新建项目', exact: true }).count(), 0);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  if (process.env.SITE_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.SITE_SCREENSHOT_DIR}/site-admin-mobile-nav.png` });
  await page.getByRole('link', { name: '返回项目工作区', exact: true }).click();
  await page.waitForURL('**/projects/alpha/overview');
  assert.equal(await page.getByRole('dialog').count(), 0);
});


test('account settings can open project creation in the project workspace', async () => {
  await page.goto(`${base}/account`);
  await page.getByLabel('显示名称', { exact: true }).waitFor();
  await page.getByRole('button', { name: '新建项目', exact: true }).click();
  await page.getByRole('heading', { name: '开始一个研究项目', exact: true }).waitFor();
  assert.equal(new URL(page.url()).pathname, '/projects/alpha/overview');
  await page.getByRole('button', { name: '取消', exact: true }).click();
  await page.getByRole('heading', { name: 'Synthetic alpha', exact: true }).waitFor();
  assert.equal(await page.getByRole('heading', { name: '开始一个研究项目', exact: true }).count(), 0);
});

test('workspace titles and toolbars stay aligned with and without actions on desktop and mobile', async () => {
  const baseline = new Map();
  for (const path of ['alpha/experiments', 'alpha/runs', 'alpha/results', 'alpha/budget', 'alpha/roadmap', 'beta/tasks']) {
    await page.goto(`${base}/projects/${path}`);
    const heading = page.getByRole('heading', { level: 1 });
    await heading.waitFor();
    await page.evaluate(() => document.fonts.ready);
    for (const width of [1440, 320]) {
      await page.setViewportSize({ width, height: 900 });
      const box = await heading.evaluate(title => {
        const rect = title.getBoundingClientRect();
        const toolbar = title.closest('header').getBoundingClientRect();
        return { x: rect.x, y: rect.y, textHeight: rect.height, toolbarHeight: toolbar.height };
      });
      if (!baseline.has(width)) baseline.set(width, box);
      else assert.deepEqual(box, baseline.get(width), `${path} at ${width}px`);
    }
  }
});

test('list controls align across pages and clearing a query keeps the search box focused', async () => {
  const baseline = new Map();
  for (const path of ['experiments', 'runs', 'results', 'tasks', 'materials', 'references', 'roadmap', 'trash']) {
    await page.goto(`${base}/projects/alpha/${path}`);
    const toolbar = page.getByRole('search');
    const search = toolbar.getByRole('searchbox');
    await search.waitFor();
    for (const width of [1440, 768, 320]) {
      await page.setViewportSize({ width, height: 900 });
      const box = await toolbar.boundingBox();
      if (!baseline.has(width)) baseline.set(width, box);
      else assert.deepEqual(box, baseline.get(width), `${path} at ${width}px`);
      const input = await search.boundingBox();
      assert.equal(input.x, box.x);
      assert.equal(input.y, box.y);
      for (const filter of await toolbar.getByRole('combobox').all()) {
        const select = await filter.boundingBox();
        assert.equal(select.height, input.height);
        assert.ok(select.y >= input.y && select.x + select.width <= box.x + box.width);
      }
      await search.fill('query');
      const clear = toolbar.getByRole('button', { name: '清除筛选' });
      await clear.waitFor();
      assert.deepEqual(await search.boundingBox(), input, `${path} search at ${width}px`);
      await clear.click();
      await page.waitForFunction(() => document.activeElement?.type === 'search' && document.activeElement.value === '');
      assert.deepEqual(await toolbar.boundingBox(), box);
    }
  }
});
