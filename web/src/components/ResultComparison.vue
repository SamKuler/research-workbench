<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import type { Result } from '../lib/types';
import { directionLabels, resultMetrics, type MetricDirection } from '../lib/resultTypes';
import ResultCard from './ResultCard.vue';
const props = defineProps<{ resultIds: string[] }>();
const loaded = ref<Record<string, Result | undefined>>({});
const ids = computed(() => [...new Set(props.resultIds)].slice(0, 6));
watch(ids, value => { loaded.value = Object.fromEntries(value.map(id => [id, loaded.value[id]])); });
const metricResults = computed(() => ids.value.map(id => loaded.value[id]).filter((result): result is Result => !!result && ['classification', 'metrics'].includes(result.kind || 'classification')));
const rows = computed(() => {
  const entries = new Map<string, { key: string; unit: string; cells: Record<string, { display: string; direction: MetricDirection }> }>();
  for (const result of metricResults.value) {
    for (const metric of resultMetrics(result)) {
      const { key, unit, display, direction } = metric;
      const entryKey = JSON.stringify([key, unit]);
      const row = entries.get(entryKey) || { key, unit, cells: {} };
      row.cells[result.id] = { display, direction };
      entries.set(entryKey, row);
    }
  }
  return [...entries.values()];
});
</script>
<template>
  <section class="result-comparison" aria-label="结果比较">
    <p v-if="resultIds.length > 6" class="muted">当前展示前 6 份结果。</p>
    <p v-if="!ids.length" class="muted">选择结果后可并排查看。</p>
    <div v-if="metricResults.length > 1 && rows.length" class="comparison-table" tabindex="0" aria-label="按指标名称与单位比较，可横向滚动">
      <table><caption>指标对照 · 按名称与单位分组，方向取自各结果配置</caption><thead><tr><th>指标</th><th>单位</th><th v-for="result in metricResults" :key="result.id">{{ result.title }}<small>v{{ result.revision }}</small></th></tr></thead>
        <tbody><tr v-for="row in rows" :key="JSON.stringify([row.key, row.unit])"><th>{{ row.key }}</th><td>{{ row.unit || '未标注' }}</td><td v-for="result in metricResults" :key="result.id">{{ row.cells[result.id]?.display || '—' }}<small v-if="row.cells[result.id]">{{ directionLabels[row.cells[result.id]!.direction] }}</small></td></tr></tbody>
      </table>
    </div>
    <div class="comparison-grid"><ResultCard v-for="id in ids" :key="id" :result-id="id" @loaded="loaded[id] = $event" /></div>
  </section>
</template>
<style scoped>
.result-comparison { min-width: 0; }
.comparison-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(360px, 100%), 1fr)); gap: var(--space-4); }
.comparison-table { overflow-x: auto; margin-bottom: var(--space-6); }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
caption { text-align: left; padding-bottom: var(--space-3); color: var(--muted); font-size: 12px; }
th, td { text-align: left; padding: var(--space-3); border-bottom: 1px solid var(--border); min-width: 110px; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
th { font-weight: 500; }
small { display: block; font-size: 11px; color: var(--muted); margin-top: var(--space-1); }
.muted { color: var(--muted); font-size: 12px; }
</style>
