import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawnSync } from 'node:child_process';
import { createServer } from 'vite';

const require = createRequire(new URL('../../web/package.json', import.meta.url));
const { chromium } = require('playwright');
const editorRoot = fileURLToPath(new URL('../', import.meta.url));
process.chdir(editorRoot);
const server = await createServer({ root: editorRoot, server: { host: '127.0.0.1', port: 0, open: false } });
const temporary = await mkdtemp(join(tmpdir(), 'workbench-citation-pptx-'));
let browser;
const citation = {
  referenceId: '12345678-1234-1234-1234-123456789abc',
  snapshot: { version: 7, title: 'Synthetic research & evidence', authors: 'A. Example', year: 2026,
    venue: 'Test Symposium', doi: '10.1234/synthetic', url: 'https://example.test/paper?x=1&y=2' },
};
const earlier = { ...citation, snapshot: { ...citation.snapshot, version: 2, title: 'Earlier snapshot' } };
const text = (id, content, extra = {}) => ({ id, type: 'text', left: 60, top: 80, width: 850, height: 100,
  rotate: 0, content, defaultFontName: 'Arial', defaultColor: '#333333', ...extra });
const initial = { slides: [
  { id: 'cited-slide', remark: '<p>Synthetic presenter note</p>', elements: [text('existing', '<p>Earlier snapshot</p>', { reference_citations: [earlier] })] },
  { id: 'legacy-slide', elements: [text('legacy', '<p><a href="https://example.test/legacy">Legacy citation</a></p>')] },
] };
try {
  await server.listen();
  const origin = new URL(server.resolvedUrls.local[0]).origin;
  browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL, headless: true });
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 }, acceptDownloads: true });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route(origin + '/citation-harness', route => route.fulfill({ contentType: 'text/html', body: `
    <script>
      window.messages = []; window.deck = ${JSON.stringify(initial)}; window.canEdit = true;
      addEventListener('message', event => {
        if (event.origin !== location.origin || event.data?.channel !== 'research-workbench/slides') return;
        messages.push(event.data);
        if (event.data.type === 'ready') document.querySelector('iframe').contentWindow.postMessage({
          channel: event.data.channel, type: 'load', title: 'Synthetic citation verification', content: deck, canEdit,
        }, location.origin);
        if (['loaded', 'changed'].includes(event.data.type)) deck = event.data.content;
      });
    </script>
    <iframe style="width:100vw;height:100vh;border:0" src="/slide-editor/?mode=workbench"></iframe>
  ` }));
  const send = message => page.evaluate(message => document.querySelector('iframe').contentWindow.postMessage({ channel: 'research-workbench/slides', ...message }, location.origin), message);
  await page.goto(origin + '/citation-harness');
  await page.waitForFunction(() => messages.some(message => message.type === 'loaded'));
  await send({ type: 'insert-reference', citation });
  await page.waitForFunction(() => deck.slides[0].elements.length === 2);
  const saved = await page.evaluate(() => deck);
  assert.deepEqual(saved.slides[0].elements[0].reference_citations, [earlier]);
  assert.deepEqual(saved.slides[0].elements[1].reference_citations, [citation]);
  // Reload the serialized deck through the real bridge in a fresh read-only editor.
  await page.evaluate(() => {
    window.messages = []; window.canEdit = false;
    document.querySelector('iframe').src = '/slide-editor/?mode=workbench&reload=readonly';
  });
  await page.waitForFunction(() => messages.some(message => message.type === 'loaded'));
  assert.deepEqual(await page.evaluate(() => deck.slides), saved.slides);
  const downloadReady = page.waitForEvent('download');
  await send({ type: 'export' });
  const download = await downloadReady;
  assert.equal(await download.failure(), null);
  assert.ok(download.suggestedFilename().endsWith('.pptx'));
  const path = join(temporary, 'citation-export.pptx');
  await download.saveAs(path);
  const bytes = await readFile(path);
  const inspect = spawnSync('python3', ['-c', `
import json, sys
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as E
ns = {'a': 'http://schemas.openxmlformats.org/drawingml/2006/main'}
with ZipFile(BytesIO(sys.stdin.buffer.read())) as archive:
    notes = []
    for name in sorted(archive.namelist()):
        if name.startswith('ppt/notesSlides/notesSlide') and name.endswith('.xml'):
            root = E.fromstring(archive.read(name))
            notes.append({'part': name, 'text': [node.text or '' for node in root.findall('.//a:t', ns)]})
    slides = []
    for name in sorted(archive.namelist()):
        if name.startswith('ppt/slides/slide') and name.endswith('.xml'):
            slides.append([node.text or '' for node in E.fromstring(archive.read(name)).findall('.//a:t', ns)])
    print(json.dumps({'notes': notes, 'slides': slides}))
`], { input: bytes, maxBuffer: 1024 * 1024 });
  assert.equal(inspect.status, 0, inspect.stderr.toString());
  const exported = JSON.parse(inspect.stdout.toString());
  assert.equal(exported.slides.length, 2);
  const firstNotes = exported.notes.find(note => note.part === 'ppt/notesSlides/notesSlide1.xml');
  assert.ok(firstNotes, 'The actual PPTX must contain the first slide speaker-note part');
  const noteLines = firstNotes.text.flatMap(text => text.split('\n'));
  assert.ok(noteLines.includes('Synthetic presenter note'));
  const exportedCitations = noteLines.filter(text => text.startsWith('文献来源 ')).map(text => JSON.parse(text.slice('文献来源 '.length)));
  assert.deepEqual(exportedCitations, [earlier, citation]);
  const allCitations = exported.notes.flatMap(note => note.text.flatMap(text => text.split('\n')).filter(text => text.startsWith('文献来源 ')));
  assert.equal(allCitations.length, 2, 'Plain legacy text must not acquire an invented citation identity');
  assert.ok(exported.slides[0].includes(citation.snapshot.title));
  assert.ok(exported.slides[1].includes('Legacy citation'));
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ result: 'PASS', downloadedBytes: bytes.length,
    citationVersions: exportedCitations.map(item => item.snapshot.version), referenceId: citation.referenceId,
    notesParts: exported.notes.map(note => note.part), verified: ['insert bridge', 'serialized readonly reload', 'real PPTX download', 'notes XML identity and complete snapshots', 'presenter notes', 'legacy text'] }));
} finally {
  await browser?.close();
  await server.close();
  await rm(temporary, { recursive: true, force: true });
}
