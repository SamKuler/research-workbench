import type { Document } from './types';

export const materialPath = (
  projectId: string,
  id: string,
  kind: Document['kind'],
) => `/projects/${projectId}/materials/${kind}/${id}`;
export const materialKindLabel = (kind: Document['kind']) =>
  kind === 'deck' ? '演示稿' : '文档';
