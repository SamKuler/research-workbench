import test, { before, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../', import.meta.url));

let server, browser, page, base, errors;
const created = '2026-12-05T08:00:00+00:00';

const tasks = Array.from({ length: 25 }, (_, i) => ({
  id: `t-${i}`, project_id: 'alpha', milestone_id: null,
  title: `实验任务 ${String(i + 1).padStart(2, '0')}`,
  description: `任务说明 ${i + 1}`,
  status: 'running', priority: 'p0', due_at: created, budget_usd: 50, version: 1,
  assignee_user_id: null, assignee_name: '测试员',
  claimed_by_user_id: null, claimed_by_token_id: null, claimant_name: null, claimed_at: null,
  created_at: created, updated_at: created,
}));

const tableResult = {
  id: 'res-table', project_id: 'alpha', run_id: 'run-1', title: '实验数据表',
  kind: 'table', key: 'metrics_table', status: 'final', revision: 1,
  created_at: created, metrics: {}, counts: {}, source_config: {}, chart: null,
  payload: {
    columns: [
      { key: 'name', label: '模型名称', type: 'string' },
      { key: 'acc', label: '准确率', type: 'number' },
    ],
    rows: Array.from({ length: 30 }, (_, i) => ({ name: `Model-${i + 1}`, acc: 0.95 })),
  },
};

const chartResult = {
  id: 'res-chart', project_id: 'alpha', run_id: 'run-1', title: '训练曲线',
  kind: 'chart', key: 'loss_curve', status: 'final', revision: 1,
  created_at: created, metrics: {}, counts: {}, source_config: {}, chart: null,
  payload: {
    chart_type: 'line', x_label: 'Step', y_label: 'Loss',
    series: [{ name: 'train', points: Array.from({ length: 30 }, (_, i) => ({ x: i + 1, y: 1 / (i + 1) })) }],
  },
};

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
  await page?.close();
  await browser?.close();
  if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); }
});

beforeEach(async () => {
  await page?.close();
  page = await browser.newPage({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2 });
  page.setDefaultTimeout(8000);
  errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/**', async route => {
    const u = new URL(route.request().url());
    if (u.pathname === '/api/auth/me') return route.fulfill({ json: { ok: true, id: 'u1', username: 't', display_name: '测试员', is_admin: false, version: 1 } });
    if (u.pathname === '/api/projects') return route.fulfill({ json: [{ id: 'alpha', name: '项目甲', role: 'owner', description: '', created_at: created, external_links: [], budget_usd: null }] });
    if (u.pathname === '/api/projects/alpha') return route.fulfill({ json: { id: 'alpha', name: '项目甲', role: 'owner', description: '', created_at: created, external_links: [], budget_usd: null } });
    if (u.pathname === '/api/projects/alpha/members') return route.fulfill({ json: [] });
    if (u.pathname === '/api/notifications') return route.fulfill({ json: { items: [], unread_count: 0, has_more: false } });
    if (u.pathname === '/api/pins') return route.fulfill({ json: [] });
    if (u.pathname === '/api/milestones') return route.fulfill({ json: [] });
    if (u.pathname === '/api/tasks') return route.fulfill({ json: tasks });
    if (u.pathname === '/api/results') return route.fulfill({ json: [tableResult, chartResult] });
    if (u.pathname === '/api/results/res-table') return route.fulfill({ json: tableResult });
    if (u.pathname === '/api/results/res-chart') return route.fulfill({ json: chartResult });
    return route.fulfill({ json: [] });
  });
});

async function assertSealedStickyTable(tableSelector, scrollSelector, overscrollY = 'contain') {
  const styles = await page.evaluate(({ tableSelector, scrollSelector }) => {
    const sc = document.querySelector(scrollSelector);
    const table = document.querySelector(tableSelector);
    const th = table.querySelector('thead th');
    sc.scrollTop = 60;
    const scStyle = getComputedStyle(sc);
    const tableStyle = getComputedStyle(table);
    const thStyle = getComputedStyle(th);
    const scRect = sc.getBoundingClientRect();
    const thRect = th.getBoundingClientRect();
    return {
      scrollTop: sc.scrollTop,
      overscrollY: scStyle.overscrollBehaviorY,
      borderCollapse: tableStyle.borderCollapse,
      borderSpacing: tableStyle.borderSpacing,
      position: thStyle.position,
      top: thStyle.top,
      zIndex: Number(thStyle.zIndex),
      borderBottomWidth: thStyle.borderBottomWidth,
      boxShadow: thStyle.boxShadow,
      gapTop: thRect.top - (scRect.top + parseFloat(scStyle.borderTopWidth)),
    };
  }, { tableSelector, scrollSelector });

  assert.equal(styles.borderCollapse, 'separate', `${tableSelector} must use border-collapse: separate so sticky th borders stay attached`);
  assert.ok(styles.borderSpacing === '0px' || styles.borderSpacing === '0px 0px', `unexpected borderSpacing: ${styles.borderSpacing}`);
  assert.equal(styles.position, 'sticky');
  assert.equal(styles.top, '0px');
  assert.ok(styles.zIndex >= 2, `${tableSelector} sticky th must have z-index >= 2`);
  assert.equal(styles.borderBottomWidth, '1px');
  assert.notEqual(styles.boxShadow, 'none', `${tableSelector} sticky th must seal the top seam against subpixel scroll leaks`);
  assert.ok(styles.scrollTop > 0, `${scrollSelector} must actually scroll during sticky header verification`);
  assert.equal(styles.overscrollY, overscrollY);
  assert.ok(styles.gapTop >= -0.5 && styles.gapTop <= 0.5, `${tableSelector} sticky th top gap was ${styles.gapTop}px`);
}

test('slow task reads survive polling and a browser reload restores the list position', async () => {
  let reads = 0, release;
  const held = new Promise(resolve => { release = resolve; });
  await page.route('**/api/tasks?*',async route => {
    reads++;
    await held;
    await route.fulfill({json:tasks});
  });
  await page.clock.install();
  await page.goto(`${base}/projects/alpha/tasks`);
  await page.getByText('正在读取任务…').waitFor();
  await page.clock.runFor(12000);
  assert.equal(reads,1);
  release();
  const list = page.locator('.task-list-scroll');
  await list.locator('tbody tr').first().waitFor();
  await page.clock.runFor(60);
  await list.evaluate(el => el.scrollTop = 510);
  await page.reload();
  await list.locator('tbody tr').first().waitFor();
  await page.clock.runFor(60);
  assert.equal(await list.evaluate(el => el.scrollTop),510);
  assert.deepEqual(errors,[]);
});

test('switching task layouts preserves list, board and column scroll independently', async () => {
  await page.setViewportSize({width:390, height:810});
  await page.goto(`${base}/projects/alpha/tasks`);
  const list = page.locator('.task-list-scroll');
  const board = page.locator('.board');
  const column = page.locator('.board-column').filter({ has: page.getByRole('heading', { name: '进行中', exact: true }) }).locator('.board-items');
  const switchTo = name => page.getByRole('button', {name, exact:true}).click();
  await list.locator('tbody tr').first().waitFor();
  await page.evaluate(() => new Promise(requestAnimationFrame));
  await list.evaluate(el => el.scrollTop = 280);
  await switchTo('看板');
  await board.evaluate(el => el.scrollLeft = 340);
  await column.evaluate(el => el.scrollTop = 370);
  await switchTo('列表');
  await page.evaluate(() => new Promise(requestAnimationFrame));
  assert.equal(await list.evaluate(el => el.scrollTop), 280);
  await switchTo('看板');
  assert.equal(await board.evaluate(el => el.scrollLeft), 340);
  assert.equal(await column.evaluate(el => el.scrollTop), 370);
  assert.deepEqual(errors, []);
});

async function chooseTaskOption(name, option) {
  await page.getByRole('combobox', { name, exact: true }).click();
  await page.getByRole('option', { name: option, exact: true }).click();
}

test('task search drops hidden selections before submitting a bulk status change', async () => {
  const writes = [];
  await page.route('**/api/tasks/*', route => {
    const req = route.request();
    writes.push([new URL(req.url()).pathname, req.postDataJSON()]);
    return route.fulfill({ json: {} });
  });
  await page.goto(`${base}/projects/alpha/tasks`);
  await page.getByRole('checkbox', { name: '选择任务 实验任务 01' }).check();
  await page.getByRole('searchbox').fill('实验任务 02');
  const bulkActions = page.getByRole('group', { name: '批量任务操作' });
  assert.equal(await bulkActions.count(), 0);
  await page.getByRole('checkbox', { name: '选择任务 实验任务 02' }).check();
  await chooseTaskOption('批量状态', '待认领');
  await page.getByRole('button', { name: '修改状态' }).click();
  await bulkActions.waitFor({ state: 'hidden' });
  assert.deepEqual(writes, [['/api/tasks/t-1', { version: 1, status: 'queued' }]]);
});

test('after a partial bulk update, refresh and clearing the filter retain only visible failures for retry', async () => {
  const rows = structuredClone(tasks.slice(0, 3));
  const writes = [];
  await page.route('**/api/tasks?*', route => route.fulfill({ json: rows }));
  await page.route('**/api/tasks/*', route => {
    const req = route.request();
    const task = rows.find(row => req.url().endsWith('/' + row.id));
    const { version, status } = req.postDataJSON();
    writes.push([task.id, version]);
    task.version++;
    if (version === 1 && task !== rows[0]) {
      if (task === rows[1]) task.status = 'queued';
      return route.fulfill({ status: 409, json: { detail: '版本冲突' } });
    }
    task.status = status;
    return route.fulfill({ json: task });
  });
  await page.goto(`${base}/projects/alpha/tasks`);
  await chooseTaskOption('筛选状态', '进行中');
  await page.getByRole('checkbox', { name: '选择当前列表全部任务' }).check();
  await chooseTaskOption('批量状态', '已完成');
  const apply = page.getByRole('button', { name: '修改状态' });
  await apply.click();
  await page.locator('.task-table tbody tr:only-child').waitFor();
  await page.getByRole('button', { name: '清除筛选' }).click();
  const checked = page.locator('.task-table tbody input:checked');
  assert.deepEqual(await checked.evaluateAll(items => items.map(item => item.value)), ['t-2']);
  await apply.click();
  await page.locator('.task-bulk').waitFor({ state: 'hidden' });
  assert.deepEqual(writes, [['t-0', 1], ['t-1', 1], ['t-2', 1], ['t-2', 2]]);
});

test('short task pages keep the list and board interactive while bulk actions are open', async () => {
  await page.setViewportSize({ width: 667, height: 375 });
  await page.goto(`${base}/projects/alpha/tasks`);
  const switchTo = name => page.getByRole('button', { name, exact: true }).click();
  const first = page.getByRole('checkbox', { name: '选择任务 实验任务 01' });
  await first.check();
  assert.ok(await first.evaluate(input => {
    const rect = input.getBoundingClientRect();
    return document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2) === input;
  }), 'opening the bulk toolbar should leave the selected checkbox in view');
  for (const [width, height] of [[667, 375], [568, 320], [900, 414]]) {
    await page.setViewportSize({ width, height });
    for (const view of ['列表', '看板']) {
      await switchTo(view);
      assert.ok(await first.isChecked());
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      await first.hover();
      // Hover can scroll a board column to center its first card. Test the wheel at its upper boundary.
      const point = await first.evaluate(input => {
        input.closest('.board-items, .task-list-scroll').scrollTop = 0;
        const bounds = input.getBoundingClientRect();
        const x = bounds.x + bounds.width / 2, y = bounds.y + bounds.height / 2;
        return document.elementFromPoint(x, y) === input ? { x, y } : null;
      });
      assert.ok(point, `${view} at ${width}×${height} first item must be reachable`);
      await page.mouse.move(point.x, point.y);
      assert.ok(await page.evaluate(() => window.scrollY > 0), `${view} at ${width}×${height} needs page scroll`);
      await page.mouse.wheel(0, -height * 2);
      await page.waitForFunction(() => window.scrollY === 0);
    }
  }
});

test('changing task counts keeps the mobile search field in place', async () => {
  const rows = Array.from({ length: 123 }, (_, i) => ({
    ...tasks[0], id: `item-${i}`, status: 'done', title: `${i < 34 ? '复核' : '实验'} ${i}`,
  }));
  await page.route('**/api/tasks?*', route => route.fulfill({ json: rows }));
  await page.setViewportSize({ width: 320, height: 740 });
  await page.goto(`${base}/projects/alpha/tasks`);
  const search = page.getByRole('searchbox');
  await page.locator('.task-table tbody tr').first().waitFor();
  await page.evaluate(() => document.fonts.ready);
  const before = await search.boundingBox();
  await search.fill('复核');
  assert.equal(await page.locator('.task-table tbody tr').count(), 34);
  assert.deepEqual(await search.boundingBox(), before);
});

test('mobile task bulk actions follow visual reading order when tabbing', async () => {
  await page.setViewportSize({ width: 320, height: 740 });
  await page.goto(`${base}/projects/alpha/tasks`);
  await page.getByRole('checkbox', { name: '选择任务 实验任务 01' }).check();
  await chooseTaskOption('批量状态', '已完成');
  await chooseTaskOption('批量负责人', '取消分配');
  const controls = page.locator('.task-bulk button:enabled');
  const order = await controls.evaluateAll(items => items
    .map((el, index) => ({ index, box: el.getBoundingClientRect() }))
    .sort((a, b) => a.box.y - b.box.y || a.box.x - b.box.x)
    .map(item => item.index));
  await controls.nth(order[0]).focus();
  const tabOrder = [order[0]];
  for (let i = 1; i < order.length; i++) {
    await page.keyboard.press('Tab');
    tabOrder.push(await controls.evaluateAll(items => items.indexOf(document.activeElement)));
  }
  assert.deepEqual(tabOrder, order);
});

test('task list, result data table, and chart data table seal sticky headers cleanly without detached borders or top leaks', async () => {
  await page.goto(`${base}/projects/alpha/tasks`);
  await page.locator('.task-table tbody tr').first().waitFor();
  assert.ok(await page.evaluate(() => document.scrollingElement.scrollHeight <= window.innerHeight));
  await assertSealedStickyTable('.task-table', '.task-list-scroll', 'auto');

  await page.goto(`${base}/projects/alpha/results/res-table`);
  await page.locator('.data-table tbody tr').first().waitFor();
  await assertSealedStickyTable('.data-table', '.result-content .table-scroll');

  await page.goto(`${base}/projects/alpha/results/res-chart`);
  await page.locator('.chart-data summary').click();
  await page.locator('.chart-data tbody tr').first().waitFor();
  await assertSealedStickyTable('.chart-data table', '.chart-data-scroll');

  assert.deepEqual(errors, []);
});
