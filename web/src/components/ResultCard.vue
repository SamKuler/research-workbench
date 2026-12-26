<script setup lang="ts">
import { ref, watch, watchEffect, onUnmounted, computed } from 'vue';
import { ExternalLink, RefreshCw, Pin } from 'lucide-vue-next';
import { api, ApiError, date, statusNames } from '../lib/api';
import { kindLabels } from '../lib/resultTypes';
import PageLoading from './PageLoading.vue';
import ResultContent from './ResultContent.vue';
import AppSelect from './ui/AppSelect.vue';
import type { Result } from '../lib/types';
const props = withDefaults(defineProps<{
  resultId: string; projectId?: string; revision?: number | null; initialResult?: Result;
  embedded?: boolean; hideTitle?: boolean; allowVersionSelection?: boolean;
  selectRevision?: (revision?: number) => void; autoRefresh?: boolean; refreshKey?: number;
}>(), { embedded: false, allowVersionSelection: true, autoRefresh: true });
const emit = defineEmits<{ loaded: [result: Result | undefined] }>();
const result = ref(props.initialResult), error = ref(''), loading = ref(!props.initialResult);
const localRevision = ref<number>(), history = ref<HTMLDetailsElement>();
const versions = ref<Pick<Result, 'revision' | 'created_at' | 'status'>[]>([]), versionsLoading = ref(false), versionsError = ref(''), moreVersions = ref(false);
let request = 0, versionRequest = 0, lastRefreshKey = props.refreshKey;
const activeRevision = computed(() => props.revision ?? localRevision.value);
const selected = computed({
  get: () => activeRevision.value ? String(activeRevision.value) : 'latest',
  set(value: string) {
    const revision = value === 'latest' ? undefined : Number(value);
    if (props.selectRevision) props.selectRevision(revision);
    else localRevision.value = revision;
  },
});
const versionOptions = computed(() => {
  const options = versions.value.map(version => ({ value: String(version.revision), label: `固定 v${version.revision} · ${date(version.created_at)}` }));
  if (selected.value !== 'latest' && !options.some(option => option.value === selected.value)) options.unshift({ value: selected.value, label: `固定 v${selected.value}` });
  return [{ value: 'latest', label: '最新版本 · 随结果更新' }, ...options];
});
const status = computed(() => result.value?.source_config.run_status === 'failed' ? '运行失败 / 已有结果' : result.value?.source_config.run_status === 'cancelled' ? '运行取消 / 已有结果' : statusNames[result.value?.status || ''] || '阶段结果');
const description = computed(() => {
  const metadata = result.value?.source_config.metadata as Record<string, unknown> | undefined;
  return typeof metadata?.description === 'string' ? metadata.description : '';
});
const notes = computed(() => {
  const metadata = result.value?.source_config.metadata as Record<string, unknown> | undefined;
  return [{ title: '局限与边界', value: metadata?.limitations }, { title: '补充说明', value: metadata?.case_notes }]
    .map(group => ({ title: group.title, items: Array.isArray(group.value) ? group.value.filter((item): item is string => typeof item === 'string') : [] }))
    .filter(group => group.items.length);
});
const sources = computed(() => {
  const config = result.value?.source_config;
  const metadata = config?.metadata as Record<string, unknown> | undefined;
  const value = metadata?.sources ?? config?.sources;
  const items = Array.isArray(value) ? value : value == null ? [] : [value];
  return items.flatMap(item => {
    if (typeof item === 'string') return [{ title: item, href: /^https?:\/\//i.test(item) ? item : undefined, detail: '' }];
    if (!item || typeof item !== 'object' || typeof item.title !== 'string') return [];
    const detail = [typeof item.date === 'string' ? item.date : '', Array.isArray(item.slides) ? `第 ${item.slides.join('、')} 页` : ''].filter(Boolean).join(' · ');
    return [{ title: item.title, href: typeof item.url === 'string' && /^https?:\/\//i.test(item.url) ? item.url : undefined, detail }];
  });
});
const sourceFields = computed(() => {
  const fields: { label: string; value: string; href?: string }[] = [];
  function visit(value: unknown, label: string) {
    if (Array.isArray(value)) value.forEach((item, index) => visit(item, `${label} ${index + 1}`));
    else if (value && typeof value === 'object') Object.entries(value).forEach(([key, item]) => visit(item, label ? `${label} / ${key}` : key));
    else fields.push({ label, value: value == null ? '—' : String(value), href: typeof value === 'string' && /^https?:\/\//i.test(value) ? value : undefined });
  }
  if (result.value) visit(result.value.source_config, '');
  return fields;
});
const detailUrl = computed(() => result.value ? `/projects/${result.value.project_id}/results/${result.value.id}${activeRevision.value ? `?revision=${result.value.revision}` : ''}` : '');
function refreshIfNeeded() {
  if (!loading.value && !activeRevision.value && props.refreshKey !== undefined && props.refreshKey !== lastRefreshKey) void load();
}
async function load() {
  const seq = ++request;
  const { resultId, projectId } = props;
  lastRefreshKey = props.refreshKey;
  const revision = activeRevision.value;
  loading.value = true;
  try {
    const data = await api<Result>(`/results/${resultId}${revision ? `?revision=${revision}` : ''}`);
    if (seq !== request) return;
    if (projectId && data.project_id !== projectId) throw new Error('此结果不属于当前项目，请检查链接中的项目。');
    if (history.value?.open && data.revision !== result.value?.revision) void loadVersions(true);
    result.value = data;
    error.value = '';
    emit('loaded', data);
  } catch (reason) {
    if (seq !== request) return;
    error.value = reason instanceof ApiError && reason.status === 404 ? '结果已删除或当前不可用。' : reason instanceof Error ? reason.message : '结果读取失败';
    if (reason instanceof ApiError && [401, 403, 404].includes(reason.status)) { result.value = undefined; emit('loaded', undefined); }
  } finally {
    if (seq === request) {
      loading.value = false;
      refreshIfNeeded();
    }
  }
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
defineExpose({ refresh: load, loading });
watch(() => [props.resultId, props.revision, props.projectId], () => {
  versionRequest++;
  localRevision.value = undefined; versions.value = []; versionsLoading.value = false; versionsError.value = ''; moreVersions.value = false;
});
watch(() => [props.resultId, props.projectId, activeRevision.value], () => {
  request++;
  result.value = undefined; error.value = '';
  emit('loaded', undefined);
  void load();
}, { immediate: !props.initialResult });
if (props.initialResult) emit('loaded', props.initialResult);
watch(() => props.refreshKey, refreshIfNeeded);
watchEffect(onCleanup => {
  if (!props.autoRefresh || activeRevision.value) return;
  const timer = setInterval(() => { if (!loading.value && !document.hidden) void load(); }, 5000);
  onCleanup(() => clearInterval(timer));
});
onUnmounted(() => { request++; versionRequest++; });
</script>
<template>
  <section class="result-card" :class="{ embedded }" :aria-busy="loading">
    <p v-if="error && !result" class="error" role="alert">{{ error }} <button type="button" @click="load">重试</button></p>
    <PageLoading v-else-if="loading && !result" label="正在读取结果…" compact />
    <template v-if="result">
      <header>
        <div><strong v-if="!hideTitle">{{ result.title }}</strong><small>{{ kindLabels[result.kind || 'classification'] }} · {{ status }} · {{ date(result.created_at) }}</small></div>
        <span class="reference-mode"><Pin v-if="activeRevision" :size="13" /><RefreshCw v-else :size="13" />{{ activeRevision ? `固定 v${result.revision}` : `实时 v${result.revision}` }}</span>
      </header>
      <p v-if="description" class="result-description">{{ description }}</p>
      <p v-if="error" class="error update-error" role="status">更新失败，保留 v{{ result.revision }}：{{ error }} <button type="button" @click="load">重试更新</button></p>
      <ResultContent :result="result" :embedded="embedded" />
      <div class="result-tools">
        <RouterLink v-if="embedded" class="detail-link" :to="detailUrl">打开详情<ExternalLink :size="13" /></RouterLink>
        <details v-if="allowVersionSelection && (!revision || selectRevision)" ref="history" class="result-history" @toggle="historyOpened">
          <summary>版本历史</summary>
          <label>查看版本<AppSelect v-model="selected" :options="versionOptions" :disabled="versionsLoading" /></label>
          <p v-if="versionsError" class="error" role="alert">{{ versionsError }} <button type="button" @click="loadVersions(!versions.length)">重试</button></p>
          <span v-if="versionsLoading" class="muted" role="status">正在读取版本…</span>
          <button v-else-if="moreVersions" type="button" @click="loadVersions()">加载更早版本</button>
        </details>
        <details v-if="notes.length" class="result-notes">
          <summary>结果说明</summary>
          <section v-for="group in notes" :key="group.title"><h3>{{ group.title }}</h3><ul><li v-for="(item, index) in group.items" :key="index">{{ item }}</li></ul></section>
        </details>
        <details class="result-resources">
          <summary>来源与导出</summary>
          <div class="result-downloads">
            <RouterLink :to="`/projects/${result.project_id}/runs/${result.run_id}`">来源运行<ExternalLink :size="13" /></RouterLink>
            <a :href="`/api/results/${result.id}/export?format=json&revision=${result.revision}`" download>导出 JSON</a>
            <a v-if="result.kind === 'table'" :href="`/api/results/${result.id}/export?format=csv&revision=${result.revision}`" download>导出 CSV</a>
            <a :href="`/api/results/${result.id}/chart.svg?revision=${result.revision}`" :download="`${result.title}.svg`">SVG 快照</a>
            <a :href="`/projects/${result.project_id}/results/${result.id}?revision=${result.revision}`" target="_blank" rel="noopener">固定 v{{ result.revision }} 链接</a>
          </div>
          <ul v-if="sources.length" class="result-sources"><li v-for="(source, index) in sources" :key="index"><a v-if="source.href" :href="source.href" target="_blank" rel="noopener noreferrer">{{ source.title }}</a><span v-else>{{ source.title }}</span><small v-if="source.detail">{{ source.detail }}</small></li></ul>
          <details class="source-config"><summary>完整来源配置</summary><dl class="source-fields"><div><dt>结果标识</dt><dd>{{ result.key }}</dd></div><div v-for="field in sourceFields" :key="field.label"><dt>{{ field.label }}</dt><dd><a v-if="field.href" :href="field.href" target="_blank" rel="noopener noreferrer">{{ field.value }}</a><template v-else>{{ field.value }}</template></dd></div></dl></details>
        </details>
      </div>
    </template>
  </section>
</template>
<style scoped>
.result-card { border: 0; border-radius: 0; padding: 0; background: transparent; overflow: visible; }
.result-card > header { flex-wrap: wrap; margin-bottom: var(--space-4); }
.result-card > header > div { min-width: 0; overflow-wrap: anywhere; }
.result-card > header small:only-child { margin-top: 0; }
.result-card > header strong { font-size: 16px; font-weight: 600; line-height: 1.4; }
.result-card.embedded > header { margin-bottom: var(--space-3); }
.result-description { max-width: 75ch; margin: 0 0 var(--space-5); color: var(--muted); font-size: 14px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.result-tools { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--space-3) var(--space-5); margin-top: var(--space-5); padding-top: var(--space-3); border-top: 1px solid var(--border); font-size: 12px; }
.result-tools details[open] { flex-basis: 100%; }
.result-tools summary { cursor: pointer; color: var(--muted); padding-block: var(--space-2); }
.detail-link, .result-downloads a { display: inline-flex; align-items: center; gap: var(--space-1); }
.result-downloads { display: flex; gap: var(--space-3) var(--space-5); flex-wrap: wrap; margin-block: var(--space-3); }
.result-history label { display: grid; gap: var(--space-2); margin-block: var(--space-2); max-width: 340px; }
.result-history button { margin-top: var(--space-2); }
.result-notes section { max-width: 75ch; line-height: 1.7; overflow-wrap: anywhere; }
.result-notes h3 { font-size: 13px; margin: var(--space-3) 0 var(--space-2); }
.result-notes ul { padding-left: var(--space-5); }
.result-notes li { margin-block: var(--space-2); white-space: pre-wrap; }
.result-sources { padding-left: var(--space-5); margin-block: var(--space-4); }
.result-sources li { margin-block: var(--space-2); overflow-wrap: anywhere; }
.result-sources small { display: block; color: var(--muted); margin-top: var(--space-1); }
.source-fields { margin: var(--space-4) 0 0; display: grid; gap: var(--space-2); }
.source-fields > div { display: grid; grid-template-columns: minmax(120px, 1fr) minmax(0, 3fr); gap: var(--space-4); }
.source-fields dt { color: var(--muted); overflow-wrap: anywhere; }
.source-fields dd { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.update-error { font-size: 12px; overflow-wrap: anywhere; }
@media (max-width: 600px) { .source-fields > div { grid-template-columns: 1fr; gap: var(--space-1); } }
</style>
