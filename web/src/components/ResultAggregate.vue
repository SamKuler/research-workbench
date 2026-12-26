<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui';
import { Plus, Trash2, X } from 'lucide-vue-next';
import { api, post, ApiError } from '../lib/api';
import { useResultDraft } from '../lib/useResultDraft';
import type { Result } from '../lib/types';
import AppSelect from './ui/AppSelect.vue';
const props = defineProps<{ open: boolean; resultId: string; revision?: number; outputResultId?: string }>();
const emit = defineEmits<{ 'update:open': [value: boolean]; saved: [value: Result] }>();
import type { TableColumn as Column } from '../lib/resultTypes';
type Aggregation = { column: string; op: string; as: string };
const source = ref<Result>(), columns = ref<Column[]>([]), groupBy = ref<string[]>([]), aggregations = ref<Aggregation[]>([]), title = ref(''), key = ref(''), loading = ref(false), saving = ref(false), error = ref('');
const output = ref<Result>(), expectedRevision = ref(0), conflict = ref(false);
let generation = 0;
const ops = [{ value: 'count', label: '有效样本数' }, { value: 'mean', label: '均值' }, { value: 'std', label: '样本标准差' }, { value: 'min', label: '最小值' }, { value: 'max', label: '最大值' }, { value: 'sum', label: '总和' }, { value: 'median', label: '中位数' }, { value: 'rate', label: '比例' }, { value: 'ci95_low', label: '95% 置信区间下界' }, { value: 'ci95_high', label: '95% 置信区间上界' }];
const columnOptions = computed(() => columns.value.map(column => ({ value: column.key, label: column.label || column.key })));
const recipeDraft = () => JSON.stringify([title.value, key.value, groupBy.value, aggregations.value]);
let initialDraft = '';
const canDiscard = useResultDraft(saving, () => !!source.value && initialDraft !== recipeDraft());
function operationOptions(key: string) {
  const type = columns.value.find(column => column.key === key)?.type;
  return ops.map(op => ({ ...op, disabled: op.value !== 'count' && type !== 'number' && !(type === 'boolean' && op.value === 'rate') }));
}
function changeColumn(row: Aggregation, value: string) {
  row.column = value;
  if (operationOptions(value).find(op => op.value === row.op)?.disabled) row.op = 'count';
}
async function load() {
  const request = ++generation;
  source.value = undefined; error.value = ''; loading.value = true; conflict.value = false;
  try {
    let sourceId = props.resultId;
    let recipe: { group_by: string[]; aggregations: Aggregation[] } | undefined;
    if (props.outputResultId) {
      const current = await api<Result>(`/results/${encodeURIComponent(props.outputResultId)}`);
      if (request !== generation) return;
      const lineage = current.source_config.lineage as { result_id: string; recipe: typeof recipe } | undefined;
      if (!lineage?.result_id || !lineage.recipe) throw new Error('此结果缺少来源配方，请从数据表重新生成统计。');
      output.value = current; expectedRevision.value = current.revision; sourceId = lineage.result_id; recipe = lineage.recipe;
    }
    const result = await api<Result>(`/results/${encodeURIComponent(sourceId)}${!props.outputResultId && props.revision ? `?revision=${props.revision}` : ''}`);
    if (request !== generation) return;
    if (result.kind !== 'table') throw new Error('分组统计需要数据表结果。');
    source.value = result; columns.value = (result.payload as { columns: Column[] }).columns;
    title.value = output.value?.title ?? `${result.title} · 统计`; key.value = output.value?.key ?? `${result.key}_aggregate`;
    groupBy.value = recipe?.group_by ?? [];
    const column = columns.value.find(column => column.type === 'number') ?? columns.value[0];
    aggregations.value = recipe?.aggregations ?? (column ? [{ column: column.key, op: 'count', as: 'n' }, ...(column.type === 'number' ? [{ column: column.key, op: 'mean', as: 'mean' }] : [])] : []);
    initialDraft = recipeDraft();
  } catch (reason) { if (request === generation) error.value = reason instanceof Error ? reason.message : '读取数据表失败'; }
  finally { if (request === generation) loading.value = false; }
}
function close(value: boolean) { if (value || canDiscard()) emit('update:open', value); }
async function save() {
  if (saving.value || !source.value) return;
  const request = generation;
  saving.value = true; error.value = '';
  try {
    const names = aggregations.value.map(row => row.as.trim());
    if (!names.length || names.some(name => !name) || new Set([...groupBy.value, ...names]).size !== groupBy.value.length + names.length) throw new Error('请填写各统计列名称，并保持与分组列、其它统计列各不相同。');
    const result = await post<Result>(`/results/${encodeURIComponent(source.value.id)}/aggregate`, { revision: source.value.revision, key: key.value.trim(), title: title.value.trim(), group_by: groupBy.value, aggregations: aggregations.value.map(row => ({ ...row, as: row.as.trim() })), expected_revision: expectedRevision.value });
    if (request !== generation) return;
    emit('saved', result); emit('update:open', false);
  } catch (reason) {
    if (request !== generation) return;
    conflict.value = reason instanceof ApiError && reason.status === 409;
    error.value = conflict.value ? props.outputResultId ? '统计结果已有新版本，当前配方已保留。请核对输出基线后重试。' : '此运行已存在同标识结果。统计配方已保留，请换一个结果标识后保存。' : reason instanceof ApiError && reason.status === 403 ? '当前账号无权整理此来源运行。实验执行者可整理自己的运行；项目管理员或研究协作者可管理项目结果。' : reason instanceof Error ? reason.message : '统计失败，请重试。';
  } finally { if (request === generation) saving.value = false; }
}
async function acceptLatestOutput() {
  if (!props.outputResultId || saving.value) return;
  const request = generation;
  loading.value = true;
  try {
    const current = await api<Result>(`/results/${encodeURIComponent(props.outputResultId)}`);
    if (request !== generation) return;
    if (current.source_config.lineage == null) throw new Error('最新版本已改为手动表格。请从来源数据表重新生成统计。');
    if (title.value === output.value?.title) title.value = current.title;
    output.value = current; expectedRevision.value = current.revision; conflict.value = false; error.value = '';
  } catch (reason) { if (request === generation) error.value = reason instanceof Error ? reason.message : '读取输出版本失败'; }
  finally { if (request === generation) loading.value = false; }
}
watch(() => [props.resultId, props.revision, props.outputResultId], load, { immediate: true });
onBeforeUnmount(() => generation++);
</script>
<template>
  <DialogRoot :open="open" @update:open="close"><DialogPortal><DialogOverlay class="aggregate-overlay" /><DialogContent class="aggregate-dialog" @escape-key-down="saving && $event.preventDefault()" @interact-outside="$event.preventDefault()">
    <header class="aggregate-heading"><div><DialogTitle class="dialog-title">{{ outputResultId ? '重新计算统计结果' : '生成分组统计' }}</DialogTitle><DialogDescription>从数据表的固定版本计算，生成一份保留来源与配方的新结果。</DialogDescription></div><DialogClose class="icon-button" aria-label="关闭分组统计" :disabled="saving"><X :size="18" /></DialogClose></header>
    <form @submit.prevent="save"><div class="aggregate-body" :aria-busy="loading || saving"><p v-if="loading" role="status">正在读取完整数据表…</p><fieldset v-if="source" :disabled="saving" class="aggregate-fields">
      <p class="help">本次来源：{{ source.title }} · v{{ source.revision }}<template v-if="output">；输出基线：{{ output.title }} · v{{ expectedRevision }}</template></p>
      <div class="aggregate-grid"><label>统计结果标题<input v-model="title" required maxlength="300" /></label><label>{{ outputResultId ? '结果标识' : '新结果标识' }}<input v-model="key" required maxlength="200" :disabled="!!outputResultId" /></label></div>
      <fieldset class="group-columns"><legend>分组列 <span>（留空时汇总整张表）</span></legend><label v-for="column in columns" :key="column.key"><input v-model="groupBy" type="checkbox" :value="column.key" />{{ column.label || column.key }}</label></fieldset>
      <div class="recipes"><div v-for="(row, index) in aggregations" :key="index" class="recipe"><label>数据列<AppSelect :model-value="row.column" :options="columnOptions" @update:model-value="changeColumn(row, $event)" /></label><label>统计方法<AppSelect v-model="row.op" :options="operationOptions(row.column)" /></label><label>输出列名<input v-model="row.as" required /></label><button type="button" :aria-label="`删除统计列 ${row.as || index + 1}`" @click="aggregations.splice(index, 1)"><Trash2 :size="15" /></button></div><button type="button" :disabled="!columns.length" @click="aggregations.push({ column: columns[0]!.key, op: 'count', as: `stat_${aggregations.length + 1}` })"><Plus :size="15" />添加统计列</button></div>
      <div class="statistics-notes"><p>缺失值会被跳过；“有效样本数”统计各列的非缺失数量。建议保留样本数列，方便解释结果。</p><p>标准差采用样本标准差；95% 区间采用 Student-t 均值置信区间。少于 2 个有效样本时，标准差与区间返回缺失。</p><p>比例接受布尔值或 0、1，结果范围为 0–1；其他数值会报错。均值、标准差和置信区间沿用输入数值的单位。</p></div>
    </fieldset><p v-if="error" class="error" role="alert">{{ error }} <button v-if="!source" type="button" :disabled="loading" @click="load">重试</button></p><button v-if="conflict && outputResultId" type="button" :disabled="loading || saving" @click="acceptLatestOutput">保留配方，以最新输出版本为基础继续</button></div><footer class="aggregate-footer"><span>生成结果归属于来源运行。</span><button type="submit" class="primary" :disabled="loading || saving || !source || !aggregations.length || !title.trim() || !key.trim() || (conflict && !!outputResultId)">{{ saving ? '正在计算…' : outputResultId ? '保存重算版本' : '生成统计结果' }}</button></footer></form>
  </DialogContent></DialogPortal></DialogRoot>
</template>
<style scoped>
.aggregate-overlay { position: fixed; inset: 0; z-index: 120; background: rgb(20 28 36 / 32%); }.aggregate-dialog { position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%); z-index: 121; width: min(820px, calc(100vw - 32px)); max-height: calc(100dvh - 32px); display: flex; flex-direction: column; background: var(--surface); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }.aggregate-heading { display: flex; align-items: start; justify-content: space-between; gap: var(--space-4); padding: var(--panel-padding); border-bottom: 1px solid var(--border); }.aggregate-heading h2 { margin: 0 0 var(--space-2); }.aggregate-heading p { margin: 0; color: var(--muted); font-size: 13px; }.aggregate-dialog form { display: flex; flex-direction: column; min-height: 0; }.aggregate-body { overflow: auto; padding: var(--panel-padding); }.aggregate-fields { display: grid; gap: var(--space-4); padding: 0; border: 0; min-width: 0; margin: 0; }.aggregate-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-4); }input { width: 100%; }.group-columns { border: 0; padding: 0; display: flex; flex-wrap: wrap; gap: var(--space-3); }.group-columns legend { font-weight: 500; margin-bottom: var(--space-3); }.group-columns legend span { color: var(--muted); font-size: 12px; font-weight: 400; }.group-columns label { flex-direction: row; align-items: center; }.group-columns input { width: 16px; min-height: auto; }.recipes { display: grid; gap: var(--space-3); }.recipes > button { justify-self: start; }.recipe { display: grid; grid-template-columns: 1fr 1.2fr 1fr auto; gap: var(--space-2); align-items: end; }.recipe label { min-width: 0; }.statistics-notes { padding: var(--space-3); background: var(--canvas); color: var(--muted); font-size: 12px; line-height: 1.6; }.statistics-notes p { margin: 0 0 var(--space-2); }.statistics-notes p:last-child { margin: 0; }.help { margin: 0; }.aggregate-footer { display: flex; align-items: center; justify-content: space-between; gap: var(--control-gap); padding: var(--space-4) var(--panel-padding); border-top: 1px solid var(--border); }.aggregate-footer span { color: var(--muted); font-size: 12px; }@media(max-width: 600px) { .aggregate-grid { grid-template-columns: 1fr; }.recipe { grid-template-columns: repeat(2, minmax(0, 1fr)); border-bottom: 1px solid var(--border); padding-bottom: var(--space-3); }.recipe > button { justify-self: start; }.aggregate-footer { flex-direction: column; align-items: stretch; } }
</style>
