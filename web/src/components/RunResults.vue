<script setup lang="ts">
import { onBeforeUnmount, ref, watch, watchEffect } from 'vue';
import { api, ApiError } from '../lib/api';
import { kindLabels } from '../lib/resultTypes';
import type { Result } from '../lib/types';
import ResultCard from './ResultCard.vue';
import PageLoading from './PageLoading.vue';
const props = defineProps<{ runId: string; running: boolean; refreshKey?: number }>();
const emit = defineEmits<{ 'before-switch': [] }>();
const pageSize = 12;
const selected = ref('');
// Reuse the card while its revision and the last manual refresh are unchanged.
const opened = ref(new Map<string, { revision: number; refreshKey?: number; request: number }>());
const results = ref<Result[]>([]), page = ref(0), hasMore = ref(false), loading = ref(true), error = ref('');
const failedPage = ref<number>();
let request = 0;
watch([selected, results], ([id, rows], [, previousRows]) => {
  const row = rows.find(result => result.id === id);
  if (!row) return;
  const previous = opened.value.get(id);
  if (rows !== previousRows || previous?.revision !== row.revision || previous.refreshKey !== props.refreshKey) {
    opened.value.set(id, { revision: row.revision, refreshKey: props.refreshKey, request });
  }
});
function resetResults() {
  results.value = [];
  page.value = 0;
  hasMore.value = false;
  failedPage.value = undefined;
  selected.value = '';
  opened.value.clear();
}
async function load(target = page.value) {
  const seq = ++request;
  loading.value = true;
  try {
    const rows = await api<Result[]>(`/results?run_id=${props.runId}&limit=${pageSize + 1}&offset=${target * pageSize}`);
    if (seq !== request) return;
    if (target !== page.value) emit('before-switch');
    page.value = target;
    failedPage.value = undefined;
    results.value = rows.slice(0, pageSize);
    for (const id of opened.value.keys()) {
      if (!results.value.some(result => result.id === id)) opened.value.delete(id);
    }
    if (!results.value.some(result => result.id === selected.value)) {
      const first = results.value.find(result => result.kind !== 'classification' || result.counts.records !== 0);
      selected.value = (first ?? results.value[0])?.id || '';
    }
    hasMore.value = rows.length > pageSize; error.value = '';
  } catch (reason) {
    if (seq !== request) return;
    error.value = reason instanceof Error ? reason.message : '结果读取失败';
    if (reason instanceof ApiError && [401, 403, 404].includes(reason.status)) resetResults();
    else if (target !== page.value) failedPage.value = target;
  } finally { if (seq === request) loading.value = false; }
}
watch(() => props.runId, () => { resetResults(); error.value = ''; void load(); }, { immediate: true });
watch([() => props.running, () => props.refreshKey], () => void load(failedPage.value));
function selectResult(id: string) {
  if (selected.value === id) return;
  emit('before-switch');
  selected.value = id;
}
watchEffect(onCleanup => {
  if (!props.running) return;
  const timer = setInterval(() => { if (!loading.value && failedPage.value === undefined && !document.hidden) void load(); }, 5000);
  onCleanup(() => clearInterval(timer));
});
onBeforeUnmount(() => { request++; });
</script>
<template>
  <section class="run-results">
    <h2>运行结果 <span v-if="results.length && !page && !hasMore" class="list-meta">{{ results.length }}</span></h2>
    <p v-if="error && failedPage === undefined" class="error" role="alert">
      {{ error }} <button type="button" :disabled="loading" @click="load(failedPage)">重新读取</button>
    </p>
    <PageLoading v-if="loading && !results.length" label="正在读取运行结果…" compact />
    <div v-else-if="results.length" class="run-result-grid">
      <div class="run-result-list" role="group" aria-label="选择运行结果">
        <button v-for="result in results" :key="result.id" type="button"
          :aria-pressed="selected === result.id" @click="selectResult(result.id)">
          <strong class="list-title">{{ result.title }}</strong>
          <small>{{ kindLabels[result.kind || 'classification'] }} · v{{ result.revision }}</small>
        </button>
      </div>
      <template v-for="result in results" :key="result.id">
        <ResultCard v-if="opened.has(result.id)" v-show="selected === result.id"
          :result-id="result.id" :auto-refresh="false"
          :refresh-key="selected === result.id ? opened.get(result.id)?.request : undefined" />
      </template>
    </div>
    <p v-else-if="!error" class="muted">{{ running ? '结果上报后将自动显示。' : '此次运行暂无结果。' }}</p>
    <div v-if="page || hasMore" class="run-result-pages">
      <div v-if="failedPage !== undefined" class="error" role="alert">
        第 {{ failedPage + 1 }} 页读取失败。{{ error }}
        <button type="button" :disabled="loading" @click="load(failedPage)">重新读取</button>
      </div>
      <button type="button" :disabled="loading || !page" @click="load(page - 1)">上一页</button>
      <span>{{ page + 1 }} 页</span>
      <button type="button" :disabled="loading || !hasMore" @click="load(page + 1)">下一页</button>
    </div>
  </section>
</template>
<style scoped>
.run-results { margin-block: var(--space-5) var(--section-gap); min-width: 0; }
h2 { margin-bottom: var(--space-4); }
h2 span { font-weight: 400; margin-left: 4px; }
.run-result-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-5); }
.run-result-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(228px, 100%), 1fr)); gap: var(--space-2); }
.run-result-list button { white-space: normal; flex-direction: column; align-items: flex-start; justify-content: flex-start; text-align: left; gap: 3px; padding: 9px 12px; min-width: 0; }
.run-result-list strong { overflow-wrap: anywhere; }
.run-result-list small { color: var(--muted); font: var(--font-meta); }
.run-result-list button[aria-pressed="true"] { border-color: var(--accent); background: var(--accent-soft); }
.run-result-list button[aria-pressed="true"] strong { color: var(--accent); }
@container lab (max-width: 480px) {
  .run-result-list { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .run-result-list button { padding: 8px; justify-content: space-between; }
}
.run-result-pages { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: var(--control-gap); margin-top: var(--space-4); font-size: 12px; }
.run-result-pages .error { flex: 1 0 100%; min-width: 0; }
.muted { color: var(--muted); }
</style>
