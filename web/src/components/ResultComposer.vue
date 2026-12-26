<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui';
import { X, Plus, Trash2 } from 'lucide-vue-next';
import { api, patch, post, ApiError, statusNames } from '../lib/api';
import { useResultDraft } from '../lib/useResultDraft';
import type { Result, Run, Artifact } from '../lib/types';
import type { TablePayload as Table, ChartPayload as Chart, MetricsPayload, TextPayload, AttachmentPayload } from '../lib/resultTypes';
import AppSelect from './ui/AppSelect.vue';
import ResultTableEditor from './ResultTableEditor.vue';
import ResultChartEditor from './ResultChartEditor.vue';
import ResultCard from './ResultCard.vue';
import ResultMetadataEditor from './ResultMetadataEditor.vue';

type Kind = 'metrics' | 'table' | 'chart' | 'text' | 'image' | 'file';
type Metric = { name: string; value: string | number; unit: string; direction: 'maximize' | 'minimize' | 'none' };
const props = defineProps<{ open: boolean; projectId: string; runs: Run[]; initialRunId?: string; resultId?: string }>();
const emit = defineEmits<{ 'update:open': [value: boolean]; saved: [value: Result] }>();
const kinds = [{ value: 'metrics', label: '指标' }, { value: 'table', label: '数据表' }, { value: 'chart', label: '图表' }, { value: 'text', label: '文本' }, { value: 'image', label: '图片' }, { value: 'file', label: '文件' }] as const;
const kind = ref<Kind>('metrics'), title = ref(''), key = ref(''), runId = ref(''), expectedRevision = ref(0), source = ref<Result>();
const metrics = ref<Metric[]>([{ name: '', value: '', unit: '', direction: 'none' }]);
const table = ref<Table>({ columns: [{ key: 'value', type: 'number' }], rows: [{ value: null }] });
const chart = ref<Chart>({ chart_type: 'line', series: [{ name: '系列 1', points: [{ x: 0, y: null }] }] });
const text = ref(''), format = ref<'plain' | 'markdown'>('plain'), caption = ref(''), artifactId = ref(''), attachmentName = ref(''), attachment = ref<File>(), importFile = ref<File>(), tableMode = ref('edit');
const loading = ref(false), saving = ref(false), error = ref(''), conflict = ref(false), showLatest = ref(false), metadata = ref<Record<string, unknown>>({});
const reviewedResult = ref<Result>();
let generation = 0;
const runOptions = computed(() => props.runs.map(run => ({ value: run.id, label: `${run.name} · ${statusNames[run.status] || run.status}` })));
const busy = computed(() => loading.value || saving.value);
const canSave = computed(() => runId.value && title.value.trim() && key.value.trim() && !busy.value && (!props.resultId || (source.value && !conflict.value)));
function problem(reason: unknown) {
  if (reason instanceof ApiError && reason.status === 409) { conflict.value = true; return '此结果已有新版本，或这个标识已被使用。当前草稿已保留，请核对最新结果后再保存。'; }
  if (reason instanceof ApiError && reason.status === 403) return '当前账号无法为此运行保存结果。实验执行者可整理自己创建的运行；项目管理员或研究协作者可管理项目结果。草稿已保留。';
  return reason instanceof Error ? reason.message : '保存失败，草稿已保留，请重试。';
}
function metadataOf(result?: Result) {
  return (result?.source_config.metadata as Record<string, unknown>) ?? {};
}
function metadataChanges() {
  const before = metadataOf(source.value);
  const changes = Object.fromEntries(Object.entries(metadata.value).filter(([key, value]) =>
    JSON.stringify(value) !== JSON.stringify(before[key])));
  for (const key of ['limitations', 'case_notes']) {
    if (Array.isArray(changes[key])) changes[key] = changes[key].filter(line => typeof line !== 'string' || line.trim());
  }
  return changes;
}
function metricRows(values: MetricsPayload): Metric[] {
  return Object.entries(values.values).map(([name, value]) => ({
    name, value: value == null ? '' : String(value), unit: values.units?.[name] ?? '', direction: values.directions?.[name] ?? 'none',
  }));
}
function loadPayload(result: Result) {
  const data = result.payload;
  if (result.kind === 'metrics') metrics.value = metricRows(data as MetricsPayload);
  if (result.kind === 'table') table.value = data as Table;
  if (result.kind === 'chart') chart.value = data as Chart;
  if (result.kind === 'text') { const value = data as TextPayload; text.value = value.text; format.value = value.format ?? 'plain'; }
  if (result.kind === 'image' || result.kind === 'file') { const value = data as AttachmentPayload; artifactId.value = value.artifact_id; caption.value = value.caption ?? ''; attachmentName.value = value.artifact?.name ?? value.artifact_id; }
}
function payloadChanged(result: Result) {
  const data = result.payload;
  if (result.kind === 'metrics') return JSON.stringify(metrics.value) !== JSON.stringify(metricRows(data as MetricsPayload));
  if (result.kind === 'table') return tableMode.value === 'import' || table.value !== data;
  if (result.kind === 'chart') return chart.value !== data;
  if (result.kind === 'text') return text.value !== (data as TextPayload).text || format.value !== ((data as TextPayload).format ?? 'plain');
  return !!attachment.value || caption.value !== ((data as AttachmentPayload).caption ?? '');
}
function newDraft() {
  return JSON.stringify([title.value, key.value, runId.value, kind.value, metadata.value, metrics.value,
    table.value, chart.value, text.value, format.value, caption.value]);
}
let initialDraft = '';
const pendingInput = ref(false);
const canDiscard = useResultDraft(saving, () => {
  if (pendingInput.value || attachment.value || importFile.value) return true;
  if (!props.resultId) return newDraft() !== initialDraft;
  const original = source.value;
  return !!original && (title.value !== original.title || Object.keys(metadataChanges()).length > 0 || payloadChanged(original));
});
async function load() {
  if (!props.open) return;
  const request = ++generation;
  loading.value = true; error.value = ''; source.value = undefined; conflict.value = false; showLatest.value = false;
  if (!props.resultId) {
    const initial = props.initialRunId ? props.runs.find(run => run.id === props.initialRunId) : props.runs[0];
    runId.value = initial?.id ?? '';
    initialDraft = newDraft();
    loading.value = false;
    return;
  }
  try {
    const result = await api<Result>(`/results/${encodeURIComponent(props.resultId)}`);
    if (request !== generation) return;
    source.value = result; title.value = result.title; key.value = result.key; runId.value = result.run_id; expectedRevision.value = result.revision; kind.value = result.kind as Kind;
    metadata.value = metadataOf(result);
    loadPayload(result);
  } catch (reason) { if (request === generation) error.value = problem(reason); }
  finally { if (request === generation) loading.value = false; }
}
function close(open: boolean) { if (open || canDiscard()) emit('update:open', open); }
function selectFile(event: Event, importing = false) {
  const file = (event.target as HTMLInputElement).files?.[0];
  if (importing) { importFile.value = file; return; }
  attachment.value = file;
  if (file) { artifactId.value = ''; attachmentName.value = file.name; }
}
function tablePayload(): Table {
  return { columns: table.value.columns.map(column => ({ ...column, label: column.label?.trim() || undefined })), rows: table.value.rows.map((row, index) => Object.fromEntries(table.value.columns.map(column => {
    const value = row[column.key];
    if (value == null || (column.type !== 'string' && value === '')) return [column.key, null];
    if (column.type === 'string') return [column.key, String(value)];
    if (column.type === 'boolean') {
      if (typeof value === 'boolean') return [column.key, value];
      if (value === 'true' || value === 'false') return [column.key, value === 'true'];
      throw new Error(`第 ${index + 1} 行 ${column.key} 需填写 true、false 或缺失。`);
    }
    const number = typeof value === 'boolean' ? NaN : Number(value);
    if (!Number.isFinite(number)) throw new Error(`第 ${index + 1} 行 ${column.key} 需填写有限数值。`);
    return [column.key, number];
  }))) };
}
function payload(): Record<string, unknown> {
  if (kind.value === 'metrics') {
    if (!metrics.value.length) throw new Error('请添加至少一个指标。');
    const names = metrics.value.map(row => row.name.trim());
    if (names.some(name => !name) || new Set(names).size !== names.length) throw new Error('每个指标需要独立的名称。');
    return {
      values: Object.fromEntries(metrics.value.map((row, index) => { const value = String(row.value).trim() === '' ? null : Number(row.value); if (value != null && !Number.isFinite(value)) throw new Error(`${names[index]} 需填写有限数值。`); return [names[index], value]; })),
      units: Object.fromEntries(metrics.value.filter(row => row.unit.trim()).map(row => [row.name.trim(), row.unit.trim()])),
      directions: Object.fromEntries(metrics.value.map(row => [row.name.trim(), row.direction])),
    };
  }
  if (kind.value === 'table') return { ...tablePayload() };
  if (kind.value === 'chart') {
    if (!chart.value.series.length || chart.value.series.some(series => !series.points.length)) throw new Error('请为每个图表系列添加数据点。');
    for (const series of chart.value.series) for (const point of series.points) {
      if (typeof point.x === 'number' ? !Number.isFinite(point.x) : !point.x.trim()) throw new Error('每个数据点需要有效的 X 值。');
      if (point.y != null && !Number.isFinite(point.y)) throw new Error('Y 值需填写有限数值，或留空表示缺失。');
    }
    return { ...chart.value };
  }
  if (kind.value === 'text') return { text: text.value, format: format.value };
  if (!artifactId.value) throw new Error('请选择需要上传的文件。');
  return { artifact_id: artifactId.value, caption: caption.value };
}
function acceptLatestBase() {
  if (!reviewedResult.value) return;
  const latest = reviewedResult.value;
  if (title.value === source.value?.title) title.value = latest.title;
  if (source.value && !payloadChanged(source.value)) loadPayload(latest);
  metadata.value = { ...metadataOf(latest), ...metadataChanges() };
  expectedRevision.value = latest.revision;
  source.value = latest;
  conflict.value = false; error.value = ''; showLatest.value = false;
}
async function save() {
  if (!canSave.value) return;
  const request = generation;
  saving.value = true; error.value = ''; conflict.value = false;
  try {
    let result: Result;
    const changes = metadataChanges();
    const fields = Object.keys(changes).length ? { ...metadataOf(source.value), ...changes } : undefined;
    if (source.value && !payloadChanged(source.value)) {
      result = await patch<Result>(`/results/${encodeURIComponent(source.value.id)}`, {
        expected_revision: expectedRevision.value, metadata: changes,
        ...(title.value.trim() !== source.value.title && { title: title.value.trim() }),
      });
    } else if (kind.value === 'table' && tableMode.value === 'import') {
      if (!importFile.value) throw new Error('请选择 CSV 或 JSON 数据文件。');
      const form = new FormData(); form.append('file', importFile.value); form.append('key', key.value.trim()); form.append('title', title.value.trim()); form.append('expected_revision', String(expectedRevision.value));
      if (fields) form.append('metadata', JSON.stringify(fields));
      result = await api<Result>(`/runs/${encodeURIComponent(runId.value)}/results/import`, { method: 'POST', body: form });
    } else {
      if ((kind.value === 'image' || kind.value === 'file') && attachment.value && !artifactId.value) {
        if (attachment.value.size > (kind.value === 'image' ? 20 : 50) * 1024 * 1024) throw new Error(`附件大小上限为 ${kind.value === 'image' ? 20 : 50} MiB，请选择更小的文件。`);
        const form = new FormData(); form.append('project_id', props.projectId); form.append('run_id', runId.value); form.append('file', attachment.value);
        const artifact = await api<Artifact>('/artifacts', { method: 'POST', body: form });
        if (request !== generation) return;
        artifactId.value = artifact.id; attachmentName.value = artifact.name;
      }
      result = await post<Result>(`/runs/${encodeURIComponent(runId.value)}/results`, { key: key.value.trim(), title: title.value.trim(), kind: kind.value, payload: payload(), metadata: fields, expected_revision: expectedRevision.value });
    }
    if (request !== generation) return;
    emit('saved', result); emit('update:open', false);
  } catch (reason) { if (request === generation) error.value = problem(reason); }
  finally { if (request === generation) saving.value = false; }
}
watch(() => [props.resultId, props.projectId], load, { immediate: true });
watch(() => props.open, open => { if (!open) generation++; });
onBeforeUnmount(() => generation++);
</script>
<template>
  <DialogRoot :open="open" @update:open="close"><DialogPortal><DialogOverlay class="result-form-overlay" /><DialogContent class="result-form-dialog" @escape-key-down="saving && $event.preventDefault()" @interact-outside="$event.preventDefault()">
    <header class="result-form-heading"><div><DialogTitle class="dialog-title">{{ resultId ? '更新结果' : '添加实验结果' }}</DialogTitle><DialogDescription>将实验产物归入已有运行，保存后可在研究材料中引用。</DialogDescription></div><DialogClose class="icon-button" :disabled="saving" aria-label="关闭结果编辑"><X :size="18" /></DialogClose></header>
    <form class="result-form" @submit.prevent="save"><div class="result-form-body" :aria-busy="busy">
      <p v-if="loading" role="status">正在读取完整结果…</p>
      <template v-if="!resultId || source"><fieldset :disabled="busy" class="result-fields">
        <div class="identity-fields"><label>结果标题<input v-model="title" required maxlength="300" /></label><label>结果标识<input v-model="key" required maxlength="200" :disabled="!!resultId" placeholder="例如 ablation_summary" /></label></div>
        <p v-if="!resultId" class="help">同一次运行中的结果标识需唯一。系统保留 summary 和 metric: 前缀。</p>
        <div class="identity-fields"><label>归属运行<AppSelect v-model="runId" aria-label="归属运行" :options="runOptions" required :disabled="!!resultId || !!artifactId" /></label><label>结果类型<AppSelect v-model="kind" aria-label="结果类型" :options="kinds" :disabled="!!resultId" /></label></div>
        <p v-if="!runs.length" class="help">先接入一次实验运行，再整理结果。<RouterLink :to="`/projects/${projectId}/runs`">查看实验接入</RouterLink></p>
        <ResultMetadataEditor v-model="metadata" @pending="pendingInput = $event" />
        <p v-if="source?.source_config.lineage" class="help">修改标题、说明和来源会保留统计配方。改动表格数据后，新版本将转为手动表格，原配方保留在历史版本中。</p>
        <div v-if="kind === 'metrics'" class="metric-editor"><div v-for="(row, index) in metrics" :key="index" class="metric-row"><label>指标名称<input v-model="row.name" required /></label><label>数值<input v-model="row.value" type="number" step="any" placeholder="缺失" /></label><label>单位<input v-model="row.unit" placeholder="例如 %、秒" /></label><label>优化方向<AppSelect v-model="row.direction" :options="[{ value: 'none', label: '无方向' }, { value: 'maximize', label: '越大越好' }, { value: 'minimize', label: '越小越好' }]" /></label><button type="button" :aria-label="`删除指标 ${row.name || index + 1}`" @click="metrics.splice(index, 1)"><Trash2 :size="15" /></button></div><button type="button" @click="metrics.push({ name: '', value: '', unit: '', direction: 'none' })"><Plus :size="15" />添加指标</button><p class="help">数值留空表示缺失。百分数请填写实际展示值，例如 92.5，并将单位设为 %。</p></div>
        <template v-if="kind === 'table'"><label>录入方式<AppSelect v-model="tableMode" :options="[{ value: 'edit', label: '编辑单元格' }, { value: 'import', label: '导入 CSV / JSON' }]" /></label><ResultTableEditor v-if="tableMode === 'edit'" v-model="table" @pending="pendingInput = $event" /><template v-else><label>数据文件<input type="file" accept=".csv,.json,text/csv,application/json" @change="selectFile($event, true)" /></label><p class="help">CSV 使用 UTF-8 编码、首行列名。JSON 支持对象数组或包含 columns、rows 的数据表。保存时由服务端解析并检查列类型。最多 10,000 行、100 列、250,000 个单元格。</p><p v-if="resultId" class="help">导入内容会成为此结果的新版本，历史版本继续保留。</p></template></template>
        <ResultChartEditor v-if="kind === 'chart'" v-model="chart" :project-id="projectId" @source="metadata = { ...metadata, table_source: $event }" />
        <template v-if="kind === 'text'"><label>文本格式<AppSelect v-model="format" :options="[{ value: 'plain', label: '纯文本' }, { value: 'markdown', label: 'Markdown' }]" /></label><label>正文<textarea v-model="text" rows="14" required /></label></template>
        <template v-if="kind === 'image' || kind === 'file'"><p v-if="attachmentName" class="help">{{ artifactId ? '当前附件' : '待上传' }}：{{ attachmentName }}</p><label>{{ artifactId ? '替换附件' : '上传附件' }}<input type="file" :accept="kind === 'image' ? 'image/png,image/jpeg' : undefined" @change="selectFile($event)" /></label><p class="help">{{ kind === 'image' ? '支持 PNG、JPEG 图片。' : '文件以下载附件保存。' }}单个附件上限 {{ kind === 'image' ? 20 : 50 }} MiB。</p><label>说明<textarea v-model="caption" rows="3" /></label></template>
      </fieldset></template>
      <p v-if="error" class="error" role="alert">{{ error }} <button v-if="resultId && !source" type="button" :disabled="busy" @click="load">重试读取</button></p>
      <div v-if="conflict && resultId" class="conflict-actions">
        <button type="button" @click="showLatest = !showLatest">{{ showLatest ? '收起最新结果' : '查看最新结果' }}</button>
        <template v-if="showLatest">
          <ResultCard :result-id="resultId" :project-id="projectId" :auto-refresh="false" :allow-version-selection="false" @loaded="reviewedResult = $event" />
          <button v-if="reviewedResult" type="button" @click="acceptLatestBase">保留草稿，基于 v{{ reviewedResult.revision }} 继续</button>
        </template>
      </div>
    </div><footer class="result-form-footer"><span>{{ resultId ? `基于 v${expectedRevision}` : '保存到所选运行' }}</span><button type="submit" class="primary" :disabled="!canSave">{{ saving ? '正在保存…' : resultId ? '保存新版本' : '保存结果' }}</button></footer></form>
  </DialogContent></DialogPortal></DialogRoot>
</template>
<style scoped>
.result-form-overlay { position: fixed; inset: 0; z-index: 120; background: rgb(20 28 36 / 32%); }
.result-form-dialog { position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%); z-index: 121; width: min(940px, calc(100vw - 32px)); max-height: calc(100dvh - 32px); display: flex; flex-direction: column; background: var(--surface); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }
.result-form-heading { display: flex; align-items: start; justify-content: space-between; gap: var(--space-4); padding: var(--panel-padding); border-bottom: 1px solid var(--border); }
.result-form-heading h2 { margin: 0 0 var(--space-2); }
.result-form-heading p { margin: 0; color: var(--muted); font-size: 13px; }
.result-form { display: flex; flex-direction: column; min-height: 0; }
.result-form-body { overflow: auto; overscroll-behavior: contain; padding: var(--panel-padding); }
.result-fields { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-4); margin: 0; padding: 0; border: 0; min-width: 0; }
.identity-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-4); }input, textarea { width: 100%; }
.help { margin: 0; }
.metric-editor { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-3); }
.metric-editor > button { justify-self: start; }
.metric-row { display: grid; grid-template-columns: 1.2fr 1fr .8fr 1.2fr auto; align-items: end; gap: var(--space-2); }
.metric-row label { min-width: 0; }
.metric-row > button { align-self: end; }
.conflict-actions { display: flex; gap: var(--space-2); flex-wrap: wrap; }
.conflict-actions :deep(.result-card) { width: 100%; }
.result-form-footer { flex-shrink: 0; padding: var(--space-4) var(--panel-padding); border-top: 1px solid var(--border); display: flex; gap: var(--control-gap); justify-content: space-between; align-items: center; }
.result-form-footer span { font-size: 12px; color: var(--muted); }
@media(max-width: 600px) { .identity-fields { grid-template-columns: minmax(0, 1fr); }
.metric-row { grid-template-columns: repeat(2, minmax(0, 1fr)); border-bottom: 1px solid var(--border); padding-bottom: var(--space-4); }
.metric-row > button { justify-self: start; }
.result-form-footer { flex-wrap: wrap; gap: 6px; } }
</style>
