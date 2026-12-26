import test, { before, after, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import vue from '@vitejs/plugin-vue';
import { chromium } from 'playwright';

const root = fileURLToPath(new URL('../../', import.meta.url));
let server, browser, page, base, cacheDir, comments, errors;
const comment = (id, body) => ({ id, document_id: 'doc', parent_id: null, body, document_version: 1, anchor: null,
  author_name: 'Alice', created_at: '2026-12-05T00:00:00Z', updated_at: '2026-12-05T00:00:00Z',
  resolved_at: null, deleted_at: null, version: 1, can_edit: true, can_resolve: true });
const harness = `import {createApp,h,reactive} from 'vue';
import {createRouter,createWebHistory} from 'vue-router';
import MaterialComments from '/src/components/MaterialComments.vue'; import '/src/style.css';
window.state=reactive({open:true});
window.router=createRouter({history:createWebHistory(),routes:[{path:'/projects/:projectId/documents/:documentId',component:{render:()=>null}}]});
const app=createApp({render:()=>h(MaterialComments,{workspace:document.getElementById('app'),documentId:'doc',version:1,kind:'doc',open:window.state.open,
'onOpen-request':()=>window.state.open=true,onClose:()=>window.state.open=false})});app.use(window.router);await window.router.isReady();app.mount('#app');`;
before(async () => {
  cacheDir = await mkdtemp(join(tmpdir(), 'comments-vite-'));
  server = await createServer({ root, cacheDir, configFile: false, plugins: [vue(), {
    name: 'comments-test', resolveId(id) { if (id === '/src/__comments_test.ts') return id; },
    load(id) { if (id === '/src/__comments_test.ts') return harness; },
    configureServer(server) { server.middlewares.use((req, res, next) => {
      if (req.url?.startsWith('/projects/')) { res.setHeader('Content-Type', 'text/html'); res.end('<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1"><div id="app"></div><script type="module" src="/src/__comments_test.ts"></script>'); }
      else next();
    }); },
  }], server: { host: '127.0.0.1', port: 0 } });
  await server.listen(); base = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL, headless: true });
});
after(async () => { await browser?.close(); await server?.close(); if (cacheDir) await rm(cacheDir, { recursive: true, force: true }); });
beforeEach(async () => {
  comments = [comment('root', '原始评论')]; errors = [];
  page = await browser.newPage({ viewport: { width: 1100, height: 850 } }); page.setDefaultTimeout(8000);
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/projects/p/members') return route.fulfill({ json: [
      { user_id: 'alice', username: 'alice', display_name: 'Alice' },
      { user_id: 'bob', username: 'bob', display_name: 'Bob' },
    ] });
    if (path === '/api/documents/doc/comments') return route.fulfill({ json: comments });
    return route.fulfill({ status: 404, json: { detail: path } });
  });
  await page.goto(`${base}/projects/p/documents/doc`);
  await page.getByText('原始评论', { exact: true }).waitFor();
  await page.getByRole('combobox', { name: '选择要提及的成员' }).waitFor();
});
afterEach(async () => { assert.deepEqual(errors, []); await page?.close(); });
const textarea = name => page.getByLabel(name, { exact: true });
async function caret(input, text, start, end = start) {
  await input.fill(text); await input.evaluate((el, range) => { el.focus(); el.setSelectionRange(...range); }, [start, end]);
}
async function mention(input, member = 'Bob (@bob)') {
  const trigger = input.locator('xpath=ancestor::form').getByRole('combobox', { name: '选择要提及的成员' });
  await trigger.click(); await page.getByRole('option', { name: member, exact: true }).click();
  await input.evaluate(el => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(document.activeElement === el))))).then(focused => assert.equal(focused, true));
}
test('mouse mention replaces the selected range in the matching root, reply and edit textarea', async () => {
  const draft = textarea('添加评论'); await caret(draft, '前文占位后文', 2, 4); await mention(draft);
  assert.equal(await draft.inputValue(), '前文 @bob 后文');
  await page.getByRole('button', { name: '回复', exact: true }).click();
  const reply = textarea('回复'); await caret(reply, '回复占位末尾', 2, 4); await mention(reply, 'Alice (@alice)');
  assert.equal(await reply.inputValue(), '回复 @alice 末尾');
  await page.getByRole('button', { name: '编辑', exact: true }).click();
  const edit = textarea('编辑评论'); await caret(edit, '编辑占位末尾', 2, 4); await mention(edit);
  assert.equal(await edit.inputValue(), '编辑 @bob 末尾');
  assert.equal(await draft.inputValue(), '前文 @bob 后文');
  assert.equal(await reply.inputValue(), '回复 @alice 末尾');
});
test('keyboard Enter chooses a mention without inserting its selection key into the textarea', async () => {
  const input = textarea('添加评论'); await caret(input, '检查占位结果', 2, 4);
  await input.press('Tab'); await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.activeElement?.getAttribute('role') === 'option');
  await page.keyboard.press('End');
  await page.waitForFunction(() => document.activeElement?.textContent?.includes('Bob (@bob)'));
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.activeElement?.tagName === 'TEXTAREA');
  assert.equal(await input.inputValue(), '检查 @bob 结果');
  const trigger = page.getByRole('combobox', { name: '选择要提及的成员' });
  await trigger.click(); await page.getByRole('listbox').waitFor(); await page.keyboard.press('Escape');
  await page.waitForFunction(() => document.activeElement?.getAttribute('role') === 'combobox');
  assert.equal(await input.inputValue(), '检查 @bob 结果');
});
test('closed select typeahead returns to the textarea for continued typing', async () => {
  const input = textarea('添加评论'); await caret(input, 'Before After', 7);
  await input.press('Tab'); await page.keyboard.press('a');
  await page.waitForFunction(() => document.activeElement?.tagName === 'TEXTAREA');
  assert.equal(await input.inputValue(), 'Before @alice After');
  await page.keyboard.type('continued ');
  assert.equal(await input.inputValue(), 'Before @alice continued After');
});
test('a new comment deep link refreshes the already-open document and reveals the target', async () => {
  await page.getByRole('button', { name: '关闭评论' }).click();
  await page.getByRole('heading', { name: '评论', exact: true }).waitFor({ state: 'hidden' });
  comments.push(comment('new', '新收到的提及 @alice'));
  await page.evaluate(() => window.router.push('/projects/p/documents/doc?comment=new'));
  await page.getByText('新收到的提及 @alice', { exact: true }).waitFor();
  assert.equal(await page.getByRole('checkbox', { name: '显示已解决' }).isChecked(), true);
});
test('mobile mention menu stays inside the viewport and returns focus to the composer', async () => {
  await page.setViewportSize({ width: 390, height: 844 });
  // Changing the dialog mode replaces the desktop textarea.
  const drawer = page.locator('.comments-drawer');
  const input = drawer.getByLabel('添加评论', { exact: true });
  await caret(input, '请核对 ', 4);
  await drawer.getByRole('combobox', { name: '选择要提及的成员' }).click();
  const rect = await page.getByRole('listbox').boundingBox();
  assert.ok(rect.x >= 0 && rect.y >= 0 && rect.x + rect.width <= 390 && rect.y + rect.height <= 844);
  await page.getByRole('option', { name: 'Bob (@bob)', exact: true }).click();
  await page.waitForFunction(() => document.activeElement?.tagName === 'TEXTAREA');
  assert.equal(await input.inputValue(), '请核对 @bob ');
});
