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
import { projectRoleKey, accountKey, canEditProject, canRun } from '../lib/access';
import { useListState } from '../lib/useListState';
import AppSelect from '../components/ui/AppSelect.vue';
import MilestonePicker from '../components/MilestonePicker.vue';
import type { Task, Run, Milestone } from '../lib/types';
const props = defineProps<{ projectId: string; itemId?: string }>();
const pins = useProjectPins(() => props.projectId);
const router = useRouter(), route = useRoute();
const milestones = ref<Milestone[]>([]);
const savedMilestone = ref('all');
const milestoneFilter = computed(() => typeof route.query.milestone === 'string' ? route.query.milestone : savedMilestone.value);
const milestoneNames = computed(() => new Map(milestones.value.map(item => [item.id, item.title])));
const milestoneOptions = computed(() => [{ value: 'all', label: '全部里程碑' }, { value: 'none', label: '未关联里程碑' }, ...milestones.value.map(item => ({ value: item.id, label: item.title })), ...(!['all', 'none'].includes(milestoneFilter.value) && !milestoneNames.value.has(milestoneFilter.value) ? [{ value: milestoneFilter.value, label: '当前里程碑暂不可用' }] : [])]);
function setMilestoneFilter(value: string) {
  savedMilestone.value = value;
  const query = { ...route.query };
  if (value === 'all') delete query.milestone; else query.milestone = value;
  void router.replace({ query });
}
function taskLocation(id?: string) { return { path: `/projects/${props.projectId}/tasks${id ? `/${id}` : ''}`, query: route.query }; }
function clearFilters() { search.value = ''; filter.value = 'all'; ownership.value = 'all'; setMilestoneFilter('all'); }
const tasks = ref<Task[]>([]),
  runs = ref<Run[]>([]),
  error = ref(''),
  loading = ref(true);
const editing = ref<Task | null>(null),
  formOpen = ref(false),
  busy = ref(false),
  deleting = ref(false);
const notice = ref('');
const members = ref<{ id: string; display_name: string }[]>([]);
const accountId = inject(accountKey);
const conflict = ref<Task | null>(null);
const selected = ref<string[]>([]), bulkBusy = ref(false), bulkStatus = ref(''), bulkAssignee = ref('');
const transferTo = ref('');
const ownership = ref('all');
const search = ref(''),
  filter = ref('all'),
  view = ref<'list' | 'board'>('list');
const listScroll = ref<HTMLElement | null>(null);
const listState = useListState('tasks', () => props.projectId, () => !loading.value && view.value === 'list', () => listScroll.value);
const memberOptions = computed(() => [{ value: '', label: '未分配' }, ...members.value.map(member => ({ value: member.id, label: member.display_name }))]);
const assigneeOptions = computed(() => [
  ...memberOptions.value,
  ...(form.value.assignee_user_id && !members.value.some(member => member.id === form.value.assignee_user_id)
    ? [{ value: form.value.assignee_user_id, label: `${editing.value?.assignee_name || '原负责人'}（已不可分配）`, disabled: true }] : []),
]);

watch(() => props.projectId, (projectId) => {
  const saved = listState.filters.value;
  search.value = saved.search || '';
  filter.value = ['all', 'todo', 'queued', 'running', 'done', 'failed'].includes(saved.status || '') ? saved.status! : 'all';
  ownership.value = saved.ownership === 'mine' ? 'mine' : 'all';
  savedMilestone.value = typeof route.query.milestone === 'string' ? route.query.milestone : saved.milestone || 'all';
  selected.value = [];
  try {
    view.value = localStorage.getItem(`workbench:tasks:${projectId}:view`) === 'board' ? 'board' : 'list';
  } catch {
    view.value = 'list';
  }
}, { immediate: true });
watch([search, filter, ownership, milestoneFilter], () => listState.setFilters({ search: search.value, status: filter.value, ownership: ownership.value, milestone: milestoneFilter.value }));
function setView(value: 'list' | 'board') {
  listState.captureScroll();
  view.value = value;
  if (value === 'list') void listState.restoreScroll();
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
  assignee_user_id: '',
});
const form = ref(empty()),
  baseline = ref(JSON.stringify(empty()));
const dirty = computed(
  () => formOpen.value && JSON.stringify(form.value) !== baseline.value,
);
function canLeave() {
  return (
    !bulkBusy.value && !(busy.value && formOpen.value) &&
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
    const [nextTasks, nextRuns, nextMilestones, nextMembers] = await Promise.all([
      api<Task[]>(`/tasks?project_id=${props.projectId}`),
      api<Run[]>(`/runs?project_id=${props.projectId}`),
      api<Milestone[]>(`/milestones?project_id=${props.projectId}`),
      api<{ id: string; display_name: string }[]>(`/projects/${props.projectId}/assignable-members`),
      pins.refresh(),
    ]);
    if (seq !== request) return;
    tasks.value = nextTasks;
    runs.value = nextRuns;
    milestones.value = nextMilestones;
    members.value = nextMembers;
    selected.value = selected.value.filter(id => nextTasks.some(task => task.id === id));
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
  conflict.value = null;
  transferTo.value = '';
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
        assignee_user_id: task.assignee_user_id ?? '',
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
watch(() => props.projectId, () => { loading.value = true; void load(); }, { immediate: true });
watch(() => props.itemId, syncSelection);
const timer = setInterval(() => {
  if (!document.hidden && !formOpen.value && !bulkBusy.value && !selected.value.length) void load();
}, 5000);
onUnmounted(() => {
  request++;
  clearInterval(timer);
  window.removeEventListener('beforeunload', beforeUnload);
});
function beforeUnload(e: BeforeUnloadEvent) {
  if (dirty.value || bulkBusy.value) {
    e.preventDefault();
    e.returnValue = '';
  }
}
window.addEventListener('beforeunload', beforeUnload);
async function open(task?: Task) {
  if (task) {
    listState.captureScroll();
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
      assignee_user_id: form.value.assignee_user_id || null,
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
        await patch(`/tasks/${original.id}`, { ...changes, version: original.version });
    } else await post('/tasks', { ...body, project_id: props.projectId });
    formOpen.value = false;
    editing.value = null;
    if (props.itemId)
      await router.replace(taskLocation());
    await load();
  } catch (e: any) {
    error.value = e.message;
    await inspectConflict(e);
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
    await api(`/tasks/${task.id}?version=${task.version}`, { method: 'DELETE' });
    tasks.value = tasks.value.filter(item => item.id !== task.id);
    formOpen.value = false;
    editing.value = null;
    notice.value = '任务已移入回收站。';
    await router.replace(taskLocation());
    await load();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '移入回收站失败，请重试。';
    await inspectConflict(cause);
  } finally {
    busy.value = deleting.value = false;
  }
}
async function move(task: Task, status: Task['status']) {
  if (!canEdit.value || task.status === status) return;
  try {
    await patch(`/tasks/${task.id}`, { status, version: task.version });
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
async function inspectConflict(cause: unknown) {
  if (!(cause instanceof ApiError) || cause.status !== 409 || !editing.value) return;
  try {
    const latest = await api<Task>(`/tasks/${editing.value.id}`);
    if (latest.version !== editing.value.version) conflict.value = latest;
  } catch { /* Keep the current draft and original request error available. */ }
}
const fieldLabels: Record<string, string> = { title: '任务名称', description: '任务说明', status: '状态', priority: '优先级', due_at: '截止时间', budget_usd: '预算', milestone_id: '里程碑', assignee_user_id: '负责人' };
const draftChanges = computed(() => {
  const original = JSON.parse(baseline.value);
  return Object.entries(form.value).filter(([key, value]) => value !== original[key]);
});
function fieldValue(key: string, value: unknown): string {
  if (key === 'assignee_user_id') return members.value.find(member => member.id === value)?.display_name || (value ? '原负责人' : '未分配');
  if (key === 'milestone_id') return milestoneNames.value.get(String(value)) || '未关联';
  if (key === 'status') return statusNames[String(value)] || String(value);
  if (key === 'priority') return { p0: '高', p1: '普通', p2: '低' }[String(value)] || String(value);
  if (key === 'due_at') return value ? date(String(value)) : '未设定';
  return value === null || value === '' ? '未设定' : String(value);
}
async function retryDraft() {
  const latest = conflict.value;
  if (!latest || busy.value) return;
  const changes = Object.fromEntries(draftChanges.value);
  populate(latest);
  Object.assign(form.value, changes);
  await save();
}
const canRelease = computed(() => !!editing.value?.claimed_at && (canEdit.value || editing.value.claimed_by_user_id === accountId?.value));
async function release(transfer = false) {
  if (!editing.value || !canRelease.value || busy.value || (transfer && !transferTo.value)) return;
  if (dirty.value && !confirm('此操作将关闭表单并丢弃未保存的修改，是否继续？')) return;
  busy.value = true;
  error.value = '';
  try {
    const updated = await post<Task>(`/tasks/${editing.value.id}/${transfer ? 'transfer' : 'release'}`, {
      version: editing.value.version, ...(transfer ? { assignee_user_id: transferTo.value } : {}),
    });
    populate(updated);
    await load();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '任务操作失败';
    await inspectConflict(cause);
  } finally { busy.value = false; }
}
const allSelected = computed(() => visible.value.length > 0 && visible.value.every(task => selected.value.includes(task.id)));
function toggleAll(checked: boolean) {
  selected.value = checked ? [...new Set([...selected.value, ...visible.value.map(task => task.id)])] : selected.value.filter(id => !visible.value.some(task => task.id === id));
}
async function bulk(action: 'status' | 'assignee' | 'trash') {
  if (!canEdit.value || bulkBusy.value || !selected.value.length) return;
  if (action === 'status' && !bulkStatus.value) return;
  if (action === 'assignee' && !bulkAssignee.value) return;
  if (action === 'trash' && !confirm(`将选中的 ${selected.value.length} 项任务移入回收站？实验运行、结果和费用会保留。`)) return;
  bulkBusy.value = true;
  ++request;
  const snapshot = tasks.value.filter(task => selected.value.includes(task.id));
  const failed: { id: string; title: string; message: string }[] = [];
  let succeeded = 0;
  for (const task of snapshot) {
    try {
      if (action === 'trash') await api(`/tasks/${task.id}?version=${task.version}`, { method: 'DELETE' });
      else await patch(`/tasks/${task.id}`, { version: task.version, ...(action === 'status' ? { status: bulkStatus.value } : { assignee_user_id: bulkAssignee.value === 'none' ? null : bulkAssignee.value }) });
      succeeded++;
    } catch (cause) { failed.push({ id: task.id, title: task.title, message: cause instanceof Error ? cause.message : '操作失败' }); }
  }
  selected.value = failed.map(task => task.id);
  bulkFailures.value = failed;
  notice.value = `已处理 ${succeeded} 项${failed.length ? `，${failed.length} 项未完成。失败项仍保留选中，请查看原因后重试。` : '。'}`;
  await load();
  bulkBusy.value = false;
}
const bulkFailures = ref<{ id: string; title: string; message: string }[]>([]);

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
        (ownership.value === 'all' || t.assignee_user_id === accountId?.value || t.claimed_by_user_id === accountId?.value || t.claimed_by_member_user_id === accountId?.value) &&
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
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="error && !formOpen" class="error" role="alert">{{ error }}</p>
    <div class="task-controls">
      <AppSelect v-model="ownership" aria-label="任务归属" :options="[{ value: 'all', label: '全部任务' }, { value: 'mine', label: '我的任务' }]" />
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
    <div v-if="search || filter !== 'all' || milestoneFilter !== 'all' || ownership !== 'all'" class="task-filter-summary">
      <span role="status">当前 {{ visible.length }} / 共 {{ tasks.length }} 项任务</span>
      <button class="text-button" @click="clearFilters">清除筛选</button>
    </div>
    <div v-if="canEdit && selected.length" class="task-bulk" aria-label="批量任务操作">
      <span>已选 {{ selected.length }} 项</span>
      <AppSelect v-model="bulkStatus" aria-label="批量状态" :disabled="bulkBusy" :options="[{ value: '', label: '选择状态' }, ...states.map(value => ({ value, label: statusNames[value] }))]" />
      <button :disabled="bulkBusy || !bulkStatus" @click="bulk('status')">修改状态</button>
      <AppSelect v-model="bulkAssignee" aria-label="批量负责人" :disabled="bulkBusy" :options="[{ value: '', label: '选择负责人' }, { value: 'none', label: '取消分配' }, ...members.map(member => ({ value: member.id, label: member.display_name }))]" />
      <button :disabled="bulkBusy || !bulkAssignee" @click="bulk('assignee')">分配负责人</button>
      <button :disabled="bulkBusy" @click="bulk('trash')">移入回收站</button>
      <button :disabled="bulkBusy" @click="selected = []; bulkFailures = []">取消选择</button>
    </div>
    <ul v-if="bulkFailures.length" class="error" role="alert"><li v-for="failure in bulkFailures" :key="failure.id">{{ failure.title }}：{{ failure.message }}</li></ul>
    <p v-if="loading" class="muted">正在读取任务…</p>
    <template v-else>
      <div v-if="view === 'list'" ref="listScroll" class="task-list-scroll">
        <table class="task-table">
          <thead>
            <tr>
              <th v-if="canEdit" class="selection-col"><input type="checkbox" aria-label="选择当前列表全部任务" :checked="allSelected" :disabled="bulkBusy" @change="toggleAll(($event.target as HTMLInputElement).checked)" /></th>
              <th class="task-title-col">任务名称</th>
              <th class="task-people-col">负责人 / 领取者</th>
              <th class="task-status-col">状态</th>
              <th class="task-priority-col">优先级</th>
              <th class="task-deadline-col">截止日期</th>
              <th class="task-budget-col">预算</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="task in visible" :key="task.id">
              <td v-if="canEdit" class="selection-col"><input v-model="selected" type="checkbox" :value="task.id" :aria-label="`选择任务 ${task.title}`" :disabled="bulkBusy" /></td>
              <td>
                <div class="task-title-actions"><PinControl kind="task" :resource-id="task.id" :title="task.title" /><button class="task-name" @click="open(task)">
                  {{ task.title }}
                </button></div>
                <p v-if="task.milestone_id" class="task-milestone"><RouterLink v-if="milestoneNames.has(task.milestone_id)" :to="`/projects/${projectId}/roadmap/${task.milestone_id}`">{{ milestoneNames.get(task.milestone_id) }}</RouterLink><span v-else>里程碑暂不可用</span></p>
                <p v-if="task.description" class="task-summary">
                  {{ task.description }}
                </p>
                <p class="task-mobile-people">{{ task.assignee_name || '未分配' }}<span v-if="task.claimed_at"> · {{ task.claimed_by_token_id ? 'Token · ' : '' }}{{ task.claimant_name }} 领取</span><span v-if="task.due_at"> · {{ date(task.due_at) }}</span></p>
              </td>
              <td class="task-people"><span>{{ task.assignee_name || '未分配' }}</span><small v-if="task.claimed_at">{{ task.claimed_by_token_id ? 'Token · ' : '' }}{{ task.claimant_name || '领取者' }} · {{ date(task.claimed_at) }}</small></td>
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
              <div class="task-meta"><input v-if="canEdit" v-model="selected" type="checkbox" :value="task.id" :aria-label="`选择任务 ${task.title}`" :disabled="bulkBusy" /><PinControl kind="task" :resource-id="task.id" :title="task.title" />
                <span :class="['priority', task.priority]">{{
                  { p0: '高优先级', p1: '普通', p2: '低优先级' }[task.priority]
                }}</span
                ><GripVertical v-if="canEdit" :size="14" />
              </div>
              <button class="task-card-open" @click="open(task)"><strong>{{ task.title }}</strong></button>
              <span v-if="task.milestone_id" class="task-milestone">{{ milestoneNames.get(task.milestone_id) || '里程碑暂不可用' }}</span>
              <p v-if="task.description">{{ task.description }}</p>
              <div class="task-people"><span>{{ task.assignee_name || '未分配' }}</span><small v-if="task.claimed_at">领取：{{ task.claimed_by_token_id ? 'Token · ' : '' }}{{ task.claimant_name }} · {{ date(task.claimed_at) }}</small></div>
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
              <label>负责人<AppSelect v-model="form.assignee_user_id" aria-label="负责人" :disabled="busy || !canEdit" :options="assigneeOptions" /></label>
              <p v-if="editing?.claimed_at" class="help">当前领取者：{{ editing.claimed_by_token_id ? 'Token · ' : '' }}{{ editing.claimant_name }} · {{ date(editing.claimed_at) }}</p>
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
              <p v-if="error" class="error" role="alert">{{ error }}</p>
            </fieldset>
            <button v-if="canEdit" class="primary" :disabled="busy">
              {{ busy && !deleting ? '正在处理…' : '保存任务' }}
            </button>
          </form>
          <section v-if="conflict" class="task-conflict" aria-label="任务编辑冲突">
            <h3>任务已有更新，草稿已保留</h3>
            <p class="help">当前版本 {{ conflict.version }}。请核对待修改字段；其余字段将保留最新内容。</p>
            <table><thead><tr><th>字段</th><th>最新内容</th><th>草稿内容</th></tr></thead><tbody><tr v-for="[key, value] in draftChanges" :key="key"><th>{{ fieldLabels[key] }}</th><td>{{ fieldValue(key, conflict[key as keyof Task]) }}</td><td>{{ fieldValue(key, value) }}</td></tr></tbody></table>
            <button v-if="canEdit && draftChanges.length" :disabled="busy" @click="retryDraft">保留这些修改并重试</button>
            <button :disabled="busy" @click="populate(conflict)">采用最新内容</button>
          </section>
          <section v-if="canRelease" class="task-release" aria-label="任务交接">
            <h3>任务交接</h3>
            <button class="task-secondary-action" :disabled="busy" @click="release()">释放任务</button>
            <label>转交给<AppSelect v-model="transferTo" aria-label="转交给" :disabled="busy" :options="members.map(member => ({ value: member.id, label: member.display_name }))" /></label>
            <button class="task-secondary-action" :disabled="busy || !transferTo" @click="release(true)">转交并等待领取</button>
          </section>
          <section v-if="taskRuns.length" class="task-linked-runs">
            <h3>关联运行</h3>
            <RouterLink
              v-for="run in taskRuns"
              :key="run.id"
              :to="`/projects/${projectId}/runs/${run.id}`"
              >{{ run.name }} <span>{{ statusNames[run.status] }}</span></RouterLink
            >
          </section>
          <section v-if="canClaim && editing?.status === 'queued'" class="task-execution" aria-label="执行任务">
            <h3>执行任务</h3>
            <p class="help">
              认领后任务进入运行中，请在实验机器启动脚本并使用此任务 ID 上报进度。
            </p>
            <button type="button" class="task-secondary-action" :disabled="busy" @click="claim">
              {{ busy ? '正在认领…' : '认领任务' }}
            </button>
          </section>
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
.task-bulk { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 12px 0; }
.task-bulk :deep(.app-select-trigger), .task-controls > :deep(.app-select-trigger) { width: auto; min-width: 120px; }
.task-mobile-people { display: none; }
.task-table { min-width: 640px; }
.task-table th { width: auto; }
.task-table th.selection-col { width: 40px; }
.task-table th.task-title-col { width: 34%; }
.task-table th.task-people-col { width: 20%; }
.task-table th.task-priority-col { width: 9%; }
.task-table th.task-budget-col { width: 10%; }
.selection-col input, .task-meta input { width: 16px; height: 16px; accent-color: var(--accent); }
.task-meta input { position: relative; z-index: 1; }
.task-people { min-width: 115px; font-size: 12px; }
.task-people span, .task-people small { display: block; }
.task-people small { color: var(--muted); margin-top: 4px; }
.task-release, .task-execution { display: grid; gap: var(--space-3); margin-top: var(--space-6); padding-top: var(--space-4); border-top: 1px solid var(--border); }
.task-release h3, .task-execution h3 { margin: 0; font-size: 14px; }
.task-execution .help { margin: 0; }
.task-secondary-action { width: 100%; border: 1px solid var(--border); background: var(--surface); }
.task-secondary-action:hover:not(:disabled) { background: var(--control-hover); }
.task-conflict { padding: 16px 0; }
.task-conflict table { width: 100%; table-layout: fixed; font-size: 12px; }
.task-conflict td, .task-conflict th { overflow-wrap: anywhere; white-space: pre-wrap; padding: 6px; vertical-align: top; }
.task-conflict button { margin: 12px 8px 0 0; }
.task-title-actions { display: flex; align-items: flex-start; gap: 4px; }
.task-title-actions :deep(.pin-control), .task-title-actions :deep(.pin-indicator) { margin: -5px 0 -5px -8px; }
.task-card { position: relative; }
.task-card-open { padding: 0; border: 0; background: transparent; white-space: normal; text-align: left; }
.task-card-open::after { content: ''; position: absolute; inset: 0; }
.task-card :deep(.pin-control) { position: relative; z-index: 1; }
.task-card .task-meta { width: 100%; align-items: center; gap: 6px; margin-bottom: 6px; }
.task-card .task-meta :deep(.pin-control), .task-card .task-meta :deep(.pin-indicator) { margin: -4px auto -4px -2px; }

.task-milestone { margin: 4px 0; color: var(--muted); font-size: 12px; }
.task-milestone a { color: var(--muted); }
.task-controls { flex-wrap: wrap; }
.task-delete-area { margin-top: var(--space-6); padding-top: var(--space-4); border-top: 1px solid var(--border); }
.delete-task { display: inline-flex; align-items: center; gap: var(--space-2); padding-inline: 8px; border-color: transparent; background: transparent; color: var(--danger, #b83a3a); }
.delete-task:hover:not(:disabled) { background: #fdf1f2; border-color: transparent; }
.task-delete-area .help { margin-bottom: 0; }
.task-filter-summary { display: flex; align-items: center; gap: 12px; margin: -4px 0 12px; color: var(--muted); font-size: 12px; }
@media (max-width: 850px) {
  .task-title-actions :deep(.pin-control), .task-title-actions :deep(.pin-indicator) { margin: -9px 0 -9px -8px; }
}
@media (max-width: 700px) {
  .task-table { min-width: 0; }
  .task-table th.task-title-col { width: auto; }
  .task-table th.task-status-col { width: 76px; }
  .task-table th.selection-col { width: 34px; }
  .task-people-col, .task-table .task-people, .task-deadline-col, .task-deadline { display: none; }
  .task-mobile-people { display: block; margin: 5px 0 0; font-size: 11px; color: var(--muted); overflow-wrap: anywhere; }
  .filter-field { max-width: none; flex: 1; min-width: 140px; }
}
</style>
