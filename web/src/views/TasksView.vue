<script setup lang="ts">
import { useProjectPins } from '../lib/projectPins';
import PinControl from '../components/PinControl.vue';
import PinFeedback from '../components/PinFeedback.vue';
import { ref, watch, computed, inject, onUnmounted } from 'vue';
import {
  DialogRoot, DialogPortal, DialogOverlay, DialogContent,
  DialogTitle, DialogDescription, DialogClose,
} from 'reka-ui';
import { useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router';
import {
  Plus,
  Calendar,
  GripVertical,
  X,
  Search,
  List,
  Columns3,
  Trash2,
} from 'lucide-vue-next';
import { api, ApiError, post, patch, money, date, statusNames } from '../lib/api';
import { projectRoleKey, canEditProject, canRun } from '../lib/access';
import AppSelect from '../components/ui/AppSelect.vue';
import MilestonePicker from '../components/MilestonePicker.vue';
import type { Task, Run, Milestone } from '../lib/types';
const props = defineProps<{ projectId: string; itemId?: string }>();
const pins = useProjectPins(() => props.projectId);
const router = useRouter(), route = useRoute();
const milestones = ref<Milestone[]>([]);
const milestoneFilter = computed(() => typeof route.query.milestone === 'string' ? route.query.milestone : 'all');
const milestoneNames = computed(() => new Map(milestones.value.map(item => [item.id, item.title])));
const milestoneOptions = computed(() => [{ value: 'all', label: '全部里程碑' }, { value: 'none', label: '未关联里程碑' }, ...milestones.value.map(item => ({ value: item.id, label: item.title })), ...(!['all', 'none'].includes(milestoneFilter.value) && !milestoneNames.value.has(milestoneFilter.value) ? [{ value: milestoneFilter.value, label: '当前里程碑暂不可用' }] : [])]);
function setMilestoneFilter(value: string) {
  const query = { ...route.query };
  if (value === 'all') delete query.milestone; else query.milestone = value;
  void router.replace({ query });
}
function taskLocation(id?: string) { return { path: `/projects/${props.projectId}/tasks${id ? `/${id}` : ''}`, query: route.query }; }
function clearFilters() { search.value = ''; filter.value = 'all'; setMilestoneFilter('all'); }
const tasks = ref<Task[]>([]),
  runs = ref<Run[]>([]),
  error = ref(''),
  loading = ref(true);
const editing = ref<Task | null>(null),
  formOpen = ref(false),
  busy = ref(false),
  deleting = ref(false);
const notice = ref('');
const search = ref(''),
  filter = ref('all'),
  view = ref<'list' | 'board'>('list');
watch(() => props.projectId, (projectId) => {
  try {
    view.value = localStorage.getItem(`workbench:tasks:${projectId}:view`) === 'board' ? 'board' : 'list';
  } catch {
    view.value = 'list';
  }
}, { immediate: true });
function setView(value: 'list' | 'board') {
  view.value = value;
  try {
    localStorage.setItem(`workbench:tasks:${props.projectId}:view`, value);
  } catch {
    // The selected view remains usable when browser storage is unavailable.
  }
}
const role = inject(projectRoleKey),
  canEdit = computed(() => canEditProject(role?.value)),
  canClaim = computed(() => canRun(role?.value));
const states = ['todo', 'queued', 'running', 'done', 'failed'] as const;
const empty = () => ({
  title: '',
  description: '',
  status: 'todo' as Task['status'],
  priority: 'p1' as Task['priority'],
  due_at: '',
  budget_usd: '',
  milestone_id: null as string | null,
});
const form = ref(empty()),
  baseline = ref(JSON.stringify(empty()));
const dirty = computed(
  () => formOpen.value && JSON.stringify(form.value) !== baseline.value,
);
function canLeave() {
  return (
    !(busy.value && formOpen.value) &&
    (!dirty.value || confirm('任务修改尚未保存，是否离开？'))
  );
}
onBeforeRouteLeave(canLeave);
onBeforeRouteUpdate(
  (to, from) =>
    (to.params.itemId === from.params.itemId &&
      to.params.projectId === from.params.projectId) ||
    canLeave(),
);
let request = 0;
async function load() {
  const seq = ++request;
  try {
    const [nextTasks, nextRuns, nextMilestones] = await Promise.all([
      api<Task[]>(`/tasks?project_id=${props.projectId}`),
      api<Run[]>(`/runs?project_id=${props.projectId}`),
      api<Milestone[]>(`/milestones?project_id=${props.projectId}`),
      pins.refresh(),
    ]);
    if (seq !== request) return;
    tasks.value = nextTasks;
    runs.value = nextRuns;
    milestones.value = nextMilestones;
    error.value = '';
    loading.value = false;
    syncSelection();
  } catch (e: any) {
    if (seq === request) error.value = e.message;
  } finally {
    if (seq === request) loading.value = false;
  }
}
function populate(task?: Task) {
  editing.value = task ?? null;
  form.value = task
    ? {
        title: task.title,
        description: task.description,
        status: task.status,
        priority: task.priority,
        due_at: task.due_at
          ? new Date(
              new Date(task.due_at).getTime() -
                new Date(task.due_at).getTimezoneOffset() * 60000,
            )
              .toISOString()
              .slice(0, 16)
          : '',
        budget_usd: task.budget_usd?.toString() ?? '',
        milestone_id: task.milestone_id ?? null,
      }
    : { ...empty(), milestone_id: milestoneNames.value.has(milestoneFilter.value) ? milestoneFilter.value : null };
  baseline.value = JSON.stringify(form.value);
  formOpen.value = true;
  error.value = '';
}
function syncSelection() {
  if (!props.itemId) {
    if (editing.value) {
      formOpen.value = false;
      editing.value = null;
    }
    return;
  }
  if (formOpen.value && editing.value?.id === props.itemId) return;
  const task = tasks.value.find((t) => t.id === props.itemId);
  if (task) populate(task);
  else if (!loading.value) error.value = '此任务不存在或当前账号无权访问。';
}
watch(() => props.projectId, load, { immediate: true });
watch(() => props.itemId, syncSelection);
const timer = setInterval(() => {
  if (!document.hidden && !formOpen.value) void load();
}, 5000);
onUnmounted(() => {
  request++;
  clearInterval(timer);
  window.removeEventListener('beforeunload', beforeUnload);
});
function beforeUnload(e: BeforeUnloadEvent) {
  if (dirty.value) {
    e.preventDefault();
    e.returnValue = '';
  }
}
window.addEventListener('beforeunload', beforeUnload);
async function open(task?: Task) {
  if (task) {
    await router.push(taskLocation(task.id));
    return;
  }
  if (!canLeave()) return;
  formOpen.value = false;
  if (props.itemId) await router.push(taskLocation());
  populate();
}
async function close() {
  if (busy.value) return;
  if (props.itemId) await router.push(taskLocation());
  else if (canLeave()) formOpen.value = false;
}
async function save() {
  if (!canEdit.value || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    const body = {
      ...form.value,
      due_at: form.value.due_at
        ? new Date(form.value.due_at).toISOString()
        : null,
      budget_usd:
        form.value.budget_usd === '' ? null : Number(form.value.budget_usd),
    };
    if (editing.value) {
      const original = editing.value;
      const changes = Object.fromEntries(
        Object.entries(body).filter(([key, value]) => {
          const prior = original[key as keyof Task];
          if (key === 'due_at')
            return value
              ? new Date(String(value)).getTime() !==
                  (prior ? new Date(String(prior)).getTime() : null)
              : prior !== null;
          return value !== prior;
        }),
      );
      if (Object.keys(changes).length)
        await patch(`/tasks/${original.id}`, changes);
    } else await post('/tasks', { ...body, project_id: props.projectId });
    formOpen.value = false;
    editing.value = null;
    if (props.itemId)
      await router.replace(taskLocation());
    await load();
  } catch (e: any) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
async function remove() {
  const task = editing.value;
  if (!task || !canEdit.value || busy.value) return;
  if (!window.confirm(`将任务「${task.title}」移入回收站？任务可恢复，实验运行、结果和费用会保留。${dirty.value ? '当前未保存的修改将丢弃。' : ''}`)) return;
  busy.value = deleting.value = true;
  error.value = '';
  try {
    await api(`/tasks/${task.id}`, { method: 'DELETE' });
    tasks.value = tasks.value.filter(item => item.id !== task.id);
    formOpen.value = false;
    editing.value = null;
    notice.value = '任务已移入回收站。';
    await router.replace(taskLocation());
    await load();
  } catch (cause) {
    error.value = cause instanceof ApiError && cause.status === 409
      ? '此任务仍有关联实验正在运行，请先在运行详情中结束或取消。'
      : cause instanceof ApiError && cause.status === 404
        ? '此任务已移入回收站或当前账号无权访问。'
        : cause instanceof Error ? cause.message : '移入回收站失败，请重试。';
  } finally {
    busy.value = deleting.value = false;
  }
}
async function move(task: Task, status: Task['status']) {
  if (!canEdit.value || task.status === status) return;
  try {
    await patch(`/tasks/${task.id}`, { status });
    await load();
  } catch (e: any) {
    error.value = e.message;
  }
}
async function claim() {
  if (!editing.value || !canClaim.value || busy.value) return;
  if (dirty.value && !confirm('认领将放弃当前未保存的表单修改，是否继续？'))
    return;
  busy.value = true;
  error.value = '';
  try {
    await post(`/tasks/${editing.value.id}/claim`, {});
    formOpen.value = false;
    editing.value = null;
    await router.replace(taskLocation());
    await load();
  } catch (e: any) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
function drop(event: DragEvent, status: Task['status']) {
  const task = tasks.value.find(
    (t) => t.id === event.dataTransfer?.getData('text/plain'),
  );
  if (task) void move(task, status);
}
const visible = computed(() =>
  tasks.value
    .filter(
      (t) =>
        (filter.value === 'all' || t.status === filter.value) &&
        (milestoneFilter.value === 'all' || (milestoneFilter.value === 'none' ? !t.milestone_id : t.milestone_id === milestoneFilter.value)) &&
        `${t.title} ${t.description}`
          .toLowerCase()
          .includes(search.value.toLowerCase()),
    )
    .sort(
      (a, b) =>
        pins.compare('task', a, b) || a.priority.localeCompare(b.priority) ||
        (a.due_at ?? '9999').localeCompare(b.due_at ?? '9999'),
    ),
);
const costs = computed(() => {
  const m: Record<string, number> = {};
  for (const r of runs.value)
    if (r.task_id) m[r.task_id] = (m[r.task_id] ?? 0) + r.cost_usd;
  return m;
});
const taskRuns = computed(() =>
  runs.value.filter((r) => r.task_id === editing.value?.id),
);
</script>
<template>
  <section class="page wide tasks-page">
    <PinFeedback />
    <header class="page-heading">
      <div>
        <h1>任务</h1>
        <p>
          {{ tasks.length }} 项任务 ·
          {{ tasks.filter((t) => t.status === 'done').length }} 项完成
        </p>
      </div>
      <button v-if="canEdit" class="primary" :disabled="loading" @click="open()">
        <Plus :size="16" />新建任务
      </button>
    </header>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="error && !formOpen" class="error" role="alert">{{ error }}</p>
    <div class="task-controls">
      <label class="search-field"
        ><Search :size="16" /><input
          v-model="search"
          aria-label="搜索任务"
          placeholder="搜索任务"
          type="search"
      /></label>
      <label class="filter-field"
        ><span class="visually-hidden">筛选状态</span
        ><AppSelect v-model="filter" aria-label="筛选状态" :options="[{ value: 'all', label: '全部状态' }, ...states.map(value => ({ value, label: statusNames[value] }))]" /></label
      >
      <label class="filter-field"><span class="visually-hidden">筛选里程碑</span><AppSelect :model-value="milestoneFilter" :options="milestoneOptions" aria-label="筛选里程碑" @update:model-value="setMilestoneFilter" /></label>
      <div class="view-switch" aria-label="任务视图">
        <button
          :class="{ selected: view === 'list' }"
          :aria-pressed="view === 'list'"
          @click="setView('list')"
        >
          <List :size="16" />列表</button
        ><button
          :class="{ selected: view === 'board' }"
          :aria-pressed="view === 'board'"
          @click="setView('board')"
        >
          <Columns3 :size="16" />看板
        </button>
      </div>
    </div>
    <div v-if="search || filter !== 'all' || milestoneFilter !== 'all'" class="task-filter-summary">
      <span role="status">当前 {{ visible.length }} / 共 {{ tasks.length }} 项任务</span>
      <button class="text-button" @click="clearFilters">清除筛选</button>
    </div>
    <p v-if="loading" class="muted">正在读取任务…</p>
    <template v-else>
      <div v-if="view === 'list'" class="task-list-scroll">
        <table class="task-table">
          <thead>
            <tr>
              <th>任务名称</th>
              <th>状态</th>
              <th class="task-priority-col">优先级</th>
              <th>截止日期</th>
              <th class="task-budget-col">预算</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="task in visible" :key="task.id">
              <td>
                <div class="task-title-actions"><PinControl kind="task" :resource-id="task.id" :title="task.title" /><button class="task-name" @click="open(task)">
                  {{ task.title }}
                </button></div>
                <p v-if="task.milestone_id" class="task-milestone"><RouterLink v-if="milestoneNames.has(task.milestone_id)" :to="`/projects/${projectId}/roadmap/${task.milestone_id}`">{{ milestoneNames.get(task.milestone_id) }}</RouterLink><span v-else>里程碑暂不可用</span></p>
                <p v-if="task.description" class="task-summary">
                  {{ task.description }}
                </p>
              </td>
              <td>
                <span :class="['status', task.status]">{{
                  statusNames[task.status]
                }}</span>
              </td>
              <td class="task-priority-col">
                <span :class="['priority', task.priority]">{{
                  { p0: '高', p1: '普通', p2: '低' }[task.priority]
                }}</span>
              </td>
              <td class="task-deadline">
                {{ task.due_at ? date(task.due_at) : '—' }}
              </td>
              <td class="task-budget-col">{{ money(task.budget_usd) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!visible.length" class="list-empty">
          {{ tasks.length ? '没有符合筛选条件的任务。' : '暂无任务。' }}
        </p>
      </div>
      <div v-else class="board">
        <section
          v-for="state in states"
          :key="state"
          class="board-column"
          @dragover.prevent
          @drop.prevent="drop($event, state)"
        >
          <header>
            <span :class="['status-dot', state]" />
            <h2>{{ statusNames[state] }}</h2>
            <span class="count">{{
              visible.filter((t) => t.status === state).length
            }}</span>
          </header>
          <div class="board-items">
            <article
              v-for="task in visible.filter((t) => t.status === state)"
              :key="task.id"
              class="task-card"
              :draggable="canEdit"
              @dragstart="
                ($event.dataTransfer as DataTransfer).setData(
                  'text/plain',
                  task.id,
                )
              "
            >
              <div class="task-meta"><PinControl kind="task" :resource-id="task.id" :title="task.title" />
                <span :class="['priority', task.priority]">{{
                  { p0: '高优先级', p1: '普通', p2: '低优先级' }[task.priority]
                }}</span
                ><GripVertical v-if="canEdit" :size="14" />
              </div>
              <button class="task-card-open" @click="open(task)"><strong>{{ task.title }}</strong></button>
              <span v-if="task.milestone_id" class="task-milestone">{{ milestoneNames.get(task.milestone_id) || '里程碑暂不可用' }}</span>
              <p v-if="task.description">{{ task.description }}</p>
              <footer>
                <span v-if="task.due_at" class="task-date"
                  ><Calendar :size="12" />{{ date(task.due_at) }}</span
                ><span>{{ money(task.budget_usd) }}</span>
              </footer>
            </article>
            <p
              v-if="!visible.some((t) => t.status === state)"
              class="board-empty"
            >
              暂无任务
            </p>
          </div>
        </section>
      </div>
    </template>
    <DialogRoot :open="formOpen" @update:open="(value) => { if (!value) void close(); }">
      <DialogPortal>
        <DialogOverlay class="drawer-backdrop" />
        <DialogContent class="edit-drawer">
          <DialogDescription class="visually-hidden">查看任务信息、实验状态与预算。</DialogDescription>
          <header>
            <DialogTitle as="h2">
              {{ canEdit ? (editing ? '编辑任务' : '新建任务') : '任务详情' }}
            </DialogTitle>
            <DialogClose class="icon-button" aria-label="关闭任务表单" :disabled="busy">
              <X :size="19" />
            </DialogClose>
          </header>
          <form @submit.prevent="save">
            <fieldset :disabled="!canEdit || busy" class="form-fields">
              <label
                >任务名称<input
                  v-model="form.title"
                  required
                  maxlength="180"
                  placeholder="例如：完成对照实验" /></label
              ><label
                >任务说明<textarea
                  v-model="form.description"
                  rows="5"
                  placeholder="目标、运行配置与完成标准"
                />
              </label>
              <label>里程碑<MilestonePicker v-model="form.milestone_id" :project-id="projectId" :disabled="!canEdit || busy" /></label>
              <div class="form-grid">
                <label
                  >状态<AppSelect v-model="form.status" aria-label="状态" :disabled="busy || !canEdit" :options="states.map(value => ({ value, label: statusNames[value] }))" /></label
                ><label
                  >优先级<AppSelect v-model="form.priority" aria-label="优先级" :disabled="busy || !canEdit" :options="[{ value: 'p0', label: '高' }, { value: 'p1', label: '普通' }, { value: 'p2', label: '低' }]" /></label
                >
              </div>
              <label
                >截止时间<input
                  v-model="form.due_at"
                  type="datetime-local" /></label
              ><label
                >预计预算（USD）<input
                  v-model="form.budget_usd"
                  type="number"
                  min="0"
                  step="0.01"
                  placeholder="可选"
              /></label>
              <p v-if="editing" class="help">
                任务 ID：<code>{{ editing.id }}</code>
              </p>
              <p v-if="error" class="error">{{ error }}</p>
            </fieldset>
            <button v-if="canEdit" class="primary" :disabled="busy">
              {{ busy && !deleting ? '正在处理…' : '保存任务' }}
            </button>
          </form>
          <section v-if="taskRuns.length" class="task-linked-runs">
            <h3>关联运行</h3>
            <RouterLink
              v-for="run in taskRuns"
              :key="run.id"
              :to="`/projects/${projectId}/runs/${run.id}`"
              >{{ run.name }} <span>{{ statusNames[run.status] }}</span></RouterLink
            >
          </section>
          <template v-if="canClaim && editing?.status === 'queued'">
            <p class="help">
              认领后任务进入运行中，请在实验机器启动脚本并使用此任务 ID 上报进度。
            </p>
            <button type="button" class="primary" :disabled="busy" @click="claim">
              {{ busy ? '正在认领…' : '认领任务' }}
            </button>
          </template>
          <div v-if="editing && canEdit" class="task-delete-area">
            <button type="button" class="delete-task" :disabled="busy" @click="remove"><Trash2 :size="15" />{{ deleting ? '正在移入…' : '移入回收站' }}</button>
            <p class="help">可在回收站恢复任务。已有实验运行、结果和费用会保留。</p>
          </div>
        </DialogContent>
      </DialogPortal>
    </DialogRoot>
  </section>
</template>

<style scoped>
.task-title-actions { display: flex; align-items: center; gap: var(--space-1); }
.task-card { position: relative; }
.task-card-open { padding: 0; border: 0; background: transparent; white-space: normal; text-align: left; }
.task-card-open::after { content: ''; position: absolute; inset: 0; }
.task-card :deep(.pin-control) { position: relative; z-index: 1; }
.task-card .task-meta { width: 100%; }
.task-card .task-meta :deep(.pin-control), .task-card .task-meta :deep(.pin-indicator) { margin-right: auto; }

.task-milestone { margin: 4px 0; color: var(--muted); font-size: 12px; }
.task-milestone a { color: var(--muted); }
.task-controls { flex-wrap: wrap; }
.task-delete-area { margin-top: var(--space-6); padding-top: var(--space-4); border-top: 1px solid var(--border); }
.delete-task { display: inline-flex; align-items: center; gap: var(--space-2); padding-inline: 0; border: 0; background: transparent; color: var(--danger, #b83a3a); }
.task-delete-area .help { margin-bottom: 0; }
.task-filter-summary { display: flex; align-items: center; gap: 12px; margin: -4px 0 12px; color: var(--muted); font-size: 12px; }
</style>
