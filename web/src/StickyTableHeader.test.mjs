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

async function assertSealedStickyTable(tableSelector, scrollSelector) {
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
  assert.equal(styles.overscrollY, 'contain');
  assert.ok(styles.gapTop >= -0.5 && styles.gapTop <= 0.5, `${tableSelector} sticky th top gap was ${styles.gapTop}px`);
}

test('task list, result data table, and chart data table seal sticky headers cleanly without detached borders or top leaks', async () => {
  await page.goto(`${base}/projects/alpha/tasks`);
  await page.locator('.task-table tbody tr').first().waitFor();
  await assertSealedStickyTable('.task-table', '.task-list-scroll');

  await page.goto(`${base}/projects/alpha/results/res-table`);
  await page.locator('.data-table tbody tr').first().waitFor();
  await assertSealedStickyTable('.data-table', '.result-content .table-scroll');

  await page.goto(`${base}/projects/alpha/results/res-chart`);
  await page.locator('.chart-data summary').click();
  await page.locator('.chart-data tbody tr').first().waitFor();
  await assertSealedStickyTable('.chart-data table', '.chart-data-scroll');

  assert.deepEqual(errors, []);
});
