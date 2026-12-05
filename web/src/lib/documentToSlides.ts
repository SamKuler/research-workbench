import type { Document } from './types';
import { parseCitation, citationLabel, citationSource, type CitationSnapshot } from './citations.ts';

export interface DocumentNode {
  type: string;
  text?: string;
  attrs?: Record<string, any>;
  marks?: Array<{ type: string; attrs?: Record<string, any> }>;
  content?: DocumentNode[];
}
export interface DocumentSection {
  id: number;
  title: string;
  level: number;
  nodes: DocumentNode[];
  citations?: CitationSnapshot[];
}
export interface ImageSnapshot {
  src: string;
  width: number;
  height: number;
}
export interface ResultSnapshot extends ImageSnapshot {
  reference: {
    result_id: string;
    revision: number | null;
    rendered_revision: number;
    title: string;
    run_id: string;
  };
}
interface TextRun { text: string; href?: string; citation?: CitationSnapshot }
type Block = { type: 'text'; runs: TextRun[] } | { type: 'result'; id: string; revision: number | null } | { type: 'image'; src: string; label: string; alignment?: string; width?: number };

export function documentSections(content: Record<string, any>, title: string): DocumentSection[] {
  const sections: DocumentSection[] = [];
  for (const node of (content.content ?? []) as DocumentNode[]) {
    if (node.type === 'heading') {
      sections.push({ id: sections.length, title: plainText(node) || '未命名章节', level: node.attrs?.level ?? 1, nodes: [], citations: inlineRuns(node).flatMap(run => run.citation ? [run.citation] : []) });
    } else {
      if (!sections.length) sections.push({ id: 0, title, level: 0, nodes: [] });
      sections[sections.length - 1].nodes.push(node);
    }
  }
  return sections;
}

function plainText(node: DocumentNode): string {
  if (node.type === 'referenceCitation') { const citation = parseCitation(node.attrs); return citation ? citationLabel(citation) : ''; }
  if (node.type === 'hardBreak') return '\n';
  if (node.type === 'inlineMath' || node.type === 'blockMath') return String(node.attrs?.latex ?? '');
  return node.text ?? (node.content ?? []).map(plainText).join('');
}
function safeLink(value: unknown): string | undefined {
  if (typeof value !== 'string') return;
  return /^(https?:\/\/|mailto:|\/(?!\/)|#)/i.test(value.trim()) ? value.trim() : undefined;
}
function inlineRuns(node: DocumentNode): TextRun[] {
  if (node.type === 'referenceCitation') {
    const citation = parseCitation(node.attrs);
    return citation ? [{ text: citationLabel(citation), href: citationSource(citation), citation }] : [];
  }
  if (node.type === 'hardBreak') return [{ text: '\n' }];
  if (node.type === 'inlineMath' || node.type === 'blockMath') return [{ text: String(node.attrs?.latex ?? '') }];
  if (node.text !== undefined) {
    return [{ text: node.text, href: safeLink(node.marks?.find(mark => mark.type === 'link')?.attrs?.href) }];
  }
  return (node.content ?? []).flatMap(inlineRuns);
}
function blocks(node: DocumentNode): Block[] {
  if (node.type === 'experimentResult') {
    return [{ type: 'result', id: node.attrs?.resultId ?? '', revision: node.attrs?.revision ?? null }];
  }
  if (node.type === 'image') {
    const src = typeof node.attrs?.src === 'string' ? node.attrs.src : '';
    const label = node.attrs?.alt || node.attrs?.title || '文档图片';
    return [{ type: 'image', src, label, alignment: node.attrs?.alignment, width: Number(node.attrs?.width) || undefined }];
  }
  if (['paragraph', 'heading', 'codeBlock', 'blockMath'].includes(node.type)) return [{ type: 'text', runs: inlineRuns(node) }];
  if (node.type === 'horizontalRule') return [];
  return (node.content ?? []).flatMap(blocks);
}

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]!);
}

// Width is measured in full-width character units at the body font size.
function wrapRuns(runs: TextRun[], width = 32): TextRun[][] {
  const lines: TextRun[][] = [];
  let line: TextRun[] = [], used = 0;
  const flush = () => { lines.push(line); line = []; used = 0; };
  for (const run of runs) {
    for (const char of run.text) {
      if (char === '\r') continue;
      if (char === '\n') { flush(); continue; }
      const size = /[\x00-\x7f]/.test(char) ? (char === '\t' ? 2 : 0.65) : 1;
      if (used + size > width) flush();
      const last = line[line.length - 1];
      if (last && last.href === run.href && last.citation === run.citation) last.text += char;
      else line.push({ text: char, href: run.href, citation: run.citation });
      used += size;
    }
  }
  if (line.length || !lines.length) flush();
  return lines;
}
function htmlLines(lines: TextRun[][], size: number): string {
  return lines.map(line => `<p style="font-size:${size}px">${line.map(run => {
    const text = escapeHtml(run.text);
    return run.href ? `<a href="${escapeHtml(run.href)}" target="_blank" rel="noopener noreferrer">${text}</a>` : text;
  }).join('') || '<br>'}</p>`).join('');
}
function citationTextElement(lines: TextRun[][]) {
  const citations = [...new Map(lines.flat().filter(run => run.citation).map(run => [JSON.stringify(run.citation), run.citation!])).values()];
  return { ...textElement(htmlLines(lines, 26), 130, 370, 'content'), ...(citations.length ? { reference_citations: citations } : {}) };
}
function textElement(content: string, top: number, height: number, textType: 'title' | 'content' | 'footer') {
  return {
    id: crypto.randomUUID(), type: 'text' as const, left: 60, top, width: 880, height, rotate: 0,
    content, defaultFontName: '', defaultColor: '#333', lineHeight: 1.25, paragraphSpace: 0,
    textType, inset: [0, 0, 0, 0],
  };
}

export function artifactImagePath(src: string, origin: string): string | undefined {
  try {
    const url = new URL(src, origin);
    if (url.origin === new URL(origin).origin && !url.username && !url.password &&
      /^\/api\/artifacts\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/content$/i.test(url.pathname)) return url.pathname;
  } catch { /* Invalid image URLs remain a source-document reference. */ }
}

export function conversionNotes(sections: DocumentSection[], origin = ''): string[] {
  const types = new Set<string>();
  let linkedImages = false;
  const walk = (node: DocumentNode) => {
    types.add(node.type);
    if (node.type === 'image' && !artifactImagePath(node.attrs?.src ?? '', origin)) linkedImages = true;
    node.content?.forEach(walk);
  };
  sections.forEach(section => section.nodes.forEach(walk));
  const notes: string[] = [];
  if (linkedImages) notes.push('外部图片保留为来源链接，可在演示编辑器中补充图片。');
  if (types.has('inlineMath') || types.has('blockMath')) notes.push('公式保留为可编辑 LaTeX 文本。');
  if (types.has('table')) notes.push('表格内容按单元格顺序转为可编辑文字。');
  return notes;
}

export async function documentToSlides(
  document: Pick<Document, 'id' | 'project_id' | 'version' | 'title'>,
  sections: DocumentSection[],
  sourceUrl: string,
  getResult: (id: string, revision: number | null) => Promise<ResultSnapshot>,
  getImage?: (path: string) => Promise<ImageSnapshot>,
) {
  if (!sections.length) throw new Error('请至少选择一个章节。');
  const slides: Array<{ id: string; elements: Array<Record<string, unknown>> }> = [];
  const snapshots = new Map<string, Promise<ResultSnapshot>>();
  const images = new Map<string, Promise<ImageSnapshot>>();
  const sourceLabel = `${Array.from(document.title).slice(0, 44).join('')} · v${document.version}`;
  const source = textElement(htmlLines([[{ text: `来源：${sourceLabel}`, href: safeLink(sourceUrl) }]], 14), 525, 24, 'footer');
  for (const section of sections) {
    let page = 0;
    const fullTitle = Array.from(section.title);
    const title = fullTitle.length > 70 ? `${fullTitle.slice(0, 69).join('')}…` : section.title;
    const addSlide = (elements: Array<Record<string, unknown>>) => {
      page++;
      slides.push({ id: crypto.randomUUID(), elements: [
        { ...textElement(htmlLines(wrapRuns([{ text: title }], 35), 30), 32, 84, 'title'),
          ...(section.citations?.length ? { reference_citations: section.citations } : {}) },
        ...elements,
        { ...source, id: crypto.randomUUID(), content: htmlLines([[{ text: `来源：${sourceLabel} · ${page}`, href: safeLink(sourceUrl) }]], 14) },
      ] });
    };
    let lines: TextRun[][] = [];
    const flush = () => {
      while (lines.length) addSlide([citationTextElement(lines.splice(0, 11))]);
    };
    const addImage = (image: ImageSnapshot, extra: Record<string, unknown>, alignment = 'center', requestedWidth?: number) => {
      const availableWidth = requestedWidth && requestedWidth > 0 ? Math.min(880, requestedWidth) : 880;
      const scale = Math.min(availableWidth / image.width, 370 / image.height);
      const width = image.width * scale, height = image.height * scale;
      addSlide([{
        id: crypto.randomUUID(), type: 'image', src: image.src, fixedRatio: true, rotate: 0,
        width, height, left: alignment === 'left' ? 60 : alignment === 'right' ? 940 - width : (1000 - width) / 2, top: 130 + (370 - height) / 2, ...extra,
      }]);
    };
    const sectionBlocks: Block[] = section.nodes.flatMap(blocks);
    if (fullTitle.length > 70) sectionBlocks.unshift({ type: 'text', runs: [{ text: section.title }] });
    for (let block of sectionBlocks) {
      if (block.type === 'image') {
        const path = artifactImagePath(block.src, sourceUrl);
        if (path && getImage) {
          flush();
          if (!images.has(path)) images.set(path, getImage(path));
          addImage(await images.get(path)!, { name: block.label, link: { type: 'web', target: new URL(path, sourceUrl).href } }, block.alignment, block.width);
          continue;
        }
        const href = safeLink(block.src);
        block = { type: 'text', runs: [{ text: href ? `${block.label}：${href}` : `${block.label}（请在来源文档查看）`, href }] };
      }
      if (block.type === 'text') {
        lines.push(...wrapRuns(block.runs));
        while (lines.length >= 11) addSlide([citationTextElement(lines.splice(0, 11))]);
      } else {
        flush();
        if (!block.id) throw new Error('结果引用缺少标识，请先检查来源文档。');
        const key = `${block.id}:${block.revision ?? 'latest'}`;
        if (!snapshots.has(key)) snapshots.set(key, getResult(block.id, block.revision));
        const image = await snapshots.get(key)!;
        addImage(image, { result_reference: image.reference });
      }
    }
    flush();
    if (!page) addSlide([]);
  }
  return {
    slides, viewportSize: 1000, viewportRatio: 0.5625,
    source_document: { id: document.id, version: document.version, title: document.title },
  };
}
