<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui';
import { ArrowDownToLine, X } from 'lucide-vue-next';
import { api, post } from '../lib/api';
import type { Artifact, Document, Result } from '../lib/types';
import { conversionNotice, createImportedDocument, exportMarkdown, prepareExport, previewImport, standaloneHTML, type ImportPreview } from '../lib/documentTransfer';
import { exportDocx } from '../lib/documentTransferDocx';
import { snapshotResult } from '../lib/resultSnapshot';
import { loadArtifactSnapshot } from '../lib/artifactSnapshot';
import AppSelect from './ui/AppSelect.vue';

const props = defineProps<{ projectId: string; documentId: string; title: string; content: Record<string, any>; editable: boolean }>();
const emit = defineEmits<{ imported: [document: Document] }>();
const open = ref(false);
const busy = ref(false);
const error = ref('');
const status = ref('');
const preview = shallowRef<ImportPreview>();
const importTitle = ref('');
const format = ref<'md' | 'html' | 'docx' | 'pdf'>('docx');
let generation = 0;
watch(() => [props.projectId, props.documentId, props.editable], () => {
  generation++; open.value = false; preview.value = undefined; error.value = ''; status.value = ''; busy.value = false;
});
onBeforeUnmount(() => generation++);
function changeOpen(value: boolean) {
  if (busy.value) return;
  open.value = value;
  if (!value) { generation++; preview.value = undefined; error.value = ''; status.value = ''; }
}
async function selectFile(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = '';
  if (!file || busy.value || !props.editable) return;
  const request = ++generation;
  busy.value = true; error.value = ''; status.value = ''; preview.value = undefined;
  try {
    const converted = await previewImport(file);
    if (generation !== request) return;
    preview.value = converted;
    importTitle.value = file.name.replace(/\.(docx|md|markdown)$/i, '').slice(0, 300) || '导入材料';
  } catch (reason) { if (request === generation) error.value = reason instanceof Error ? reason.message : '读取文件失败'; }
  finally { if (request === generation) busy.value = false; }
}
async function importDocument() {
  if (!preview.value || busy.value || !props.editable || !importTitle.value.trim()) return;
  const request = generation, projectId = props.projectId;
  busy.value = true; error.value = ''; status.value = '正在上传图片并创建材料…';
  try {
    const created = await createImportedDocument(preview.value, projectId, importTitle.value, async file => {
      const form = new FormData(); form.append('project_id', projectId); form.append('file', file);
      return api<Artifact>('/artifacts', { method: 'POST', body: form });
    }, body => post<Document>('/documents', body), () => generation === request && props.editable);
    if (generation !== request || !created) return;
    open.value = false; preview.value = undefined; emit('imported', created);
  } catch (reason) { if (generation === request) error.value = reason instanceof Error ? reason.message : '导入失败'; }
  finally { if (request === generation) { busy.value = false; status.value = ''; } }
}
function download(blob: Blob, suffix: string, title: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a'); anchor.href = url;
  anchor.download = `${title.replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_').slice(0, 150) || '文档'}.${suffix}`;
  anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function exportDocument() {
  if (busy.value) return;
  const request = generation, selected = format.value;
  const title = props.title, content = JSON.parse(JSON.stringify(props.content));
  const printWindow = selected === 'pdf' ? window.open('', '_blank') : null;
  if (selected === 'pdf' && !printWindow) { error.value = '请允许弹出窗口后重试打印。'; return; }
  if (printWindow) { printWindow.opener = null; printWindow.document.title = '正在准备打印'; }
  busy.value = true; error.value = ''; status.value = '正在准备当前草稿与结果快照…';
  try {
    const exported = await prepareExport(title, content, location.origin, {
      result: (id, revision) => api<Result>(`/results/${encodeURIComponent(id)}${revision === null ? '' : `?revision=${revision}`}`),
      snapshot: snapshotResult, image: loadArtifactSnapshot,
    });
    if (request !== generation) { printWindow?.close(); return; }
    const blob = selected === 'docx' ? await exportDocx(exported) : new Blob([selected === 'md' ? exportMarkdown(exported) : standaloneHTML(exported)], { type: selected === 'md' ? 'text/markdown;charset=utf-8' : 'text/html;charset=utf-8' });
    if (request !== generation) { printWindow?.close(); return; }
    if (printWindow) {
      printWindow.document.open(); printWindow.document.write(standaloneHTML(exported)); printWindow.document.close();
      await Promise.all([...printWindow.document.images].map(image => image.decode()));
      await printWindow.document.fonts.ready;
      if (request !== generation) { printWindow.close(); return; }
      printWindow.focus(); printWindow.print();
      status.value = '在打印窗口中选择“另存为 PDF”。';
    } else { download(blob, selected, title); status.value = '已导出当前草稿。'; }
  } catch (reason) {
    printWindow?.close();
    if (request === generation) { error.value = reason instanceof Error ? reason.message : '导出失败'; status.value = ''; }
  } finally { if (request === generation) busy.value = false; }
}
</script>

<template>
  <button type="button" @click="changeOpen(true)"><ArrowDownToLine :size="14" /> 导入 / 导出</button>
  <DialogRoot :open="open" @update:open="changeOpen">
    <DialogPortal>
      <DialogOverlay class="transfer-overlay" />
      <DialogContent class="transfer-dialog" @escape-key-down="busy && $event.preventDefault()" @interact-outside="busy && $event.preventDefault()">
        <header><div><DialogTitle class="dialog-title">导入 / 导出</DialogTitle><DialogDescription>导出使用当前草稿，包含结果快照与来源。公式保留 LaTeX。</DialogDescription></div><DialogClose class="icon-button" :disabled="busy" aria-label="关闭导入导出"><X :size="18" /></DialogClose></header>
        <div class="transfer-body" :aria-busy="busy">
          <form class="transfer-export" @submit.prevent="exportDocument">
            <label>导出格式<AppSelect v-model="format" :disabled="busy" :options="[{ value: 'docx', label: 'Word（.docx）' }, { value: 'md', label: 'Markdown（.md）' }, { value: 'html', label: '独立 HTML' }, { value: 'pdf', label: '打印 / PDF' }]" /></label>
            <button class="primary" :disabled="busy" type="submit">{{ format === 'pdf' ? '打开打印' : '导出' }}</button>
          </form>
          <section v-if="editable" class="transfer-import">
            <h3>导入为新材料</h3>
            <label class="transfer-file">选择 Markdown / Word<input type="file" accept=".md,.markdown,.docx" :disabled="busy" @change="selectFile" /></label>
            <p class="transfer-note">{{ conversionNotice }}</p>
            <template v-if="preview">
              <label>材料标题<input v-model="importTitle" maxlength="300" :disabled="busy" /></label>
              <p v-for="note in preview.notes" :key="note" class="transfer-note">{{ note }}</p>
              <div class="transfer-preview" aria-label="导入预览" v-html="preview.html" />
              <button class="primary" type="button" :disabled="busy || !importTitle.trim()" @click="importDocument">创建新材料</button>
            </template>
          </section>
          <p v-if="status" class="transfer-note" role="status">{{ status }}</p><p v-if="error" class="error" role="alert">{{ error }}</p>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.transfer-overlay{position:fixed;inset:0;z-index:120;background:rgb(20 28 36 / 32%)}
.transfer-dialog{position:fixed;top:50%;left:50%;transform:translate(-50%,-50%);z-index:121;width:min(720px,calc(100vw - 32px));max-height:calc(100dvh - 40px);display:flex;flex-direction:column;background:var(--surface);border-radius:10px;box-shadow:0 16px 48px rgb(0 0 0 / 16%)}
.transfer-dialog header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;padding:var(--panel-padding);border-bottom:1px solid var(--border)}
.transfer-dialog header h2{margin:0}.transfer-dialog header p{font-size:13px;color:var(--muted);margin:6px 0 0}
.transfer-body{padding:var(--panel-padding);overflow:auto;min-height:0}.transfer-export{display:flex;align-items:flex-end;gap:12px}.transfer-export label{flex:1}.transfer-dialog label{display:flex;flex-direction:column;gap:8px}.transfer-dialog input,.transfer-dialog select{width:100%}.transfer-import{margin-top:24px;padding-top:16px;border-top:1px solid var(--border)}.transfer-import h3{margin:0 0 16px}.transfer-note{font-size:12px;color:var(--muted);line-height:1.6}.transfer-file input{font-size:13px}.transfer-preview{max-height:300px;overflow:auto;border:1px solid var(--border);padding:16px;margin:16px 0;overflow-wrap:anywhere}.transfer-preview :deep(img){max-width:100%;height:auto}.transfer-preview :deep(table){border-collapse:collapse;width:100%}.transfer-preview :deep(td),.transfer-preview :deep(th){border:1px solid var(--border);padding:6px}.transfer-preview :deep(pre){white-space:pre-wrap}
</style>
