<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ListboxRoot, ListboxContent, ListboxItem } from 'reka-ui';
import { Search } from 'lucide-vue-next';
import { api } from '../lib/api';
import { kindLabels } from '../lib/resultTypes';
import type { Result, Run } from '../lib/types';
export interface ResultChoice { result: Result; revision: number | null; mode?: 'snapshot' | 'native-chart' }
const props = defineProps<{ projectId: string; busy?: boolean; error?: string; allowNativeChart?: boolean }>();
const nativeChart = ref(false);
const emit = defineEmits<{ insert: [choice: ResultChoice] }>();
const results = ref<Result[]>([]), runs = ref<Run[]>([]), loading = ref(true), error = ref(''), pinned = ref(false), revision = ref<number | string>(''), query = ref(''), page = ref(0), hasMore = ref(false);
const runNames = computed(() => new Map(runs.value.map(run => [run.id, run.name])));
let request = 0, projectRequest = 0, debounce: ReturnType<typeof setTimeout> | undefined;
async function load() {
  const session = ++request;
  loading.value = true;
  error.value = '';
  try {
    const params = new URLSearchParams({ project_id: props.projectId, search: query.value.trim(), limit: '51', offset: String(page.value * 50) });
    const data = await api<Result[]>(`/results?${params}`);
    if (session !== request) return;
    results.value = data.slice(0, 50);
    hasMore.value = data.length > 50;
  } catch (reason) { if (session === request) { results.value = []; error.value = reason instanceof Error ? reason.message : '结果读取失败'; } }
  finally { if (session === request) loading.value = false; }
}
async function loadRuns() {
  const session = ++projectRequest;
  try { const data = await api<Run[]>(`/runs?project_id=${props.projectId}`); if (session === projectRequest) runs.value = data; } catch { if (session === projectRequest) runs.value = []; }
}
function insert(result: Result) {
  if (props.busy || loading.value) return;
  const version = pinned.value ? revision.value === '' ? result.revision : Number(revision.value) : null;
  if (version !== null && (!Number.isInteger(version) || version < 1 || version > result.revision)) { error.value = `该结果可用版本为 1–${result.revision}。`; return; }
  emit('insert', { result, revision: version, mode: props.allowNativeChart && nativeChart.value ? 'native-chart' : 'snapshot' });
}
watch(() => props.projectId, () => { clearTimeout(debounce); page.value = 0; results.value = []; runs.value = []; void load(); void loadRuns(); }, { immediate: true });
watch(query, () => { request++; loading.value = true; clearTimeout(debounce); debounce = setTimeout(() => { page.value = 0; void load(); }, 250); });
watch([pinned, revision], () => error.value = '');
function changePage(delta: number) { page.value += delta; void load(); }
onBeforeUnmount(() => { request++; projectRequest++; clearTimeout(debounce); });
</script>
<template>
  <div class="result-picker">
    <div class="picker-search"><Search :size="16" /><input v-model="query" type="search" data-picker-search aria-label="搜索实验结果" placeholder="搜索实验结果" autofocus /></div>
    <div class="result-options"><label class="checkbox"><input v-model="pinned" type="checkbox" />固定版本</label><input v-if="pinned" v-model="revision" aria-label="引用版本" type="number" min="1" placeholder="当前版本" /><span v-else>随结果更新</span></div>
    <label v-if="allowNativeChart" class="result-options checkbox"><input v-model="nativeChart" type="checkbox" />可编辑图表（支持的数据保留为原生图表）</label>
    <p v-if="props.error || error" class="error" role="alert">{{ props.error || error }} <button v-if="error" type="button" @click="load">重新读取</button></p>
    <p v-if="loading" class="picker-status" role="status">正在读取…</p>
    <ListboxRoot v-else :disabled="busy" :model-value="null"><ListboxContent class="picker-items" aria-label="实验结果">
      <ListboxItem v-for="result in results" :key="result.id" :value="result.id" class="picker-item" @select="insert(result)"><strong>{{ result.title }}</strong><small>{{ kindLabels[result.kind || 'classification'] }} · {{ runNames.get(result.run_id) || `运行 ${result.run_id.slice(0, 8)}` }} · 当前 v{{ result.revision }}</small></ListboxItem>
      <p v-if="!results.length && !error" class="picker-status">{{ query ? '没有匹配的结果' : '项目暂无结果' }}</p>
    </ListboxContent></ListboxRoot>
    <div v-if="page || hasMore" class="picker-pages"><button type="button" :disabled="loading || busy || page === 0" @click="changePage(-1)">上一页</button><span>{{ page + 1 }} 页</span><button type="button" :disabled="loading || busy || !hasMore" @click="changePage(1)">下一页</button></div>
    <p v-if="busy" class="picker-status" role="status">正在插入…</p>
  </div>
</template>
<style scoped>
.picker-search { display: flex; align-items: center; gap: var(--space-2); border: 1px solid var(--border); border-radius: 4px; padding-inline: var(--space-2); }
.picker-search input { min-width: 0; width: 100%; border: 0; background: transparent; }
.picker-search:focus-within { border-color: var(--accent); }
.result-options { display: flex; flex-wrap: wrap; align-items: center; gap: var(--control-gap); margin-block: var(--space-3); color: var(--muted); font-size: 12px; }
.result-options input[type='number'] { width: 112px; min-width: 0; }
.result-options .checkbox { font-size: 12px; }
.picker-items { max-height: 300px; overflow: auto; }
.picker-item { display: flex; flex-direction: column; gap: var(--space-1); padding: var(--space-3); border-radius: 3px; cursor: pointer; overflow-wrap: anywhere; font-size: 13px; }
.picker-item strong { font-weight: 500; }
.picker-item small, .picker-status { color: var(--muted); line-height: 1.5; }
.picker-item[data-highlighted] { background: var(--canvas); outline: none; }
.picker-item[data-disabled] { opacity: 0.5; pointer-events: none; }
.picker-status { font-size: 13px; padding: var(--space-3) var(--space-2); }
.picker-pages { display: flex; align-items: center; justify-content: flex-end; gap: var(--control-gap); padding-top: var(--space-3); font-size: 12px; }
</style>
