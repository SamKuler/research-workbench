import { diffLines } from 'diff';
import type { DocumentNode } from './documentToSlides';

export interface VersionSummary {
  version: number;
  title: string;
  created_at: string;
  actor_name: string | null;
  restored_from: number | null;
}
export interface VersionDetail extends VersionSummary {
  document_id: string;
  kind: 'doc' | 'deck';
  content: Record<string, any>;
}
export interface DiffRow {
  kind: 'added' | 'removed' | 'unchanged';
  text: string;
  beforeLine?: number;
  afterLine?: number;
}
export interface VersionDiff {
  rows: DiffRow[];
  added: number;
  removed: number;
  coarse: boolean;
  beforeEmpty: boolean;
  afterEmpty: boolean;
  snapshotChanged: boolean;
}

function citationText(attrs: Record<string, any>): string {
  const snapshot = attrs.snapshot ?? {};
  const authors = Array.isArray(snapshot.authors) ? snapshot.authors.join('、') : snapshot.authors;
  return `[文献：${[snapshot.title || attrs.referenceId, authors, snapshot.year, snapshot.venue,
    snapshot.doi ? `DOI ${snapshot.doi}` : '', snapshot.url, attrs.referenceId ? `ID ${attrs.referenceId}` : '',
    snapshot.version ? `v${snapshot.version}` : ''].filter(Boolean).join(' · ')}]`;
}

function nodeText(node: DocumentNode): string {
  const attrs = node.attrs ?? {};
  const children = () => (node.content ?? []).map(nodeText).join('');
  switch (node.type) {
    case 'text': return node.text ?? '';
    case 'hardBreak': return '\n';
    case 'heading': return `${'#'.repeat(attrs.level ?? 1)} ${children()}\n`;
    case 'paragraph': return `${children()}\n`;
    case 'inlineMath': return `$${attrs.latex ?? ''}$`;
    case 'blockMath': return `$$${attrs.latex ?? ''}$$\n`;
    case 'tableRow': return `${(node.content ?? []).map(cell => nodeText(cell).trim().replace(/\n/g, ' / ')).join(' | ')}\n`;
    case 'codeBlock': return `\`\`\`\n${children()}\n\`\`\`\n`;
    case 'listItem': return `• ${children().trim()}\n`;
    case 'horizontalRule': return '───\n';
    case 'image': return `[图片：${attrs.alt || attrs.title || '图片'} · ${attrs.src ?? ''}]\n`;
    case 'experimentResult': return `[实验结果：${attrs.resultId ?? ''} · ${attrs.revision == null ? '实时引用' : `r${attrs.revision}`}]\n`;
    case 'referenceCitation': return citationText(attrs);
    default: return children();
  }
}

function htmlText(html: string): string {
  const body = new DOMParser().parseFromString(html, 'text/html').body;
  body.querySelectorAll('script, style').forEach(node => node.remove());
  body.querySelectorAll('br').forEach(node => node.replaceWith('\n'));
  body.querySelectorAll('p, div, li').forEach(node => node.append('\n'));
  return (body.textContent ?? '').trim();
}

export function versionBodyText(version: Pick<VersionDetail, 'kind' | 'content'>, readHtml = htmlText): string {
  if (version.kind === 'doc') return nodeText(version.content as DocumentNode).trimEnd();
  return (version.content.slides ?? []).map((slide: any, index: number) => {
    const lines: string[] = [`第 ${index + 1} 页`];
    for (const element of slide.elements ?? []) {
      if (element.type === 'text') lines.push(readHtml(element.content ?? ''));
      for (const citation of element.reference_citations ?? []) lines.push(citationText(citation));
      if (element.type === 'latex') lines.push(`公式：${element.latex ?? ''}`);
      if (element.type === 'table') {
        for (const row of element.data ?? []) lines.push(row.map((cell: any) => readHtml(cell.text ?? '')).join(' | '));
      }
      if (element.result_reference) {
        const result = element.result_reference;
        lines.push(`[实验结果：${result.title || result.result_id} · ${result.revision == null ? '实时引用' : `r${result.revision}`} · 快照 r${result.rendered_revision}]`);
      }
    }
    if (slide.remark) lines.push(`备注：${readHtml(slide.remark)}`);
    return lines.filter(Boolean).join('\n');
  }).join('\n\n');
}

/** The callback form yields between edit-distance steps for large revisions. */
export async function compareVersions(before: VersionDetail, after: VersionDetail): Promise<VersionDiff> {
  const beforeBody = versionBodyText(before), afterBody = versionBodyText(after);
  const oldText = `标题：${before.title}\n${beforeBody}\n`, newText = `标题：${after.title}\n${afterBody}\n`;
  return new Promise(resolve => {
    diffLines(oldText, newText, { timeout: 1500, callback(changes) {
      const coarse = changes === undefined;
      const chunks = changes ?? [
        { value: oldText, added: false, removed: true },
        { value: newText, added: true, removed: false },
      ];
      let beforeLine = 0, afterLine = 0;
      const rows: DiffRow[] = [];
      for (const chunk of chunks) {
        const lines = chunk.value.split('\n');
        if (lines.at(-1) === '') lines.pop();
        for (const text of lines) rows.push({
          kind: chunk.added ? 'added' : chunk.removed ? 'removed' : 'unchanged', text,
          beforeLine: chunk.added ? undefined : ++beforeLine,
          afterLine: chunk.removed ? undefined : ++afterLine,
        });
      }
      resolve({ rows, coarse, added: rows.filter(row => row.kind === 'added').length,
        removed: rows.filter(row => row.kind === 'removed').length,
        beforeEmpty: !beforeBody, afterEmpty: !afterBody,
        snapshotChanged: JSON.stringify(before.content) !== JSON.stringify(after.content),
      });
    } });
  });
}
