import { AlignmentType, Document, ExternalHyperlink, HeadingLevel, ImageRun, LevelFormat, Packer, Paragraph, ShadingType, Table, TableCell, TableRow, TextRun, WidthType, type ParagraphChild } from 'docx';
import { imageData, type ExportDocument } from './documentTransfer';

type Block = Paragraph | Table;
export async function exportDocx(value: ExportDocument): Promise<Blob> {
  const root = document.createElement('div');
  root.innerHTML = value.html;
  let listIndex = 0;
  const numbering: { reference: string; levels: any[] }[] = [];
  async function inline(node: Node, marks: Record<string, any> = {}): Promise<ParagraphChild[]> {
    if (node.nodeType === Node.TEXT_NODE) return [new TextRun({ text: node.textContent || '', ...marks })];
    if (!(node instanceof HTMLElement)) return [];
    const tag = node.tagName;
    if (tag === 'BR') return [new TextRun({ break: 1 })];
    if (tag === 'IMG') {
      const image = node as HTMLImageElement;
      const { bytes, mime } = imageData(image.getAttribute('src') || '');
      const decoded = new Image();
      decoded.src = image.getAttribute('src')!;
      await decoded.decode();
      const naturalWidth = decoded.naturalWidth || 600, naturalHeight = decoded.naturalHeight || 400;
      const width = Math.min(600, Number(image.getAttribute('width')) || naturalWidth);
      const height = width * naturalHeight / naturalWidth;
      return [new ImageRun({ type: mime === 'image/png' ? 'png' : 'jpg', data: bytes, transformation: { width, height }, altText: { title: image.alt || '', description: image.alt || '', name: 'image' } })];
    }
    const next = { ...marks };
    if (tag === 'STRONG' || tag === 'B') next.bold = true;
    if (tag === 'EM' || tag === 'I') next.italics = true;
    if (tag === 'U') next.underline = {};
    if (tag === 'S' || tag === 'DEL') next.strike = true;
    if (tag === 'CODE') next.font = 'Courier New';
    const children = (await Promise.all([...node.childNodes].map(child => inline(child, next)))).flat();
    const href = node.getAttribute('href');
    if (tag === 'A' && href && /^(https?:|mailto:)/i.test(href)) return [new ExternalHyperlink({ link: href, children: children as TextRun[] })];
    return children;
  }
  async function blocks(parent: Element, level = 0): Promise<Block[]> {
    const output: Block[] = [];
    for (const node of parent.childNodes) {
      if (node.nodeType === Node.TEXT_NODE) { if (node.textContent?.trim()) output.push(new Paragraph({ children: await inline(node) })); continue; }
      if (!(node instanceof HTMLElement)) continue;
      const tag = node.tagName;
      if (tag === 'TABLE') {
        const rows = [...node.querySelectorAll(':scope > tbody > tr, :scope > thead > tr, :scope > tr')];
        const columns = Math.max(1, ...rows.map(row => [...row.children].reduce((sum, cell) => sum + Number(cell.getAttribute('colspan') || 1), 0)));
        const width = Math.floor(9000 / columns);
        const tableRows: TableRow[] = [];
        for (const row of rows) {
          const cells: TableCell[] = [];
          for (const cell of row.children) {
            const columnSpan = Number(cell.getAttribute('colspan') || 1);
            const children = await blocks(cell, level);
            cells.push(new TableCell({ children: children.length ? children : [new Paragraph('')], columnSpan, rowSpan: Number(cell.getAttribute('rowspan') || 1), width: { size: width * columnSpan, type: WidthType.DXA }, ...(cell.tagName === 'TH' ? { shading: { type: ShadingType.CLEAR, fill: 'EEEEEE' } } : {}) }));
          }
          tableRows.push(new TableRow({ children: cells }));
        }
        output.push(new Table({ rows: tableRows, columnWidths: Array(columns).fill(width), width: { size: width * columns, type: WidthType.DXA } }));
      } else if (tag === 'UL' || tag === 'OL') {
        const reference = `list-${listIndex++}`;
        const indentLevel = Math.min(level, 8);
        numbering.push({ reference, levels: [{ level: indentLevel, format: tag === 'OL' ? LevelFormat.DECIMAL : LevelFormat.BULLET, text: tag === 'OL' ? `%${indentLevel + 1}.` : '•', start: Number(node.getAttribute('start') || 1), alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: (indentLevel + 1) * 480, hanging: 240 } } } }] });
        for (const item of node.children) {
          const paragraphs = await blocks(item, level + 1);
          if (paragraphs.length) {
            const first = item.firstElementChild;
            const firstChildren = first && first.tagName === 'P' ? await inline(first) : await inline(item.cloneNode(false));
            if (firstChildren.length) paragraphs[0] = new Paragraph({ children: firstChildren, numbering: { reference, level: indentLevel } });
            else if (item.firstChild?.nodeType === Node.TEXT_NODE) paragraphs[0] = new Paragraph({ children: await inline(item.firstChild), numbering: { reference, level: indentLevel } });
            output.push(...paragraphs);
          }
        }
      } else if (['P', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'PRE', 'BLOCKQUOTE', 'FIGCAPTION'].includes(tag)) {
        const heading = /^H[1-6]$/.test(tag) ? (Object.values(HeadingLevel)[Number(tag[1]) - 1] as typeof HeadingLevel.HEADING_1) : undefined;
        const alignment = ({ center: AlignmentType.CENTER, right: AlignmentType.RIGHT, justify: AlignmentType.JUSTIFIED } as Record<string, typeof AlignmentType[keyof typeof AlignmentType]>)[node.style.textAlign];
        if (tag === 'PRE') for (const line of (node.textContent || '').split('\n')) output.push(new Paragraph({ children: [new TextRun({ text: line, font: 'Courier New', size: 18 })] }));
        else output.push(new Paragraph({ children: await inline(node), heading, alignment }));
      } else if (tag === 'IMG') output.push(new Paragraph({ children: await inline(node) }));
      else if (tag === 'HR') output.push(new Paragraph({ border: { bottom: { color: '999999', size: 6, style: 'single' } } }));
      else output.push(...await blocks(node, level));
    }
    return output;
  }
  const content = await blocks(root);
  const heading = { run: { font: { ascii: 'Arial', eastAsia: 'SimHei' }, bold: true, size: 28 }, paragraph: { spacing: { before: 240, after: 120 }, keepNext: true } };
  const metadata = JSON.stringify(value.raw, null, 2).split('\n').map(line => new Paragraph({ children: [new TextRun({ text: line, font: 'Courier New', size: 16 })] }));
  return Packer.toBlob(new Document({
    styles: { default: { document: { run: { font: { ascii: 'Times New Roman', eastAsia: 'SimSun' }, size: 24 } }, heading1: heading, heading2: heading, heading3: heading, heading4: heading, heading5: heading, heading6: heading } },
    numbering: { config: numbering },
    sections: [{ children: [new Paragraph({ text: value.title, heading: HeadingLevel.HEADING_1 }), ...value.notes.map(text => new Paragraph(text)), ...content, new Paragraph({ text: '结构数据与结果来源', heading: HeadingLevel.HEADING_2 }), ...metadata] }],
  }));
}
