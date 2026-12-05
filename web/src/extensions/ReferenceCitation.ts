import { Node } from '@tiptap/core';
import { VueNodeViewRenderer } from '@tiptap/vue-3';
import ReferenceCitationView from '../components/ReferenceCitationView.vue';
import { parseCitation, citationLabel, citationSource } from '../lib/citations';

export const ReferenceCitation = Node.create({
  name: 'referenceCitation', group: 'inline', inline: true, atom: true,
  addAttributes() { return { referenceId: { default: '' }, snapshot: { default: null } }; },
  parseHTML() { return [{ tag: 'span[data-reference-citation]', getAttrs: element => {
    try { return parseCitation(JSON.parse((element as HTMLElement).dataset.referenceCitation || '')) || false; }
    catch { return false; }
  } }]; },
  renderHTML({ node }) {
    const citation = parseCitation(node.attrs);
    if (!citation) return ['span', {}, '文献引用信息不完整'];
    const source = citationSource(citation);
    return ['span', { 'data-reference-citation': JSON.stringify(citation) },
      source ? ['a', { href: source, target: '_blank', rel: 'noopener noreferrer' }, citationLabel(citation)] : citationLabel(citation)];
  },
  renderText({ node }) { const citation = parseCitation(node.attrs); return citation ? citationLabel(citation) : '文献引用信息不完整'; },
  addNodeView() { return VueNodeViewRenderer(ReferenceCitationView); },
});
