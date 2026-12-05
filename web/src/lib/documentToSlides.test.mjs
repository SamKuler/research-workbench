import test from 'node:test';
import assert from 'node:assert/strict';
import { artifactImagePath, documentSections, documentToSlides, conversionNotes } from './documentToSlides.ts';

const source = { id: 'doc-1', project_id: 'project-1', title: '研究记录', version: 7 };
const sourceUrl = 'https://workbench.example/projects/project-1/materials/doc/doc-1';
const paragraph = text => ({ type: 'paragraph', content: [{ type: 'text', text }] });
const heading = (text, level = 1) => ({ type: 'heading', attrs: { level }, content: [{ type: 'text', text }] });
const result = (id, revision = null) => ({ type: 'experimentResult', attrs: { resultId: id, revision } });
const section = nodes => ({ id: 0, title: '方法与结果', level: 1, nodes });
const noResult = async () => { throw new Error('Unexpected result lookup'); };
const bodyElements = deck => deck.slides.flatMap(slide => slide.elements.filter(element => element.textType === 'content'));
const textContent = html => html.replace(/<[^>]*>/g, '').replace(/&(amp|lt|gt|quot|#39);/g, (_, entity) => ({ amp: '&', lt: '<', gt: '>', quot: '"', '#39': "'" })[entity]);

test('splits preamble and nested headings into independently selectable ordered sections', async () => {
  const content = { content: [paragraph('摘要'), heading('方法'), paragraph('实验设置'), heading('子实验', 2), paragraph('控制组'), heading('讨论')] };
  const sections = documentSections(content, source.title);
  assert.deepEqual(sections.map(({ id, title, level }) => ({ id, title, level })), [
    { id: 0, title: '研究记录', level: 0 }, { id: 1, title: '方法', level: 1 },
    { id: 2, title: '子实验', level: 2 }, { id: 3, title: '讨论', level: 1 },
  ]);
  const deck = await documentToSlides(source, [sections[2], sections[3]], sourceUrl, noResult);
  assert.equal(deck.slides.length, 2);
  assert.deepEqual(bodyElements(deck).map(element => textContent(element.content)), ['控制组']);
  assert.equal(textContent(deck.slides[1].elements[0].content), '讨论');
  assert.deepEqual(deck.source_document, { id: source.id, version: 7, title: source.title });
  assert.equal(deck.viewportSize, 1000);
  assert.equal(deck.viewportRatio, 0.5625);
});

test('paginates long mixed Unicode text without loss within bounded slide geometry', async () => {
  const text = '研究结果🙂，Performance 99.5%. '.repeat(160);
  const deck = await documentToSlides(source, [section([paragraph(text)])], sourceUrl, noResult);
  assert.ok(deck.slides.length > 5);
  assert.equal(bodyElements(deck).map(element => textContent(element.content)).join(''), text);
  for (const slide of deck.slides) {
    for (const element of slide.elements) {
      assert.ok(element.left >= 0 && element.left + element.width <= 1000);
      assert.ok(element.top >= 0 && element.top + element.height <= 562.5);
      if (element.textType === 'content') assert.ok((element.content.match(/<p /g) ?? []).length <= 11);
    }
  }
  assert.equal(new Set(deck.slides.flatMap(slide => [slide.id, ...slide.elements.map(element => element.id)])).size, deck.slides.length * 4);
});

test('escapes document text and link attributes while preserving linked citation text', async () => {
  const text = '<script>alert("x")</script> & 引文'.repeat(30);
  const href = 'https://example.test/paper?title="x"&author=A';
  const node = { type: 'paragraph', content: [
    { type: 'text', text, marks: [{ type: 'link', attrs: { href } }] },
    { type: 'text', text: '（作者，2026）', marks: [{ type: 'link', attrs: { href: 'javascript:alert(1)' } }] },
  ] };
  const deck = await documentToSlides(source, [section([node])], sourceUrl, noResult);
  const bodies = bodyElements(deck);
  assert.equal(bodies.map(element => textContent(element.content)).join(''), text + '（作者，2026）');
  for (const element of bodies) {
    assert.equal(/<script|javascript:/.test(element.content), false);
    for (const [, encoded] of element.content.matchAll(/href="([^"]+)"/g)) assert.equal(textContent(encoded), href);
  }
});

test('keeps latest and fixed result semantics, caches repeated snapshots and retains text order', async () => {
  const requests = [];
  const getResult = async (id, revision) => {
    requests.push([id, revision]);
    return { src: 'data:image/png;base64,cG5n', width: 1200, height: 600,
      reference: { result_id: id, revision, rendered_revision: revision ?? 9, title: 'F1', run_id: 'run-1' } };
  };
  const deck = await documentToSlides(source, [section([paragraph('之前'), result('r1'), result('r1', 2), result('r1'), paragraph('之后')])], sourceUrl, getResult);
  assert.deepEqual(requests, [['r1', null], ['r1', 2]]);
  assert.deepEqual(bodyElements(deck).map(element => textContent(element.content)), ['之前', '之后']);
  const images = deck.slides.flatMap(slide => slide.elements.filter(element => element.type === 'image'));
  assert.deepEqual(images.map(image => [image.result_reference.revision, image.result_reference.rendered_revision]), [[null, 9], [2, 2], [null, 9]]);
  assert.ok(images.every(image => image.fixedRatio && image.src.startsWith('data:image/png;')));
  assert.equal(deck.slides[1].elements[1].type, 'image');
  assert.equal(images[0].width / images[0].height, 2);
});

test('returns no partial deck if a result snapshot fails', async () => {
  await assert.rejects(documentToSlides(source, [section([paragraph('正文'), result('missing')])], sourceUrl,
    async () => { throw new Error('Result unavailable'); }), /Result unavailable/);
  await assert.rejects(documentToSlides(source, [], sourceUrl, noResult), /选择/);
});

test('keeps image sources as text links without fetching and describes table conversion', async () => {
  const image = { type: 'image', attrs: { alt: '外部图', src: 'https://external.example/image.png' } };
  const table = { type: 'table', content: [{ type: 'tableRow', content: [
    { type: 'tableCell', content: [paragraph('数值')] }, { type: 'tableCell', content: [paragraph('42')] },
  ] }] };
  const sections = [section([image, table])];
  const deck = await documentToSlides(source, sections, sourceUrl, noResult);
  assert.equal(bodyElements(deck).map(element => textContent(element.content)).join(''), '外部图：https://external.example/image.png数值42');
  assert.equal(conversionNotes(sections).length, 2);
});

test('retains complete oversized headings in editable paginated content', async () => {
  const title = '长标题'.repeat(150);
  const deck = await documentToSlides(source, [{ ...section([]), title }], sourceUrl, noResult);
  assert.equal(bodyElements(deck).map(element => textContent(element.content)).join(''), title);
  assert.ok(deck.slides.length > 1);
});

test('embeds only authenticated local artifact images and preserves image ratio', async () => {
  const path = '/api/artifacts/12345678-1234-1234-1234-123456789012/content';
  const requests = [];
  const image = src => ({ type: 'image', attrs: { src, alt: '实验结构' } });
  const sections = [section([
    image(path), image(new URL(path, sourceUrl).href), image(`https://external.example${path}`), image('/other.png'),
  ])];
  const deck = await documentToSlides(source, sections, sourceUrl, noResult, async requested => {
    requests.push(requested);
    return { src: 'data:image/png;base64,cG5n', width: 200, height: 400 };
  });
  assert.deepEqual(requests, [path]);
  const images = deck.slides.flatMap(slide => slide.elements.filter(element => element.type === 'image'));
  assert.equal(images.length, 2);
  assert.ok(images.every(image => image.width / image.height === 0.5 && image.name === '实验结构'));
  assert.equal(images[0].link.target, new URL(path, sourceUrl).href);
  assert.equal(conversionNotes([section([image(path)])], sourceUrl).length, 0);
  assert.equal(conversionNotes(sections, sourceUrl).length, 1);
  for (const untrusted of [`https://external.example${path}`, '//external.example/image.png', '/api/projects', 'javascript:alert(1)', 'data:image/png;base64,xxx']) {
    assert.equal(artifactImagePath(untrusted, sourceUrl), undefined);
  }
});

test('aborts conversion when a local image cannot be read', async () => {
  const nodes = [{ type: 'image', attrs: { src: '/api/artifacts/12345678-1234-1234-1234-123456789012/content' } }];
  await assert.rejects(documentToSlides(source, [section(nodes)], sourceUrl, noResult,
    async () => { throw new Error('Image unavailable'); }), /Image unavailable/);
});


test('retains inline and block math and image alignment through document conversion', async () => {
  const content = [
    { type: 'paragraph', content: [{ type: 'text', text: 'Formula: ' }, { type: 'inlineMath', attrs: { latex: 'x^2' } }] },
    { type: 'blockMath', attrs: { latex: 'a+b=c' } },
    { type: 'image', attrs: { src: '/api/artifacts/12345678-1234-1234-1234-123456789abc/content', width: 240, alignment: 'right' } },
  ];
  const deck = await documentToSlides(source, [section(content)], sourceUrl, noResult,
    async () => ({ src: 'data:image/png;base64,cG5n', width: 600, height: 300 }));
  assert.equal(bodyElements(deck).map(el => textContent(el.content)).join(''), 'Formula: x^2a+b=c');
  const image = deck.slides.flatMap(slide => slide.elements).find(el => el.type === 'image');
  assert.equal(image.width, 240);
  assert.equal(image.height, 120);
  assert.equal(image.left + image.width, 940);
});


test('retains citation identity and the original metadata snapshot through pagination', async () => {
  const citation = { referenceId: '12345678-1234-1234-1234-123456789abc', snapshot: {
    version: 2, title: '研究来源'.repeat(120), authors: 'Author', year: 2025, venue: 'Venue', doi: '', url: 'https://example.test/paper',
  } };
  const nodes = [{ type: 'paragraph', content: [{ type: 'text', text: 'Before ' }, { type: 'referenceCitation', attrs: citation }, { type: 'text', text: ' After' }] }];
  const deck = await documentToSlides(source, [section(nodes)], sourceUrl, noResult);
  const elements = bodyElements(deck);
  assert.ok(elements.length > 1);
  const cited = elements.filter(element => element.reference_citations);
  assert.ok(cited.length > 1);
  assert.ok(cited.every(element => JSON.stringify(element.reference_citations) === JSON.stringify([citation])));
  assert.equal(elements.map(element => textContent(element.content)).join(''), `Before ${citation.snapshot.title}（Author，2025，Venue） After`);
  assert.deepEqual(nodes[0].content[1].attrs, citation);
});


test('heading citations retain their identity on converted slide titles', async () => {
  const citation = { referenceId: '12345678-1234-1234-1234-123456789abc', snapshot: {
    version: 1, title: 'Heading source', authors: '', year: null, venue: '', doi: '', url: '',
  } };
  const sections = documentSections({ content: [{ type: 'heading', attrs: { level: 2 }, content: [{ type: 'referenceCitation', attrs: citation }] }] }, 'Document');
  const deck = await documentToSlides(source, sections, sourceUrl, noResult);
  assert.deepEqual(deck.slides[0].elements[0].reference_citations, [citation]);
  assert.equal(textContent(deck.slides[0].elements[0].content), citation.snapshot.title);
});
