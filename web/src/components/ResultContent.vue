<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import MarkdownIt from 'markdown-it';
import { ArrowDown, ArrowUp, ArrowUpDown, Download } from 'lucide-vue-next';
import type { Result } from '../lib/types';
import { directionLabels, formatValue, resultMetrics, type TablePayload, type ChartPayload, type TextPayload, type AttachmentPayload } from '../lib/resultTypes';
import ResultChart from './ResultChart.vue';
const props = defineProps<{ result: Result; compact?: boolean }>();
const kind = computed(() => props.result.kind || 'classification');
const table = computed(() => props.result.payload as TablePayload);
const chart = computed(() => props.result.payload as ChartPayload);
const text = computed(() => props.result.payload as TextPayload);
const attachment = computed(() => props.result.payload as AttachmentPayload);
const metricEntries = computed(() => resultMetrics(props.result));
const sampleTotal = computed(() => props.result.counts.total || props.result.counts.records || 0);
const query = ref(''), sortKey = ref(''), descending = ref(false), page = ref(0);
const pageSize = computed(() => props.compact ? 10 : 50);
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
watch(() => props.result.id, () => { query.value = ''; sortKey.value = ''; page.value = 0; });
watch(pages, value => page.value = Math.min(page.value, value - 1));
function sort(key: string) { if (sortKey.value === key) descending.value = !descending.value; else { sortKey.value = key; descending.value = false; } }
const markdown = new MarkdownIt({ html: false, linkify: false });
markdown.disable('image');
const renderedText = computed(() => markdown.render(text.value.text || ''));
const previewText = computed(() => (text.value.text || '').slice(0, 600));
const artifactUrl = computed(() => {
  const raw = attachment.value.artifact?.url;
  if (!raw) return '';
  try { const url = new URL(raw, window.location.origin); return url.origin === window.location.origin && url.pathname.startsWith('/api/artifacts/') ? url.href : ''; } catch { return ''; }
});
const downloadUrl = computed(() => { if (!artifactUrl.value) return ''; const url = new URL(artifactUrl.value); url.searchParams.set('download', 'true'); return url.href; });
const imageAllowed = computed(() => ['image/png', 'image/jpeg'].includes(attachment.value.artifact?.mime || ''));
</script>
<template>
  <div class="result-content">
    <template v-if="kind === 'classification' || kind === 'metrics'">
      <img v-if="kind === 'classification' && !compact" class="result-chart" :src="`/api/results/${result.id}/chart.svg?revision=${result.revision}`" :alt="`${result.title}的评估图表`" />
      <dl class="result-metrics">
        <div v-for="metric in metricEntries" :key="metric.key">
          <dt>{{ metric.label }}<span v-if="metric.unit">（{{ metric.unit }}）</span></dt>
          <dd>{{ metric.display }}</dd>
          <small v-if="kind === 'metrics' && metric.direction !== 'none'">{{ directionLabels[metric.direction] }}</small>
        </div>
      </dl>
      <p v-if="!metricEntries.length" class="muted">暂无指标数据</p>
      <div v-if="kind === 'classification'" class="sample-counts muted">
        <span v-if="result.counts.labeled">标签与预测齐全 {{ result.counts.labeled }} / {{ sampleTotal }}</span>
        <span v-if="result.counts.scored_samples">原生评分 {{ result.counts.scored_samples }} / {{ sampleTotal }}</span>
        <span v-if="!result.counts.labeled && !result.counts.scored_samples">已上报记录 {{ result.counts.records || 0 }}</span>
      </div>
    </template>
    <template v-else-if="kind === 'table'">
      <div class="table-tools"><input v-model="query" type="search" aria-label="搜索表格内容" placeholder="搜索表格内容" /><span>{{ filtered.length }} / {{ table.rows.length }} 行 · {{ table.columns.length }} 列</span></div>
      <div class="table-scroll" tabindex="0" aria-label="结果数据表，可横向滚动">
        <table><thead><tr><th v-for="column in table.columns" :key="column.key" :aria-sort="sortKey === column.key ? descending ? 'descending' : 'ascending' : 'none'"><button type="button" @click="sort(column.key)">{{ column.label || column.key }}<ArrowUpDown v-if="sortKey !== column.key" :size="13" /><ArrowDown v-else-if="descending" :size="13" /><ArrowUp v-else :size="13" /></button></th></tr></thead>
          <tbody><tr v-for="(row, index) in visibleRows" :key="index"><td v-for="column in table.columns" :key="column.key" :class="{ numeric: column.type === 'number' }">{{ formatValue(row[column.key]) }}</td></tr></tbody>
        </table>
      </div>
      <p v-if="!filtered.length" class="muted">{{ query ? '没有匹配的数据' : '暂无行数据' }}</p>
      <div class="table-pagination"><button type="button" :disabled="page === 0" @click="page--">上一页</button><span aria-live="polite">{{ page + 1 }} / {{ pages }} 页</span><button type="button" :disabled="page + 1 >= pages" @click="page++">下一页</button></div>
    </template>
    <template v-else-if="kind === 'chart'">
      <img v-if="compact" class="result-chart" :src="`/api/results/${result.id}/chart.svg?revision=${result.revision}`" :alt="`${result.title}的图表快照`" />
      <ResultChart v-else :payload="chart" :title="result.title" />
    </template>
    <template v-else-if="kind === 'text'">
      <div v-if="text.format === 'markdown' && !compact" class="result-markdown" v-html="renderedText" />
      <p v-else class="result-plain">{{ compact ? previewText : text.text }}</p>
      <small v-if="compact && text.text.length > 600" class="muted">显示前 600 字 · 下载 JSON 查看全文</small>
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
.sample-counts { display: flex; flex-wrap: wrap; gap: var(--control-gap); margin-top: var(--space-4); }
.result-content { min-width: 0; margin-block: var(--space-4); }
.result-metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: var(--space-4); margin: 0; }
.result-metrics dt, .result-metrics small, .muted, .table-tools span { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
.result-metrics dd { margin: var(--space-1) 0; font-size: 20px; font-variant-numeric: tabular-nums; }
.table-tools { display: flex; align-items: center; flex-wrap: wrap; gap: var(--control-gap); margin-bottom: var(--space-3); }
.table-tools input { min-width: 0; flex: 1; width: 180px; }
.table-scroll { max-width: 100%; overflow: auto; max-height: 540px; border-block: 1px solid var(--border); }
table { border-collapse: collapse; width: 100%; font-size: 12px; }
th, td { text-align: left; padding: var(--space-2) var(--space-3); border-bottom: 1px solid var(--border); max-width: 360px; min-width: 90px; overflow-wrap: anywhere; }
th { position: sticky; top: 0; background: var(--canvas); z-index: 1; }
th button { display: inline-flex; gap: var(--space-1); align-items: center; border: 0; padding: 0; background: transparent; text-align: left; min-height: 30px; }
th button svg { flex-shrink: 0; }
.numeric { text-align: right; font-variant-numeric: tabular-nums; }
.table-pagination { display: flex; align-items: center; justify-content: flex-end; gap: var(--control-gap); margin-top: var(--space-3); font-size: 12px; }
.result-plain { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; }
.result-markdown { overflow-wrap: anywhere; line-height: 1.7; }
.result-markdown :deep(pre) { overflow-x: auto; padding: var(--space-3); background: var(--canvas); }
.result-markdown :deep(table) { display: block; overflow-x: auto; }
.result-markdown :deep(th), .result-markdown :deep(td) { padding: var(--space-2); border: 1px solid var(--border); }
.result-markdown :deep(blockquote) { margin-inline: 0; padding-left: var(--space-4); border-left: 1px solid var(--border); color: var(--muted); }
.attachment { margin: 0; display: flex; flex-direction: column; gap: var(--space-3); }
.attachment img { max-width: 100%; max-height: 480px; object-fit: contain; align-self: start; }
.attachment a { display: flex; gap: var(--space-2); align-items: center; overflow-wrap: anywhere; }
.attachment a svg { flex-shrink: 0; }
.attachment small { color: var(--muted); }
</style>
