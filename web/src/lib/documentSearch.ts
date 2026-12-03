import type { Node } from '@tiptap/pm/model';
import type { Transaction } from '@tiptap/pm/state';

export interface TextMatch { from: number; to: number }

export function findDocumentText(doc: Node, query: string, caseSensitive = false): TextMatch[] {
  if (!query) return [];
  const expression = new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), caseSensitive ? 'gu' : 'giu');
  const matches: TextMatch[] = [];
  doc.descendants((node, pos) => {
    if (!node.isTextblock) return;
    // Atom boundaries keep text positions aligned with ProseMirror's node sizes.
    const text = node.textBetween(0, node.content.size, '', '\ufffc');
    for (const match of text.matchAll(expression)) {
      const from = pos + 1 + match.index;
      matches.push({ from, to: from + match[0].length });
    }
    return false;
  });
  return matches;
}

export function replaceDocumentMatches(tr: Transaction, matches: readonly TextMatch[], replacement: string): Transaction {
  for (const match of [...matches].reverse()) tr.insertText(replacement, match.from, match.to);
  return tr;
}
