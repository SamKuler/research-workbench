import test from 'node:test';
import assert from 'node:assert/strict';
import { citationSnapshot, documentCitations, bibliographyNodes, parseCitation } from './citations.ts';

const reference = () => ({ id: '12345678-1234-1234-1234-123456789abc', version: 1, title: 'Original', authors: 'Author', year: 2025, venue: 'Venue', doi: '', url: '', notes: 'Private working notes', reading_status: 'unread' });
const document = citations => ({ type: 'doc', content: [{ type: 'paragraph', content: citations.map(attrs => ({ type: 'referenceCitation', attrs })) }] });

test('citation creation captures independent bibliographic fields and an explicit version', () => {
  const source = reference();
  const citation = citationSnapshot(source);
  source.title = 'Revised'; source.version = 2;
  assert.equal(citation.snapshot.title, 'Original');
  assert.equal(citation.snapshot.version, 1);
  assert.equal(citation.referenceId, source.id);
  assert.equal('notes' in citation.snapshot, false);
});

test('bibliography deduplicates matching snapshots and preserves first-use ordering and distinct versions', () => {
  const first = citationSnapshot(reference());
  const second = citationSnapshot({ ...reference(), version: 2, title: 'Revised' });
  const content = document([first, first, second]);
  assert.deepEqual(documentCitations(content), [first, first, second]);
  const bibliography = bibliographyNodes(content);
  assert.equal(bibliography.length, 3);
  assert.equal(bibliography[1].content[0].text, 'Author. (2025). Original. Venue.');
  assert.equal(bibliography[2].content[0].text, 'Author. (2025). Revised. Venue.');
  assert.deepEqual(bibliographyNodes({ type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Original (Author, 2025)' }] }] }), []);
});

test('imported citations require identity and complete typed snapshot metadata', () => {
  const valid = citationSnapshot(reference());
  assert.deepEqual(parseCitation(valid), valid);
  for (const invalid of [{ ...valid, referenceId: 'invented' }, { ...valid, snapshot: { ...valid.snapshot, version: 0 } }, { ...valid, snapshot: { ...valid.snapshot, year: '2025' } }, { ...valid, snapshot: null }]) assert.equal(parseCitation(invalid), undefined);
});
