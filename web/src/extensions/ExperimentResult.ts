import { Node, mergeAttributes } from '@tiptap/core';
import { VueNodeViewRenderer } from '@tiptap/vue-3';
import ExperimentResultView from '../components/ExperimentResultView.vue';
export const ExperimentResult = Node.create({
  name: 'experimentResult',
  group: 'block',
  atom: true,
  draggable: true,
  addAttributes() {
    return { resultId: { default: '' }, revision: { default: null } };
  },
  parseHTML() {
    return [
      {
        tag: 'div[data-experiment-result]',
        getAttrs: (el) => ({
          resultId: (el as HTMLElement).dataset.experimentResult,
          revision: (el as HTMLElement).dataset.revision
            ? Number((el as HTMLElement).dataset.revision)
            : null,
        }),
      },
    ];
  },
  renderHTML({ HTMLAttributes }) {
    return [
      'div',
      mergeAttributes({
        'data-experiment-result': HTMLAttributes.resultId,
        'data-revision': HTMLAttributes.revision ?? '',
      }),
    ];
  },
  addNodeView() {
    return VueNodeViewRenderer(ExperimentResultView);
  },
});
