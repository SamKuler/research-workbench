<script setup lang="ts">
import SearchField from './ui/SearchField.vue';
import { computed, ref, watch } from 'vue';
import MarkdownIt from 'markdown-it';
import { ArrowDown, ArrowUp, ArrowUpDown, Download, Search } from 'lucide-vue-next';
import type { Result } from '../lib/types';
import { metricNames } from '../lib/api';
import { directionLabels, formatValue, resultMetrics, type TablePayload, type ChartPayload, type TextPayload, type AttachmentPayload, type ResultMetric } from '../lib/resultTypes';
import { displayResultValue, formatJsonText } from '../lib/resultPresentation';
import ResultChart from './ResultChart.vue';
const props = defineProps<{ result: Result; embedded?: boolean }>();
const kind = computed(() => props.result.kind || 'classification');
const table = computed(() => props.result.payload as TablePayload);
const chart = computed(() => props.result.payload as ChartPayload);
const text = computed(() => props.result.payload as TextPayload);
const attachment = computed(() => props.result.payload as AttachmentPayload);
const costs = new Set(['cost_usd', 'cost_cny', 'total_cost_usd']);
const metricEntries = computed<ResultMetric[]>(() => kind.value === 'metrics' ? resultMetrics(props.result) : Object.entries(props.result.metrics)
  .filter(([key]) => !costs.has(key))
  .map(([key, value]) => ({ key, label: metricNames[key] || key, unit: '', value, display: displayResultValue(value), direction: 'none' })));
const visibleMetrics = computed(() => kind.value === 'classification' ? metricEntries.value.filter(metric => metric.value !== null) : metricEntries.value);
const unavailableMetrics = computed(() => kind.value === 'classification' ? metricEntries.value.filter(metric => metric.value === null) : []);
const costMetrics = computed(() => kind.value === 'classification' ? resultMetrics(props.result).filter(metric => costs.has(metric.key)) : []);
const hasReportedCost = computed(() => costMetrics.value.some(metric => metric.value !== null || metric.display === '待折算'));
const hasDirection = computed(() => visibleMetrics.value.some(metric => metric.direction !== 'none'));
const hasClassificationChart = computed(() => (props.result.counts.labeled ?? 0) > 0 || props.result.metrics.auroc != null);
const showClassificationChart = ref(false);
const sampleTotal = computed(() => props.result.counts.total ?? props.result.counts.records ?? 0);
const expanded = ref(false), searchOpen = ref(false), rawJson = ref(false);
const searchInput = ref<InstanceType<typeof SearchField>>();
watch(searchOpen, open => { if (open) searchInput.value?.focus(); }, { flush: 'post' });
const query = ref(''), sortKey = ref(''), descending = ref(false), page = ref(0);
const pageSize = computed(() => props.embedded && !expanded.value ? 8 : 50);
const filtered = computed(() => {
  if (kind.value !== 'table') return [];
  const needle = query.value.trim().toLocaleLowerCase();
  let rows = table.value.rows || [];
  if (needle) rows = rows.filter(row => table.value.columns.some(column => String(row[column.key] ?? '').toLocaleLowerCase().includes(needle)));
  if (sortKey.value) rows = [...rows].sort((a, b) => {
    const left = a[sortKey.value], right = b[sortKey.value];
    if (left == null) return right == null ? 0 : 1;
    if (right == null) return -1;
    const order = typeof left === 'number' && typeof right === 'number' ? left - right : String(left).localeCompare(String(right), 'zh-CN', { numeric: true });
    return descending.value ? -order : order;
  });
  return rows;
});
const pages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize.value)));
const visibleRows = computed(() => filtered.value.slice(page.value * pageSize.value, (page.value + 1) * pageSize.value));
watch([query, sortKey, descending, pageSize], () => page.value = 0);
watch(() => props.result.id, () => { query.value = ''; sortKey.value = ''; page.value = 0; expanded.value = false; searchOpen.value = false; rawJson.value = false; showClassificationChart.value = false; });
watch(pages, value => page.value = Math.min(page.value, value - 1));
function sort(key: string) { if (sortKey.value === key) descending.value = !descending.value; else { sortKey.value = key; descending.value = false; } }
const markdown = new MarkdownIt({ html: false, linkify: false });
markdown.disable('image');
const renderedText = computed(() => markdown.render(text.value.text || ''));
const formattedJson = computed(() => kind.value === 'text' && text.value.format !== 'markdown' ? formatJsonText(text.value.text || '') : null);
const longText = computed(() => kind.value === 'text' && ((text.value.text || '').length > (props.embedded ? 800 : 4000) || (text.value.text || '').split('\n').length > (props.embedded ? 16 : 50)));
const artifactUrl = computed(() => {
  const raw = attachment.value.artifact?.url;
  if (!raw) return '';
  try { const url = new URL(raw, window.location.origin); return url.origin === window.location.origin && url.pathname.startsWith('/api/artifacts/') ? url.href : ''; } catch { return ''; }
});
const downloadUrl = computed(() => { if (!artifactUrl.value) return ''; const url = new URL(artifactUrl.value); url.searchParams.set('download', 'true'); return url.href; });
const imageAllowed = computed(() => ['image/png', 'image/jpeg'].includes(attachment.value.artifact?.mime || ''));
</script>
<template>
  <div class="result-content" :class="{ embedded }">
    <template v-if="kind === 'classification' || kind === 'metrics'">
      <div v-if="visibleMetrics.length" class="metric-scroll" tabindex="0" aria-label="完整指标数据，可横向滚动"><table class="metric-table">
        <thead><tr><th scope="col">指标</th><th scope="col" class="numeric">数值</th><th scope="col">单位</th><th v-if="hasDirection" scope="col">优化方向</th></tr></thead>
        <tbody><tr v-for="metric in visibleMetrics" :key="metric.key"><th scope="row" :title="metric.key">{{ metric.label }}</th><td class="numeric" :aria-label="metric.value === null ? '空值' : undefined">{{ displayResultValue(metric.value) }}</td><td class="metric-unit">{{ metric.unit || '—' }}</td><td v-if="hasDirection" class="metric-direction">{{ directionLabels[metric.direction] }}</td></tr></tbody>
      </table></div>
      <p v-else class="muted">暂无指标数据</p>
      <template v-if="kind === 'classification'">
        <div class="sample-counts muted">
          <span>已上报记录 {{ result.counts.records ?? 0 }}</span>
          <span v-if="result.counts.labeled != null">标签与预测齐全 {{ result.counts.labeled }} / {{ sampleTotal }}</span>
          <span v-if="result.counts.scored_samples != null">原生评分 {{ result.counts.scored_samples }} / {{ sampleTotal }}</span>
        </div>
        <details v-if="unavailableMetrics.length" class="secondary-details"><summary>未计算指标（{{ unavailableMetrics.length }}）</summary><dl class="missing-metrics"><div v-for="metric in unavailableMetrics" :key="metric.key"><dt>{{ metric.label }}</dt><dd>— <span class="muted">空值</span></dd></div></dl></details>
        <details v-if="hasClassificationChart" class="secondary-details" @toggle="showClassificationChart = ($event.target as HTMLDetailsElement).open"><summary>查看评估图表</summary><img v-if="showClassificationChart" class="result-chart" :src="`/api/results/${result.id}/chart.svg?revision=${result.revision}`" :alt="`${result.title}的评估图表`" /></details>
        <details class="secondary-details result-costs"><summary>费用<span v-if="!hasReportedCost" class="muted"> · 未上报</span></summary><dl><div v-for="metric in costMetrics" :key="metric.key"><dt>{{ metric.label }} <span class="muted">{{ metric.unit }}</span></dt><dd>{{ metric.value === null ? metric.display : displayResultValue(metric.value) }}</dd></div></dl></details>
      </template>
    </template>
    <template v-else-if="kind === 'table'">
      <div class="table-tools">
        <SearchField v-if="searchOpen || table.rows.length > 50" ref="searchInput" v-model="query" label="搜索表格内容" />
        <button v-else type="button" class="quiet-button" @click="searchOpen = true"><Search :size="16" />搜索</button>
        <span>{{ query ? `${filtered.length} / ` : '' }}{{ table.rows.length }} 行 · {{ table.columns.length }} 列</span>
      </div>
      <div class="table-scroll" tabindex="0" aria-label="结果数据表，可横向滚动">
        <table class="data-table"><thead><tr><th v-for="column in table.columns" :key="column.key" scope="col" :class="{ numeric: column.type === 'number' }" :aria-sort="sortKey === column.key ? descending ? 'descending' : 'ascending' : 'none'"><button type="button" :aria-label="`${column.label || column.key}，点击${sortKey === column.key && !descending ? '降序' : '升序'}排列`" @click="sort(column.key)"><span>{{ column.label || column.key }}</span><ArrowDown v-if="sortKey === column.key && descending" :size="13" /><ArrowUp v-else-if="sortKey === column.key" :size="13" /><ArrowUpDown v-else class="sort-hint" :size="13" /></button></th></tr></thead>
          <tbody><tr v-for="(row, index) in visibleRows" :key="index"><td v-for="column in table.columns" :key="column.key" :class="{ numeric: column.type === 'number' }" :aria-label="row[column.key] === null ? '空值' : undefined">{{ displayResultValue(row[column.key]) }}</td></tr></tbody>
        </table>
      </div>
      <p v-if="!filtered.length" class="muted">{{ query ? '没有匹配的数据' : '暂无行数据' }}</p>
      <div v-if="pages > 1 || (embedded && table.rows.length > 8)" class="table-pagination"><button v-if="embedded && table.rows.length > 8" type="button" class="quiet-button expand-table" :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? '收起表格' : '展开表格' }}</button><template v-if="pages > 1"><button type="button" :disabled="page === 0" @click="page--">上一页</button><span aria-live="polite">{{ page + 1 }} / {{ pages }} 页</span><button type="button" :disabled="page + 1 >= pages" @click="page++">下一页</button></template></div>
    </template>
    <ResultChart v-else-if="kind === 'chart'" :key="result.id" :payload="chart" :title="result.title" :embedded="embedded" />
    <template v-else-if="kind === 'text'">
      <div v-if="formattedJson !== null" class="text-tools"><span class="muted">JSON</span><button type="button" class="quiet-button" :aria-pressed="rawJson" @click="rawJson = !rawJson">{{ rawJson ? '格式化' : '查看原文' }}</button></div>
      <div class="text-body" :class="{ 'text-collapsed': longText && !expanded }" :tabindex="longText && !expanded ? 0 : undefined" :aria-label="longText && !expanded ? '文本预览，可滚动或展开全文' : undefined">
        <div v-if="text.format === 'markdown'" class="result-markdown" v-html="renderedText" />
        <pre v-else-if="formattedJson !== null" class="result-json">{{ rawJson ? text.text : formattedJson }}</pre>
        <p v-else class="result-plain">{{ text.text }}</p>
      </div>
      <button v-if="longText" type="button" class="quiet-button text-expand" :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? '收起全文' : `展开全文（${text.text.length} 字符）` }}</button>
    </template>
    <figure v-else-if="kind === 'image' || kind === 'file'" class="attachment">
      <img v-if="kind === 'image' && artifactUrl && imageAllowed" :src="artifactUrl" :alt="attachment.caption || attachment.artifact?.name || result.title" loading="lazy" />
      <figcaption v-if="attachment.caption">{{ attachment.caption }}</figcaption>
      <a v-if="artifactUrl" :href="downloadUrl" :download="attachment.artifact?.name"><Download :size="16" />{{ attachment.artifact?.name || '下载附件' }}<small v-if="attachment.artifact">{{ formatValue(attachment.artifact.size / 1024) }} KB</small></a>
      <p v-else class="muted">附件暂不可用</p>
    </figure>
  </div>
</template>
<style scoped>
.result-content { min-width: 0; margin-block: var(--space-4); }
.muted, .table-tools > span { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th, td { text-align: left; padding: var(--space-2) var(--space-3); border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
th { font-weight: 500; }
thead th { color: var(--muted); font-size: 12px; }
.metric-scroll { max-width: 100%; overflow-x: auto; }
.metric-table { table-layout: auto; }
.metric-table th:first-child { width: 36%; min-width: 120px; padding-left: 0; }
.metric-table th.numeric { width: 32%; }
.metric-table tbody th { background: transparent; color: inherit; font-weight: 400; }
.metric-table tbody tr:last-child th { border-bottom: 0; }
.metric-table td:last-child, .metric-table th:last-child { padding-right: 0; }
.metric-table .metric-unit, .metric-direction { color: var(--muted); font-size: 12px; }
.metric-unit { min-width: 64px; }
.metric-direction { min-width: 80px; }
.numeric { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.sample-counts { display: flex; flex-wrap: wrap; gap: var(--control-gap); margin-top: var(--space-4); }
.secondary-details { margin-top: var(--space-3); font-size: 12px; }
.secondary-details summary { color: var(--muted); cursor: pointer; padding-block: var(--space-2); }
.secondary-details dl { margin: var(--space-2) 0; }
.secondary-details dl > div { display: flex; gap: var(--space-4); justify-content: space-between; padding-block: var(--space-1); }
.secondary-details dd { margin: 0; font-variant-numeric: tabular-nums; }
.result-costs { border-top: 1px solid var(--border); }
.result-chart { display: block; max-width: 100%; height: auto; }
.table-tools, .text-tools { display: flex; align-items: center; flex-wrap: wrap; gap: var(--control-gap); margin-bottom: var(--space-3); }
.table-tools > .search-field { flex: 1 1 160px; max-width: 400px; }
.table-tools > span { margin-left: auto; }
.quiet-button { display: inline-flex; align-items: center; gap: var(--space-1); padding: var(--space-1) var(--space-2); min-height: 32px; border: 0; background: transparent; color: var(--accent); font-size: 12px; }
.quiet-button:hover { background: var(--canvas); }
.table-scroll { max-width: 100%; overflow: auto; overscroll-behavior: contain; max-height: 640px; border-block: 1px solid var(--border); }
.embedded .table-scroll { max-height: 440px; }
.data-table { border-collapse: separate; border-spacing: 0; }
.data-table th, .data-table td { min-width: 100px; max-width: 360px; }
.data-table td:not(.numeric) { white-space: pre-wrap; }
.data-table th { position: sticky; top: 0; background: var(--canvas); background-clip: padding-box; box-shadow: 0 -2px 0 var(--canvas); z-index: 2; }
th button { display: flex; width: 100%; gap: var(--space-1); align-items: center; border: 0; padding: 0; background: transparent; text-align: inherit; min-height: 32px; font: inherit; color: inherit; }
th.numeric button { justify-content: flex-end; }
th button span { white-space: normal; overflow-wrap: anywhere; }
th button svg { flex-shrink: 0; }
.sort-hint { color: #7a8794; }
th button:hover, th button:hover .sort-hint, th[aria-sort]:not([aria-sort="none"]) button { color: var(--accent); }
.data-table tbody tr:hover { background: var(--canvas); }
@media (max-width: 580px) {
  .data-table th, .data-table td { min-width: 85px; padding-inline: 6px; }
  .data-table th button { min-height: 40px; }
}
.table-pagination { display: flex; align-items: center; flex-wrap: wrap; justify-content: flex-end; gap: var(--control-gap); margin-top: var(--space-3); font-size: 12px; }
.expand-table { margin-right: auto; }
.text-body { min-width: 0; }
.text-collapsed { max-height: 560px; overflow: auto; }
.embedded .text-collapsed { max-height: 300px; }
.text-expand { margin-top: var(--space-3); }
.result-plain { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; margin: 0; }
.result-json { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.65; margin: 0; padding: var(--space-3); background: var(--canvas); font-size: 12px; }
.result-markdown { overflow-wrap: anywhere; line-height: 1.7; }
.result-markdown :deep(> :first-child) { margin-top: 0; }
.result-markdown :deep(pre) { overflow-x: auto; padding: var(--space-3); background: var(--canvas); }
.result-markdown :deep(table) { display: block; overflow-x: auto; }
.result-markdown :deep(th), .result-markdown :deep(td) { padding: var(--space-2); border: 1px solid var(--border); }
.result-markdown :deep(blockquote) { margin-inline: 0; padding-left: var(--space-4); border-left: 1px solid var(--border); color: var(--muted); }
.attachment { margin: 0; display: flex; flex-direction: column; gap: var(--space-3); }
.attachment img { max-width: 100%; max-height: 480px; object-fit: contain; align-self: start; }
.attachment a { display: flex; gap: var(--space-2); align-items: center; flex-wrap: wrap; overflow-wrap: anywhere; }
.attachment a svg { flex-shrink: 0; }
.attachment small { color: var(--muted); }
@media (max-width: 580px) { .metric-table th:first-child { width: 30%; } .metric-table th.numeric { width: 38%; } .metric-table th, .metric-table td { padding-inline: var(--space-1); font-size: 12px; } }
</style>
