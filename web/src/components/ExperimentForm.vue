<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router';
import { api, ApiError, patch, post } from '../lib/api';
import type { Experiment, ExperimentDetail, Task, Milestone } from '../lib/types';
import { AGENT_INSTRUCTIONS_TEMPLATE } from '../lib/taskInstructions';
import AppSelect from './ui/AppSelect.vue';

const props = defineProps<{
  projectId: string;
  parent?: Experiment;
  experiment?: Experiment;
  section?: 'instructions' | 'config' | 'task' | 'new-task';
}>();
const emit = defineEmits<{ cancel: [latest?: ExperimentDetail]; saved: [value: ExperimentDetail] }>();
const baseline = ref(props.experiment);
const full = !props.section;
const chooseLink = full || props.section === 'task';
const isChild = !!(props.parent || props.experiment?.parent_id);
const title = props.section === 'new-task' ? '新建并关联任务'
  : props.section === 'task' ? '关联任务'
  : props.section === 'instructions' ? 'Agent 执行指令'
  : props.section === 'config' ? '实验配置'
  : `${props.experiment ? '编辑' : '新建'}${isChild ? '子实验' : '实验'}`;

function localTime(value?: string | null) {
  if (!value) return '';
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
function formFields(row?: Experiment) {
  return {
    title: row?.title ?? '', description: row?.description ?? '',
    config: JSON.stringify(row?.config ?? {}, null, 2),
    task_id: row?.task_id || '', milestone_id: row?.milestone_id || '',
    target_runs: row?.target_runs ?? 1,
    budget_usd: row?.budget_usd ?? '', budget_cny: row?.budget_cny ?? '',
    due_at: localTime(row?.due_at),
  };
}
type Field = keyof ReturnType<typeof formFields>;
const labels: Record<Field,string> = {
  title:'名称', description:'说明', config:'实验配置', task_id:'关联任务', milestone_id:'里程碑',
  target_runs:'目标成功运行数', budget_usd:'预算（USD）', budget_cny:'预算（CNY）', due_at:'截止时间',
};
const keys = Object.keys(labels) as Field[];
const initial = computed(() => formFields(baseline.value));
const form = ref({...initial.value});
if (props.section === 'new-task') form.value.task_id = 'new';
const saving = ref(false), error = ref('');
const tasks = ref<Task[]>(), milestones = ref<Milestone[]>();
const taskError = ref(''), milestoneError = ref('');
const taskTitle = ref(''), draft = ref<string>();
const newTask = computed(() => form.value.task_id === 'new');
const task = computed(() => tasks.value?.find(item => item.id === form.value.task_id));
const instructions = computed({
  get: () => draft.value ?? task.value?.agent_instructions ?? '',
  set: value => { draft.value = value; },
});
const instructionsChanged = computed(() => instructions.value !== (task.value?.agent_instructions ?? ''));
// Instruction edits are bound to the selected task, even when only the server changed the link.
const edited = computed(() => keys.filter(key => form.value[key] !== initial.value[key]
  || (key === 'task_id' && instructionsChanged.value)));
const dirty = computed(() => instructionsChanged.value || !!taskTitle.value || (props.section !== 'new-task' && !!edited.value.length));
const conflictExperiment = ref<ExperimentDetail>();
const conflictTask = ref<Task>();
const readError = ref('');
const needsReview = computed(() => !!(conflictExperiment.value || conflictTask.value || readError.value));
const editor = ref<HTMLFormElement>();
const review = ref<HTMLElement>();
const configInput = ref<HTMLTextAreaElement>();
let disposed = false;
let saved = false;

function changeTask(id: string) {
  if (form.value.task_id === id) return;
  if ((instructionsChanged.value || taskTitle.value) && !window.confirm('切换关联任务会放弃当前任务草稿，继续吗？')) return;
  draft.value = undefined; taskTitle.value = '';
  conflictTask.value = undefined; error.value = '';
  form.value.task_id = id;
}
function useLatestTask(keepDraft: boolean) {
  const latest = conflictTask.value!;
  if (!keepDraft) draft.value = undefined;
  tasks.value = tasks.value?.map(item => item.id === latest.id ? latest : item);
  conflictTask.value = undefined;
  error.value = '';
}
function linkOptions(items: Array<Task | Milestone> | undefined, id: string, label: string, failed: boolean) {
  const options = [{ value: '', label: '暂不关联' }];
  if (label === '任务') options.push({value:'new', label:'新建并关联任务'});
  for (const item of items ?? []) options.push({value:item.id, label:item.title});
  if (!options.some(option => option.value === id)) {
    const state = failed ? '读取失败' : items ? '已移至回收站' : '读取中…';
    options.push({value:id, label:`原关联${label}（${state}）`});
  }
  return options;
}
const taskOptions = computed(() => linkOptions(tasks.value, form.value.task_id, '任务', !!taskError.value));
const milestoneOptions = computed(() => linkOptions(milestones.value, form.value.milestone_id, '里程碑', !!milestoneError.value));

function display(key: Field, value: string | number) {
  if (key === 'task_id') {
    if (value === 'new') return '新建任务';
    if (!value) return '未关联';
    if (value === conflictExperiment.value?.task?.id) return conflictExperiment.value.task.title;
    return tasks.value?.find(item => item.id === value)?.title ?? value;
  }
  if (key === 'milestone_id') return milestones.value?.find(item => item.id === value)?.title ?? (value || '未关联');
  return value === '' ? '（空）' : value;
}
const differences = computed(() => {
  const latest = formFields(conflictExperiment.value);
  return keys.filter(key => form.value[key] !== latest[key]).map(key => ({
    key, edited: edited.value.includes(key),
    draft: display(key, form.value[key]), latest: display(key, latest[key]),
  }));
});
async function readConflict() {
  saving.value = true;
  readError.value = '';
  try {
    if (baseline.value) {
      const latest = await api<ExperimentDetail>(`/experiments/${baseline.value.id}`);
      if (latest.version !== baseline.value.version) conflictExperiment.value = latest;
    }
    if (task.value && instructionsChanged.value) {
      const latest = await api<Task>(`/tasks/${task.value.id}`);
      if (latest.version !== task.value.version) conflictTask.value = latest;
    }
  } catch (cause) {
    readError.value = cause instanceof Error ? cause.message : '读取最新版本失败。';
  } finally {
    saving.value = false;
    await nextTick();
    review.value?.focus({preventScroll:true});
    review.value?.scrollIntoView({block:'start'});
  }
}
function retryExperiment() {
  if (!editor.value?.reportValidity()) return;
  const changes = Object.fromEntries(edited.value.map(key => [key, form.value[key]]));
  if (!edited.value.includes('task_id')) draft.value = undefined;
  baseline.value = conflictExperiment.value;
  form.value = {...initial.value, ...changes};
  conflictExperiment.value = undefined;
  void save();
}

function focusField() {
  const field = editor.value?.querySelector<HTMLElement>('[data-initial], [data-task] button');
  if (!field) return;
  field.focus({preventScroll:true});
  field.scrollIntoView({block:'nearest'});
}
async function loadTasks() {
  taskError.value = '';
  try {
    tasks.value = props.section === 'instructions'
      ? [await api<Task>(`/tasks/${form.value.task_id}`)]
      : await api<Task[]>(`/tasks?project_id=${props.projectId}`);
    if (!full) { await nextTick(); focusField(); }
  } catch (cause) {
    taskError.value = cause instanceof Error ? cause.message : '读取任务失败';
  }
}
async function loadMilestones() {
  milestoneError.value = '';
  try {
    milestones.value = await api<Milestone[]>(`/milestones?project_id=${props.projectId}`);
  } catch (cause) {
    milestoneError.value = cause instanceof Error ? cause.message : '读取里程碑失败';
  }
}
onMounted(() => {
  if (chooseLink || props.section === 'instructions') void loadTasks();
  if (full) void loadMilestones();
  focusField();
});
function mayLeave() {
  return saved || (!saving.value && (!dirty.value || window.confirm('实验修改尚未保存，是否放弃？')));
}
onBeforeRouteLeave(mayLeave);
onBeforeRouteUpdate(mayLeave);
const unload = (event: BeforeUnloadEvent) => {
  if (!saved && (dirty.value || saving.value)) { event.preventDefault(); event.returnValue = ''; }
};
window.addEventListener('beforeunload', unload);
onBeforeUnmount(() => { disposed = true; window.removeEventListener('beforeunload', unload); });

function parseConfig() {
  try {
    const config: unknown = JSON.parse(form.value.config);
    if (config && typeof config === 'object' && !Array.isArray(config)) return config;
    error.value = '配置请填写 JSON 对象。';
  } catch {
    error.value = '请检查实验配置的 JSON 格式。';
  }
  const input = configInput.value!;
  const details = input.closest('details');
  if (details) details.open = true;
  void nextTick(() => {
    input.focus({preventScroll:true});
    input.scrollIntoView({block:'center'});
  });
}
function values(config: object) {
  const fields = form.value;
  const body = {
    title: fields.title.trim(), description: fields.description, config,
    task_id: fields.task_id || null, milestone_id: fields.milestone_id || null,
    budget_usd: fields.budget_usd === '' ? null : Number(fields.budget_usd),
    budget_cny: fields.budget_cny === '' ? null : Number(fields.budget_cny),
    target_runs: Number(fields.target_runs),
    due_at: fields.due_at ? new Date(fields.due_at).toISOString() : null,
  };
  const changes = baseline.value ? Object.fromEntries(edited.value.map(key => [key, body[key]])) : body;
  if (newTask.value) {
    return {...changes, task_id:null, task_edit:{title:taskTitle.value.trim() || body.title, agent_instructions:instructions.value}};
  }
  if (task.value && instructionsChanged.value) {
    return {...changes, task_id:task.value.id, task_edit:{version:task.value.version, agent_instructions:instructions.value}};
  }
  return changes;
}
async function save() {
  if (saving.value || needsReview.value) return;
  const config = parseConfig();
  if (!config) return;
  saving.value = true; error.value = '';
  try {
    const data = values(config);
    const result = baseline.value
      ? await patch<ExperimentDetail>(`/experiments/${baseline.value.id}`, {...data, version:baseline.value.version})
      : await post<ExperimentDetail>('/experiments', {...data, project_id:props.projectId, parent_id:props.parent?.id ?? null});
    if (disposed) return;
    saved = true;
    emit('saved', result);
  } catch (cause) {
    if (disposed) return;
    if (cause instanceof ApiError && cause.status === 409) await readConflict();
    else error.value = cause instanceof Error ? cause.message : '保存失败，请重试。';
  } finally { saving.value = false; }
}
</script>

<template>
  <form ref="editor" class="experiment-editor" :class="{ full }" :aria-label="title" @submit.prevent="save">
    <header class="editor-controls">
      <h2>{{ title }}</h2>
      <div class="lab-actions">
        <button type="button" :disabled="saving" @click="emit('cancel')">取消</button>
        <button class="primary" type="submit" :disabled="saving || !form.title.trim() || needsReview || (section === 'instructions' && !task)">
          {{ saving ? '保存中…' : '保存' }}
        </button>
      </div>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
    </header>
    <section v-if="needsReview" ref="review" class="edit-conflict" tabindex="-1" aria-label="实验编辑冲突">
      <p v-if="readError" role="alert" class="error">
        草稿已保留。{{ readError }}
        <button type="button" :disabled="saving" @click="readConflict">重新读取最新版本</button>
      </p>
      <div v-if="conflictTask" class="instruction-conflict">
        <p role="alert">任务「{{ conflictTask.title }}」已更新，请核对最新指令。</p>
        <pre>{{ conflictTask.agent_instructions || '（空）' }}</pre>
        <div class="lab-actions">
          <button type="button" @click="useLatestTask(true)">保留草稿继续编辑</button>
          <button type="button" @click="useLatestTask(false)">采用最新指令</button>
        </div>
      </div>
      <template v-if="conflictExperiment">
        <p role="alert">实验已被其他成员修改。请核对草稿和最新版本 v{{ conflictExperiment.version }}。</p>
        <table v-if="differences.length">
          <thead><tr><th>字段</th><th>草稿内容</th><th>最新内容</th></tr></thead>
          <tbody>
            <tr v-for="item in differences" :key="item.key">
              <th scope="row">{{ labels[item.key] }}<small>{{ item.edited ? '保留草稿' : '沿用最新' }}</small></th>
              <td><div>{{ item.draft }}</div></td><td><div>{{ item.latest }}</div></td>
            </tr>
          </tbody>
        </table>
        <p v-if="instructionsChanged && task && task.id !== conflictExperiment.task_id">
          重试会重新关联「{{ task.title }}」，并保存该任务的指令。
        </p>
        <p v-else class="help">重试仅提交你编辑的字段，其余字段沿用最新内容。</p>
        <div class="lab-actions">
          <button v-if="edited.length" type="button" :disabled="saving || !!conflictTask || !!readError || !form.title.trim()" @click="retryExperiment">保留草稿并重试</button>
          <button type="button" :disabled="saving" @click="emit('cancel',conflictExperiment)">放弃草稿，采用最新版本</button>
        </div>
      </template>
    </section>
    <fieldset :disabled="saving" class="experiment-fields">
      <template v-if="full">
        <label>名称<input v-model="form.title" required maxlength="300" data-initial /></label>
        <label>说明<textarea v-model="form.description" rows="3" maxlength="100000" /></label>
      </template>
      <div v-if="chooseLink" class="experiment-form-grid">
        <label :data-task="section === 'task' ? '' : undefined">关联任务
          <AppSelect :model-value="form.task_id" :options="taskOptions" aria-label="实验关联任务"
            :disabled="!tasks && !taskError" @update:model-value="changeTask" />
        </label>
        <label v-if="full">里程碑
          <AppSelect v-model="form.milestone_id" :options="milestoneOptions" aria-label="实验里程碑" :disabled="!milestones && !milestoneError" />
        </label>
      </div>
      <p v-if="taskError" class="error" role="alert">{{ taskError }} <button type="button" @click="loadTasks">重试选项</button></p>
      <p v-if="milestoneError" class="error" role="alert">{{ milestoneError }} <button type="button" @click="loadMilestones">重试里程碑</button></p>
      <p v-if="section === 'instructions' && !task && !taskError" role="status">正在读取指令…</p>
      <label v-if="newTask">新任务名称<input v-model="taskTitle" :placeholder="form.title.trim() || '默认使用实验名称'" maxlength="300" /></label>
      <div v-if="newTask || task" class="instruction-editor">
        <div class="instruction-toolbar">
          <label v-if="section !== 'instructions'" for="experiment-instructions">Agent 执行指令</label>
          <button type="button" class="text-button" :disabled="!!instructions.trim()" @click="instructions = AGENT_INSTRUCTIONS_TEMPLATE">插入模板</button>
        </div>
        <textarea id="experiment-instructions" aria-label="Agent 执行指令" v-model="instructions" :rows="full ? 5 : 9" maxlength="100000"
          :data-initial="section === 'instructions' || section === 'new-task' ? '' : undefined" placeholder="运行命令、环境与参数、验收标准… 支持 Markdown" />
        <p v-if="task" class="help">指令保存在任务「{{ task.title }}」中，共用该任务的实验会同步更新。</p>
        <p v-else class="help">保存时将在任务看板创建任务并关联到本实验。</p>
      </div>
      <div v-if="full" class="experiment-form-grid plan">
        <label v-if="isChild">目标成功运行数<input v-model="form.target_runs" type="number" min="1" max="1000000" step="1" required /></label>
        <label>截止时间<input v-model="form.due_at" type="datetime-local" /></label>
        <label>预算（USD）<input v-model="form.budget_usd" type="number" min="0" step="any" placeholder="未设定" /></label>
        <label>预算（CNY）<input v-model="form.budget_cny" type="number" min="0" step="any" placeholder="未设定" /></label>
      </div>
      <component :is="full ? 'details' : 'div'" v-if="full || section === 'config'" class="config-options">
        <summary v-if="full">实验配置</summary>
        <label class="config-label">JSON 配置<textarea ref="configInput" v-model="form.config" :data-initial="section === 'config' ? '' : undefined" class="config-input" rows="7" spellcheck="false" /></label>
      </component>
    </fieldset>
  </form>
</template>

<style scoped>
.experiment-editor { background: var(--surface); min-width: 0; max-width: 100%; container: experiment-editor / inline-size; }
.experiment-editor.full { padding-block: var(--space-3) var(--space-4); }
.editor-controls {
  position: sticky; top: var(--workspace-sticky-offset); z-index: 4;
  display: flex; align-items: center; flex-wrap: wrap; gap: var(--toolbar-gap); justify-content: space-between;
  background: var(--surface); padding-bottom: var(--space-3);
}
.editor-controls h2, .editor-controls .error { margin: 0; }
.editor-controls .error { flex-basis: 100%; }
.editor-controls .primary { min-width: 6em; }
.experiment-fields :is(input, textarea, button), .edit-conflict {
  scroll-margin-top: calc(var(--workspace-sticky-offset) + var(--control-height) + var(--space-5));
}
.experiment-fields, .instruction-editor { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-4); min-width: 0; padding: 0; margin: 0; border: 0; }
.experiment-form-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: var(--space-4); }
.experiment-form-grid.plan { grid-template-columns: repeat(auto-fit,minmax(min(196px,100%),1fr)); }
.experiment-fields label, .experiment-fields details { min-width: 0; }
.experiment-fields input, .experiment-fields textarea { width: 100%; }
.instruction-editor { gap: var(--space-2); }
.instruction-toolbar { display: flex; align-items: center; justify-content: space-between; }
.instruction-toolbar button { min-height: var(--control-height); }
.instruction-editor textarea { font-size: 14px; line-height: 1.6; resize: vertical; }
.instruction-editor .help { overflow-wrap: anywhere; margin: 0; }
.edit-conflict { margin-bottom: var(--space-4); overflow-wrap: anywhere; }
.edit-conflict table { width: 100%; table-layout: fixed; font-size: 13px; }
.edit-conflict :is(td, th) { padding: var(--space-2); white-space: normal; vertical-align: top; }
.edit-conflict small { display: block; color: var(--muted); }
.edit-conflict pre, .edit-conflict td div { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 180px; overflow: auto; }
.config-options > summary { cursor: pointer; font-weight: 600; }
details .config-label { margin-top: var(--space-3); }
.config-input { font: 13px/1.55 ui-monospace, monospace; }
@container experiment-editor (max-width: 540px) {
  .experiment-form-grid, .experiment-form-grid.plan { grid-template-columns: minmax(0,1fr); gap: var(--space-3); }
}
</style>
