import test, { before, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { extname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../', import.meta.url));
const slideEditorDist = resolve(web, '../slide-editor/dist');
const mimeTypes = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.woff2': 'font/woff2',
  '.json': 'application/json',
};

let server, browser, page, base, docs, mutations, errors, role, nextPatchConflict, delayDeckLoaded;
const created = '2026-12-05T08:00:00+00:00';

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
  page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.setDefaultTimeout(8000);
  role = 'owner';
  nextPatchConflict = false;
  delayDeckLoaded = false;
  mutations = [];
  errors = [];
  docs = [
    {
      id: 'doc-1', project_id: 'alpha', kind: 'doc', title: '未命名研究文档', version: 1,
      archived_at: null, updated_at: created,
      content: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: '正文内容' }] }] },
    },
    {
      id: 'deck-1', project_id: 'alpha', kind: 'deck', title: '未命名演示稿', version: 2,
      archived_at: null, updated_at: created,
      content: { slides: [{ id: 's1', elements: [] }] },
    },
    {
      id: 'doc-archived', project_id: 'alpha', kind: 'doc', title: '已归档材料', version: 3,
      archived_at: created, updated_at: created,
      content: { type: 'doc', content: [{ type: 'paragraph' }] },
    },
  ];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/slide-editor/**', route => route.fulfill({
    contentType: 'text/html',
    body: `<!doctype html><html><body><script>
      window.__received = [];
      let state = { title: '', content: { slides: [{ id: 's1', elements: [] }] } };
      let pendingLoad = null;
      window.__finishLoaded = () => {
        if (!pendingLoad) return;
        const payload = pendingLoad;
        pendingLoad = null;
        window.parent.postMessage({ channel: 'research-workbench/slides', type: 'loaded', slideId: 's1', ...payload }, location.origin);
      };
      window.addEventListener('message', event => {
        const msg = event.data;
        if (!msg || msg.channel !== 'research-workbench/slides') return;
        window.__received.push(msg);
        if (msg.type === 'load') {
          state = { title: msg.title, content: msg.content };
          if (${delayDeckLoaded}) {
            pendingLoad = { title: msg.title, content: msg.content };
          } else {
            window.parent.postMessage({ channel: 'research-workbench/slides', type: 'loaded', slideId: 's1', ...state }, location.origin);
          }
        } else if (msg.type === 'set-title') {
          state.title = msg.title;
        }
      });
      window.__emitFrameChange = (patch) => {
        if (patch.title !== undefined) state.title = patch.title;
        if (patch.content !== undefined) state.content = patch.content;
        window.parent.postMessage({
          channel: 'research-workbench/slides',
          type: 'changed',
          titleChanged: Boolean(patch.titleChanged),
          ...state,
        }, location.origin);
      };
      window.parent.postMessage({ channel: 'research-workbench/slides', type: 'ready' }, location.origin);
    </script></body></html>`,
  }));
  await page.route('**/api/**', async route => {
    const req = route.request();
    const u = new URL(req.url());
    const method = req.method();
    if (u.pathname === '/api/auth/me') {
      return route.fulfill({ json: { ok: true, id: 'acct', username: 'tester', display_name: '测试员', is_admin: false, version: 1 } });
    }
    if (u.pathname === '/api/projects') {
      return route.fulfill({ json: [{ id: 'alpha', name: '项目甲', role, description: '', created_at: created, external_links: [], budget_usd: null }] });
    }
    if (u.pathname === '/api/projects/alpha') {
      return route.fulfill({ json: { id: 'alpha', name: '项目甲', role, description: '', created_at: created, external_links: [], budget_usd: null } });
    }
    if (u.pathname === '/api/notifications') {
      return route.fulfill({ json: { items: [], unread_count: 0, has_more: false } });
    }
    if (u.pathname === '/api/pins') {
      return route.fulfill({ json: [] });
    }
    if (u.pathname === '/api/projects/alpha/members') {
      return route.fulfill({ json: [{ user_id: 'bob', username: 'bob', display_name: 'Bob' }] });
    }
    if (u.pathname.endsWith('/comments')) {
      if (method === 'POST') mutations.push({ method, body: req.postDataJSON() });
      return route.fulfill({ json: [] });
    }
    if (u.pathname === '/api/documents' && method === 'GET') {
      const includeArchived = u.searchParams.get('include_archived') === 'true';
      const list = docs.filter(d => includeArchived || !d.archived_at);
      return route.fulfill({ json: list });
    }
    if (u.pathname === '/api/documents' && method === 'POST') {
      const body = req.postDataJSON();
      mutations.push({ method, id: 'new', body });
      const createdDoc = {
        id: `copy-${mutations.length}`,
        project_id: body.project_id,
        kind: body.kind || 'doc',
        title: String(body.title || '').trim(),
        version: 1,
        archived_at: null,
        updated_at: created,
        content: body.content ?? {},
      };
      docs.unshift(createdDoc);
      return route.fulfill({ json: createdDoc });
    }
    const docMatch = u.pathname.match(/^\/api\/documents\/([^/]+)$/);
    if (docMatch) {
      const doc = docs.find(d => d.id === docMatch[1]);
      if (!doc) return route.fulfill({ status: 404, json: { detail: 'Resource not found' } });
      if (method === 'GET') return route.fulfill({ json: doc });
      const body = req.postDataJSON();
      mutations.push({ method, id: doc.id, body });
      if (method === 'PATCH') {
        if (nextPatchConflict) {
          nextPatchConflict = false;
          doc.version++;
          return route.fulfill({ status: 409, json: { detail: 'Document version has changed' } });
        }
        if (doc.archived_at) return route.fulfill({ status: 409, json: { detail: 'Unarchive the document before renaming' } });
        if (body.version !== doc.version) return route.fulfill({ status: 409, json: { detail: 'Document version has changed' } });
        if (!String(body.title || '').trim()) return route.fulfill({ status: 422, json: { detail: 'String should have at least 1 character' } });
        doc.title = String(body.title).trim();
        doc.version++;
        return route.fulfill({ json: { ...doc } });
      }
      if (method === 'PUT') {
        if (body.version !== doc.version) return route.fulfill({ status: 409, json: { detail: 'Document version has changed' } });
        if (!String(body.title || '').trim()) return route.fulfill({ status: 422, json: { detail: 'String should have at least 1 character' } });
        doc.title = String(body.title).trim();
        doc.content = body.content;
        doc.version++;
        return route.fulfill({ json: { ...doc } });
      }
    }
    return route.fulfill({ status: 404, json: { detail: u.pathname } });
  });
});

test('material refresh keeps filters and active drafts, prunes deleted selections and updates access on return', async () => {
  await page.goto(`${base}/projects/alpha/materials`);
  await page.getByRole('checkbox', { name: '选择：未命名演示稿', exact: true }).check();
  const search = page.getByRole('searchbox', { name: '搜索研究材料' });
  await search.fill('研究');
  docs = docs.filter(doc => doc.id !== 'deck-1');
  docs[0].title = '研究现状';
  const refresh = page.getByRole('button', { name: '刷新研究材料', exact: true });
  await refresh.click();
  await page.getByRole('link', { name: '研究现状', exact: true }).waitFor();
  assert.equal(await search.inputValue(), '研究');
  assert.equal(await page.getByRole('group', { name: '材料批量操作' }).count(), 0);

  await page.getByRole('button', { name: '更多操作：研究现状', exact: true }).click();
  await page.getByRole('menuitem', { name: '重命名', exact: true }).click();
  const draft = page.getByRole('textbox', { name: '材料标题', exact: true });
  await draft.fill('研究笔记草稿');
  docs[0].title = '研究现状修订';
  role = 'viewer';
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  assert.equal(await draft.inputValue(), '研究笔记草稿');
  await page.getByRole('button', { name: '取消', exact: true }).click();
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await page.getByRole('link', { name: '研究现状修订', exact: true }).waitFor();
  assert.equal(await page.getByRole('button', { name: '新建材料' }).count(), 0);
  assert.equal(await page.locator('.workspace-header .quiet-tag').innerText(), '查看者');

  role = 'editor';
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.getByRole('button', { name: '新建材料' }).waitFor();
  await page.route('**/api/projects/alpha', route => route.fulfill({ status: 404, json: { detail: 'Resource not found' } }), { times: 1 });
  await refresh.click();
  await page.getByRole('alert').waitFor();
  assert.equal(await page.locator('.material-row').count(), 0);
  assert.equal(await page.getByRole('button', { name: '新建材料' }).count(), 0);
  await refresh.click();
  await page.getByRole('link', { name: '研究现状修订', exact: true }).waitFor();
  assert.deepEqual(errors, []);
});

test('materials list renames active doc and deck via dialog, blocks blank input, handles 409, and hides rename on archived items', async () => {
  await page.goto(`${base}/projects/alpha/materials`);
  await page.getByRole('link', { name: '未命名研究文档', exact: true }).waitFor();

  // Open row menu and rename doc
  await page.getByRole('button', { name: '更多操作：未命名研究文档', exact: true }).click();
  await page.getByRole('menuitem', { name: '重命名', exact: true }).click();
  const input = page.getByRole('textbox', { name: '材料标题', exact: true });
  await input.waitFor();
  assert.equal(await input.inputValue(), '未命名研究文档');

  // Blank title disables save
  await input.fill('   ');
  const saveButton = page.getByRole('dialog').getByRole('button', { name: '保存', exact: true });
  assert.equal(await saveButton.isDisabled(), true);

  // Submit trimmed title
  await input.fill('  实验设计方案  ');
  assert.equal(await saveButton.isDisabled(), false);
  await saveButton.click();

  await page.getByRole('link', { name: '实验设计方案', exact: true }).waitFor();
  assert.equal(mutations.length, 1);
  assert.deepEqual(mutations[0], { method: 'PATCH', id: 'doc-1', body: { title: '实验设计方案', version: 1 } });

  // Rename deck hitting 409 shows conflict error, keeps typed title, and allows refreshing version to save
  nextPatchConflict = true;
  await page.getByRole('button', { name: '更多操作：未命名演示稿', exact: true }).click();
  await page.getByRole('menuitem', { name: '重命名', exact: true }).click();
  await input.fill('中期进展汇报');
  await page.getByRole('dialog').getByRole('button', { name: '保存', exact: true }).click();
  await page.getByRole('dialog').getByRole('alert').waitFor();
  assert.equal(await input.inputValue(), '中期进展汇报');
  await page.getByRole('dialog').getByRole('button', { name: '读取最新版本', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: '保存', exact: true }).click();
  await page.getByRole('link', { name: '中期进展汇报', exact: true }).waitFor();
  assert.deepEqual(mutations.at(-1), { method: 'PATCH', id: 'deck-1', body: { title: '中期进展汇报', version: 3 } });

  // Archived materials do not offer rename
  await page.getByRole('button', { name: /已归档/ }).click();
  await page.getByRole('button', { name: '更多操作：已归档材料', exact: true }).click();
  assert.equal(await page.getByRole('menuitem', { name: '恢复归档', exact: true }).count(), 1);
  assert.equal(await page.getByRole('menuitem', { name: '重命名', exact: true }).count(), 0);
  assert.deepEqual(errors, []);
});

test('document editor prevents blank-title 422 autosave pause, shows hover cue, and saves renamed title on Enter or autosave', async () => {
  await page.setViewportSize({ width: 414, height: 896 });
  await page.goto(`${base}/projects/alpha/materials/doc/doc-1`);
  const titleInput = page.getByRole('textbox', { name: '文档标题', exact: true });
  await titleInput.waitFor();
  assert.equal(await titleInput.inputValue(), '未命名研究文档');
  const body = page.locator('.document-paper [contenteditable="true"]');
  await body.waitFor();
  await page.evaluate(() => document.fonts.ready);
  const initialBody = await body.boundingBox();
  assert.equal(initialBody.x, (await titleInput.boundingBox()).x);

  // Hovering an editable title reveals a subtle bottom border affordance
  await titleInput.hover();
  await page.waitForFunction(() => {
    const el = document.querySelector('.document-title-input');
    return el && getComputedStyle(el).borderBottomColor !== 'rgba(0, 0, 0, 0)';
  }, undefined, { timeout: 2000 });

  // Clearing the title shows validation status, disables Save, and does NOT fire a doomed 422 PUT after autosave delay
  await titleInput.fill('   ');
  await page.getByText('标题不能为空', { exact: true }).waitFor();
  assert.deepEqual(await body.boundingBox(), initialBody);
  const saveButton = page.getByRole('button', { name: '保存', exact: true });
  assert.equal(await saveButton.isDisabled(), true);
  await page.waitForTimeout(1450);
  assert.equal(mutations.length, 0);

  // Clicking 评论 while blank shows blank-title alert (not generic save error) and does not block autosave recovery
  await page.getByRole('button', { name: '评论', exact: true }).click();
  await page.getByRole('alert').filter({ hasText: '标题不能为空' }).waitFor();
  assert.equal(mutations.length, 0);

  // Explicit Ctrl/Meta+S while blank surfaces alert without sending PUT
  await page.keyboard.press('Control+s');
  await page.getByRole('alert').filter({ hasText: '标题不能为空' }).waitFor();
  assert.equal(mutations.length, 0);

  // Typing a valid title clears the error and autosaves without getting stuck paused
  await titleInput.fill('  新研究文档名称  ');
  await page.waitForFunction(() => document.querySelector('.save-state')?.textContent?.trim() === '已保存', undefined, { timeout: 5000 });
  assert.equal(mutations.length, 1);
  assert.equal(mutations[0].method, 'PUT');
  assert.equal(mutations[0].id, 'doc-1');
  assert.equal(mutations[0].body.title, '新研究文档名称');
  assert.equal(await titleInput.inputValue(), '新研究文档名称');

  // Pressing Enter during IME composition does not commit/save prematurely
  await titleInput.fill('组合中的文档名');
  await titleInput.evaluate(el => el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true })));
  assert.equal(mutations.length, 1);

  // Pressing Enter commits and saves immediately
  await titleInput.fill('回车确认后的标题');
  await titleInput.press('Enter');
  await page.waitForFunction(() => document.querySelector('.save-state')?.textContent?.trim() === '已保存', undefined, { timeout: 5000 });
  assert.equal(mutations.length, 2);
  assert.equal(mutations[1].body.title, '回车确认后的标题');
  assert.deepEqual(errors, []);
});

test('slides editor supports editable title on desktop and narrow mobile viewports, syncs with iframe without clobbering, and blocks blank titles', async () => {
  // Test at narrow mobile viewport (390px) where slide-editor uses Mobile view without EditorHeader
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${base}/projects/alpha/materials/deck/deck-1?new=1`);
  const titleInput = page.getByRole('textbox', { name: '演示稿标题', exact: true });
  await titleInput.waitFor();
  assert.equal(await titleInput.inputValue(), '未命名演示稿');

  // Auto-focuses title when opened with ?new=1
  await page.waitForFunction(() => document.activeElement?.getAttribute('aria-label') === '演示稿标题');

  // Wait for iframe handshake
  const frame = page.frameLocator('iframe.slide-frame');
  await page.waitForFunction(() => {
    const iframe = document.querySelector('iframe.slide-frame');
    return iframe?.contentWindow?.__received?.some(m => m.type === 'load');
  });

  // Blank title disables save and does not send a doomed 422 PUT
  await titleInput.fill('   ');
  await page.getByText('标题不能为空', { exact: true }).waitFor();
  const saveButton = page.getByRole('button', { name: '保存', exact: true });
  assert.equal(await saveButton.isDisabled(), true);
  await page.waitForTimeout(1000);
  assert.equal(mutations.length, 0);

  // Clicking 评论 while blank shows blank-title alert and does NOT freeze autosave when a valid title is typed
  await page.getByRole('button', { name: '评论', exact: true }).click();
  await page.getByRole('alert').filter({ hasText: '标题不能为空' }).waitFor();
  assert.equal(mutations.length, 0);

  // Typing a valid title syncs set-title to iframe and autosaves trimmed title
  await titleInput.fill('  阶段汇报终稿  ');
  await page.waitForFunction(() => document.querySelector('.save-state')?.textContent?.trim() === '已保存', undefined, { timeout: 5000 });
  assert.equal(mutations.length, 1);
  assert.equal(mutations[0].method, 'PUT');
  assert.equal(mutations[0].id, 'deck-1');
  assert.equal(mutations[0].body.title, '阶段汇报终稿');
  assert.equal(await titleInput.inputValue(), '阶段汇报终稿');

  const sentSetTitles = await page.evaluate(() => {
    const iframe = document.querySelector('iframe.slide-frame');
    return iframe.contentWindow.__received.filter(m => m.type === 'set-title').map(m => m.title);
  });
  assert.equal(sentSetTitles.at(-1), '阶段汇报终稿');

  // A slide-content-only change from iframe with stale title must NOT clobber outer title
  await titleInput.fill('外层最新标题');
  await page.evaluate(() => {
    const iframe = document.querySelector('iframe.slide-frame');
    iframe.contentWindow.__emitFrameChange({
      titleChanged: false,
      title: '过期的标题',
      content: { slides: [{ id: 's2', elements: [] }] },
    });
  });
  assert.equal(await titleInput.inputValue(), '外层最新标题');
  await titleInput.press('Enter');
  await page.waitForFunction(() => document.querySelector('.save-state')?.textContent?.trim() === '已保存', undefined, { timeout: 5000 });
  assert.equal(mutations.at(-1).body.title, '外层最新标题');
  assert.deepEqual(mutations.at(-1).body.content, { slides: [{ id: 's2', elements: [] }] });

  // An explicit title change inside iframe updates outer title and saves
  await page.evaluate(() => {
    const iframe = document.querySelector('iframe.slide-frame');
    iframe.contentWindow.__emitFrameChange({
      titleChanged: true,
      title: '编辑器内改名',
    });
  });
  assert.equal(await titleInput.inputValue(), '编辑器内改名');
  await page.waitForFunction(() => document.querySelector('.save-state')?.textContent?.trim() === '已保存', undefined, { timeout: 5000 });
  assert.equal(mutations.at(-1).body.title, '编辑器内改名');

  // Viewer role renders deck title as readonly
  role = 'viewer';
  await page.goto(`${base}/projects/alpha/materials/deck/deck-1`);
  await titleInput.waitFor();
  assert.equal(await titleInput.getAttribute('readonly'), '');
  assert.deepEqual(errors, []);
});

test('compact document tools leave editable text in view and keep formatting and insert panels usable', async () => {
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto(`${base}/projects/alpha/materials/doc/doc-1`);
  const editor = page.locator('.document-paper [contenteditable="true"]');
  await editor.waitFor();
  await page.evaluate(() => document.fonts.ready);
  const body = await editor.boundingBox();
  assert.ok(body.y + 100 <= 568, `First lines start at ${body.y}px`);
  const heading = page.getByRole('combobox', { name: '段落样式' });
  const bold = page.getByRole('button', { name: '粗体' });
  assert.equal((await heading.boundingBox()).height, (await bold.boundingBox()).height);
  await editor.selectText();
  await bold.click();
  assert.equal(await editor.locator('strong').innerText(), '正文内容');
  const more = page.getByRole('button', { name: '更多工具' });
  await more.click();
  await page.getByRole('button', { name: '表格', exact: true }).click();
  await page.getByRole('button', { name: '插入 3 × 3 表格' }).click();
  assert.equal(await editor.locator('table tr').count(), 3);
  await page.getByRole('button', { name: '关闭工具面板' }).click();
  await more.click();
  assert.equal(await editor.locator('table tr').count(), 3);
  assert.deepEqual(errors, []);
});

test('short comment drawers submit the selected document text or slide together with a mention', async () => {
  for (const [path, height, anchor] of [
    ['doc/doc-1', 270, { kind: 'text', quote: '正文内容' }],
    ['deck/deck-1', 320, { kind: 'slide', slide_id: 's1' }],
  ]) {
    await page.setViewportSize({ width: 390, height });
    await page.goto(`${base}/projects/alpha/materials/${path}`);
    if (anchor.kind === 'text') await page.locator('.document-paper [contenteditable="true"]').selectText();
    await page.getByRole('button', { name: '评论', exact: true }).click();
    await page.getByRole('button', { name: '移除评论引用' }).waitFor();
    const input = page.getByLabel('添加评论', { exact: true });
    await input.fill('核对 ');
    await page.getByRole('combobox', { name: '选择要提及的成员' }).click();
    await page.getByRole('option', { name: 'Bob (@bob)' }).click();
    await page.getByRole('button', { name: '发送', exact: true }).click();
    await page.waitForFunction(() => document.querySelector('.new-comment textarea')?.value === '');
    assert.deepEqual(mutations.at(-1).body.anchor, anchor);
    assert.equal(mutations.at(-1).body.body, '核对 @bob');
    await page.getByRole('button', { name: '关闭评论' }).click();
  }
  assert.deepEqual(errors, []);
});

test('slide comments follow workspace width across project navigation, focus and resize without losing drafts', async () => {
  await page.setViewportSize({ width: 1150, height: 720 });
  await page.goto(`${base}/projects/alpha/materials/deck/deck-1`);
  await page.getByRole('button', { name: '专注编辑' }).click();
  await page.getByRole('button', { name: '评论', exact: true }).click();
  const sidebar = page.locator('.material-comments:not(.comments-drawer)');
  await sidebar.getByLabel('添加评论', { exact: true }).fill('保留草稿');
  await page.getByRole('button', { name: '退出专注' }).click();
  const drawer = page.locator('.comments-drawer');
  await drawer.waitFor();
  for (const viewport of [{ width: 851, height: 720 }, { width: 701, height: 610 }]) {
    await page.setViewportSize(viewport);
    await drawer.getByRole('button', { name: '关闭评论' }).click();
    await page.getByRole('button', { name: '新建演示稿' }).click({ trial: true });
    await page.getByRole('button', { name: '评论', exact: true }).click();
    await drawer.waitFor();
    assert.ok((await page.locator('.deck-switch').boundingBox()).width >= 160);
    assert.equal(await drawer.getByLabel('添加评论', { exact: true }).inputValue(), '保留草稿');
  }
  await page.setViewportSize({ width: 1280, height: 720 });
  assert.equal(await sidebar.getByLabel('添加评论', { exact: true }).inputValue(), '保留草稿');
  assert.equal((await sidebar.boundingBox()).width, 340);
  assert.ok((await page.locator('.slide-frame').boundingBox()).width >= 720);
  await page.getByRole('button', { name: '新建演示稿' }).click({ trial: true });
  assert.deepEqual(errors, []);
});

test('a viewer can leave slide focus after resizing to a phone', async () => {
  role = 'viewer';
  await page.goto(`${base}/projects/alpha/materials/deck/deck-1`);
  await page.getByRole('button', { name: '专注编辑' }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '退出专注' }).click();
  assert.equal(await page.getByRole('button', { name: '专注编辑' }).getAttribute('aria-pressed'), 'false');
  assert.deepEqual(errors, []);
});

async function useSlideEditor() {
  assert.ok(
    existsSync(resolve(slideEditorDist, 'index.html')),
    'slide-editor/dist is missing; run `npm --prefix slide-editor run build` before running this integration test',
  );
  await page.unroute('**/slide-editor/**');
  await page.route('**/slide-editor/**', async route => {
    const pathname = new URL(route.request().url()).pathname.replace(/^\/slide-editor\/?/, '');
    const rel = pathname || 'index.html';
    const filePath = resolve(slideEditorDist, rel);
    if (!filePath.startsWith(slideEditorDist)) return route.fulfill({ status: 403 });
    try {
      const body = await readFile(filePath);
      return route.fulfill({ contentType: mimeTypes[extname(filePath)] || 'application/octet-stream', body });
    } catch {
      return route.fulfill({ status: 404 });
    }
  });
}

test('a short slide workspace with a long source title scrolls to the real mobile canvas and back to focus controls', async () => {
  await useSlideEditor();
  docs[1].content.source_document = { id: 'doc-1', version: 1, title: '研究进展'.repeat(40) };
  await page.setViewportSize({ width: 390, height: 350 });
  await page.goto(`${base}/projects/alpha/materials/deck/deck-1`);
  const frame = page.frameLocator('iframe.slide-frame');
  await frame.getByText('编辑', { exact: true }).click({ timeout: 15000 });
  const canvas = frame.locator('.mobile-editor .viewport-wrapper');
  await canvas.waitFor();
  assert.ok((await canvas.boundingBox()).height >= 140);
  await frame.getByText('新幻灯片', { exact: true }).click({ trial: true });
  await page.getByRole('button', { name: '专注编辑' }).click();
  await frame.getByText('退出编辑', { exact: true }).click();
  await frame.getByText('播放', { exact: true }).click({ trial: true });
  await page.getByRole('button', { name: '退出专注' }).click();
  assert.deepEqual(errors, []);
});

test('real slide-editor iframe stays in sync with outer deck title and supports Enter/Escape/blank guard', async () => {
  await useSlideEditor();
  await page.goto(`${base}/projects/alpha/materials/deck/deck-1`);
  const outerTitle = page.getByRole('textbox', { name: '演示稿标题', exact: true });
  await outerTitle.waitFor();
  const frame = page.frameLocator('iframe.slide-frame');
  const innerTitleText = frame.locator('.editor-header .title-text');
  await innerTitleText.waitFor({ timeout: 15000 });
  assert.equal((await innerTitleText.textContent())?.trim(), '未命名演示稿');

  // Outer rename updates iframe title text without echo-looping extra PUTs
  await outerTitle.fill('外层同步标题');
  await outerTitle.press('Enter');
  await page.waitForFunction(() => document.querySelector('.save-state')?.textContent?.trim() === '已保存', undefined, { timeout: 5000 });
  await page.waitForTimeout(300);
  assert.equal((await innerTitleText.textContent())?.trim(), '外层同步标题');
  assert.equal(mutations.length, 1);

  // Inside PPTist EditorHeader, pressing Enter commits trimmed title and syncs back to outer input
  await innerTitleText.click();
  const innerInput = frame.locator('.editor-header .title-input input');
  await innerInput.waitFor();
  await innerInput.fill('  内嵌回车改名  ');
  await innerInput.press('Enter');
  await innerTitleText.waitFor();
  assert.equal((await innerTitleText.textContent())?.trim(), '内嵌回车改名');
  await page.waitForFunction(() => document.querySelector('input[aria-label="演示稿标题"]')?.value === '内嵌回车改名', undefined, { timeout: 5000 });
  assert.equal(await outerTitle.inputValue(), '内嵌回车改名');
  await page.waitForFunction(() => document.querySelector('.save-state')?.textContent?.trim() === '已保存', undefined, { timeout: 5000 });
  assert.equal(mutations.length, 2);
  assert.equal(mutations[1].body.title, '内嵌回车改名');

  // Whitespace-only input inside EditorHeader preserves previous title instead of resetting
  await innerTitleText.click();
  await innerInput.fill('   ');
  await innerInput.press('Enter');
  await innerTitleText.waitFor();
  assert.equal((await innerTitleText.textContent())?.trim(), '内嵌回车改名');
  assert.equal(await outerTitle.inputValue(), '内嵌回车改名');

  // Escape cancels editing inside EditorHeader
  await innerTitleText.click();
  await innerInput.fill('将被取消的标题');
  await innerInput.press('Escape');
  await innerTitleText.waitFor();
  assert.equal((await innerTitleText.textContent())?.trim(), '内嵌回车改名');
  assert.equal(mutations.length, 2);
  assert.deepEqual(errors, []);
});

test('delayed iframe loaded after early deck save does not revert outer title, IME composing Enter is ignored, and 404 refresh clears selection', async () => {
  // 1. Early save before iframe loaded arrives must not revert title
  delayDeckLoaded = true;
  await page.goto(`${base}/projects/alpha/materials/deck/deck-1?new=1`);
  const deckTitle = page.getByRole('textbox', { name: '演示稿标题', exact: true });
  await deckTitle.waitFor();
  await page.waitForFunction(() => {
    const iframe = document.querySelector('iframe.slide-frame');
    return iframe?.contentWindow?.__received?.some(m => m.type === 'load');
  });

  // IME composing Enter does not commit/save prematurely
  await deckTitle.fill('组合中的标题');
  await deckTitle.evaluate(el => el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true })));
  assert.equal(mutations.length, 0);

  // Real Enter saves before iframe finishes loading
  await deckTitle.fill('提前保存的新标题');
  await deckTitle.press('Enter');
  await page.waitForFunction(() => document.querySelector('.save-state')?.textContent?.trim() === '已保存', undefined, { timeout: 5000 });
  assert.equal(mutations.length, 1);
  assert.equal(mutations[0].body.title, '提前保存的新标题');

  // Now delayed iframe loaded arrives with the stale initial title
  await page.evaluate(() => {
    document.querySelector('iframe.slide-frame').contentWindow.__finishLoaded();
  });
  await page.waitForTimeout(100);
  assert.equal(await deckTitle.inputValue(), '提前保存的新标题');
  const setTitlesAfterLoaded = await page.evaluate(() =>
    document.querySelector('iframe.slide-frame').contentWindow.__received
      .filter(m => m.type === 'set-title')
      .map(m => m.title)
  );
  assert.equal(setTitlesAfterLoaded.at(-1), '提前保存的新标题');

  // 2. MaterialsView 404 on refreshRenameTarget removes row and clears selection checkbox state
  delayDeckLoaded = false;
  await page.goto(`${base}/projects/alpha/materials`);
  await page.getByRole('checkbox', { name: '选择：未命名研究文档', exact: true }).check();
  await page.getByText('已选择 1 份', { exact: true }).waitFor();

  nextPatchConflict = true;
  await page.getByRole('button', { name: '更多操作：未命名研究文档', exact: true }).click();
  await page.getByRole('menuitem', { name: '重命名', exact: true }).click();
  const dialogInput = page.getByRole('textbox', { name: '材料标题', exact: true });
  await dialogInput.fill('将冲突的文档');
  await page.getByRole('dialog').getByRole('button', { name: '保存', exact: true }).click();
  await page.getByRole('dialog').getByRole('alert').waitFor();

  // Simulate concurrent deletion before user clicks 读取最新版本
  docs = docs.filter(d => d.id !== 'doc-1');
  await page.getByRole('dialog').getByRole('button', { name: '读取最新版本', exact: true }).click();
  await page.getByText('材料已删除，已从列表移除。', { exact: true }).waitFor();
  assert.equal(await page.getByText('已选择 1 份', { exact: true }).count(), 0);
  assert.equal(await page.getByLabel('材料批量操作').count(), 0);

  // 3. MaterialsView refreshRenameTarget closes cleanly when item was concurrently archived
  nextPatchConflict = true;
  await page.getByRole('button', { name: '更多操作：提前保存的新标题', exact: true }).click();
  await page.getByRole('menuitem', { name: '重命名', exact: true }).click();
  await dialogInput.fill('归档冲突测试');
  await page.getByRole('dialog').getByRole('button', { name: '保存', exact: true }).click();
  await page.getByRole('dialog').getByRole('alert').waitFor();
  docs.find(d => d.id === 'deck-1').archived_at = created;
  await page.getByRole('dialog').getByRole('button', { name: '读取最新版本', exact: true }).click();
  await page.getByText('材料已归档，请恢复归档后再重命名。', { exact: true }).waitFor();
  assert.equal(await page.getByRole('dialog').count(), 0);

  // 4. DocumentsView readonly title suppresses hover border
  role = 'viewer';
  await page.goto(`${base}/projects/alpha/materials/doc/doc-archived`);
  const readonlyTitle = page.getByRole('textbox', { name: '文档标题', exact: true });
  await readonlyTitle.waitFor();
  await readonlyTitle.hover();
  await page.waitForTimeout(180);
  assert.equal(await readonlyTitle.evaluate(el => getComputedStyle(el).borderBottomColor), 'rgba(0, 0, 0, 0)');
  assert.deepEqual(errors, []);
});

test('direct submitRename 404 cleanup, modal IME Enter guard, readonly ?new=1 focus guard, and Unicode-safe saveConflictCopy truncation', async () => {
  // 1. Direct submitRename 404 removes row, clears selection, and shows localized notice + IME Enter guard
  await page.goto(`${base}/projects/alpha/materials`);
  await page.getByRole('checkbox', { name: '选择：未命名研究文档', exact: true }).check();
  await page.getByText('已选择 1 份', { exact: true }).waitFor();
  await page.getByRole('button', { name: '更多操作：未命名研究文档', exact: true }).click();
  await page.getByRole('menuitem', { name: '重命名', exact: true }).click();
  const dialogInput = page.getByRole('textbox', { name: '材料标题', exact: true });
  await dialogInput.waitFor();

  const composingPrevented = await dialogInput.evaluate(el => {
    const event = new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true });
    el.dispatchEvent(event);
    return event.defaultPrevented;
  });
  assert.equal(composingPrevented, true);

  await dialogInput.fill('将被并发删除的文档');
  docs = docs.filter(d => d.id !== 'doc-1');
  await page.getByRole('dialog').getByRole('button', { name: '保存', exact: true }).click();
  await page.getByText('材料已删除，已从列表移除。', { exact: true }).waitFor();
  assert.equal(await page.getByRole('dialog').count(), 0);
  assert.equal(await page.getByText('已选择 1 份', { exact: true }).count(), 0);

  // 2. DocumentsView ?new=1 does NOT focus/select readonly archived title
  await page.goto(`${base}/projects/alpha/materials/doc/doc-archived?new=1`);
  const archivedTitle = page.getByRole('textbox', { name: '文档标题', exact: true });
  await archivedTitle.waitFor();
  await page.waitForTimeout(100);
  assert.notEqual(await page.evaluate(() => document.activeElement?.getAttribute('aria-label')), '文档标题');

  // 3. DocumentsView saveConflictCopy bounds title <= 300 chars without splitting surrogate pairs
  docs.push({
    id: 'doc-long', project_id: 'alpha', kind: 'doc', title: '长标题初始名', version: 1,
    archived_at: null, updated_at: created,
    content: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: '正文' }] }] },
  });
  await page.goto(`${base}/projects/alpha/materials/doc/doc-long`);
  const docTitle = page.getByRole('textbox', { name: '文档标题', exact: true });
  await docTitle.waitFor();
  // 295 BMP chars + 1 surrogate-pair emoji (indices 295..296 in UTF-16) + 2 chars -> .slice(0, 296) would split the emoji
  const longEmojiTitle = `${'a'.repeat(295)}🚀bc`;
  await docTitle.fill(longEmojiTitle);
  docs.find(d => d.id === 'doc-long').version = 2;
  await docTitle.press('Enter');
  await page.getByRole('button', { name: '另存为副本', exact: true }).waitFor();
  await page.getByRole('button', { name: '另存为副本', exact: true }).click();
  await page.waitForFunction(() => location.pathname.includes('/materials/doc/copy-'), undefined, { timeout: 5000 });
  const copyMutation = mutations.find(m => m.method === 'POST');
  assert.ok(copyMutation);
  assert.equal(copyMutation.body.title.endsWith('（副本）'), true);
  assert.ok(Array.from(copyMutation.body.title).length <= 300);
  assert.equal(copyMutation.body.title.isWellFormed(), true);
  assert.equal(copyMutation.body.title, `${'a'.repeat(295)}🚀（副本）`);
  assert.deepEqual(errors, []);
});
