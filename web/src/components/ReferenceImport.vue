<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { post } from '../lib/api';
import AppSelect from './ui/AppSelect.vue';
import type { Reference, ReferenceFields } from '../lib/references';

const props = defineProps<{ projectId: string }>();
const emit = defineEmits<{ imported: []; busy: [value: boolean] }>();
type Entry = { index: number; fields: ReferenceFields; duplicates: Reference[]; duplicate_indices: number[]; warnings: string[]; error: string | null };
type Decision = { index: number; action: 'create' | 'skip' | 'update'; reference_id?: string; version?: number };
type Result = { index: number; title: string; status: string; detail?: string };
const format = ref<'bibtex' | 'ris'>('bibtex');
const content = ref('');
const fileName = ref('');
const entries = ref<Entry[]>([]);
const choices = ref<Record<number, string>>({});
const warnings = ref<string[]>([]);
const results = ref<Result[]>([]);
const error = ref('');
const busy = ref(false);
const previewed = ref(false);
const count = computed(() => entries.value.filter(entry => choices.value[entry.index] !== 'skip').length);
watch(busy, value => emit('busy', value), { flush: 'sync' });
watch([content, format], () => { entries.value = []; previewed.value = false; results.value = []; error.value = ''; });
async function readFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0];
  if (!file) return;
  error.value = '';
  if (file.size > 5_000_000) { error.value = '每次文件大小上限为 5 MB。'; return; }
  try {
    const bytes = await file.arrayBuffer();
    content.value = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    fileName.value = file.name;
    format.value = /\.ris$/i.test(file.name) ? 'ris' : 'bibtex';
  } catch { error.value = '文件读取失败，请使用 UTF-8 编码的 BibTeX 或 RIS 文件。'; }
}
async function preview() {
  busy.value = true;
  error.value = '';
  results.value = [];
  try {
    const response = await post<{ entries: Entry[]; warnings: string[] }>('/references/import/preview', {
      project_id: props.projectId, format: format.value, content: content.value,
    });
    entries.value = response.entries;
    warnings.value = response.warnings;
    choices.value = Object.fromEntries(response.entries.map(entry => [entry.index,
      entry.error || entry.duplicates.length || entry.duplicate_indices.length ? 'skip' : 'create']));
    previewed.value = true;
  } catch (e: any) { error.value = e.message; }
  finally { busy.value = false; }
}
function options(entry: Entry) {
  const items = [{ value: 'skip', label: '跳过' }];
  if (entry.error) return items;
  if (!entry.duplicates.length) items.push({ value: 'create', label: '新增' });
  for (const match of entry.duplicates) items.push({ value: match.id, label: `更新：${match.title}（v${match.version}）` });
  return items;
}
async function commit() {
  busy.value = true;
  error.value = '';
  try {
    const decisions: Decision[] = entries.value.map(entry => {
      const choice = choices.value[entry.index];
      if (choice === 'skip' || choice === 'create') return { index: entry.index, action: choice };
      const existing = entry.duplicates.find(item => item.id === choice)!;
      return { index: entry.index, action: 'update', reference_id: existing.id, version: existing.version };
    });
    const response = await post<{ results: Result[] }>('/references/import', {
      project_id: props.projectId, format: format.value, content: content.value, decisions,
    });
    results.value = response.results;
    previewed.value = false;
    emit('imported');
  } catch (e: any) { error.value = e.message; }
  finally { busy.value = false; }
}
const resultLabels: Record<string, string> = { created: '已新增', updated: '已更新', skipped: '已跳过', conflict: '版本或重复项变化', error: '导入失败' };
</script>

<template>
  <section class="import-panel" aria-label="导入文献">
    <h2>导入文献</h2>
    <p class="muted">支持 UTF-8 编码的 BibTeX 和 RIS，每次最多 1000 条、5 MB。重复项按 DOI 匹配，默认跳过。</p>
    <fieldset :disabled="busy">
      <div class="import-controls">
        <label>文献文件<input type="file" accept=".bib,.bibtex,.ris,text/plain" @change="readFile" /></label>
        <label>文件格式<AppSelect v-model="format" :disabled="busy" :options="[{value:'bibtex', label:'BibTeX'}, {value:'ris', label:'RIS'}]" /></label>
      </div>
      <label>文件内容<span v-if="fileName" class="muted"> · {{ fileName }}</span><textarea v-model="content" rows="5" maxlength="5000000" placeholder="选择文件，或粘贴 BibTeX / RIS 内容" /></label>
      <button :disabled="busy || !content.trim()" @click="preview">{{ busy ? '处理中…' : '预览导入' }}</button>
    </fieldset>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <template v-if="previewed">
      <p v-for="warning in warnings" :key="warning" class="import-warning">{{ warning }}</p>
      <p class="muted">更新会替换标题、作者、年份、来源、链接和 DOI，并保留现有阅读笔记、阅读状态及引用身份。原始扩展字段随文献保存。文件内重复项可选择其中一条新增。</p>
      <ol class="preview-list">
        <li v-for="entry in entries" :key="entry.index">
          <strong>{{ entry.fields.title || '缺少标题' }}</strong>
          <p class="muted">{{ [entry.fields.authors, entry.fields.year, entry.fields.doi].filter(Boolean).join(' · ') }}</p>
          <p v-if="entry.error" class="error">{{ entry.error }}</p>
          <p v-for="warning in entry.warnings" :key="warning" class="import-warning">{{ warning }}</p>
          <p v-if="entry.duplicates.length" class="import-warning">已有 {{ entry.duplicates.length }} 条相同 DOI 文献</p>
          <p v-if="entry.duplicate_indices.length" class="import-warning">与文件中第 {{ entry.duplicate_indices.map(index => index + 1).join('、') }} 条 DOI 相同</p>
          <AppSelect v-model="choices[entry.index]" :aria-label="`第 ${entry.index + 1} 条导入操作`" :disabled="busy" :options="options(entry)" />
        </li>
      </ol>
      <button class="primary" :disabled="busy || !count" @click="commit">确认导入 {{ count }} 条</button>
    </template>
    <section v-if="results.length" aria-live="polite">
      <h3>导入结果</h3>
      <p>{{ results.filter(item => ['created', 'updated'].includes(item.status)).length }} 条已写入，{{ results.filter(item => item.status === 'skipped').length }} 条跳过，{{ results.filter(item => ['error', 'conflict'].includes(item.status)).length }} 条需要处理。</p>
      <ul class="result-list"><li v-for="result in results" :key="result.index">{{ result.title }}：{{ resultLabels[result.status] }}<span v-if="result.detail"> · {{ result.detail }}</span></li></ul>
      <p class="muted">需要处理的条目可重新预览，已写入的 DOI 会作为重复项显示。</p>
    </section>
  </section>
</template>

<style scoped>
.import-panel { border: 1px solid var(--border); padding: var(--space-5); margin-bottom: var(--space-4); max-height: 65dvh; overflow: auto; }
h2 { margin: 0 0 12px; font-size: 17px; } h3 { font-size: 14px; }
p { font-size: 13px; line-height: 1.7; overflow-wrap: anywhere; }
fieldset { border: 0; padding: 0; display: grid; gap: 12px; min-width: 0; }
.import-controls { display: flex; gap: 16px; flex-wrap: wrap; }
.import-controls > label:first-child { flex: 1; min-width: 200px; }
.import-controls > label:last-child { width: 130px; }
textarea { font-family: monospace; font-size: 12px; }
.preview-list { padding-left: 24px; } .preview-list li { padding: 12px 0; border-bottom: 1px solid var(--border); }
.preview-list strong { font-size: 14px; overflow-wrap: anywhere; } .preview-list p { margin: 5px 0; }
.import-warning { color: var(--muted); } .result-list { font-size: 13px; line-height: 1.8; }
button { justify-self: start; }
</style>
