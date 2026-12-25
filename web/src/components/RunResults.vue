<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import { api, ApiError } from '../lib/api';
import { kindLabels } from '../lib/resultTypes';
import type { Result } from '../lib/types';
import ResultCard from './ResultCard.vue';
import PageLoading from './PageLoading.vue';
const props = defineProps<{ runId: string; running: boolean; refreshKey?: number }>();
const selected = ref('');
const results = ref<Result[]>([]), page = ref(0), hasMore = ref(false), loading = ref(true), error = ref('');
let request = 0;
async function load() {
  const seq = ++request;
  if (!results.value.length) loading.value = true;
  try {
    const rows = await api<Result[]>(`/results?run_id=${props.runId}&limit=13&offset=${page.value * 12}`);
    if (seq !== request) return;
    results.value = rows.slice(0, 12);
    if (!results.value.some(result => result.id === selected.value)) {
      const first = results.value.find(result => result.kind !== 'classification' || result.counts.records !== 0);
      selected.value = (first ?? results.value[0])?.id || '';
    }
    hasMore.value = rows.length > 12; error.value = '';
  } catch (reason) {
    if (seq !== request) return;
    error.value = reason instanceof Error ? reason.message : '结果读取失败';
    if (reason instanceof ApiError && [401, 403, 404].includes(reason.status)) results.value = [];
  } finally { if (seq === request) loading.value = false; }
}
watch(() => props.runId, () => { results.value = []; selected.value = ''; page.value = 0; error.value = ''; void load(); }, { immediate: true });
watch(() => [props.running, props.refreshKey], () => void load());
function changePage(delta: number) { page.value += delta; results.value = []; void load(); }
const timer = setInterval(() => { if (props.running && !document.hidden) void load(); }, 5000);
onBeforeUnmount(() => { request++; clearInterval(timer); });
</script>
<template>
  <section class="run-results">
    <h2>运行结果</h2>
    <p v-if="error" class="error" role="alert">{{ error }} <button type="button" @click="load">重新读取</button></p>
    <PageLoading v-if="loading" label="正在读取运行结果…" compact />
    <div v-else-if="results.length" class="run-result-grid">
      <div class="run-result-list" aria-label="选择运行结果"><button v-for="result in results" :key="result.id" type="button" :aria-pressed="selected === result.id" @click="selected = result.id"><strong class="list-title">{{ result.title }}</strong><small>{{ kindLabels[result.kind || 'classification'] }} · v{{ result.revision }}</small></button></div>
      <ResultCard v-if="selected" :key="selected" :result-id="selected" :auto-refresh="running" :refresh-key="refreshKey" />
    </div>
    <p v-else-if="!error" class="muted">{{ running ? '结果上报后将自动显示。' : '此次运行暂无结果。' }}</p>
    <div v-if="page || hasMore" class="run-result-pages"><button type="button" :disabled="loading || !page" @click="changePage(-1)">上一页</button><span>{{ page + 1 }} 页</span><button type="button" :disabled="loading || !hasMore" @click="changePage(1)">下一页</button></div>
  </section>
</template>
<style scoped>
.run-results { margin-block: var(--section-gap); min-width: 0; }
h2 { margin-bottom: var(--space-4); }
.run-result-grid { display: grid; gap: var(--space-4); }
.run-result-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: var(--space-2); }
.run-result-list button { display: flex; white-space: normal; justify-content: space-between; align-items: baseline; text-align: left; gap: var(--space-3); padding: var(--space-3); min-width: 0; }
.run-result-list strong { min-width: 0; }
.run-result-list small { color: var(--muted); white-space: nowrap; }
.run-result-list button[aria-pressed="true"] { border-color: var(--accent); background: var(--accent-soft); color: var(--accent); }
.run-result-pages { display: flex; align-items: center; justify-content: flex-end; gap: var(--control-gap); margin-top: var(--space-4); font-size: 12px; }
.muted { color: var(--muted); }
</style>
