import { Extension, mergeAttributes, type AnyExtension } from '@tiptap/core';
import { Plugin, PluginKey } from '@tiptap/pm/state';
import StarterKit from '@tiptap/starter-kit';
import Image from '@tiptap/extension-image';
import { TableKit } from '@tiptap/extension-table';
import Placeholder from '@tiptap/extension-placeholder';
import TextAlign from '@tiptap/extension-text-align';
import Mathematics from '@tiptap/extension-mathematics';
import { ExperimentResult } from './ExperimentResult';
import { ReferenceCitation } from './ReferenceCitation';
import 'katex/dist/katex.min.css';
import './documentEditor.css';

export type MathKind = 'inlineMath' | 'blockMath';

const DocumentLinkNavigation = Extension.create({
  name: 'documentLinkNavigation',
  addProseMirrorPlugins() {
    return [new Plugin({
      key: new PluginKey('documentLinkNavigation'),
      props: {
        handleDOMEvents: {
          mousedown(view, event) {
            if (!view.editable || event.button !== 0 || !(event.metaKey || event.ctrlKey)) return false;
            const anchor = event.target instanceof Element ? event.target.closest('a[href]') : null;
            if (!(anchor instanceof HTMLAnchorElement) || !view.dom.contains(anchor)) return false;
            // Preserve the caret/range before the browser and ProseMirror select link text.
            event.preventDefault();
            return true;
          },
          click(view, event) {
            if (!view.editable || event.button !== 0) return false;
            const anchor = event.target instanceof Element ? event.target.closest('a[href]') : null;
            if (!(anchor instanceof HTMLAnchorElement) || !view.dom.contains(anchor)) return false;
            event.preventDefault();
            const href = anchor.getAttribute('href')?.trim();
            if (!href) return true;
            try {
              const url = new URL(href, view.dom.ownerDocument.baseURI);
              if (['http:', 'https:', 'mailto:', 'tel:'].includes(url.protocol)) {
                view.dom.ownerDocument.defaultView?.open(url.href, '_blank', 'noopener,noreferrer');
              }
            } catch { /* Keep malformed links inside the editor. */ }
            return true;
          },
        },
      },
    })];
  },
});


export const DocumentImage = Image.extend({
  addAttributes() {
    return {
      ...this.parent?.(),
      alignment: {
        default: 'left',
        parseHTML: element => element.getAttribute('data-alignment') || 'left',
        renderHTML: attrs => {
          const alignment = ['left', 'center', 'right'].includes(attrs.alignment) ? attrs.alignment : 'left';
          const margin = alignment === 'center' ? '0 auto' : alignment === 'right' ? '0 0 0 auto' : '0 auto 0 0';
          return { 'data-alignment': alignment, style: `display:block;margin:${margin};max-width:100%` };
        },
      },
    };
  },
  renderHTML({ HTMLAttributes }) {
    const src = String(HTMLAttributes.src || '');
    let safe = /^data:image\/(png|jpeg|gif|webp|avif);base64,/i.test(src);
    try { safe ||= ['http:', 'https:'].includes(new URL(src, 'https://workbench.example').protocol); } catch { /* Invalid image URL. */ }
    return safe
      ? ['img', mergeAttributes(this.options.HTMLAttributes, HTMLAttributes, { referrerpolicy: 'no-referrer' })]
      : ['span', {}, '图片地址不可用'];
  },
});

export function createDocumentExtensions(options: {
  editable?: boolean;
  placeholder?: string;
  resultExtension?: AnyExtension;
  onMathClick?: (kind: MathKind, pos: number) => void;
} = {}): AnyExtension[] {
  return [
    StarterKit.configure({ link: { openOnClick: false } }),
    DocumentLinkNavigation,
    DocumentImage.configure({
      HTMLAttributes: { referrerpolicy: 'no-referrer' },
      resize: options.editable === false ? false : { enabled: true, alwaysPreserveAspectRatio: true, minWidth: 32, minHeight: 32 },
    }),
    TableKit.configure({ table: { resizable: options.editable !== false, HTMLAttributes: { class: 'document-table' } } }),
    TextAlign.configure({ types: ['heading', 'paragraph'] }),
    Mathematics.configure({
      katexOptions: { throwOnError: false, trust: false },
      inlineOptions: { onClick: (_node, pos) => options.onMathClick?.('inlineMath', pos) },
      blockOptions: { onClick: (_node, pos) => options.onMathClick?.('blockMath', pos) },
    }),
    Placeholder.configure({ placeholder: options.placeholder ?? '开始输入…' }),
    options.resultExtension ?? ExperimentResult,
    ReferenceCitation,
  ];
}
