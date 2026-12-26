import { after, afterEach, before, beforeEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { chromium } from 'playwright';

let server, browser, page, latest, dialog, writes;
before(async () => {
  server = await createServer({
    root: fileURLToPath(new URL('../../', import.meta.url)),
    server: { host: '127.0.0.1', port: 0 },
  });
  await server.listen();
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome' });
});
after(async () => { await browser?.close(); await server?.close(); });
afterEach(async () => page?.close());
beforeEach(async () => {
  page = await browser.newPage();
  page.setDefaultTimeout(10000);
  latest = {
    id: 'sample', run_id: 'run', project_id: 'test', key: 'scores', revision: 3,
    title: '合成记录', kind: 'table', status: 'final', created_at: '2026-01-02T12:00:00Z',
    payload: { columns: [{ key: 'n', type: 'number' }], rows: [{ n: 10 }] }, counts: { rows: 1 }, metrics: {},
    source_config: { metadata: {
      description: '原描述', limitations: ['原范围'], custom: { seed: 42 },
      sources: ['历史简报', { title: '组会', date: '2026-01-02', slides: [3], extra: true }],
    } },
  };
  writes = [];
  await page.route('**/api/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === 'GET') {
      const data = {
        '/api/auth/me': { ok: true, id: 'tester', username: 'tester', display_name: '测试' },
        '/api/projects': [{ id: 'test', name: '合成项目', role: 'editor', external_links: [] }],
        '/api/runs': [{ id: 'run', name: '合成运行', status: 'completed' }],
        '/api/results': [latest], '/api/results/sample': latest,
        '/api/results/input': { ...latest, id: 'input', key: 'raw', title: '来源表' },
      };
      return route.fulfill({ json: data[path] ?? [] });
    }
    if (path.endsWith('/results/import')) {
      const form = await new Response(request.postDataBuffer(), { headers: request.headers() }).formData();
      writes.push({ path, metadata: JSON.parse(form.get('metadata')), file: await form.get('file').text() });
    } else {
      const body = request.postDataJSON();
      writes.push({ path, method: request.method(), body });
      if (body.expected_revision !== latest.revision) return route.fulfill({ status: 409, json: { detail: '冲突' } });
      latest = { ...latest, title: body.title ?? latest.title, payload: body.payload ?? latest.payload,
        revision: latest.revision + 1, source_config: { metadata: { ...latest.source_config.metadata, ...body.metadata } } };
    }
    return route.fulfill({ json: latest });
  });
  await page.goto(new URL('projects/test/results/sample', server.resolvedUrls.local[0]).href);
  await page.getByRole('button', { name: '编辑最新版本', exact: true }).click();
  dialog = page.getByRole('dialog');
  await dialog.locator('.result-metadata summary').click();
});

const save = () => dialog.getByRole('button', { name: '保存新版本' }).click();
for (const [label, value] of [['第 1 列标识', 'new_key'], ['页码', '6、7']]) {
  test(`Escape protects the focused ${label} before its change event`, async () => {
    const input = dialog.getByRole('textbox', { name: label, exact: true }).last();
    const original = await input.inputValue();
    let prompts = 0;
    page.on('dialog', prompt => { prompts++; return prompt.dismiss(); });
    await input.fill(value);
    await input.press('Escape');
    assert.equal(prompts, 1);
    assert.equal(await input.inputValue(), value);
    await input.fill(original);
    await input.press('Escape');
    await dialog.waitFor({state:'hidden'});
    assert.equal(prompts, 1);
    assert.equal(writes.length, 0);
  });
}

test('metadata-only edits send a partial revision and retain source details on narrow screens', async () => {
  await page.setViewportSize({ width: 320, height: 760 });
  await dialog.getByLabel('结果描述').fill('新描述');
  await dialog.getByLabel('局限与边界').fill('');
  await dialog.getByLabel('补充说明').fill('案例甲\n案例乙');
  await dialog.getByRole('button', { name: '删除来源 1' }).click();
  await dialog.getByLabel('来源名称').fill('组会记录');
  await dialog.getByLabel('页码').fill('6、7');
  await dialog.getByRole('button', { name: '添加来源' }).click();
  await dialog.getByLabel('来源名称').last().fill('附录');
  await dialog.getByLabel('链接', { exact: true }).last().fill('https://example.com/');
  assert.ok(await dialog.locator('.result-form-body').evaluate(node => node.scrollWidth <= node.clientWidth));
  await save();
  await dialog.waitFor({ state: 'hidden' });
  assert.deepEqual(writes, [{ path: '/api/results/sample', method: 'PATCH', body: {
    expected_revision: 3, metadata: { description: '新描述', limitations: [], case_notes: ['案例甲', '案例乙'],
      sources: [{ title: '组会记录', date: '2026-01-02', slides: [6, 7], extra: true }, { title: '附录', url: 'https://example.com/' }] },
  } }]);
  await page.locator('.result-description').filter({ hasText: '新描述' }).waitFor();
});

test('reviewing a conflict keeps the draft and updates untouched title, cells and SDK metadata', async () => {
  await dialog.getByLabel('结果描述').fill('我的说明');
  latest.title = '另一位作者';
  latest.revision++;
  latest.payload.rows[0].n = 23;
  latest.source_config.metadata.custom.seed = 84;
  latest.source_config.metadata.limitations = ['更新后的范围'];
  await save();
  await dialog.getByRole('button', { name: '查看最新结果' }).click();
  await dialog.getByRole('button', { name: /基于 v4 继续/ }).click();
  assert.equal(await dialog.getByLabel('结果标题').inputValue(), latest.title);
  assert.equal(await dialog.getByLabel('第 1 行 n', { exact: true }).inputValue(), '23');
  assert.equal(await dialog.getByLabel('局限与边界').inputValue(), '更新后的范围');
  await dialog.getByLabel('第 1 行 n', { exact: true }).fill('24');
  await save();
  await dialog.waitFor({ state: 'hidden' });
  const { body } = writes[1];
  assert.equal(body.expected_revision, 4);
  assert.equal(body.payload.rows[0].n, 24);
  assert.deepEqual(body.metadata.custom, { seed: 84 });
  assert.equal(body.metadata.description, '我的说明');
});

test('CSV replacement keeps the edited description and unrecognized source metadata in the same request', async () => {
  await dialog.getByLabel('结果描述').fill('重新导入');
  await dialog.getByRole('combobox', { name: '录入方式' }).click();
  await page.getByRole('option', { name: '导入 CSV / JSON' }).click();
  await dialog.getByLabel('数据文件').setInputFiles({ name: 'data.csv', mimeType: 'text/csv', buffer: Buffer.from('n\n25') });
  await save();
  await dialog.waitFor({ state: 'hidden' });
  assert.deepEqual(writes, [{ path: '/api/runs/run/results/import', file: 'n\n25',
    metadata: { ...latest.source_config.metadata, description: '重新导入' } }]);
});

test('recalculation after a concurrent rename keeps the new title and the chosen recipe', async () => {
  await dialog.getByRole('button', { name: '关闭结果编辑' }).click();
  latest.source_config.lineage = { result_id: 'input', revision: 1, recipe: {
    group_by: [], aggregations: [{ column: 'n', op: 'sum', as: 'n' }],
  } };
  await page.getByRole('button', { name: '刷新结果' }).click();
  await page.getByRole('button', { name: '重新计算' }).click();
  await dialog.getByLabel('输出列名').fill('total');
  latest.title = '更新的统计标题';
  latest.revision++;
  const recalculate = dialog.getByRole('button', { name: '保存重算版本' });
  await recalculate.click();
  await dialog.getByRole('button', { name: '保留配方，以最新输出版本为基础继续' }).click();
  await recalculate.click();
  await dialog.waitFor({ state: 'hidden' });
  assert.equal(writes[1].body.title, '更新的统计标题');
  assert.equal(writes[1].body.expected_revision, 4);
  assert.equal(writes[1].body.aggregations[0].as, 'total');
});
