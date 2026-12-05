<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogClose } from 'reka-ui';
import { X } from 'lucide-vue-next';
import { api, post } from '../lib/api';
import type { Document } from '../lib/types';
import { conversionNotes, documentSections, documentToSlides } from '../lib/documentToSlides';
import { loadResultSnapshot } from '../lib/resultSnapshot';
import { loadArtifactSnapshot } from '../lib/artifactSnapshot';

const props = defineProps<{ documentId: string; projectId: string; open: boolean }>();
const emit = defineEmits<{ 'update:open': [value: boolean]; created: [document: Document] }>();
const source = shallowRef<Document>();
const title = ref('');
const selected = ref<number[]>([]);
const loading = ref(false);
const creating = ref(false);
const error = ref('');
let generation = 0;
const sections = computed(() => source.value ? documentSections(source.value.content, source.value.title) : []);
const chosen = computed(() => sections.value.filter(section => selected.value.includes(section.id)));
const notes = computed(() => conversionNotes(chosen.value, location.origin));

async function load() {
  const request = ++generation;
  source.value = undefined;
  error.value = '';
  creating.value = false;
  if (!props.open) return;
  loading.value = true;
  try {
    const document = await api<Document>(`/documents/${encodeURIComponent(props.documentId)}`);
    if (request !== generation) return;
    if (document.project_id !== props.projectId || document.kind !== 'doc') throw new Error('请从当前项目选择研究文档。');
    source.value = document;
    title.value = `${document.title} · 演示`;
    selected.value = sections.value.map(section => section.id);
  } catch (reason) {
    if (request === generation) error.value = reason instanceof Error ? reason.message : '读取文档失败';
  } finally {
    if (request === generation) loading.value = false;
  }
}
function updateOpen(open: boolean) {
  if (!creating.value) emit('update:open', open);
}
async function create() {
  if (creating.value || loading.value || !source.value || !chosen.value.length || !title.value.trim()) return;
  const request = generation;
  const document = source.value;
  const deckTitle = title.value.trim();
  creating.value = true;
  error.value = '';
  try {
    const url = new URL(`/projects/${encodeURIComponent(document.project_id)}/materials/doc/${encodeURIComponent(document.id)}`, location.origin).href;
    const content = await documentToSlides(document, chosen.value, url, loadResultSnapshot, loadArtifactSnapshot);
    if (request !== generation) return;
    const created = await post<Document>('/documents', {
      project_id: document.project_id, kind: 'deck', title: deckTitle, content,
    });
    if (request !== generation) return;
    emit('created', created);
    emit('update:open', false);
  } catch (reason) {
    if (request === generation) error.value = reason instanceof Error ? reason.message : '生成演示草稿失败';
  } finally {
    if (request === generation) creating.value = false;
  }
}
watch(() => [props.open, props.documentId, props.projectId], load, { immediate: true });
onBeforeUnmount(() => generation++);
</script>

<template>
  <DialogRoot :open="open" @update:open="updateOpen">
    <DialogPortal>
      <DialogOverlay class="conversion-overlay" />
      <DialogContent :aria-describedby="undefined" class="conversion-dialog" @escape-key-down="creating && $event.preventDefault()" @interact-outside="creating && $event.preventDefault()">
        <header class="conversion-heading">
          <div>
            <DialogTitle class="conversion-title">从文档生成演示稿</DialogTitle>
          </div>
          <DialogClose class="icon-button" :disabled="creating" aria-label="关闭演示稿生成窗口"><X :size="18" /></DialogClose>
        </header>
        <form class="conversion-form" @submit.prevent="create">
          <div class="conversion-body" :aria-busy="loading || creating">
            <p v-if="loading" role="status">正在读取文档…</p>
            <template v-if="source">
              <p class="conversion-source">{{ source.title }} · 已保存版本 v{{ source.version }}</p>
              <label class="conversion-field">演示稿标题<input v-model="title" required maxlength="300" :disabled="creating" /></label>
              <fieldset :disabled="creating" class="conversion-sections">
                <legend>选择章节</legend>
                <div v-if="sections.length" class="conversion-selection">
                  <span>已选 {{ chosen.length }} / {{ sections.length }}</span>
                  <button type="button" @click="selected = sections.map(section => section.id)">全选</button>
                  <button type="button" @click="selected = []">清空</button>
                </div>
                <label v-for="section in sections" :key="section.id" class="conversion-section" :style="{ paddingLeft: `${12 + Math.max(0, section.level - 1) * 10}px` }">
                  <input v-model="selected" type="checkbox" :value="section.id" />
                  <span>{{ section.title }}</span>
                </label>
                <p v-if="!sections.length">文档暂无内容，添加章节后即可生成演示稿。</p>
              </fieldset>
              <p v-for="note in notes" :key="note" class="conversion-note">{{ note }}</p>
            </template>
            <p v-if="error" class="error" role="alert">{{ error }} <button v-if="!source" type="button" :disabled="loading" @click="load">重试</button></p>
          </div>
          <footer class="conversion-footer">
            <span v-if="creating" role="status">正在准备文字与结果图表…</span>
            <button class="primary" type="submit" :disabled="loading || creating || !chosen.length || !title.trim()">{{ creating ? '正在生成…' : '生成可编辑草稿' }}</button>
          </footer>
        </form>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.conversion-overlay { position: fixed; inset: 0; z-index: 120; background: rgb(20 28 36 / 32%); }
.conversion-dialog { position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%); z-index: 121; width: min(620px, calc(100vw - 32px)); max-height: calc(100dvh - 40px); display: flex; flex-direction: column; background: var(--surface); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }
.conversion-heading { display: flex; justify-content: space-between; align-items: flex-start; gap: var(--space-4); padding: var(--panel-padding); border-bottom: 1px solid var(--border); }
.conversion-title { margin: 0; font-size: 19px; }
.conversion-description { margin: 6px 0 0; font-size: 13px; color: var(--muted); }
.conversion-form { display: flex; flex-direction: column; min-height: 0; }
.conversion-body { padding: var(--panel-padding); overflow-y: auto; }
.conversion-source { margin: 0 0 16px; color: var(--muted); overflow-wrap: anywhere; }
.conversion-field { display: flex; flex-direction: column; gap: var(--space-2); font-weight: 500; }
.conversion-field input { width: 100%; }
.conversion-sections { margin: var(--space-6) 0 var(--space-4); padding: 0; border: 0; min-width: 0; }
.conversion-sections legend { font-weight: 500; margin-bottom: 8px; }
.conversion-selection { display: flex; gap: var(--control-gap); align-items: center; margin-bottom: 8px; font-size: 12px; }
.conversion-selection span { margin-right: auto; color: var(--muted); }
.conversion-section { display: flex; flex-direction: row; align-items: flex-start; gap: var(--control-gap); padding: var(--space-3); border-bottom: 1px solid var(--border); cursor: pointer; }
.conversion-section input { flex-shrink: 0; width: 16px; height: 16px; min-height: 0; padding: 0; margin: 2px 0 0; accent-color: var(--accent); }
.conversion-section span { overflow-wrap: anywhere; }
.conversion-note { font-size: 12px; color: var(--muted); margin: 8px 0 0; }
.conversion-footer { display: flex; align-items: center; justify-content: space-between; gap: var(--control-gap); padding: var(--space-4) var(--panel-padding); border-top: 1px solid var(--border); }
.conversion-footer span { font-size: 12px; color: var(--muted); }
.conversion-footer button { flex-shrink: 0; }
@media (max-width: 480px) { .conversion-footer { align-items: stretch; flex-direction: column; } }
</style>
