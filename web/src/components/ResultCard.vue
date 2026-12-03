<script setup lang="ts">
import { ref, watch, onUnmounted, computed } from 'vue';
import { ExternalLink, RefreshCw, Pin } from 'lucide-vue-next';
import { api, ApiError, date, statusNames } from '../lib/api';
import { kindLabels } from '../lib/resultTypes';
import PageLoading from './PageLoading.vue';
import ResultContent from './ResultContent.vue';
import AppSelect from './ui/AppSelect.vue';
import type { Result } from '../lib/types';
const props = withDefaults(defineProps<{ resultId: string; projectId?: string; revision?: number | null; compact?: boolean; allowVersionSelection?: boolean }>(), { allowVersionSelection: true });
const emit = defineEmits<{ loaded: [result: Result | undefined] }>();
const result = ref<Result>(), error = ref(''), loading = ref(true), selected = ref('latest');
const versions = ref<Pick<Result, 'revision' | 'created_at' | 'status'>[]>([]), versionsLoading = ref(false), versionsError = ref(''), moreVersions = ref(false);
let request = 0, versionRequest = 0;
const activeRevision = computed(() => props.revision ?? (selected.value === 'latest' ? null : Number(selected.value)));
const versionOptions = computed(() => [{ value: 'latest', label: '最新版本 · 随结果更新' }, ...versions.value.map(version => ({ value: String(version.revision), label: `固定 v${version.revision} · ${date(version.created_at)}` }))]);
const status = computed(() => result.value?.source_config.run_status === 'failed' ? '运行失败 / 已有结果' : result.value?.source_config.run_status === 'cancelled' ? '运行取消 / 已有结果' : statusNames[result.value?.status || ''] || '阶段结果');
async function load() {
  const seq = ++request;
  if (!result.value) loading.value = true;
  try {
    const data = await api<Result>(`/results/${props.resultId}${activeRevision.value ? `?revision=${activeRevision.value}` : ''}`);
    if (seq !== request) return;
    if (props.projectId && data.project_id !== props.projectId) throw new Error('此结果不属于当前项目，请检查链接中的项目。');
    result.value = data;
    error.value = '';
    emit('loaded', data);
  } catch (reason) {
    if (seq !== request) return;
    error.value = reason instanceof Error ? reason.message : '结果读取失败';
    if (reason instanceof ApiError && [401, 403, 404].includes(reason.status)) { result.value = undefined; emit('loaded', undefined); }
  } finally { if (seq === request) loading.value = false; }
}
async function loadVersions(reset = false) {
  if (versionsLoading.value && !reset) return;
  const seq = ++versionRequest;
  versionsLoading.value = true;
  versionsError.value = '';
  try {
    const rows = await api<typeof versions.value>(`/results/${props.resultId}/versions?limit=100&offset=${reset ? 0 : versions.value.length}`);
    if (seq !== versionRequest) return;
    versions.value = reset ? rows : [...versions.value, ...rows];
    moreVersions.value = rows.length === 100;
  } catch (reason) {
    if (seq !== versionRequest) return;
    versionsError.value = reason instanceof Error ? reason.message : '版本读取失败';
    if (reason instanceof ApiError && [401, 403, 404].includes(reason.status)) { versions.value = []; result.value = undefined; error.value = versionsError.value; emit('loaded', undefined); }
  } finally { if (seq === versionRequest) versionsLoading.value = false; }
}
function historyOpened(event: Event) { if ((event.target as HTMLDetailsElement).open) void loadVersions(true); }
watch(() => [props.resultId, props.revision, props.projectId], () => {
  request++; versionRequest++;
  result.value = undefined; error.value = ''; selected.value = 'latest'; versions.value = []; versionsLoading.value = false;
  emit('loaded', undefined);
  void load();
}, { immediate: true });
watch(selected, () => { result.value = undefined; error.value = ''; emit('loaded', undefined); void load(); });
const timer = setInterval(() => { if (!activeRevision.value && !document.hidden) void load(); }, 5000);
onUnmounted(() => { request++; versionRequest++; clearInterval(timer); });
</script>
<template>
  <section class="result-card" :class="{ compact }" :aria-busy="loading">
    <p v-if="error && !result" class="error" role="alert">{{ error }} <button type="button" @click="load">重试</button></p>
    <PageLoading v-else-if="loading && !result" label="正在读取结果…" compact />
    <template v-if="result">
      <header><div><strong>{{ result.title }}</strong><small>{{ kindLabels[result.kind || 'classification'] }} · {{ status }} · {{ date(result.created_at) }}</small></div>
        <span class="reference-mode"><Pin v-if="activeRevision" :size="13" /><RefreshCw v-else :size="13" />{{ activeRevision ? `固定 v${activeRevision}` : `实时 v${result.revision}` }}</span>
      </header>
      <p v-if="error" class="error update-error" role="status">更新失败，保留 v{{ result.revision }}：{{ error }} <button type="button" @click="load">重试更新</button></p>
      <ResultContent :result="result" :compact="compact" />
      <details v-if="!revision && allowVersionSelection !== false" class="result-history" @toggle="historyOpened"><summary>版本历史</summary>
        <label>查看版本<AppSelect v-model="selected" :options="versionOptions" :disabled="versionsLoading" /></label>
        <p v-if="versionsError" class="error" role="alert">{{ versionsError }} <button type="button" @click="loadVersions(!versions.length)">重试</button></p>
        <span v-if="versionsLoading" class="muted" role="status">正在读取版本…</span>
        <button v-else-if="moreVersions" type="button" @click="loadVersions()">加载更早版本</button>
      </details>
      <footer><div class="result-downloads"><a :href="`/api/results/${result.id}/export?format=json&revision=${result.revision}`" download>JSON</a><a v-if="result.kind === 'table'" :href="`/api/results/${result.id}/export?format=csv&revision=${result.revision}`" download>CSV</a><a :href="`/api/results/${result.id}/chart.svg?revision=${result.revision}`" :download="`${result.title}.svg`">SVG 快照</a><a :href="`/projects/${result.project_id}/results/${result.id}?revision=${result.revision}`" target="_blank" rel="noopener">固定版本链接</a></div><RouterLink :to="`/projects/${result.project_id}/runs/${result.run_id}`">查看运行<ExternalLink :size="13" /></RouterLink></footer>
    </template>
  </section>
</template>
<style scoped>
.result-card > header { flex-wrap: wrap; }
.result-card > header > div { min-width: 0; overflow-wrap: anywhere; }
.result-card > footer { flex-wrap: wrap; align-items: center; }
.result-downloads { display: flex; gap: var(--control-gap); flex-wrap: wrap; }
.result-history { margin-block: var(--space-4); font-size: 12px; }
.result-history summary { cursor: pointer; color: var(--muted); padding-block: var(--space-2); }
.result-history label { gap: var(--space-2); margin-block: var(--space-2); }
.result-history button { margin-top: var(--space-2); }
.update-error { font-size: 12px; overflow-wrap: anywhere; }
</style>
