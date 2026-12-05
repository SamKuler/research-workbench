import { createApp, h } from 'vue';
import { Editor, EditorContent } from '@tiptap/vue-3';
import { createRouter, createMemoryHistory } from 'vue-router';
import { createDocumentExtensions } from '../../src/extensions/documentExtensions';

export async function mountCitation(content: Record<string, any>) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/projects/:projectId', component: { render: () => null } }] });
  await router.push('/projects/project-one');
  const editor = new Editor({ extensions: createDocumentExtensions(), content });
  const host = document.createElement('div'); document.body.append(host);
  const app = createApp({ render: () => h(EditorContent, { editor }) }).use(router); app.mount(host);
  return { editor, unmount: () => { app.unmount(); editor.destroy(); host.remove(); } };
}
