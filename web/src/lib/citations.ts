import { referenceSource, referenceCitation, type Reference } from './references.ts';

export interface CitationSnapshot {
  referenceId: string;
  snapshot: { version: number; title: string; authors: string; year: number | null; venue: string; doi: string; url: string };
}
export function citationSnapshot(reference: Reference): CitationSnapshot {
  const { version, title, authors, year, venue, doi, url } = reference;
  return { referenceId: reference.id, snapshot: { version, title, authors, year, venue, doi, url } };
}
export function parseCitation(value: unknown): CitationSnapshot | undefined {
  if (!value || typeof value !== 'object') return;
  const { referenceId, snapshot } = value as CitationSnapshot;
  if (typeof referenceId !== 'string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(referenceId) ||
    !snapshot || !Number.isInteger(snapshot.version) || snapshot.version < 1 ||
    !['title', 'authors', 'venue', 'doi', 'url'].every(key => typeof snapshot[key as keyof typeof snapshot] === 'string') ||
    !(snapshot.year === null || Number.isInteger(snapshot.year))) return;
  return { referenceId, snapshot: { version: snapshot.version, title: snapshot.title, authors: snapshot.authors,
    year: snapshot.year, venue: snapshot.venue, doi: snapshot.doi, url: snapshot.url } };
}
export function citationLabel(citation: CitationSnapshot): string {
  const metadata = [citation.snapshot.authors, citation.snapshot.year, citation.snapshot.venue].filter(value => value !== null && value !== '').join('，');
  return citation.snapshot.title + (metadata ? `（${metadata}）` : '');
}
export const citationSource = (citation: CitationSnapshot) => referenceSource(citation.snapshot);
export const bibliographyText = (citation: CitationSnapshot) => referenceCitation({ ...citation.snapshot, notes: '', reading_status: 'unread' });
export function documentCitations(content: Record<string, any>): CitationSnapshot[] {
  const citations: CitationSnapshot[] = [];
  const visit = (node: Record<string, any>) => {
    if (node.type === 'referenceCitation') { const value = parseCitation(node.attrs); if (value) citations.push(value); }
    for (const child of node.content ?? []) visit(child);
  };
  visit(content);
  return citations;
}
export function bibliographyNodes(content: Record<string, any>) {
  const citations = [...new Map(documentCitations(content).map(citation => [JSON.stringify(citation), citation])).values()];
  return citations.length ? [
    { type: 'heading', attrs: { level: 2 }, content: [{ type: 'text', text: '参考文献' }] },
    ...citations.map(citation => ({ type: 'paragraph', content: [{ type: 'text', text: bibliographyText(citation) }] })),
  ] : [];
}
