<script setup lang="ts">
import { computed, defineComponent, h, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import { Editor, EditorContent, NodeViewWrapper, VueNodeViewRenderer, nodeViewProps } from '@tiptap/vue-3';
import { createDocumentExtensions } from '../extensions/documentExtensions';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui';
import { RotateCcw, X } from 'lucide-vue-next';
import { ExperimentResult } from '../extensions/ExperimentResult';
import ResultCard from './ResultCard.vue';
import { api, date } from '../lib/api';
import HistoryVersionDiff from './HistoryVersionDiff.vue';
import type { VersionDetail, VersionSummary } from '../lib/documentDiff';

const props = defineProps<{
  open: boolean;
  documentId: string;
  currentVersion: number;
  canEdit: boolean;
  busy: boolean;
  restoreError: string;
}>();
const emit = defineEmits<{
  'update:open': [open: boolean];
  restore: [version: number];
}>();
const versions = ref<VersionSummary[]>([]);
const mode = ref<'preview' | 'compare'>('preview');
const compared = ref(false);
const selected = ref<number>();
const detail = shallowRef<VersionDetail>();
const editor = shallowRef<Editor>();
const frame = ref<HTMLIFrameElement>();
const loading = ref(false);
const previewLoading = ref(false);
const error = ref('');
const previewError = ref('');
let listRequest = 0;
let previewRequest = 0;
let previewTimer: ReturnType<typeof setTimeout>;

const HistoricalResult = ExperimentResult.extend({
  addNodeView() {
    return VueNodeViewRenderer(defineComponent({
      props: nodeViewProps,
      setup(nodeProps) {
        return () => h(NodeViewWrapper, { class: 'document-result', contenteditable: false }, () =>
          nodeProps.node.attrs.revision == null
            ? h('p', { class: 'history-live-reference' }, '实时结果引用 · 此版本保留实时关联，结果随实验更新。')
            : h(ResultCard, { resultId: nodeProps.node.attrs.resultId, revision: nodeProps.node.attrs.revision, allowVersionSelection: false, embedded: true }),
        );
      },
    }));
  },
});
const deckHasLiveResults = computed(() => detail.value?.kind === 'deck' &&
  detail.value.content.slides?.some((slide: any) =>
    slide.elements?.some((element: any) => element.result_reference?.revision === null)));

function clearPreview() {
  previewRequest++;
  clearTimeout(previewTimer);
  editor.value?.destroy();
  editor.value = undefined;
  detail.value = undefined;
  previewError.value = '';
  previewLoading.value = false;
}
async function selectVersion(version: number) {
  if (version === selected.value && !previewError.value) return;
  compared.value = false;
  clearPreview();
  selected.value = version;
  const request = previewRequest;
  previewLoading.value = true;
  try {
    const data = await api<VersionDetail>(`/documents/${props.documentId}/versions/${version}`);
    if (request !== previewRequest) return;
    detail.value = data;
    if (data.kind === 'doc') {
      editor.value = new Editor({
        extensions: createDocumentExtensions({ editable: false, resultExtension: HistoricalResult }),
        content: data.content,
        editable: false,
      });
      previewLoading.value = false;
    } else {
      previewTimer = setTimeout(() => {
        previewLoading.value = false;
        previewError.value = '历史演示稿加载超时，请重试。';
      }, 15000);
    }
  } catch (reason) {
    if (request !== previewRequest) return;
    previewError.value = reason instanceof Error ? reason.message : '读取版本失败';
    previewLoading.value = false;
  }
}
async function load() {
  const request = ++listRequest;
  clearPreview();
  selected.value = undefined;
  mode.value = 'preview';
  versions.value = [];
  error.value = '';
  if (!props.open) return;
  loading.value = true;
  try {
    const data = await api<VersionSummary[]>(`/documents/${props.documentId}/versions`);
    if (request !== listRequest) return;
    versions.value = data;
    if (data[0]) void selectVersion(data[0].version);
  } catch (reason) {
    if (request === listRequest)
      error.value = reason instanceof Error ? reason.message : '读取历史失败';
  } finally {
    if (request === listRequest) loading.value = false;
  }
}
function onMessage(event: MessageEvent) {
  if (event.origin !== location.origin || event.source !== frame.value?.contentWindow ||
      event.data?.channel !== 'research-workbench/slides' || detail.value?.kind !== 'deck') return;
  if (event.data.type === 'ready') {
    frame.value?.contentWindow?.postMessage({
      channel: 'research-workbench/slides', type: 'load',
      title: detail.value.title, content: detail.value.content, canEdit: false,
    }, location.origin);
  } else if (event.data.type === 'loaded' || event.data.type === 'error') {
    clearTimeout(previewTimer);
    previewLoading.value = false;
    if (event.data.type === 'error') previewError.value = event.data.message;
  }
}
watch(() => [props.open, props.documentId, props.currentVersion], load, { immediate: true });
onMounted(() => window.addEventListener('message', onMessage));
onBeforeUnmount(() => {
  listRequest++;
  clearPreview();
  window.removeEventListener('message', onMessage);
});
</script>

<template>
  <DialogRoot :open="open" @update:open="emit('update:open', $event)">
    <DialogPortal>
      <DialogOverlay class="history-overlay" />
      <DialogContent class="history-dialog" @escape-key-down="busy && $event.preventDefault()" @interact-outside="busy && $event.preventDefault()">
        <header class="history-heading">
          <div>
            <DialogTitle class="dialog-title history-title">版本历史</DialogTitle>
            <DialogDescription class="history-description">查看、比较已保存版本；恢复后生成新版本。</DialogDescription>
          </div>
          <DialogClose class="icon-button" aria-label="关闭版本历史" :disabled="busy"><X :size="18" /></DialogClose>
        </header>
        <p v-if="error" class="error history-status" role="alert">{{ error }} <button @click="load">重试</button></p>
        <p v-else-if="loading" class="history-status" role="status">正在读取版本…</p>
        <p v-else-if="!versions.length" class="history-status">暂无已保存版本。</p>
        <div v-if="versions.length && !loading && !error" class="history-modes" role="group" aria-label="历史记录视图">
          <button type="button" :aria-pressed="mode === 'preview'" :disabled="busy" @click="mode = 'preview'">版本预览</button>
          <button type="button" :aria-pressed="mode === 'compare'" :disabled="busy" @click="mode = 'compare'; compared = true">版本比较</button>
        </div>
        <HistoryVersionDiff v-if="compared && versions.length && !loading && !error" v-show="mode === 'compare'"
          class="history-comparison" :document-id="documentId" :versions="versions" :initial-version="selected" />
        <div v-show="mode === 'preview'" v-if="versions.length && !loading && !error" class="history-layout">
          <nav class="history-list" aria-label="已保存版本">
            <button v-for="entry in versions" :key="entry.version" type="button"
              :class="['history-version', { selected: selected === entry.version }]"
              :aria-current="selected === entry.version ? 'true' : undefined" :disabled="busy"
              @click="selectVersion(entry.version)">
              <strong>v{{ entry.version }} <span v-if="entry.version === currentVersion">当前版本</span></strong>
              <span class="history-version-title">{{ entry.title }}</span>
              <small>{{ entry.actor_name || '历史记录' }} · {{ date(entry.created_at) }}</small>
              <small v-if="entry.restored_from != null">恢复自 v{{ entry.restored_from }}</small>
            </button>
          </nav>
          <section class="history-preview" aria-label="版本内容预览" :aria-busy="previewLoading">
            <header v-if="detail" class="history-preview-heading">
              <h3>{{ detail.title }}</h3>
              <span>v{{ detail.version }} · 只读预览</span>
            </header>
            <p v-if="previewLoading" class="history-status" role="status">正在加载预览…</p>
            <p v-if="previewError" class="error history-status" role="alert">{{ previewError }}
              <button v-if="selected != null" @click="selectVersion(selected)">重试</button>
            </p>
            <EditorContent v-if="editor" :editor="editor" class="history-document" />
            <template v-if="detail?.kind === 'deck'">
              <p v-if="deckHasLiveResults" class="history-reference-note">实时结果引用显示此版本保存的图表快照。</p>
              <iframe :key="`${documentId}-${detail.version}-${previewRequest}`" ref="frame"
                class="history-deck" title="历史演示稿只读预览" src="/slide-editor/?mode=workbench"
                sandbox="allow-scripts allow-same-origin" />
            </template>
          </section>
        </div>
        <footer class="history-footer">
          <p v-if="restoreError" class="error" role="alert">{{ restoreError }}</p>
          <span v-else>{{ canEdit ? '恢复操作保留已有版本记录。' : '你拥有此文件的查看权限。' }}</span>
          <button v-if="canEdit && mode === 'preview'" type="button" class="primary"
            :disabled="busy || !detail || previewLoading || Boolean(previewError) || detail.version === currentVersion"
            @click="detail && emit('restore', detail.version)">
            <RotateCcw :size="16" />{{ busy ? '正在处理…' : `恢复到 v${detail?.version ?? '…'}` }}
          </button>
        </footer>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.history-overlay { position: fixed; inset: 0; z-index: 120; background: rgb(20 28 36 / 32%); }
.history-dialog { position: fixed; inset: 4vh 4vw; z-index: 121; display: flex; flex-direction: column; min-height: 0; background: var(--surface, #fff); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }
.history-heading { display: flex; justify-content: space-between; align-items: flex-start; gap: var(--space-4); padding: var(--panel-padding); border-bottom: 1px solid var(--border); }
.history-title { margin: 0; }
.history-description { margin: 4px 0 0; color: var(--muted); font-size: 13px; }
.history-modes { display: flex; gap: var(--control-gap); padding: var(--space-3) var(--panel-padding); border-bottom: 1px solid var(--border); }
.history-modes button[aria-pressed="true"] { color: var(--accent); background: #edf4f7; border-color: var(--accent); }
.history-comparison { flex: 1; min-height: 0; }
.history-layout { display: grid; grid-template-columns: 238px minmax(0, 1fr); flex: 1; min-height: 0; }
.history-list { overflow-y: auto; overscroll-behavior: contain; border-right: 1px solid var(--border); padding: 8px; }
.history-version { width: 100%; text-align: left; display: flex; align-items: flex-start; flex-direction: column; gap: 5px; padding: 12px; margin-bottom: 4px; border: 0; background: transparent; border-radius: 5px; font-weight: 400; }
.history-version:hover { background: var(--canvas); border-color: transparent; }
.history-version.selected { background: #edf4f7; color: var(--accent); }
.history-version strong { display: flex; gap: var(--control-gap); align-items: center; }
.history-version strong span { font-size: 11px; font-weight: 400; }
.history-version-title { width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.history-version small { font-size: 12px; color: var(--muted); }
.history-preview { min-width: 0; min-height: 0; overflow: auto; overscroll-behavior: contain; display: flex; flex-direction: column; background: var(--canvas, #f7f8fa); }
.history-preview-heading { padding: var(--space-4) var(--panel-padding); }
.history-preview-heading h3 { margin: 0 0 5px; font-size: 17px; overflow-wrap: anywhere; }
.history-preview-heading span, .history-reference-note { color: var(--muted); font-size: 12px; }
.history-document { margin: 0 var(--panel-padding) var(--panel-padding); background: #fff; padding: var(--panel-padding); }
.history-document :deep(.tiptap) { outline: none; overflow-wrap: anywhere; }
.history-document :deep(img) { max-width: 100%; height: auto; }
.history-document :deep(table) { border-collapse: collapse; width: 100%; }
.history-document :deep(td), .history-document :deep(th) { border: 1px solid var(--border); padding: 8px; }
.history-document :deep(.history-live-reference) { padding: 16px; background: var(--canvas); color: var(--muted); }
.history-deck { flex: 1; width: 100%; min-height: 300px; border: 0; }
.history-reference-note { margin: 0; padding: 0 var(--panel-padding) var(--space-3); }
.history-footer { display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); padding: var(--space-4) var(--panel-padding); border-top: 1px solid var(--border); }
.history-footer p { margin: 0; }
.history-footer > span { color: var(--muted); font-size: 12px; }
.history-footer button { flex-shrink: 0; }
.history-status { padding: var(--space-4) var(--panel-padding); }
@media (max-width: 700px) {
  .history-dialog { inset: 0; border-radius: 0; }
  .history-layout { grid-template-columns: minmax(0, 1fr); grid-template-rows: 150px minmax(0, 1fr); }
  .history-list { border-right: 0; border-bottom: 1px solid var(--border); }

  .history-footer { flex-wrap: wrap; }

}
</style>
