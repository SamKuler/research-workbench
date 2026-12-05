import DOMPurify from 'dompurify';
import MarkdownIt from 'markdown-it';
import TurndownService from 'turndown';
import * as mammoth from 'mammoth';
import { generateJSON, generateHTML } from '@tiptap/core';
import { createDocumentExtensions } from '../extensions/documentExtensions';
import type { Artifact, Document as WorkbenchDocument, Result } from './types';
import type { DocumentNode, ImageSnapshot, ResultSnapshot } from './documentToSlides';
import { artifactImagePath } from './documentToSlides';
import { documentCitations, bibliographyText } from './citations';

export interface ImportPreview { html: string; content: Record<string, any>; notes: string[] }
export const conversionNotice = '保留正文、标题、列表、表格和 PNG/JPEG 图片；页眉页脚、批注及复杂排版需导入后检查。Word 原生公式请先转为 LaTeX 文本。';
const escapeHTML = (value: unknown) => String(value ?? '').replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character]!);
const markdown = new MarkdownIt({ html: true, linkify: true, breaks: false });
const safeLink = (value: string) => /^(https?:\/\/|mailto:|\/(?!\/)|#)/i.test(value.trim()) ? value.trim() : '';
const limits = { document: 50 * 1024 * 1024, image: 20 * 1024 * 1024 };

export function imageData(source: string): { bytes: Uint8Array; mime: 'image/png' | 'image/jpeg' } {
  const match = /^data:(image\/(?:png|jpeg));base64,([a-z\d+/=\s]+)$/i.exec(source);
  if (!match || match[2]!.length > limits.image * 4 / 3 + 8) throw new Error('内嵌图片需为 20 MiB 以内的 PNG/JPEG。');
  const bytes = Uint8Array.from(atob(match[2]!.replace(/\s/g, '')), character => character.charCodeAt(0));
  const png = bytes[0] === 137 && bytes[1] === 80 && bytes[2] === 78 && bytes[3] === 71 && bytes[4] === 13 && bytes[5] === 10 && bytes[6] === 26 && bytes[7] === 10;
  const jpeg = bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255;
  const mime = match[1]!.toLowerCase() as 'image/png' | 'image/jpeg';
  if (mime === 'image/png' ? !png : !jpeg) throw new Error('图片内容与格式不符。');
  return { bytes, mime };
}

export function cleanImportHTML(input: string): { html: string; notes: string[] } {
  const html = DOMPurify.sanitize(input, {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ['script', 'style', 'iframe', 'object', 'embed', 'form', 'input', 'button', 'textarea', 'select', 'video', 'audio', 'source'],
    FORBID_ATTR: ['style', 'srcset', 'id'],
  });
  const root = new DOMParser().parseFromString(html, 'text/html').body;
  const notes = new Set<string>();
  if (DOMPurify.removed.length) notes.add('已清理脚本、活动内容及不支持的样式。');
  for (const anchor of root.querySelectorAll('a')) {
    const href = safeLink(anchor.getAttribute('href') || '');
    if (href) { anchor.setAttribute('href', href); anchor.setAttribute('rel', 'noopener noreferrer'); }
    else anchor.removeAttribute('href');
  }
  for (const image of root.querySelectorAll('img')) {
    const src = image.getAttribute('src') || '';
    if (/^data:/i.test(src)) {
      imageData(src);
      continue;
    }
    const href = safeLink(src);
    const link = document.createElement(href ? 'a' : 'span');
    link.textContent = image.alt || '图片';
    if (href) link.setAttribute('href', href);
    image.replaceWith(link);
    notes.add('外部与相对路径图片已转换为链接；可在编辑器中重新上传。');
  }
  // Imported files cannot introduce live project references or editor controls.
  for (const element of root.querySelectorAll('[data-experiment-result]')) {
    element.removeAttribute('data-experiment-result');
    element.removeAttribute('data-revision');
    notes.add('结果保留导出快照与来源；实时引用可在编辑器中重新插入。');
  }
  return { html: root.innerHTML, notes: [...notes] };
}

export async function previewImport(file: File): Promise<ImportPreview> {
  if (file.size > limits.document) throw new Error('文件需小于 50 MiB。');
  let html: string;
  const notes: string[] = [];
  if (/\.(md|markdown)$/i.test(file.name)) html = markdown.render(await file.text());
  else if (/\.docx$/i.test(file.name)) {
    const result = await mammoth.convertToHtml({ arrayBuffer: await file.arrayBuffer() }, {
      convertImage: mammoth.images.imgElement(async image => {
        if (!['image/png', 'image/jpeg'].includes(image.contentType)) throw new Error('DOCX 含不支持的图片，请先转换为 PNG/JPEG。');
        return { src: `data:${image.contentType};base64,${await image.read('base64')}` };
      }),
    });
    html = result.value;
    if (result.messages.length) notes.push('部分 Word 样式或对象已简化，请检查预览。');
  } else throw new Error('请选择 Markdown（.md）或 Word（.docx）文件。');
  const cleaned = cleanImportHTML(html);
  return { html: cleaned.html, content: generateJSON(cleaned.html, createDocumentExtensions({ editable: false }).map(extension => extension.name === 'image' ? extension.configure({ allowBase64: true }) : extension)), notes: [...notes, ...cleaned.notes] };
}

export async function createImportedDocument(
  preview: ImportPreview, projectId: string, title: string,
  upload: (file: File) => Promise<Artifact>,
  create: (body: { project_id: string; title: string; kind: 'doc'; content: Record<string, any> }) => Promise<WorkbenchDocument>,
  isCurrent: () => boolean = () => true,
): Promise<WorkbenchDocument | undefined> {
  const content = JSON.parse(JSON.stringify(preview.content));
  const uploads = new Map<string, string>();
  async function visit(node: DocumentNode): Promise<void> {
    if (!isCurrent()) return;
    if (node.type === 'image' && node.attrs?.src?.startsWith('data:')) {
      const src = node.attrs.src as string;
      let url = uploads.get(src);
      if (!url) {
        const { bytes, mime } = imageData(src);
        const artifact = await upload(new File([bytes as BlobPart], `image-${uploads.size + 1}.${mime === 'image/png' ? 'png' : 'jpg'}`, { type: mime }));
        url = artifact.url;
        uploads.set(src, url);
      }
      node.attrs.src = url;
    }
    for (const child of node.content ?? []) await visit(child);
  }
  await visit(content as DocumentNode);
  if (!isCurrent()) return;
  return create({ project_id: projectId, title: title.trim(), kind: 'doc', content });
}

export interface ExportDependencies {
  result: (id: string, revision: number | null) => Promise<Result>;
  snapshot: (result: Result, revision: number | null) => Promise<ResultSnapshot>;
  image: (path: string) => Promise<ImageSnapshot>;
}
export interface ExportDocument { title: string; html: string; raw: Record<string, any>; notes: string[] }
export async function prepareExport(title: string, content: Record<string, any>, origin: string, dependencies: ExportDependencies): Promise<ExportDocument> {
  const raw = JSON.parse(JSON.stringify(content));
  const root = new DOMParser().parseFromString(DOMPurify.sanitize(generateHTML(raw, createDocumentExtensions()), { USE_PROFILES: { html: true } }), 'text/html').body;
  const resolved = new Map<string, Promise<{ result: Result; snapshot: ResultSnapshot }>>();
  const references: Record<string, any>[] = [];
  for (const element of root.querySelectorAll<HTMLElement>('[data-experiment-result]')) {
    const id = element.dataset.experimentResult!;
    const revision = element.dataset.revision ? Number(element.dataset.revision) : null;
    const key = `${id}:${revision ?? 'live'}`;
    if (!resolved.has(key)) resolved.set(key, (async () => {
      const result = await dependencies.result(id, revision);
      if (result.id !== id || (revision !== null && result.revision !== revision)) throw new Error('结果版本与引用不符，请重试。');
      return { result, snapshot: await dependencies.snapshot(result, revision) };
    })());
    const { result, snapshot } = await resolved.get(key)!;
    imageData(snapshot.src);
    const reference = { result_id: id, revision, rendered_revision: result.revision, mode: revision === null ? 'live' : 'fixed', result };
    references.push(reference);
    const source = new URL(`/api/results/${encodeURIComponent(id)}?revision=${result.revision}`, origin).href;
    const mode = revision === null ? '跟随最新' : '固定版本';
    element.innerHTML = `<figure><img src="${escapeHTML(snapshot.src)}" alt="${escapeHTML(result.title)}" width="${snapshot.width}" height="${snapshot.height}"><figcaption>${escapeHTML(result.title)} · ${mode} · 导出快照 r${result.revision} · <a href="${escapeHTML(source)}">来源</a></figcaption></figure><pre>${escapeHTML(JSON.stringify(reference, null, 2))}</pre>`;
  }
  const notes = new Set<string>();
  const images = new Map<string, Promise<ImageSnapshot>>();
  for (const image of root.querySelectorAll<HTMLImageElement>('img')) {
    const src = image.getAttribute('src') || '';
    if (src.startsWith('data:')) { imageData(src); continue; }
    const path = artifactImagePath(src, origin);
    if (path) {
      if (!images.has(path)) images.set(path, dependencies.image(path));
      const snapshot = await images.get(path)!;
      imageData(snapshot.src);
      image.src = snapshot.src;
    } else {
      const href = safeLink(src);
      const link = document.createElement(href ? 'a' : 'span');
      link.textContent = image.alt || '图片';
      if (href) link.setAttribute('href', new URL(href, origin).href);
      image.replaceWith(link);
      notes.add('外部图片保留为链接。');
    }
  }
  for (const math of root.querySelectorAll<HTMLElement>('[data-type="inline-math"], [data-type="block-math"]')) {
    const latex = math.dataset.latex || math.getAttribute('latex') || math.textContent || '';
    math.textContent = math.dataset.type === 'block-math' ? `$$${latex}$$` : `$${latex}$`;
    notes.add('公式以 LaTeX 文本保留。');
  }
  for (const link of root.querySelectorAll('a')) {
    const href = safeLink(link.getAttribute('href') || '');
    if (href) { link.href = new URL(href, origin).href; link.rel = 'noopener noreferrer'; }
    else link.removeAttribute('href');
  }
  return { title, html: root.innerHTML, raw: { content: raw, references, citations: documentCitations(raw) }, notes: [...notes] };
}

export function standaloneHTML(value: ExportDocument): string {
  const citations = [...new Map(documentCitations(value.raw.content ?? {}).map(citation => [JSON.stringify(citation), citation])).values()];
  const sources = citations.length ? `<section class="citation-sources"><h2>文献来源</h2><ol>${citations.map(citation => `<li>${escapeHTML(bibliographyText(citation))}<br><small>文献 ${escapeHTML(citation.referenceId)} · 元数据快照 v${citation.snapshot.version}</small></li>`).join('')}</ol></section>` : '';
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>${escapeHTML(value.title)}</title><style>body{max-width:850px;margin:40px auto;padding:0 24px;font-family:'Times New Roman',SimSun,serif;line-height:1.65;overflow-wrap:anywhere}h1,h2,h3,h4,h5,h6{font-family:Arial,SimHei,sans-serif}img{max-width:100%;height:auto}table{border-collapse:collapse;width:100%}td,th{border:1px solid #aaa;padding:6px}pre{white-space:pre-wrap;font-size:12px}figure{margin:16px 0}figcaption{font-size:12px}details{margin-top:32px}@media print{body{margin:0;max-width:none}details{display:none}img,table{break-inside:avoid}a{color:inherit}}</style></head><body><h1>${escapeHTML(value.title)}</h1>${value.notes.length ? `<p>${escapeHTML(value.notes.join(' '))}</p>` : ''}${value.html}${sources}<details><summary>结构数据与结果来源</summary><pre>${escapeHTML(JSON.stringify(value.raw, null, 2))}</pre></details></body></html>`;
}
export function exportMarkdown(value: ExportDocument): string {
  const service = new TurndownService({ headingStyle: 'atx', codeBlockStyle: 'fenced' });
  service.keep(['table']);
  service.addRule('referenceCitation', { filter: node => node.nodeType === 1 && (node as HTMLElement).hasAttribute('data-reference-citation'), replacement: (_content, node) => (node as HTMLElement).outerHTML });
  service.addRule('math', { filter: node => node.nodeType === 1 && ['inline-math', 'block-math'].includes((node as HTMLElement).dataset.type || ''), replacement: (_content, node) => (node as HTMLElement).outerHTML });
  const data = JSON.stringify(value.raw, null, 2);
  const fence = '`'.repeat(Math.max(3, ...[...data.matchAll(/`+/g)].map(match => match[0].length + 1)));
  return `# ${service.escape(value.title.replace(/[\r\n]/g, ' '))}\n\n${value.notes.join(' ')}\n\n${service.turndown(value.html)}\n\n## 结构数据与结果来源\n\n${fence}json\n${data}\n${fence}\n`;
}
