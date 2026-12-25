<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui';
import { X } from 'lucide-vue-next';
import { api, ApiError, patch, post } from '../lib/api';
import type { Experiment, Task, Milestone } from '../lib/types';
import AppSelect from './ui/AppSelect.vue';
const props = defineProps<{ projectId: string; open: boolean; parent?: Experiment; experiment?: Experiment }>();
const emit = defineEmits<{ 'update:open': [value: boolean]; saved: [value: Experiment] }>();
const empty = () => ({ title: '', description: '', config: '{}', task_id: '', milestone_id: '', budget_usd: '' as number | string, budget_cny: '' as number | string, target_runs: 1, due_at: '' });
const form = ref(empty()), baseline = ref(''), saving = ref(false), error = ref(''), optionsError = ref('');
const tasks = ref<Task[]>([]), milestones = ref<Milestone[]>([]), optionsLoading = ref(false), optionsLoaded = ref(false);
const isChild = computed(() => !!(props.parent || props.experiment?.parent_id));
const title = computed(() => `${props.experiment ? '编辑' : '新建'}${isChild.value ? '子实验' : '实验'}`);
const dirty = computed(() => props.open && JSON.stringify(form.value) !== baseline.value);
let generation = 0;
const missingLinkLabel = (name: string) => `原关联${name}${optionsLoading.value ? '（读取中…）' : optionsError.value ? '（读取失败）' : optionsLoaded.value ? '（已移至回收站）' : ''}`;
const taskOptions = computed(() => [{ value: '', label: '暂不关联' }, ...tasks.value.map(row => ({ value: row.id, label: row.title })), ...(form.value.task_id && !tasks.value.some(row => row.id === form.value.task_id) ? [{ value: form.value.task_id, label: missingLinkLabel('任务') }] : [])]);
const milestoneOptions = computed(() => [{ value: '', label: '暂不关联' }, ...milestones.value.map(row => ({ value: row.id, label: row.title })), ...(form.value.milestone_id && !milestones.value.some(row => row.id === form.value.milestone_id) ? [{ value: form.value.milestone_id, label: missingLinkLabel('里程碑') }] : [])]);
async function loadOptions() {
  const seq = generation; optionsLoading.value = true; optionsError.value = '';
  try {
    const [t, m] = await Promise.all([api<Task[]>(`/tasks?project_id=${props.projectId}`), api<Milestone[]>(`/milestones?project_id=${props.projectId}`)]);
    if (seq === generation) { tasks.value = t; milestones.value = m; optionsLoaded.value = true; optionsError.value = ''; }
  } catch (cause) { if (seq === generation) optionsError.value = cause instanceof Error ? cause.message : '关联选项读取失败'; }
  finally { if (seq === generation) optionsLoading.value = false; }
}
function localTime(value: string | null) {
  if (!value) return '';
  const date = new Date(value); return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
watch([() => props.open, () => props.projectId, () => props.experiment?.id, () => props.parent?.id], () => {
  generation++;
  if (!props.open) return;
  const row = props.experiment;
  form.value = row ? { title: row.title, description: row.description, config: JSON.stringify(row.config, null, 2), task_id: row.task_id || '', milestone_id: row.milestone_id || '', budget_usd: row.budget_usd ?? '', budget_cny: row.budget_cny ?? '', target_runs: row.target_runs, due_at: localTime(row.due_at) } : empty();
  baseline.value = JSON.stringify(form.value); saving.value = false; error.value = ''; tasks.value = []; milestones.value = []; optionsLoaded.value = false;
  void loadOptions();
}, { immediate: true });
function mayLeave() { return !saving.value && (!dirty.value || window.confirm('实验修改尚未保存，是否放弃？')); }
function close(value: boolean) { if (value || mayLeave()) emit('update:open', value); }
onBeforeRouteLeave(mayLeave); onBeforeRouteUpdate(mayLeave);
const unload = (event: BeforeUnloadEvent) => { if (dirty.value) { event.preventDefault(); event.returnValue = ''; } };
window.addEventListener('beforeunload', unload);
onBeforeUnmount(() => { generation++; window.removeEventListener('beforeunload', unload); });
async function save() {
  if (saving.value) return;
  const seq = generation; error.value = '';
  try {
    const config: unknown = JSON.parse(form.value.config);
    if (!config || typeof config !== 'object' || Array.isArray(config)) throw new Error('配置请填写 JSON 对象。');
    const body = { title: form.value.title.trim(), description: form.value.description, config, task_id: form.value.task_id || null, milestone_id: form.value.milestone_id || null, budget_usd: form.value.budget_usd === '' ? null : Number(form.value.budget_usd), budget_cny: form.value.budget_cny === '' ? null : Number(form.value.budget_cny), target_runs: Number(form.value.target_runs), due_at: form.value.due_at ? new Date(form.value.due_at).toISOString() : null };
    saving.value = true;
    const original = JSON.parse(baseline.value);
    const changes = Object.fromEntries(Object.entries(body).filter(([key]) => form.value[key as keyof typeof form.value] !== original[key]));
    const row = props.experiment ? await patch<Experiment>(`/experiments/${props.experiment.id}`, { ...changes, version: props.experiment.version }) : await post<Experiment>('/experiments', { ...body, project_id: props.projectId, parent_id: props.parent?.id ?? null });
    if (seq !== generation) return;
    baseline.value = JSON.stringify(form.value); emit('saved', row); emit('update:open', false);
  } catch (cause) { if (seq === generation) error.value = cause instanceof ApiError && cause.status === 409 ? '实验已被其他成员修改。请关闭后刷新，再合并本次修改。' : cause instanceof Error ? cause.message : '保存失败，请重试。'; }
  finally { if (seq === generation) saving.value = false; }
}
</script>
<template>
  <DialogRoot :open="open" @update:open="close"><DialogPortal><DialogOverlay class="experiment-overlay" /><DialogContent class="experiment-dialog">
    <header><div><DialogTitle class="dialog-title">{{ title }}</DialogTitle><DialogDescription>{{ parent ? `所属实验：${parent.title}` : '实验目标、执行安排与配置' }}</DialogDescription></div><DialogClose class="icon-button" aria-label="关闭实验编辑" :disabled="saving"><X :size="18" /></DialogClose></header>
    <form @submit.prevent="save">
      <div class="experiment-form-body">
        <fieldset :disabled="saving" class="experiment-fields">
          <label>名称<input v-model="form.title" required maxlength="300" autofocus /></label>
          <label>说明<textarea v-model="form.description" rows="3" /></label>
          <div class="experiment-form-grid"><label>关联任务<AppSelect v-model="form.task_id" :options="taskOptions" :disabled="optionsLoading" aria-label="实验关联任务" /></label><label>里程碑<AppSelect v-model="form.milestone_id" :options="milestoneOptions" :disabled="optionsLoading" aria-label="实验里程碑" /></label></div>
          <p v-if="optionsError" class="error" role="alert">{{ optionsError }} <button type="button" :disabled="optionsLoading" @click="loadOptions">重试选项</button></p>
          <div class="experiment-form-grid"><label>预算（USD）<input v-model="form.budget_usd" type="number" min="0" step="any" placeholder="未设定" /></label><label>预算（CNY）<input v-model="form.budget_cny" type="number" min="0" step="any" placeholder="未设定" /></label><label v-if="isChild">目标成功运行数<input v-model="form.target_runs" type="number" min="1" max="1000000" step="1" required /></label><label>截止时间<input v-model="form.due_at" type="datetime-local" /></label></div>
          <details><summary>实验配置</summary><label class="config-label">JSON 配置<textarea v-model="form.config" class="config-input" rows="7" spellcheck="false" /></label><p class="help">用于记录实验条件；运行保留独立配置。</p></details>
        </fieldset>
      </div>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <footer><button type="button" :disabled="saving" @click="close(false)">取消</button><button class="primary" type="submit" :disabled="saving || !form.title.trim()">{{ saving ? '保存中…' : '保存' }}</button></footer></form>
  </DialogContent></DialogPortal></DialogRoot>
</template>
<style scoped>
.experiment-overlay { position: fixed; inset: 0; z-index: 120; background: rgb(20 28 36 / 32%); }
.experiment-dialog { position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%); z-index: 121; width: min(640px, calc(100vw - 32px)); max-height: calc(100dvh - 32px); display: flex; flex-direction: column; background: var(--surface); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }
.experiment-dialog header { display: flex; align-items: start; justify-content: space-between; gap: var(--space-4); padding: var(--panel-padding); border-bottom: 1px solid var(--border); }
.experiment-dialog header h2 { margin: 0 0 var(--space-2); }.experiment-dialog header p { overflow-wrap: anywhere; margin: 0; color: var(--muted); font-size: 13px; }
.experiment-dialog form { display: flex; flex-direction: column; min-height: 0; }
.experiment-form-body { overflow: auto; overscroll-behavior: contain; padding: var(--panel-padding); }
.experiment-fields { border: 0; margin: 0; padding: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-4); min-width: 0; }
.experiment-dialog form > .error { margin: 0 var(--panel-padding) 8px; }
.experiment-form-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: var(--space-4); }.experiment-fields label { min-width: 0; }.experiment-fields input,.experiment-fields textarea { width: 100%; }.experiment-fields details { min-width: 0; }.experiment-fields summary { cursor: pointer; }.config-label { margin-top: var(--space-3); }.config-input { font-family: ui-monospace,monospace; font-size: 12px; }
.experiment-dialog footer { flex-shrink: 0; padding: var(--space-4) var(--panel-padding); border-top: 1px solid var(--border); display: flex; gap: var(--control-gap); justify-content: end; }.help { margin-bottom: 0; }
@media(max-width: 600px) { .experiment-form-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
