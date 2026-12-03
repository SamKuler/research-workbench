import { entries, set, del, update } from 'idb-keyval';
import type { Document } from './types';

export interface DocumentDraft {
  accountId: string;
  projectId: string;
  documentId: string;
  sessionId: string;
  baseVersion: number;
  title: string;
  content: Document['content'];
  updatedAt: number;
  revision: number;
}
const prefix = 'workbench-document-draft:';
export function draftKey(draft: Pick<DocumentDraft, 'accountId' | 'projectId' | 'documentId' | 'sessionId'>) {
  return prefix + JSON.stringify([draft.accountId, draft.projectId, draft.documentId, draft.sessionId]);
}
export async function readDocumentDrafts(accountId: string, projectId: string, documentId: string) {
  return (await entries<string, DocumentDraft>())
    .filter(([key, draft]) => typeof key === 'string' && key.startsWith(prefix) && draft
      && draft.accountId === accountId && draft.projectId === projectId && draft.documentId === documentId)
    .map(([, draft]) => draft)
    .sort((a, b) => b.updatedAt - a.updatedAt);
}
export const writeDocumentDraft = (draft: DocumentDraft) => set(draftKey(draft), draft);
export const deleteDocumentDraft = (draft: DocumentDraft) => del(draftKey(draft));
/** A recovered snapshot can be retired only if its original tab has not advanced. */
export function retireRecoveredDraft(draft: DocumentDraft) {
  return update<DocumentDraft | undefined>(draftKey(draft), current =>
    current?.revision === draft.revision && current?.updatedAt === draft.updatedAt ? undefined : current);
}
