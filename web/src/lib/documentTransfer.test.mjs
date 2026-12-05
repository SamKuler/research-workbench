import test, { before, after } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';

// Run with Playwright available, or PLAYWRIGHT_MODULE_PATH pointing to its package.
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const web = fileURLToPath(new URL('../../', import.meta.url));
let server, browser, page, base;
before(async () => {
  server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '0'], { cwd: web, stdio: ['ignore', 'pipe', 'pipe'] });
  await Promise.race([new Promise((resolve, reject) => { server.stdout.on('data', data => { const match = String(data).match(/http:\/\/127\.0\.0\.1:\d+/); if (match) { base = match[0]; resolve(); } }); server.stderr.pipe(process.stderr); server.once('exit', code => reject(new Error(`Vite exited ${code}`))); }), new Promise((_, reject) => setTimeout(() => reject(new Error('Vite did not start')), 20000).unref())]);
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL, headless: true });
  page = await browser.newPage();
  page.on('pageerror', error => console.error(error.message));
  page.on('requestfailed', request => console.error(request.url(), request.failure()?.errorText));
  await page.route('**/__transfer_test.html', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><head></head><body><script type="module">
    import * as transfer from '/src/lib/documentTransfer.ts';
    import * as docxTransfer from '/src/lib/documentTransferDocx.ts';
    import { mountCitation } from '/tests/fixtures/citationHarness.ts';
    window.mountCitation = async content => { const harness = await mountCitation(content); window.citationEditor = harness.editor; return harness.unmount; };
    window.transfer = transfer; window.docxTransfer = docxTransfer;
    const canvas = document.createElement('canvas'); canvas.width = 8; canvas.height = 6;
    const context = canvas.getContext('2d'); context.fillStyle = '#406080'; context.fillRect(0, 0, 8, 6);
    window.png = canvas.toDataURL('image/png');
  </script></body></html>` }));
  await page.goto(`${base}/__transfer_test.html`);
  await page.waitForFunction(() => !!window.png);

});
after(async () => { await browser?.close(); if (server && server.exitCode === null) { server.kill(); await once(server, 'exit'); } });

test('Markdown import removes active content and external images, preserving rich content and embedded PNG', async () => {
  const result = await page.evaluate(async () => {
    const source = `# 合成标题\n\n**粗体**和[来源](https://example.test/source)\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\n![内嵌](${window.png})\n\n<img src="https://example.invalid/tracking.png" onerror="window.pwned=1"><script>window.pwned=2</script><iframe src="javascript:alert(1)"></iframe><a href="javascript:alert(1)">危险链接</a>`;
    const preview = await window.transfer.previewImport(new File([source], 'synthetic.md'));
    const root = new DOMParser().parseFromString(preview.html, 'text/html');
    return { content: preview.content, active: root.querySelectorAll('script,iframe,[onerror],[href^="javascript:"]').length, images: [...root.images].map(image => image.getAttribute('src')), links: [...root.querySelectorAll('a')].map(a => a.getAttribute('href')) };
  });
  assert.equal(result.active, 0);
  assert.equal(result.images.length, 1); assert.ok(result.images[0].startsWith('data:image/png;'));
  assert.ok(result.links.includes('https://example.invalid/tracking.png'));
  assert.ok(result.content.content.some(node => node.type === 'table'));
  assert.ok(result.content.content.some(node => node.type === 'image'));
});

test('image uploads finish before creation, deduplicate data, and abort creation on failure or navigation', async () => {
  const result = await page.evaluate(async () => {
    const preview = await window.transfer.previewImport(new File([`![A](${window.png})\n\n![B](${window.png})`], 'images.md'));
    const events = [];
    const created = await window.transfer.createImportedDocument(preview, 'project', '图片', async file => { events.push(['upload', file.type, file.size]); return { url: '/api/artifacts/synthetic/content' }; }, async body => { events.push(['create']); return body; });
    let failedCreates = 0, error = '';
    try { await window.transfer.createImportedDocument(preview, 'project', '图片', async () => { throw new Error('offline'); }, async () => { failedCreates++; }); } catch (reason) { error = reason.message; }
    let current = true, staleCreates = 0;
    await window.transfer.createImportedDocument(preview, 'project', '图片', async () => { current = false; return { url: '/api/artifacts/synthetic/content' }; }, async () => { staleCreates++; }, () => current);
    return { events, created, failedCreates, staleCreates, error, original: preview.content };
  });
  assert.deepEqual(result.events.map(event => event[0]), ['upload', 'create']);
  assert.equal(result.failedCreates, 0); assert.equal(result.staleCreates, 0); assert.equal(result.error, 'offline');
  assert.ok(result.created.content.content.filter(node => node.type === 'image').every(node => node.attrs.src === '/api/artifacts/synthetic/content'));
  assert.ok(result.original.content.some(node => node.attrs?.src?.startsWith('data:')));
});

test('export resolves fixed/live results once and binds snapshots to the exact fetched revision', async () => {
  const result = await page.evaluate(async () => {
    const calls = [];
    const p = text => ({ type: 'paragraph', content: [{ type: 'text', text }] });
    const content = { type: 'doc', content: [p('未保存草稿'), { type: 'inlineMath', attrs: { latex: 'x^2' } }, ...[2, null, null].map(revision => ({ type: 'experimentResult', attrs: { resultId: 'synthetic-result', revision } }))] };
    // Inline formulas belong to paragraphs in the shared schema.
    content.content[1] = { type: 'paragraph', content: [content.content[1]] };
    const exported = await window.transfer.prepareExport('合成结果', content, location.origin, {
      result: async (id, revision) => { calls.push(['result', id, revision]); return { id, revision: revision ?? 9, title: '合成图表', run_id: 'synthetic-run', payload: { text: '<script>bad</script>' } }; },
      snapshot: async (result, revision) => { calls.push(['snapshot', result.revision, revision]); return { src: window.png, width: 8, height: 6 }; },
      image: async () => { throw new Error('unexpected image request'); },
    });
    window.syntheticExport = exported;
    const html = window.transfer.standaloneHTML(exported);
    const parsed = new DOMParser().parseFromString(html, 'text/html');
    return { calls, references: exported.raw.references, original: exported.raw.content, text: parsed.body.textContent, scripts: parsed.scripts.length, sources: [...parsed.querySelectorAll('a')].map(a => a.href), pictures: parsed.images.length };
  });
  assert.deepEqual(result.calls, [['result', 'synthetic-result', 2], ['snapshot', 2, 2], ['result', 'synthetic-result', null], ['snapshot', 9, null]]);
  assert.deepEqual(result.references.map(reference => [reference.mode, reference.rendered_revision]), [['fixed', 2], ['live', 9], ['live', 9]]);
  assert.equal(result.scripts, 0); assert.equal(result.pictures, 3);
  assert.ok(result.text.includes('未保存草稿')); assert.ok(result.text.includes('$x^2$'));
  assert.ok(result.sources.some(url => url.endsWith('?revision=2'))); assert.ok(result.sources.some(url => url.endsWith('?revision=9')));
});

test('Markdown and DOCX round trips preserve table, images, links, bold text and formula source', async () => {
  const result = await page.evaluate(async () => {
    const source = `# 合成文档\n\n**观察**与[来源](https://example.test/paper)\n\n1. 第一项\n2. 第二项\n\n| 方法 | 数值 |\n| --- | --- |\n| A | 2 |\n\n![图片](${window.png})\n\n<span data-type="inline-math" data-latex="x^2">$x^2$</span>`;
    const preview = await window.transfer.previewImport(new File([source], 'roundtrip.md'));
    const exported = await window.transfer.prepareExport('合成文档', preview.content, location.origin, { result: async () => { throw Error('unexpected result'); }, snapshot: async () => { throw Error('unexpected snapshot'); }, image: async () => { throw Error('unexpected image'); } });
    const md = await window.transfer.previewImport(new File([window.transfer.exportMarkdown(exported)], 'export.md'));
    const blob = await window.docxTransfer.exportDocx(exported);
    const docx = await window.transfer.previewImport(new File([blob], 'export.docx'));
    window.docxFixture = blob;
    const summarize = content => { const types = [], texts = [], links = [], bold = []; const visit = node => { types.push(node.type); if (node.text) texts.push(node.text); for (const mark of node.marks || []) { if (mark.type === 'link') links.push(mark.attrs.href); if (mark.type === 'bold') bold.push(node.text); } (node.content || []).forEach(visit); }; visit(content); return { types, text: texts.join(' '), links, bold }; };
    return { md: summarize(md.content), docx: summarize(docx.content), size: blob.size };
  });
  for (const output of [result.md, result.docx]) {
    assert.ok(output.types.includes('table')); assert.ok(output.types.includes('image')); assert.ok(output.types.includes('orderedList'));
    assert.ok(output.text.includes('第一项')); assert.ok(output.text.includes('第二项'));
    assert.ok(output.links.includes('https://example.test/paper')); assert.ok(output.bold.includes('观察'));
  }
  assert.ok(result.md.types.includes('inlineMath')); assert.ok(result.docx.text.includes('$x^2$'));
  assert.ok(result.size > 1000);
});

test('unsupported inline images and mismatched result revisions fail visibly', async () => {
  const messages = await page.evaluate(async () => {
    const messages = [];
    for (const source of ['<img src="data:image/svg+xml;base64,PHN2Zz4=">', '<img src="data:image/png;base64,YmFk">']) {
      try { window.transfer.cleanImportHTML(source); } catch (reason) { messages.push(reason.message); }
    }
    try { await window.transfer.prepareExport('测试', { type: 'doc', content: [{ type: 'experimentResult', attrs: { resultId: 'synthetic', revision: 2 } }] }, location.origin, { result: async () => ({ id: 'synthetic', revision: 3 }), snapshot: async () => { throw Error('must not snapshot'); } }); } catch (reason) { messages.push(reason.message); }
    return messages;
  });
  assert.equal(messages.length, 3); assert.ok(messages[2].includes('版本'));
});


test('DOCX and browser PDF export contain resolved result snapshots and revision source text', async () => {
  const result = await page.evaluate(async () => {
    const exported = window.syntheticExport;
    const blob = await window.docxTransfer.exportDocx(exported);
    const imported = await window.transfer.previewImport(new File([blob], 'results.docx'));
    const doc = new DOMParser().parseFromString(imported.html, 'text/html');
    return { imageCount: doc.images.length, text: doc.body.textContent, html: window.transfer.standaloneHTML(exported) };
  });
  assert.equal(result.imageCount, 3);
  assert.ok(result.text.includes('导出快照 r2')); assert.ok(result.text.includes('导出快照 r9'));
  assert.ok(result.text.includes('"mode": "fixed"')); assert.ok(result.text.includes('"mode": "live"'));
  const printable = await browser.newPage();
  try {
    await printable.setContent(result.html);
    await printable.evaluate(async () => { await Promise.all([...document.images].map(image => image.decode())); await document.fonts.ready; });
    const dimensions = await printable.locator('img').evaluateAll(images => images.map(image => [image.naturalWidth, image.naturalHeight]));
    assert.deepEqual(dimensions, [[8, 6], [8, 6], [8, 6]]);
    const pdf = await printable.pdf({ format: 'A4', printBackground: true });
    assert.equal(pdf.subarray(0, 5).toString(), '%PDF-');
    assert.ok(pdf.length > 3000);
  } finally { await printable.close(); }
});


test('citation exports and Markdown import retain identity, snapshot and readable legacy citations', async () => {
  const result = await page.evaluate(async () => {
    const citation = { referenceId: '12345678-1234-1234-1234-123456789abc', snapshot: {
      version: 3, title: '<Unsafe> & Original', authors: 'Author', year: 2025, venue: 'Venue', doi: '', url: 'javascript:alert(1)',
    } };
    const content = { type: 'doc', content: [{ type: 'paragraph', content: [
      { type: 'referenceCitation', attrs: citation }, { type: 'text', text: ' Legacy citation' },
    ] }] };
    const exported = await window.transfer.prepareExport('Citations', content, location.origin, {});
    const html = new DOMParser().parseFromString(exported.html, 'text/html');
    const roundtrip = await window.transfer.previewImport(new File([window.transfer.exportMarkdown(exported)], 'citations.md'));
    const invalid = await window.transfer.previewImport(new File(['<p><span data-reference-citation="{&quot;referenceId&quot;:&quot;fake&quot;}">Legacy</span></p>'], 'invalid.md'));
    const docx = await window.docxTransfer.exportDocx(exported);
    const docxPreview = await window.transfer.previewImport(new File([docx], 'citation.docx'));
    window.citationExportHTML = window.transfer.standaloneHTML(exported);
    return { citation, raw: exported.raw, text: html.body.textContent, unsafe: html.querySelectorAll('unsafe,[href^="javascript:"]').length,
      roundtrip: roundtrip.content, invalid: invalid.content, docx: docxPreview.content };
  });
  assert.deepEqual(result.raw.citations, [result.citation]);
  assert.equal(result.unsafe, 0);
  assert.equal(result.text, '<Unsafe> & Original（Author，2025，Venue） Legacy citation');
  const find = (node, type) => [ ...(node.type === type ? [node] : []), ...(node.content || []).flatMap(child => find(child, type)) ];
  assert.deepEqual(find(result.roundtrip, 'referenceCitation').map(node => node.attrs), [result.citation]);
  assert.equal(find(result.invalid, 'referenceCitation').length, 0);
  assert.equal(find(result.invalid, 'text').map(node => node.text).join(''), 'Legacy');
  const docxText = find(result.docx, 'text').map(node => node.text).join('');
  assert.ok(docxText.includes(result.citation.referenceId));
  assert.ok(docxText.includes(result.citation.snapshot.title));
});


test('citation node keeps its snapshot until explicit refresh and supports editor undo', async () => {
  const citation = { referenceId: '12345678-1234-1234-1234-123456789abc', snapshot: {
    version: 1, title: 'Original title', authors: 'Author', year: 2025, venue: '', doi: '', url: '',
  } };
  let requests = 0;
  await page.route(`**/api/references/${citation.referenceId}`, route => {
    requests++;
    return route.fulfill({ json: { ...citation.snapshot, id: citation.referenceId, version: 2, title: 'Updated title' } });
  });
  await page.evaluate(async citation => { window.unmountCitation = await window.mountCitation({ type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'referenceCitation', attrs: citation }] }] }); }, citation);
  await page.getByRole('button', { name: 'Original title（Author，2025）' }).click();
  assert.equal(await page.getByRole('link', { name: '打开文献' }).getAttribute('href'), `/projects/project-one/references/${citation.referenceId}`);
  assert.equal(requests, 0);
  await page.getByRole('button', { name: '更新为最新元数据' }).click();
  await page.getByRole('button', { name: 'Updated title（Author，2025）' }).waitFor();
  assert.equal(requests, 1);
  assert.equal(await page.evaluate(() => window.citationEditor.getJSON().content[0].content[0].attrs.snapshot.version), 2);
  await page.evaluate(() => window.citationEditor.commands.undo());
  assert.deepEqual(await page.evaluate(() => window.citationEditor.getJSON().content[0].content[0].attrs), citation);
  await page.evaluate(() => window.citationEditor.setEditable(false));
  assert.equal(await page.getByRole('button', { name: '更新为最新元数据' }).count(), 0);
  await page.evaluate(() => window.unmountCitation());
});


test('print export keeps citation identity and version in visible provenance', async () => {
  const printable = await browser.newPage();
  try {
    await printable.setContent(await page.evaluate(() => window.citationExportHTML));
    await printable.emulateMedia({ media: 'print' });
    assert.equal(await printable.locator('.citation-sources').isVisible(), true);
    const identity = await printable.locator('.citation-sources small').textContent();
    assert.equal(identity, '文献 12345678-1234-1234-1234-123456789abc · 元数据快照 v3');
    const pdf = await printable.pdf({ format: 'A4' });
    assert.ok(pdf.length > 3000);
  } finally { await printable.close(); }
});


test('citation details preserve paragraph layout and wrap within a mobile viewport', async () => {
  await page.setViewportSize({ width: 390, height: 844 });
  const citation = { referenceId: '12345678-1234-1234-1234-123456789abc', snapshot: {
    version: 1, title: 'Reliable evaluation with reproducible methods and long literature titles', authors: 'Research Team', year: 2026, venue: 'Methods Review', doi: '', url: '',
  } };
  await page.evaluate(async citation => { window.unmountCitation = await window.mountCitation({ type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Before ' }, { type: 'referenceCitation', attrs: citation }, { type: 'text', text: ' After' }] }] }); }, citation);
  const before = await page.locator('.tiptap p').boundingBox();
  const content = await page.evaluate(() => window.citationEditor.getJSON());
  await page.locator('.citation-label').click();
  await page.getByRole('button', { name: '关闭文献引用详情', exact: true }).waitFor();
  const after = await page.locator('.tiptap p').boundingBox();
  assert.equal(after.height, before.height);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  const popup = await page.locator('.citation-details').boundingBox();
  assert.ok(popup.x >= 0 && popup.x + popup.width <= 390);
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => document.activeElement?.classList.contains('citation-label'));
  assert.deepEqual(await page.evaluate(() => window.citationEditor.getJSON()), content);
  await page.evaluate(() => window.unmountCitation());
});
