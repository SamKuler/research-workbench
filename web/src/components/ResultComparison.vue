<script setup lang="ts">
import { computed, onUnmounted, reactive, watch } from 'vue';
import type { Result } from '../lib/types';
import { api, ApiError, date } from '../lib/api';
import { directionLabels, kindLabels, resultMetrics, type MetricDirection } from '../lib/resultTypes';
import ResultContent from './ResultContent.vue';
import AppSelect from './ui/AppSelect.vue';
const props = defineProps<{ resultIds: string[] }>();
type Version = Pick<Result, 'revision' | 'created_at' | 'status'>;
interface Entry {
  result?: Result; selected: string; loading: boolean; error: string; request: number;
  versions: Version[]; versionsLoading: boolean; versionsError: string; versionRequest: number; moreVersions: boolean;
  expanded: boolean;
}
const entries = reactive<Record<string, Entry>>({});
const ids = computed(() => [...new Set(props.resultIds)].slice(0, 6));
async function load(id: string) {
  const entry = entries[id];
  if (!entry) return;
  const seq = ++entry.request;
  const revision = entry.selected;
  entry.loading = true;
  try {
    const data = await api<Result>(`/results/${id}${revision === 'latest' ? '' : `?revision=${revision}`}`);
    if (entries[id] !== entry || seq !== entry.request) return;
    entry.result = data;
    entry.error = '';
  } catch (reason) {
    if (entries[id] !== entry || seq !== entry.request) return;
    entry.error = reason instanceof ApiError && reason.status === 404 ? '结果已删除或当前不可用。' : reason instanceof Error ? reason.message : '结果读取失败';
    if (reason instanceof ApiError && [401, 403, 404].includes(reason.status)) entry.result = undefined;
  } finally { if (entries[id] === entry && seq === entry.request) entry.loading = false; }
}
async function loadVersions(id: string, reset = false) {
  const entry = entries[id];
  if (!entry || entry.versionsLoading) return;
  const seq = ++entry.versionRequest;
  entry.versionsLoading = true;
  entry.versionsError = '';
  try {
    const rows = await api<Version[]>(`/results/${id}/versions?limit=100&offset=${reset ? 0 : entry.versions.length}`);
    if (entries[id] !== entry || seq !== entry.versionRequest) return;
    entry.versions = reset ? rows : [...entry.versions, ...rows];
    entry.moreVersions = rows.length === 100;
  } catch (reason) {
    if (entries[id] !== entry || seq !== entry.versionRequest) return;
    entry.versionsError = reason instanceof Error ? reason.message : '版本读取失败';
    if (reason instanceof ApiError && [401, 403, 404].includes(reason.status)) { entry.result = undefined; entry.error = entry.versionsError; }
  } finally { if (entries[id] === entry && seq === entry.versionRequest) entry.versionsLoading = false; }
}
function selectVersion(id: string, value: string) {
  const entry = entries[id];
  if (!entry || entry.selected === value) return;
  entry.selected = value;
  entry.result = undefined;
  entry.error = '';
  void load(id);
}
function versionOptions(entry: Entry) {
  const options = entry.versions.map(version => ({ value: String(version.revision), label: `固定 v${version.revision} · ${date(version.created_at)}` }));
  if (entry.selected !== 'latest' && !options.some(option => option.value === entry.selected)) options.unshift({ value: entry.selected, label: `固定 v${entry.selected}` });
  return [{ value: 'latest', label: '最新版本 · 随结果更新' }, ...options];
}
function historyOpened(id: string, event: Event) { if ((event.target as HTMLDetailsElement).open) void loadVersions(id, true); }
watch(ids, value => {
  for (const id of Object.keys(entries)) if (!value.includes(id)) { entries[id]!.request++; entries[id]!.versionRequest++; delete entries[id]; }
  for (const id of value) if (!entries[id]) {
    entries[id] = { selected: 'latest', loading: true, error: '', request: 0, versions: [], versionsLoading: false, versionsError: '', versionRequest: 0, moreVersions: false, expanded: false };
    void load(id);
  }
}, { immediate: true });
const timer = setInterval(() => {
  if (document.hidden) return;
  for (const id of ids.value) if (entries[id]?.selected === 'latest' && !entries[id]?.loading) void load(id);
}, 5000);
onUnmounted(() => { clearInterval(timer); for (const entry of Object.values(entries)) { entry.request++; entry.versionRequest++; } });
const metricResults = computed(() => ids.value.map(id => entries[id]?.result).filter((result): result is Result => !!result && ['classification', 'metrics'].includes(result.kind || 'classification')));
const rows = computed(() => {
  const values = new Map<string, { key: string; label: string; unit: string; cells: Record<string, { display: string; direction: MetricDirection }> }>();
  for (const result of metricResults.value) {
    for (const metric of resultMetrics(result)) {
      const { key, label, unit, display, direction } = metric;
      const entryKey = JSON.stringify([key, unit]);
      const row = values.get(entryKey) || { key, label, unit, cells: {} };
      row.cells[result.id] = { display, direction };
      values.set(entryKey, row);
    }
  }
  return [...values.values()];
});
</script>
<template>
  <section class="result-comparison" aria-label="结果比较">
    <p v-if="resultIds.length > 6" class="muted">当前展示前 6 份结果。</p>
    <p v-if="!ids.length" class="muted">选择结果后可并排查看。</p>
    <div v-if="rows.length" class="comparison-table" tabindex="0" aria-label="按指标名称与单位比较，可横向滚动">
      <table :style="{ '--columns': metricResults.length + 1 }">
        <caption>指标对照 · 按指标标识与单位分组</caption>
        <thead>
          <tr>
            <th scope="col">指标<small>单位</small></th>
            <th v-for="result in metricResults" :key="result.id" scope="col">
              {{ result.title }}
              <small>{{ entries[result.id]?.selected === 'latest' ? '实时' : '固定' }} v{{ result.revision }}</small>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="JSON.stringify([row.key, row.unit])">
            <th scope="row">
              {{ row.label }}<small v-if="row.label !== row.key">{{ row.key }}</small>
              <small>{{ row.unit || '未标注' }}</small>
            </th>
            <td v-for="result in metricResults" :key="result.id">
              {{ row.cells[result.id]?.display ?? '—' }}
              <small v-if="row.cells[result.id] && row.cells[result.id]!.direction !== 'none'">
                {{ directionLabels[row.cells[result.id]!.direction] }}
              </small>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="comparison-results">
      <article v-for="id in ids" :key="id" class="comparison-result" :aria-busy="entries[id]!.loading">
        <header><strong class="list-title">{{ entries[id]!.result?.title || (entries[id]!.error ? '结果不可用' : '正在读取结果') }}</strong><span v-if="entries[id]!.result" class="muted">{{ kindLabels[entries[id]!.result!.kind || 'classification'] }} · {{ entries[id]!.selected === 'latest' ? '实时' : '固定' }} v{{ entries[id]!.result!.revision }}</span></header>
        <p v-if="entries[id]!.error" class="error" role="status">{{ entries[id]!.result ? `更新失败，保留 v${entries[id]!.result!.revision}：` : '' }}{{ entries[id]!.error }} <button type="button" @click="load(id)">重试</button></p>
        <p v-else-if="entries[id]!.loading && !entries[id]!.result" class="muted" role="status">正在读取所选版本…</p>
        <div class="comparison-controls">
          <details @toggle="historyOpened(id, $event)"><summary>选择版本</summary>
            <AppSelect :model-value="entries[id]!.selected" :options="versionOptions(entries[id]!)" :disabled="entries[id]!.versionsLoading" :aria-label="`${entries[id]!.result?.title || '结果'}的比较版本`" @update:model-value="selectVersion(id, $event)" />
            <p v-if="entries[id]!.versionsError" class="error" role="alert">{{ entries[id]!.versionsError }} <button type="button" @click="loadVersions(id, !entries[id]!.versions.length)">重试</button></p>
            <p v-if="entries[id]!.versionsLoading" class="muted" role="status">正在读取版本…</p>
            <button v-else-if="entries[id]!.moreVersions" type="button" @click="loadVersions(id)">加载更早版本</button>
          </details>
          <button v-if="entries[id]!.result" type="button" class="content-toggle" :aria-expanded="entries[id]!.expanded" @click="entries[id]!.expanded = !entries[id]!.expanded">{{ entries[id]!.expanded ? '收起内容' : '展开内容' }}</button>
        </div>
        <div v-if="entries[id]!.expanded && entries[id]!.result" class="comparison-content">
          <ResultContent :result="entries[id]!.result!" />
          <footer><RouterLink :to="`/projects/${entries[id]!.result!.project_id}/results/${id}?revision=${entries[id]!.result!.revision}`">打开 v{{ entries[id]!.result!.revision }} 详情</RouterLink><a :href="`/api/results/${id}/export?format=json&revision=${entries[id]!.result!.revision}`" download>导出 JSON</a></footer>
        </div>
      </article>
    </div>
  </section>
</template>
<style scoped>
.result-comparison { min-width: 0; container: comparison / inline-size; }
.comparison-table { overflow-x: auto; margin-bottom: var(--space-6); }
table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13px; }
caption { text-align: left; padding-bottom: var(--space-3); color: var(--muted); font-size: 12px; }
th, td { text-align: right; padding: var(--space-3); border-bottom: 1px solid var(--border); min-width: 110px; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; vertical-align: top; }
th:first-child { text-align: left; position: sticky; left: 0; background: var(--canvas); z-index: 1; }
@container comparison (max-width: 500px) {
  table { table-layout: fixed; min-width: calc(var(--columns) * 84px); font-size: 12px; }
  th, td { min-width: 0; padding: 8px 5px; }
}
th { font-weight: 500; }
tbody tr:last-child th, tbody tr:last-child td { border-bottom: 0; }
small { display: block; font-size: 11px; color: var(--muted); margin-top: var(--space-1); }
.muted { color: var(--muted); font-size: 12px; }
.comparison-result { padding-block: var(--space-4); border-top: 1px solid var(--border); min-width: 0; }
.comparison-result > header { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--space-2) var(--space-4); overflow-wrap: anywhere; }
.comparison-controls { display: flex; align-items: baseline; flex-wrap: wrap; gap: var(--space-2) var(--space-4); margin-top: var(--space-2); font-size: 12px; }
.comparison-controls details[open] { flex-basis: 100%; }
.comparison-controls summary { padding-block: var(--space-2); cursor: pointer; color: var(--muted); }
.comparison-controls :deep(.app-select-trigger) { max-width: 360px; }
.content-toggle { padding: 0; border: 0; background: transparent; color: var(--accent); font-size: 12px; }
.comparison-content { margin-top: var(--space-4); }
.comparison-content footer { display: flex; flex-wrap: wrap; gap: var(--space-4); font-size: 12px; margin-top: var(--space-3); }
</style>
