<script setup lang="ts">
import ListToolbar from '../components/ListToolbar.vue';
import PageHeading from '../components/PageHeading.vue';
import ActionNotice from '../components/ui/ActionNotice.vue';
import { computed, inject, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { onBeforeRouteUpdate, useRouter } from 'vue-router';
import { useListState } from '../lib/useListState';
import MarkdownIt from 'markdown-it';
import { ArrowLeft, ArrowUpRight, ChartNoAxesCombined, ChevronLeft, ChevronRight, Code, Flag, FlaskConical, FolderOpen, Link, ListTodo, Pencil, Plus, RefreshCw, Trash2 } from 'lucide-vue-next';
import { api, ApiError, date, statusNames } from '../lib/api';
import { projectRoleKey, canEditProject, canRun } from '../lib/access';
import type { Experiment, ExperimentDetail, Run } from '../lib/types';
import AppSelect from '../components/ui/AppSelect.vue';
import CopyButton from '../components/ui/CopyButton.vue';
import ExperimentList from '../components/ExperimentList.vue';
import RunProgress from '../components/RunProgress.vue';
import PageLoading from '../components/PageLoading.vue';
import ExperimentForm from '../components/ExperimentForm.vue';
import ExperimentSummary from '../components/ExperimentSummary.vue';
import AssignExperimentRuns from '../components/AssignExperimentRuns.vue';
const props = defineProps<{ projectId: string; itemId?: string }>();
const router = useRouter(), role = inject(projectRoleKey);
const canEdit = computed(() => canEditProject(role?.value)), canAssign = computed(() => canRun(role?.value));
const rows = ref<Experiment[]>([]), detail = ref<ExperimentDetail>(), runs = ref<Run[]>([]);
const loading = ref(true), refreshing = ref(false), loaded = ref(false), error = ref(''), runError = ref(''), runsLoading = ref(false), busy = ref(false), notice = ref('');
const page = ref(0), more = ref(false), assignOpen = ref(false), showCode = ref(false);
type Editor = Pick<InstanceType<typeof ExperimentForm>['$props'], 'experiment' | 'parent' | 'section'>;
const editor = ref<Editor>();
const editorRowId = computed(() => {
  const id = editor.value?.experiment?.id ?? editor.value?.parent?.id;
  return id !== props.itemId ? id : undefined;
});
const editingHere = computed(() => editor.value && !editorRowId.value && !editor.value.section);
const editorProps = computed(() => ({ ...editor.value, projectId: props.projectId, onSaved: saved, onCancel: closeEditor }));
let editPosition = 0;
let editTriggerId: string | undefined;
let generation = 0, runGeneration = 0, controller: AbortController | undefined;
const listState = useListState('experiments', () => props.projectId, () => loaded.value && !props.itemId);
const search = ref(listState.filters.value.search ?? '');
const expanded = ref(listState.filters.value.expanded?.split(',').filter(Boolean) ?? []);
const filter = ref(listState.filters.value.filter ?? '');
const filterOptions = [
  { value: '', label: '全部实验' }, { value: 'running', label: '运行中' },
  { value: 'stale', label: '等待心跳' },
  { value: 'failed', label: '有失败记录' }, { value: 'complete', label: '已达目标' },
  { value: 'pending', label: '尚未运行' },
];
const query = computed(() => search.value.trim().toLocaleLowerCase());
const matches = (row: Experiment) => row.title.toLocaleLowerCase().includes(query.value);
const children = computed(() => {
  const matchingParents = new Set(rows.value.filter(row => !row.parent_id && matches(row)).map(row => row.id));
  const grouped = new Map<string, Experiment[]>();
  for (const row of rows.value) {
    if (!row.parent_id || (!matchingParents.has(row.parent_id) && !matches(row))) continue;
    if (!grouped.has(row.parent_id)) grouped.set(row.parent_id, []);
    grouped.get(row.parent_id)!.push(row);
  }
  return grouped;
});
const roots = computed(() => rows.value.filter(row => {
  if (row.parent_id) return false;
  if (!matches(row) && !children.value.has(row.id)) return false;
  const summary = row.summary;
  switch (filter.value) {
    case 'running': return summary.running > summary.stale;
    case 'stale': return summary.stale > 0;
    case 'failed': return summary.failed > 0;
    case 'complete': return summary.target_runs > 0 && summary.achieved_runs === summary.target_runs;
    case 'pending': return summary.runs_total === 0;
    default: return true;
  }
}));
watch(query, value => {
  expanded.value = value ? [...children.value].filter(([, items]) => items.some(matches)).map(([id]) => id) : [];
});
watch([search, filter, expanded], () => {
  listState.setFilters({ search: search.value, filter: filter.value, expanded: expanded.value.join(',') });
});
onBeforeRouteUpdate((to, from) => {
  if (!from.params.itemId && to.params.itemId) listState.captureScroll();
});
const parent = computed(() => detail.value?.parent);
const base = computed(() => `/projects/${props.projectId}`);
const path = (id?: string) => `${base.value}/experiments${id ? '/' + id : ''}`;
const instructions = computed(() => detail.value?.task?.agent_instructions ?? '');
const markdown = new MarkdownIt({ html: false, linkify: false, breaks: true }).disable('image');
const formattedInstructions = computed(() => markdown.render(instructions.value));
const snippet = computed(() => detail.value?.parent_id ? `from research_workbench import Client

with Client.from_env() as client:
    with client.run(
        project_id=${JSON.stringify(props.projectId)},
        name="seed-1",
        experiment_id=${JSON.stringify(detail.value.id)},
        config={"seed": 1},
    ) as run:
        execute_experiment(run=run, config={"seed": 1})` : '');
async function loadRuns(target = page.value) {
  if (!props.itemId) return;
  const seq = ++runGeneration; runsLoading.value = true; runError.value = '';
  try {
    const data = await api<Run[]>(`/runs?${new URLSearchParams({ project_id: props.projectId, experiment_id: props.itemId, limit: '21', offset: String(target * 20) })}`);
    if (seq !== runGeneration) return;
    if (!data.length && target > 0) { await loadRuns(0); return; }
    page.value = target;
    runs.value = data.slice(0,20); more.value = data.length > 20;
  } catch (cause) { if (seq === runGeneration) { runError.value = cause instanceof Error ? cause.message : '运行读取失败'; if (cause instanceof ApiError && [401,403,404].includes(cause.status)) runs.value = []; } }
  finally { if (seq === runGeneration) runsLoading.value = false; }
}
async function load() {
  const seq = ++generation; controller?.abort(); controller = new AbortController(); refreshing.value = true;
  if (!loaded.value) loading.value = true;
  try {
    const options = { signal: controller.signal };
    if (props.itemId) {
      const selected = await api<ExperimentDetail>(`/experiments/${props.itemId}`, options);
      if (seq !== generation) return;
      if (selected.project_id !== props.projectId) throw new ApiError(404, '此实验不属于当前项目。');
      detail.value = selected;
      void loadRuns();
    } else {
      const items = await api<Experiment[]>(`/experiments?project_id=${props.projectId}`, options);
      if (seq !== generation) return;
      rows.value = items;
    }
    loaded.value = true; error.value = '';
  } catch (cause) { if (seq === generation && !(cause instanceof DOMException && cause.name === 'AbortError')) { error.value = cause instanceof Error ? cause.message : '实验读取失败'; if (cause instanceof ApiError && [401,403,404].includes(cause.status)) { detail.value = undefined; rows.value = []; runs.value = []; loaded.value = false; } } }
  finally { if (seq === generation) { loading.value = false; refreshing.value = false; } }
}
watch(() => [props.projectId, props.itemId], () => { generation++; runGeneration++; controller?.abort(); loaded.value = false; rows.value = []; detail.value = undefined; runs.value = []; page.value = 0; more.value = false; editor.value = undefined; assignOpen.value = showCode.value = false; notice.value = ''; void load(); }, { immediate: true });
function openForm(experiment?: Experiment, parent?: Experiment, section?: Editor['section']) {
  generation++;
  controller?.abort();
  refreshing.value = false;
  editPosition = window.scrollY;
  editTriggerId = document.activeElement?.id;
  editor.value = { experiment, parent, section };
  notice.value = '';
}
function closeEditor(latest?: ExperimentDetail) {
  editor.value = undefined;
  void nextTick(() => {
    if (editTriggerId) document.getElementById(editTriggerId)?.focus({ preventScroll: true });
    window.scrollTo({top:editPosition, behavior:'instant'});
  });
  if (!latest) return;
  generation++; controller?.abort(); refreshing.value = false; error.value = '';
  if (latest.id === props.itemId) {
    detail.value = latest;
    return;
  }
  const list = detail.value?.children ?? rows.value;
  const index = list.findIndex(item => item.id === latest.id);
  if (index >= 0) list[index] = latest;
  void load();
}
async function saved(row: ExperimentDetail) {
  if (!editor.value?.experiment) {
    closeEditor();
    await router.push(path(row.id));
    return;
  }
  notice.value = '实验已保存';
  closeEditor(row);
}
async function remove() {
  if (!detail.value || busy.value) return;
  const row = detail.value;
  if (!window.confirm(`将「${row.title}」移至回收站？运行、结果和材料引用继续保留。`)) return;
  const seq = generation; busy.value = true; error.value = '';
  try {
    await api(`/experiments/${row.id}?version=${row.version}`, { method: 'DELETE' });
    if (seq === generation) await router.push(path(row.parent_id || undefined));
  } catch (cause) { if (seq === generation) error.value = cause instanceof Error ? cause.message : '移至回收站失败'; }
  finally { busy.value = false; }
}
function refreshIfIdle() {
  if (!document.hidden && loaded.value && !refreshing.value && !runsLoading.value && !editor.value && !assignOpen.value && !busy.value) void load();
}
const timer = setInterval(refreshIfIdle, 10000);
document.addEventListener('visibilitychange', refreshIfIdle);
onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', refreshIfIdle);
  generation++; runGeneration++; controller?.abort(); clearInterval(timer);
});
</script>
<template>
  <main class="page lab-page experiments-page">
    <PageHeading :title="detail?.title || '实验'">
      <template v-if="itemId" #back>
        <RouterLink :to="path()" class="button icon-button" aria-label="全部实验" title="返回全部实验"><ArrowLeft :size="18" /></RouterLink>
      </template>
      <button class="icon-button" :disabled="refreshing || !!editor" title="刷新实验" aria-label="刷新实验" @click="load">
        <RefreshCw :size="17" />
      </button>
      <button v-if="canEdit && detail" :disabled="!!editor" :id="`experiment-edit-${detail.id}`" class="edit-experiment compact-action" aria-label="编辑" title="编辑实验" @click="openForm(detail)">
        <Pencil :size="16" /><span>编辑</span>
      </button>
      <RouterLink v-if="detail" class="button" :class="{ primary: detail.parent_id || !canEdit, 'compact-action': !detail.parent_id && canEdit }"
        title="结果与对比" aria-label="结果与对比"
        :to="{ path: `${base}/results`, query: { experiment_id: detail.id } }">
        <ChartNoAxesCombined :size="16" /><span>结果与对比</span>
      </RouterLink>
      <button v-if="canEdit && (!itemId || (detail && !detail.parent_id))" :disabled="!!editor"
        class="primary" :id="`experiment-new-${detail?.id ?? 'root'}`" @click="openForm(undefined, detail)">
        <Plus :size="17" />{{ detail ? '新建子实验' : '新建实验' }}
      </button>
    </PageHeading>
    <ActionNotice v-model="notice" />
    <p v-if="error" class="error" role="alert">{{ error }} <button :disabled="refreshing" @click="load">重试</button></p>
    <PageLoading v-if="loading" label="读取实验…" />
    <template v-else-if="!itemId && loaded">
      <ListToolbar :inert="!!editor" v-model="search" label="搜索实验" placeholder="搜索实验或子实验"
        :active="!!filter" @clear="search = ''; filter = ''">
        <AppSelect v-model="filter" aria-label="实验筛选" :options="filterOptions" :class="{ 'is-filtered': filter }" />
        <template #actions>
          <RouterLink class="button" aria-label="未归属运行" title="查看未归属运行"
            :to="{ path: `${base}/runs`, query: { unassigned: 'true' } }">
            <FolderOpen :size="16" /><span>未归属<span class="compact-label">运行</span></span>
          </RouterLink>
        </template>
      </ListToolbar>
      <ExperimentForm v-if="editingHere" v-bind="editorProps" />
      <div v-if="!roots.length && !editor" class="empty">
        <FlaskConical :size="32" />
        <h2>{{ rows.length ? '没有匹配的实验' : canEdit ? '规划第一个实验' : '暂无实验' }}</h2>
        <p v-if="!rows.length && canEdit">用子实验区分数据集、基线或消融条件。</p>
      </div>
      <ExperimentList v-if="roots.length" v-model:expanded="expanded" :rows="roots" :children="children" :searching="!!query"
        :can-edit="canEdit" :editing="!!editor" :editor-row-id="editorRowId" @create="openForm(undefined, $event)" @edit="openForm($event)">
        <ExperimentForm v-bind="editorProps" />
      </ExperimentList>
    </template>
    <template v-else-if="detail">
      <ExperimentForm v-if="editingHere" v-bind="editorProps" />
      <p v-if="!editingHere && detail.description" class="experiment-description">{{ detail.description }}</p>
      <nav v-if="!editingHere && (parent || detail.task_id || detail.milestone_id || canEdit)" class="lab-context experiment-context" aria-label="实验导航">
        <RouterLink v-if="parent" :to="path(parent.id)"><FolderOpen :size="15" />{{ parent.title }}</RouterLink>
        <RouterLink v-if="detail.task" :to="`${base}/tasks/${detail.task.id}`"><ListTodo :size="15" />{{ detail.task.title }}</RouterLink>
        <span v-else-if="detail.task_id">关联任务已不可用</span>
        <RouterLink v-if="detail.milestone_id" :to="`${base}/roadmap/${detail.milestone_id}`"><Flag :size="15" />关联里程碑</RouterLink>
        <button v-if="canEdit && !detail.task" :disabled="!!editor" id="experiment-task" class="text-button" @click="openForm(detail, undefined, 'task')"><Link :size="15" />关联任务</button>
        <button v-if="canEdit && !detail.task" :disabled="!!editor" id="experiment-new-task" class="text-button" @click="openForm(detail, undefined, 'new-task')"><Pencil :size="15" />新建任务并填写指令</button>
      </nav>
      <ExperimentForm v-if="editor?.section === 'task' || editor?.section === 'new-task'" v-bind="editorProps" class="link-editor" />
      <ExperimentSummary v-if="!editingHere" :experiment="detail" />
      <ExperimentForm v-if="editor?.section === 'instructions'" v-bind="editorProps" class="experiment-section" />
      <section v-else-if="detail.task && !editingHere" class="experiment-section" aria-labelledby="agent-instructions">
        <div class="section-heading">
          <h2 id="agent-instructions">Agent 执行指令</h2>
          <div class="lab-actions">
            <CopyButton v-if="instructions.trim()" class="copy-instructions" :text="instructions" label="复制指令" />
            <button v-if="canEdit" :disabled="!!editor" id="experiment-edit-instructions" @click="openForm(detail, undefined, 'instructions')">
              <Pencil :size="15" />{{ instructions.trim() ? '编辑指令' : '填写指令' }}
            </button>
          </div>
        </div>
        <div v-if="instructions.trim()" class="agent-instructions" v-html="formattedInstructions"></div>
        <p v-else class="help">关联任务尚未填写执行指令。</p>
      </section>
      <section v-if="!detail.parent_id" class="experiment-section">
        <header class="section-heading"><h2>子实验 <span>{{ detail.children.length }}</span></h2></header>
        <ExperimentList v-if="detail.children.length" :rows="detail.children" :can-edit="canEdit" :editing="!!editor"
          :editor-row-id="editorRowId" @edit="openForm($event)">
          <ExperimentForm v-bind="editorProps" />
        </ExperimentList>
        <p v-else class="help">暂无子实验。</p>
      </section>
      <section class="experiment-section">
        <header class="section-heading">
          <h2>运行记录 <span>{{ detail.summary.runs_total }}</span></h2>
          <div class="lab-actions">
            <button v-if="detail.parent_id && canAssign" :disabled="!!editor" @click="assignOpen = true"><Link :size="15" />关联已有运行</button>
            <button v-if="detail.parent_id" :aria-expanded="showCode" @click="showCode = !showCode"><Code :size="15" />Python 接入</button>
            <RouterLink class="button icon-button" title="查看全部运行" aria-label="查看全部运行"
              :to="{ path: `${base}/runs`, query: { experiment_id: detail.id } }">
              <ArrowUpRight :size="17" />
            </RouterLink>
          </div>
        </header>
        <div v-if="showCode" class="experiment-code integration-panel">
          <div class="section-heading"><h3>上报到当前子实验</h3><CopyButton :text="snippet" label="复制 SDK 片段" /></div>
          <pre><code>{{ snippet }}</code></pre>
        </div>
        <p v-if="runError" class="error" role="alert">{{ runError }} <button @click="loadRuns()">重试运行</button></p>
        <PageLoading v-if="runsLoading && !runs.length" compact label="读取运行…" />
        <p v-else-if="!runs.length && !runError" class="help">{{ detail.parent_id ? '暂无运行。通过 Python SDK 上报，或关联已有运行。' : '子实验的运行记录会汇总到这里。' }}</p>
        <ul v-if="runs.length" class="experiment-run-list">
          <li v-for="run in runs" :key="run.id">
            <div>
              <RouterLink class="list-title" :to="`${base}/runs/${run.id}`">{{ run.name }}</RouterLink>
              <small>{{ date(run.created_at) }}<template v-if="!detail.parent_id"> · {{ detail.children.find(row => row.id === run.experiment_id)?.title || '已移至回收站的子实验' }}</template></small>
            </div>
            <span :class="['status',run.is_stale ? 'failed' : run.status]">{{ run.is_stale ? '等待心跳' : statusNames[run.status] }}</span>
            <RunProgress :run="run" />
            <RouterLink class="button icon-button" title="查看运行结果" :aria-label="`查看${run.name}的结果`"
              :to="{ path: `${base}/results`, query: { run: run.id } }"><ChartNoAxesCombined :size="17" /></RouterLink>
          </li>
        </ul>
        <nav v-if="page || more" class="lab-pages" aria-label="运行记录分页">
          <span>第 {{ page + 1 }} 页</span>
          <button class="icon-button" aria-label="上一页" title="上一页" :disabled="!page || runsLoading" @click="loadRuns(page - 1)"><ChevronLeft :size="16" /></button>
          <button class="icon-button" aria-label="下一页" title="下一页" :disabled="!more || runsLoading" @click="loadRuns(page + 1)"><ChevronRight :size="16" /></button>
        </nav>
      </section>
      <ExperimentForm v-if="editor?.section === 'config'" v-bind="editorProps" class="experiment-section" />
      <section v-if="Object.keys(detail.config).length || canEdit" v-show="!editingHere && editor?.section !== 'config'" class="experiment-section config-section">
        <details v-if="Object.keys(detail.config).length" :key="detail.id">
          <summary>实验配置</summary>
          <pre>{{ JSON.stringify(detail.config, null, 2) }}</pre>
        </details>
        <h2 v-else>实验配置</h2>
        <button v-if="canEdit" :disabled="!!editor" id="experiment-config" class="text-button" @click="openForm(detail, undefined, 'config')"><Pencil :size="15" />编辑配置</button>
      </section>
      <footer v-if="canEdit" class="experiment-footer">
        <button class="text-button" :disabled="busy || !!editor || !!detail.children.length" @click="remove"><Trash2 :size="15" />移至回收站</button>
        <span v-if="detail.children.length">先处理子实验后可移除本实验。</span>
      </footer>
    </template>
    <AssignExperimentRuns v-if="detail?.parent_id" :experiment="detail" v-model:open="assignOpen" @changed="load" />
  </main>
</template>

<style scoped>
.link-editor { margin-block-end: var(--space-4); }
.experiments-page > .experiment-editor.full { border-block: 1px solid var(--border); }
.experiment-editor + .experiment-grid { margin-top: var(--space-4); }
.experiment-description { margin: 0 0 var(--space-4); white-space: pre-wrap; overflow-wrap: anywhere; max-width: 75ch; color: var(--muted); line-height: 1.7; }
.experiment-section { margin-top: var(--space-6); }
.config-section { display: flex; gap: var(--control-gap); align-items: flex-start; justify-content: space-between; }
.config-section details { min-width: 0; flex: 1; }
.config-section h2, .config-section summary { margin: 0; line-height: var(--control-height); font-size: 16px; font-weight: 600; }
.config-section summary { cursor: pointer; }
.config-section button { min-height: var(--control-height); }
.config-section pre { margin: var(--space-3) 0 0; }
.experiment-section > .section-heading { flex-wrap: wrap; gap: var(--toolbar-gap); margin-bottom: var(--space-3); }
.section-heading h2 span { color: var(--muted); font-weight: 400; font-size: 13px; margin-left: 6px; }

.experiment-run-list { list-style: none; padding: 0; margin: 0; border-top: 1px solid var(--border); }
.experiment-run-list li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 90px minmax(120px, 22%) auto;
  align-items: center;
  gap: var(--space-2) var(--space-4);
  padding: var(--space-3);
  border-bottom: 1px solid var(--divider);
}
.experiment-run-list li:hover { background: var(--canvas); }
.experiment-run-list li > div { min-width: 0; overflow-wrap: anywhere; }
.experiment-run-list small { display: block; color: var(--muted); margin-top: 3px; }
.experiment-run-list .status { justify-self: start; }
.experiment-run-list .icon-button { color: var(--muted); }
.experiment-context { column-gap: var(--space-4); row-gap: 4px; }
.experiment-context .text-button { min-height: var(--control-height); }
.agent-instructions { overflow-wrap: anywhere; line-height: 1.7; border-left: 3px solid #bedce5; padding-inline-start: var(--space-4); max-width: 85ch; }
.agent-instructions :deep(:first-child) { margin-top: 0; }
.agent-instructions :deep(:last-child) { margin-bottom: 0; }
.agent-instructions :deep(:is(ul,ol)) { padding-inline-start: 1.5em; }
.agent-instructions :deep(li + li) { margin-top: 3px; }
@container lab (max-width: 460px) {
  .edit-experiment span { display: none; }
}
@container lab (max-width: 340px) {
  .copy-instructions { width: var(--control-height); }
  .copy-instructions :deep(span) { display: none; }
}
.agent-instructions :deep(:is(h1,h2,h3,h4,h5,h6)) { font-size: 14px; margin: 16px 0 4px; font-weight: 600; }
.agent-instructions :deep(p) { margin: 0 0 8px; }
.agent-instructions :deep(pre) { white-space: pre-wrap; padding: 12px; background: var(--canvas); }
.agent-instructions :deep(code) { font-size: 13px; }
.agent-instructions :deep(table) { display: block; max-width: 100%; overflow-x: auto; }
.experiment-footer { display: flex; align-items: center; flex-wrap: wrap; gap: var(--control-gap); border-top: 1px solid var(--border); margin-top: var(--space-6); padding-top: var(--space-4); font-size: 12px; color: var(--muted); }
.experiment-footer button { color: var(--danger); }
@container lab (max-width: 710px) {
  .experiment-run-list li { grid-template-columns: minmax(0, 1fr) auto; padding-inline: var(--space-2); }
  .experiment-run-list .status, .experiment-run-list .icon-button { justify-self: end; }
  .experiment-run-list .run-progress { flex-direction: row; align-items: center; gap: 10px; }
  .experiment-run-list :deep(progress) { flex: 1; }
}
</style>
