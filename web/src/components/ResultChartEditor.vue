<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { Plus, Trash2 } from 'lucide-vue-next';
import AppSelect from './ui/AppSelect.vue';
import { api } from '../lib/api';
import type { Result } from '../lib/types';
import type { ChartPayload as Chart, TablePayload as Table } from '../lib/resultTypes';
const props = defineProps<{ modelValue: Chart; projectId: string }>();
const emit = defineEmits<{ 'update:modelValue': [value: Chart]; source: [value: { result_id: string; revision: number }] }>();
const active = ref('0'), page = ref(0), tables = ref<Result[]>([]), sourceId = ref(''), source = ref<Result>(), sourceTable = ref<Table>(), xColumn = ref(''), yColumns = ref<string[]>([]), error = ref(''), loading = ref(false);
const xMode = ref<'number' | 'string'>(props.modelValue.series.some(series => series.points.some(point => typeof point.x === 'string')) ? 'string' : 'number');
let generation = 0;
const current = computed(() => props.modelValue.series[Number(active.value)]);
const totalPoints = computed(() => props.modelValue.series.reduce((n, series) => n + series.points.length, 0));
const pages = computed(() => Math.max(1, Math.ceil((current.value?.points.length ?? 0) / 20)));
const activePage = computed(() => Math.min(page.value, pages.value - 1));
const numericColumns = computed(() => sourceTable.value?.columns.filter(column => column.type === 'number') ?? []);
function patch(value: Partial<Chart>) { emit('update:modelValue', { ...props.modelValue, ...value }); }
function updateSeries(name: string) { patch({ series: props.modelValue.series.map((series, i) => i === Number(active.value) ? { ...series, name } : series) }); }
function point(index: number, field: 'x' | 'y', value: string) {
  patch({ series: props.modelValue.series.map((series, i) => i === Number(active.value) ? { ...series, points: series.points.map((point, j) => j === activePage.value * 20 + index ? { ...point, [field]: field === 'y' ? value === '' ? null : Number(value) : xMode.value === 'number' ? value.trim() === '' ? '' : Number(value) : value } : point) } : series) });
}
function changeXMode(value: string) {
  if (value === xMode.value) return;
  if (value === 'number' && props.modelValue.series.some(series => series.points.some(point => typeof point.x === 'string' && (!point.x.trim() || !Number.isFinite(Number(point.x)))))) {
    error.value = '部分 X 值无法转换为数值，请先修正这些数据点。'; return;
  }
  error.value = ''; xMode.value = value as 'number' | 'string';
  patch({ series: props.modelValue.series.map(series => ({ ...series, points: series.points.map(point => ({ ...point, x: value === 'number' ? Number(point.x) : String(point.x) })) })) });
}
function addSeries() { patch({ series: [...props.modelValue.series, { name: `系列 ${props.modelValue.series.length + 1}`, points: [{ x: xMode.value === 'number' ? 0 : '0', y: null }] }] }); active.value = String(props.modelValue.series.length); page.value = 0; }
function removeSeries() { patch({ series: props.modelValue.series.filter((_, i) => i !== Number(active.value)) }); active.value = '0'; page.value = 0; }
function addPoint() { patch({ series: props.modelValue.series.map((series, i) => i === Number(active.value) ? { ...series, points: [...series.points, { x: xMode.value === 'number' ? series.points.length : String(series.points.length), y: null }] } : series) }); page.value = Math.floor((current.value?.points.length ?? 0) / 20); }
function removePoint(index: number) { patch({ series: props.modelValue.series.map((series, i) => i === Number(active.value) ? { ...series, points: series.points.filter((_, j) => j !== activePage.value * 20 + index) } : series) }); }
async function loadTables() {
  const request = ++generation;
  try { const data = await api<Result[]>(`/results?project_id=${encodeURIComponent(props.projectId)}&kind=table&limit=1000`); if (request === generation) tables.value = data; }
  catch (reason) { if (request === generation) error.value = reason instanceof Error ? reason.message : '读取数据表失败'; }
}
async function loadSource() {
  const request = ++generation;
  source.value = undefined; sourceTable.value = undefined; xColumn.value = ''; yColumns.value = []; error.value = ''; loading.value = false;
  if (!sourceId.value) return;
  loading.value = true;
  try {
    const result = await api<Result>(`/results/${encodeURIComponent(sourceId.value)}`);
    if (request !== generation) return;
    source.value = result; sourceTable.value = result.payload as unknown as Table;
    xColumn.value = sourceTable.value.columns.find(column => column.type !== 'boolean')?.key ?? '';
  } catch (reason) { if (request === generation) error.value = reason instanceof Error ? reason.message : '读取数据表失败'; }
  finally { if (request === generation) loading.value = false; }
}
function generate() {
  if (!source.value || !sourceTable.value) return;
  if (yColumns.value.length > 20 || sourceTable.value.rows.length * yColumns.value.length > 20000) { error.value = '图表最多包含 20 个系列、共 20,000 个数据点，请减少选中列。'; return; }
  xMode.value = sourceTable.value.columns.find(column => column.key === xColumn.value)?.type === 'number' ? 'number' : 'string';
  const rows = sourceTable.value.rows.filter(row => row[xColumn.value] != null);
  patch({ x_label: sourceTable.value.columns.find(column => column.key === xColumn.value)?.label || xColumn.value, series: yColumns.value.map(key => ({ name: sourceTable.value!.columns.find(column => column.key === key)?.label || key, points: rows.map(row => ({ x: row[xColumn.value] as string | number, y: row[key] as number | null })) })) });
  emit('source', { result_id: source.value.id, revision: source.value.revision }); active.value = '0'; page.value = 0;
}
watch(() => props.projectId, loadTables, { immediate: true });
watch(sourceId, loadSource);
watch(active, () => page.value = 0);
onBeforeUnmount(() => generation++);
</script>
<template>
  <div class="chart-editor">
    <div class="chart-fields"><label>X 轴类型<AppSelect :model-value="xMode" :options="[{ value: 'number', label: '数值轴（按数值间隔）' }, { value: 'string', label: '类别轴（等距分类）' }]" @update:model-value="changeXMode" /></label><label>图表类型<AppSelect :model-value="modelValue.chart_type" :options="[{ value: 'line', label: '折线图' }, { value: 'bar', label: '柱状图' }, { value: 'scatter', label: '散点图' }]" @update:model-value="patch({ chart_type: $event as Chart['chart_type'] })" /></label><label>X 轴名称<input :value="modelValue.x_label" @input="patch({ x_label: ($event.target as HTMLInputElement).value })" /></label><label>Y 轴名称<input :value="modelValue.y_label" @input="patch({ y_label: ($event.target as HTMLInputElement).value })" /></label></div>
    <details class="from-table"><summary>从已有数据表生成</summary><div class="chart-editor"><label>来源数据表<AppSelect v-model="sourceId" :options="[{ value: '', label: '选择数据表' }, ...tables.map(result => ({ value: result.id, label: result.title }))]" /></label><p v-if="!tables.length" class="help">创建或导入数据表后，可按列生成图表。</p><p v-if="tables.length === 1000" class="help">当前列出最近 1,000 份数据表。</p><p v-if="loading" role="status">正在读取完整表格…</p><template v-if="sourceTable"><p class="help">{{ source?.title }} · 固定版本 v{{ source?.revision }}。缺失 X 值所在行会跳过，缺失 Y 值保留为曲线间隔。</p><label>X 轴列<AppSelect v-model="xColumn" :options="sourceTable.columns.filter(column => column.type !== 'boolean').map(column => ({ value: column.key, label: column.label || column.key }))" /></label><fieldset class="column-options"><legend>数值系列</legend><label v-for="column in numericColumns" :key="column.key"><input v-model="yColumns" type="checkbox" :value="column.key" />{{ column.label || column.key }}</label></fieldset><button type="button" :disabled="!xColumn || !yColumns.length" @click="generate">使用所选列生成图表</button></template></div></details>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div class="series-tools"><label>编辑系列<AppSelect v-model="active" :options="modelValue.series.map((series, index) => ({ value: String(index), label: series.name || `系列 ${index + 1}` }))" /></label><button type="button" :disabled="modelValue.series.length >= 20 || totalPoints >= 20000" @click="addSeries"><Plus :size="15" />添加系列</button><button v-if="current" type="button" @click="removeSeries"><Trash2 :size="15" />删除系列</button></div>
    <template v-if="current"><label>系列名称<input :value="current.name" required @input="updateSeries(($event.target as HTMLInputElement).value)" /></label><div class="points"><div v-for="(value, index) in current.points.slice(activePage * 20, (activePage + 1) * 20)" :key="activePage * 20 + index" class="point"><label>X<input :value="value.x" :type="xMode === 'number' ? 'number' : 'text'" step="any" required :aria-label="`第 ${activePage * 20 + index + 1} 点 X`" @input="point(index, 'x', ($event.target as HTMLInputElement).value)" /></label><label>Y<input :value="value.y ?? ''" type="number" step="any" placeholder="缺失" :aria-label="`第 ${activePage * 20 + index + 1} 点 Y`" @input="point(index, 'y', ($event.target as HTMLInputElement).value)" /></label><button type="button" :aria-label="`删除第 ${activePage * 20 + index + 1} 点`" @click="removePoint(index)"><Trash2 :size="15" /></button></div></div><div class="series-tools"><button type="button" :disabled="totalPoints >= 20000" @click="addPoint"><Plus :size="15" />添加数据点</button><span>{{ current.points.length }} 个点</span><button v-if="pages > 1" type="button" :disabled="activePage === 0" @click="page = activePage - 1">上一页</button><span v-if="pages > 1">{{ activePage + 1 }} / {{ pages }}</span><button v-if="pages > 1" type="button" :disabled="activePage + 1 >= pages" @click="page = activePage + 1">下一页</button></div></template>
    <p class="help">最多 20 个系列、共 20,000 个数据点。Y 留空表示缺失。数值轴保留 X 的实际间隔，类别轴按标签等距排列。</p>
  </div>
</template>
<style scoped>
.chart-editor { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-4); min-width: 0; }.chart-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }.chart-fields input, .point input { width: 100%; }.from-table { border-block: 1px solid var(--border); padding: var(--space-3) 0; }.from-table summary { cursor: pointer; font-weight: 500; }.from-table > div { padding-top: var(--space-4); }.column-options { display: flex; flex-wrap: wrap; gap: var(--space-3); border: 0; padding: 0; }.column-options label { flex-direction: row; align-items: center; }.column-options input { width: 16px; min-height: auto; }.series-tools { display: flex; align-items: end; flex-wrap: wrap; gap: var(--control-gap); }.series-tools label { flex: 1; min-width: 150px; }.series-tools span { color: var(--muted); font-size: 12px; }.point { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)) auto; gap: var(--space-2); align-items: end; }.points { display: grid; gap: var(--space-2); }.help { margin: 0; }@media(max-width: 600px) { .chart-fields { grid-template-columns: minmax(0, 1fr); } }
</style>
