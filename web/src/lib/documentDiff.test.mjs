import test from 'node:test';
import assert from 'node:assert/strict';
import { compareVersions, versionBodyText } from './documentDiff.ts';

const text = value => ({ type: 'text', text: value });
const paragraph = value => ({ type: 'paragraph', content: typeof value === 'string' ? [text(value)] : value });
const version = (content, extra = {}) => ({
  version: 1, title: '研究报告', kind: 'doc', document_id: 'doc',
  content: { type: 'doc', content }, actor_name: '研究员', created_at: '2026-12-05T00:00:00Z', restored_from: null, ...extra,
});

test('extracts heading, marked text, table boundaries, math and saved citation metadata', () => {
  const content = version([
    { type: 'heading', attrs: { level: 2 }, content: [text('方法')] },
    paragraph([text('中文🙂 '), { ...text('bold'), marks: [{ type: 'bold' }] }, { type: 'hardBreak' }, { type: 'inlineMath', attrs: { latex: 'x^2' } }]),
    { type: 'table', content: [{ type: 'tableRow', content: [
      { type: 'tableHeader', content: [paragraph('指标')] }, { type: 'tableCell', content: [paragraph('0.8'), paragraph('±0.1')] },
    ] }] },
    { type: 'blockMath', attrs: { latex: '\\sum_i x_i' } },
    paragraph([{ type: 'referenceCitation', attrs: { referenceId: 'ref-1', snapshot: { version: 3, title: '原始论文', authors: ['张三', '李四'], year: 2024, venue: '会议', doi: '10.1/example' } } }]),
    { type: 'experimentResult', attrs: { resultId: 'result-1', revision: 2 } },
  ]);
  assert.equal(versionBodyText(content), '## 方法\n中文🙂 bold\n$x^2$\n指标 | 0.8 / ±0.1\n$$\\sum_i x_i$$\n[文献：原始论文 · 张三、李四 · 2024 · 会议 · DOI 10.1/example · ID ref-1 · v3]\n[实验结果：result-1 · r2]');
});

test('reports additions/removals with stable line numbers and preserves unchanged final paragraph on append', async () => {
  const before = version([paragraph('保留'), paragraph('原段落')]);
  const after = version([paragraph('保留'), paragraph('新段落'), paragraph('新增')], { version: 2 });
  const result = await compareVersions(before, after);
  assert.equal(result.added, 2);
  assert.equal(result.removed, 1);
  assert.deepEqual(result.rows.filter(row => row.kind === 'removed'), [{ kind: 'removed', text: '原段落', beforeLine: 3, afterLine: undefined }]);
  assert.deepEqual(result.rows.filter(row => row.kind === 'added').map(row => [row.text, row.afterLine]), [['新段落', 3], ['新增', 4]]);
  const appended = await compareVersions(before, version([...before.content.content, paragraph('末尾新增')]));
  assert.equal(appended.removed, 0);
  assert.equal(appended.added, 1);
});

test('detects title, formula and citation identity/version edits even when surrounding text matches', async () => {
  const citation = (id, v) => ({ type: 'referenceCitation', attrs: { referenceId: id, snapshot: { version: v, title: '同名论文' } } });
  const result = await compareVersions(
    version([paragraph([citation('a', 1)]), { type: 'blockMath', attrs: { latex: 'x' } }]),
    version([paragraph([citation('b', 2)]), { type: 'blockMath', attrs: { latex: 'y' } }], { title: '新报告' }),
  );
  assert.equal(result.added, 3);
  assert.equal(result.removed, 3);
  assert.deepEqual(result.rows.filter(row => row.kind === 'added').map(row => row.text), ['标题：新报告', '[文献：同名论文 · ID b · v2]', '$$y$$']);
});

test('preserves both DOI and source URL when comparing a citation snapshot', async () => {
  const document = url => version([paragraph([{ type: 'referenceCitation', attrs: {
    referenceId: 'ref', snapshot: { version: 1, title: '论文', authors: '作者', doi: '10.1/example', url },
  } }])]);
  const result = await compareVersions(document('https://example.org/old'), document('https://example.org/new'));
  assert.equal(result.added, 1);
  assert.equal(result.removed, 1);
  assert.equal(result.rows.find(row => row.kind === 'added').text, '[文献：论文 · 作者 · DOI 10.1/example · https://example.org/new · ID ref · v1]');
});

test('distinguishes identical content, style-only changes, empty content and deletion', async () => {
  const before = version([paragraph('保留')]);
  const same = await compareVersions(before, { ...before, version: 2 });
  assert.equal(same.added + same.removed, 0);
  assert.equal(same.snapshotChanged, false);
  const styled = await compareVersions(before, version([paragraph([{ ...text('保留'), marks: [{ type: 'italic' }] }])]));
  assert.equal(styled.added + styled.removed, 0);
  assert.equal(styled.snapshotChanged, true);
  const empty = version([paragraph('')]);
  const deleted = await compareVersions(before, empty);
  assert.equal(deleted.afterEmpty, true);
  assert.equal(deleted.beforeEmpty, false);
  assert.equal(deleted.rows.find(row => row.kind === 'removed').text, '保留');
  const bothEmpty = await compareVersions(empty, empty);
  assert.equal(bothEmpty.beforeEmpty && bothEmpty.afterEmpty, true);
  assert.equal(bothEmpty.added + bothEmpty.removed, 0);
});

test('extracts slide page summaries, tables, formulas and pinned references independently of layout', () => {
  const deck = { kind: 'deck', content: { slides: [{ elements: [
    { type: 'text', content: '标题' },
    { type: 'latex', latex: 'E=mc^2' },
    { type: 'table', data: [[{ text: 'A' }, { text: 'B' }]] },
    { type: 'image', result_reference: { title: '实验图', result_id: 'r', revision: null, rendered_revision: 3 } },
    { type: 'text', content: '引用', reference_citations: [{ referenceId: 'ref', snapshot: { title: '论文', version: 2 } }] },
  ], remark: '演讲备注' }, { elements: [] }] } };
  assert.equal(versionBodyText(deck, value => value), '第 1 页\n标题\n公式：E=mc^2\nA | B\n[实验结果：实验图 · 实时引用 · 快照 r3]\n引用\n[文献：论文 · ID ref · v2]\n备注：演讲备注\n\n第 2 页');
});

test('long document comparison retains changes after thousands of unchanged paragraphs', async () => {
  const content = Array.from({ length: 6000 }, (_, index) => paragraph(`第 ${index} 段：研究记录`));
  const result = await compareVersions(version(content), version([...content.slice(0, 5999), paragraph('修订结论')]));
  assert.equal(result.coarse, false);
  assert.equal(result.rows.length, 6002);
  assert.equal(result.added, 1);
  assert.equal(result.removed, 1);
  assert.equal(result.rows.at(-1).text, '修订结论');
});
