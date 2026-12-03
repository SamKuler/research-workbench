import test from 'node:test';
import assert from 'node:assert/strict';
import { getSchema } from '@tiptap/core';
import StarterKit from '@tiptap/starter-kit';
import { TableKit } from '@tiptap/extension-table';
import { EditorState } from '@tiptap/pm/state';
import { findDocumentText, replaceDocumentMatches } from './documentSearch.ts';

const schema = getSchema([StarterKit, TableKit]);
const text = value => ({ type: 'text', text: value });
const paragraph = content => ({ type: 'paragraph', content });
const doc = content => schema.nodeFromJSON({ type: 'doc', content });

test('searches across text marks and preserves document positions for Unicode', () => {
  const document = doc([paragraph([text('🙂 Alpha '), { ...text('be'), marks: [{ type: 'bold' }] }, text('ta ALPHA')])]);
  const matches = findDocumentText(document, 'beta');
  assert.equal(matches.length, 1);
  assert.equal(document.textBetween(matches[0].from, matches[0].to), 'beta');
  assert.equal(findDocumentText(document, 'alpha').length, 2);
  assert.equal(findDocumentText(document, 'alpha', true).length, 0);
});

test('keeps paragraph, hard break and table cell boundaries distinct', () => {
  const document = doc([
    paragraph([text('a'), { type: 'hardBreak' }, text('b')]), paragraph([text('c')]),
    { type: 'table', content: [{ type: 'tableRow', content: [
      { type: 'tableCell', content: [paragraph([text('target')])] },
      { type: 'tableCell', content: [paragraph([text('target')])] },
    ] }] },
  ]);
  assert.deepEqual(findDocumentText(document, 'ab'), []);
  assert.deepEqual(findDocumentText(document, 'bc'), []);
  const matches = findDocumentText(document, 'target');
  assert.equal(matches.length, 2);
  for (const match of matches) assert.equal(document.textBetween(match.from, match.to), 'target');
});

test('replaces all literal matches in one transaction while retaining unaffected marks', () => {
  const document = doc([paragraph([{ ...text('keep '), marks: [{ type: 'bold' }] }, text('a.b a.b')])]);
  const state = EditorState.create({ doc: document });
  const matches = findDocumentText(document, 'a.b');
  const next = state.apply(replaceDocumentMatches(state.tr, matches, '$1'));
  assert.equal(next.doc.textContent, 'keep $1 $1');
  assert.equal(next.doc.firstChild.firstChild.marks[0].type.name, 'bold');
  assert.deepEqual(findDocumentText(document, ''), []);
  const deleted = state.apply(replaceDocumentMatches(state.tr, matches, ''));
  assert.equal(deleted.doc.textContent, 'keep  ');
});
