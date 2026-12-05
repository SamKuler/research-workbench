import test, { before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
import { writeFile, rm } from 'node:fs/promises';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../../', import.meta.url));
let server, browser, page, base, handler, requests, errors;
const harness = `.search-test-${process.pid}.html`;
const item = (id, project = 'alpha') => ({ kind: 'task', id, title: `搜索任务 ${id}`, excerpt: '<img src=x onerror="alert(1)">正文', path: `/projects/${project}/tasks/${id}` });
before(async () => {
  await writeFile(web + harness, `<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app"></div><script type="module">
    import {createApp,h,reactive} from 'vue';
    import {createRouter,createMemoryHistory} from 'vue-router';
    import ProjectSearch from '/src/components/ProjectSearch.vue'; import '/src/style.css';
    window.state=reactive({projectId:'alpha'}); window.router=createRouter({history:createMemoryHistory(),routes:[{path:'/:pathMatch(.*)*',component:{render:()=>null}}]});
    createApp({render:()=>h(ProjectSearch,window.state)}).use(window.router).mount('#app');
  </script></body></html>`);
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '0'], { cwd: web, stdio: ['ignore', 'pipe', 'pipe'] });
  await Promise.race([new Promise((resolve, reject) => { server.stdout.on('data', data => { const match = String(data).match(/http:\/\/127\.0\.0\.1:\d+/); if (match) { base = match[0]; resolve(); } }); server.stderr.pipe(process.stderr); server.once('exit', code => reject(new Error(`Vite exited ${code}`))); }), new Promise((_, reject) => setTimeout(() => reject(new Error('Vite did not start')), 20000).unref())]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL, headless: true });
});
after(async () => { await rm(web + harness, { force: true }); await browser?.close(); if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); } });
afterEach(async () => { await page?.close(); });
beforeEach(async () => {
  page = await browser.newPage({ viewport: { width: 1100, height: 850 } }); page.setDefaultTimeout(8000);
  requests = []; errors = [];
  page.on('pageerror', error => errors.push(error.message));
  handler = () => ({ items: [item('one'), item('two')], has_more: false });
  await page.route('**/api/search?**', async route => { const url = new URL(route.request().url()); requests.push(url); const result = await handler(url); await route.fulfill(result?.status ? result : { json: result }).catch(() => {}); });

  await page.goto(`${base}/${harness}`); await page.getByRole('button', { name: '搜索当前项目', exact: true }).waitFor();
});
const query = () => page.getByRole('textbox', { name: '项目搜索关键词' });
const open = async () => { await page.getByRole('button', { name: '搜索当前项目', exact: true }).click(); await query().fill('搜索'); await page.getByRole('option', { name: /搜索任务 one/ }).waitFor(); };
test('keyboard opens, selects result, navigates and returns focus; text remains escaped', async () => {
  await page.keyboard.press('Control+k'); await query().waitFor();
  assert.equal(await query().evaluate(el => document.activeElement === el), true);
  await query().fill('搜索'); await page.getByRole('option', { name: /搜索任务 one/ }).waitFor();
  assert.equal(await page.locator('.project-search-results img').count(), 0);
  await query().press('ArrowDown'); await page.keyboard.press('Enter');
  await page.waitForFunction(() => window.router.currentRoute.value.path.startsWith('/projects/alpha/tasks/'));
  await page.waitForFunction(() => !document.querySelector('[role="dialog"]'));
  await page.keyboard.press('Control+k'); await query().waitFor(); await page.keyboard.press('Escape');
  assert.equal(await page.getByRole('button', { name: '搜索当前项目', exact: true }).evaluate(el => document.activeElement === el), true);
  assert.deepEqual(errors, []);
});
test('filters and pagination issue bounded server queries and show empty feedback', async () => {
  handler = url => ({ items: [item(url.searchParams.get('offset') === '0' ? 'one' : 'two')], has_more: url.searchParams.get('offset') === '0' });
  await open(); await page.getByRole('button', { name: '加载更多' }).click(); await page.getByRole('option', { name: /搜索任务 two/ }).waitFor();
  assert.equal(requests.at(-1).searchParams.get('offset'), '1');
  handler = () => ({ items: [], has_more: false });
  await page.getByRole('combobox', { name: '搜索类型' }).click(); await page.getByRole('option', { name: '文献', exact: true }).click();
  await page.getByText('当前项目暂无匹配内容。试试更短的关键词或其他类型。').waitFor();
  assert.equal(requests.at(-1).searchParams.get('kind'), 'reference');
  assert.deepEqual(errors, []);
});
test('project change clears pending results and closes dialog', { timeout: 15000 }, async () => {
  let release, receive;
  const received = new Promise(resolve => { receive = resolve; });
  handler = () => new Promise(resolve => { release = resolve; receive(); });
  await page.getByRole('button', { name: '搜索当前项目', exact: true }).click(); await query().fill('搜索');
  await received;
  assert.ok(release);
  await page.evaluate(() => { window.state.projectId = 'beta'; });
  release({ items: [item('private')], has_more: false });
  await page.waitForFunction(() => !document.querySelector('[role="dialog"]'));
  handler = () => ({ items: [item('beta', 'beta')], has_more: false });
  await page.getByRole('button', { name: '搜索当前项目', exact: true }).click();
  assert.equal(await query().inputValue(), '');
  await query().fill('new'); await page.getByRole('option', { name: /搜索任务 beta/ }).waitFor();
  assert.equal(await page.getByText('搜索任务 private').count(), 0);
  assert.equal(requests.at(-1).searchParams.get('project_id'), 'beta');
  assert.deepEqual(errors, []);
});

test('mobile error feedback retries and keeps controls within the dialog', async () => {
  await page.setViewportSize({ width: 375, height: 740 });
  handler = () => ({ status: 503, json: { detail: '搜索服务暂不可用' } });
  await page.getByRole('button', { name: '搜索当前项目', exact: true }).click(); await query().fill('搜索');
  await page.getByRole('alert').getByText('搜索服务暂不可用').waitFor();
  handler = () => ({ items: [item('recovered')], has_more: false });
  await page.getByRole('button', { name: '重新搜索' }).click(); await page.getByRole('option', { name: /搜索任务 recovered/ }).waitFor();
  const layout = await page.getByRole('dialog').evaluate(el => ({ width: el.getBoundingClientRect().width, viewport: window.innerWidth, scroll: el.scrollWidth, client: el.clientWidth, input: el.querySelector('input').getBoundingClientRect().width }));
  assert.ok(layout.width <= layout.viewport && layout.scroll <= layout.client && layout.input > 100);
  if (process.env.SEARCH_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.SEARCH_SCREENSHOT_DIR}/search-mobile.png` });
  assert.deepEqual(errors, []);
});
