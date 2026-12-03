export type ReadingStatus = 'unread' | 'reading' | 'read';

export interface ReferenceFields {
  title: string;
  authors: string;
  year: number | null;
  venue: string;
  url: string;
  doi: string;
  notes: string;
  reading_status: ReadingStatus;
}

export interface Reference extends ReferenceFields {
  id: string;
  project_id: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export const readingStatusLabels: Record<ReadingStatus, string> = {
  unread: '待读',
  reading: '在读',
  read: '已读',
};

export function referenceSource(reference: Pick<ReferenceFields, 'url' | 'doi'>): string {
  if (reference.url.trim()) {
    try {
      const url = new URL(reference.url.trim());
      if (url.protocol === 'https:' || url.protocol === 'http:') return url.href;
    } catch {
      // Incomplete URLs remain editable until the form is submitted.
    }
  }
  const doi = reference.doi.trim().replace(/^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:\s*)/i, '');
  return doi ? `https://doi.org/${encodeURI(doi).replace(/[?#]/g, encodeURIComponent)}` : '';
}

export function referenceCitation(reference: ReferenceFields): string {
  const sentence = (value: string) => {
    const text = value.trim();
    return text ? (/[.!?。！？]$/.test(text) ? text : `${text}.`) : '';
  };
  const doi = reference.doi.trim().replace(/^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:\s*)/i, '');
  return [
    sentence(reference.authors),
    reference.year === null ? '' : `(${reference.year}).`,
    sentence(reference.title),
    sentence(reference.venue),
    doi ? `https://doi.org/${doi}` : reference.url.trim(),
  ].filter(Boolean).join(' ');
}
