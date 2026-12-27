<script setup lang="ts">
import ListToolbar from '../components/ListToolbar.vue';
import PageHeading from '../components/PageHeading.vue';
import ActionNotice from '../components/ui/ActionNotice.vue';
import { AGENT_INSTRUCTIONS_TEMPLATE } from '../lib/taskInstructions';
import { useProjectPins } from '../lib/projectPins';
import PinControl from '../components/PinControl.vue';
import PinFeedback from '../components/PinFeedback.vue';
import { ref, watch, computed, inject, nextTick, onUnmounted } from 'vue';
import {
  DialogRoot, DialogPortal, DialogOverlay, DialogContent,
  DialogTitle, DialogDescription, DialogClose,
} from 'reka-ui';
import { useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router';
import {
  Plus,
  RefreshCw,
  Calendar,
  GripVertical,
  X,
  List,
  Columns3,
  Trash2,
  Copy,
} from 'lucide-vue-next';
import { api, ApiError, post, patch, money, date, statusNames, taskStatusNames } from '../lib/api';
import { projectRoleKey, accountKey, canEditProject, canRun } from '../lib/access';
import { useListState } from '../lib/useListState';
import AppSelect from '../components/ui/AppSelect.vue';
import MilestonePicker from '../components/MilestonePicker.vue';
import type { BudgetItem, Task, Run, Milestone } from '../lib/types';

interface MetricLimitDraft {
  metric: string;
  value: string | number;
}

interface BudgetDraftRow {
  component: string;
  resource: string;
  limits: MetricLimitDraft[];
  budget_usd: string | number;
}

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
const selected = ref(new Set<string>()), bulkBusy = ref(false), bulkStatus = ref(''), bulkAssignee = ref('');
const bulkFailures = ref<{ id: string; title: string; message: string }[]>([]);
const transferTo = ref('');
const ownership = ref('all');
const search = ref(''),
  filter = ref('all'),
  view = ref<'list' | 'board'>('list');
const listScroll = ref<HTMLElement | null>(null);
const switchedView = ref(false);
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
  filter.value = saved.status && Object.hasOwn(taskStatusNames, saved.status) ? saved.status : 'all';
  ownership.value = saved.ownership === 'mine' ? 'mine' : 'all';
  savedMilestone.value = typeof route.query.milestone === 'string' ? route.query.milestone : saved.milestone || 'all';
  selected.value.clear();
  bulkFailures.value = [];
  try {
    view.value = localStorage.getItem(`workbench:tasks:${projectId}:view`) === 'board' ? 'board' : 'list';
  } catch {
    view.value = 'list';
  }
}, { immediate: true });
watch([search, filter, ownership, milestoneFilter], () => listState.setFilters({ search: search.value, status: filter.value, ownership: ownership.value, milestone: milestoneFilter.value }));
function setView(value: 'list' | 'board') {
  if (value === view.value) return;
  listState.captureScroll();
  switchedView.value = true;
  view.value = value;
  try {
    localStorage.setItem(`workbench:tasks:${props.projectId}:view`, value);
  } catch {
    // The selected view remains usable when browser storage is unavailable.
  }
}
const role = inject(projectRoleKey),
  canEdit = computed(() => canEditProject(role?.value));
const assignedElsewhere = computed(() => !!editing.value?.assignee_user_id && editing.value.assignee_user_id !== accountId?.value);
const canClaim = computed(() => canRun(role?.value) && (canEdit.value || !assignedElsewhere.value));
const states = Object.keys(taskStatusNames) as Task['status'][];
const statusOptions = states.map(value => ({ value, label: taskStatusNames[value] }));
const copyInstructionsStatus = ref('');
const copyAgentButton = ref<HTMLButtonElement>();
const toBudgetDraft = (item: BudgetItem): BudgetDraftRow => ({
  component: item.component,
  resource: item.resource,
  limits: Object.entries(item.limits ?? {}).map(([metric, value]) => ({
    metric,
    value: String(value),
  })),
  budget_usd: item.budget_usd == null ? '' : String(item.budget_usd),
});
const empty = () => ({
  title: '',
  description: '',
  agent_instructions: '',
  status: 'todo' as Task['status'],
  priority: 'p1' as Task['priority'],
  due_at: '',
  budget_usd: '',
  budget_breakdown: [] as BudgetDraftRow[],
  milestone_id: null as string | null,
  assignee_user_id: '',
});
function normalizeDraftScalar(value: unknown): string {
  return value == null ? '' : String(value).trim();
}
function normalizeFormSnapshot(data: ReturnType<typeof empty>) {
  return {
    ...data,
    budget_usd: normalizeDraftScalar(data.budget_usd),
    budget_breakdown: data.budget_breakdown.map((row) => ({
      component: normalizeDraftScalar(row.component),
      resource: normalizeDraftScalar(row.resource),
      limits: row.limits.map((limit) => ({
        metric: normalizeDraftScalar(limit.metric),
        value: normalizeDraftScalar(limit.value),
      })),
      budget_usd: normalizeDraftScalar(row.budget_usd),
    })),
  };
}
const form = ref(empty()),
  baseline = ref(JSON.stringify(normalizeFormSnapshot(empty())));
const dirty = computed(
  () => formOpen.value && JSON.stringify(normalizeFormSnapshot(form.value)) !== baseline.value,
);
const breakdownUsdSum = computed<number | null>(() => {
  const nums = form.value.budget_breakdown
    .map((row) => {
      const trimmed = String(row.budget_usd).trim();
      if (!trimmed) return null;
      const n = Number(trimmed);
      return Number.isFinite(n) && n >= 0 ? n : null;
    })
    .filter((n): n is number => n !== null);
  if (!nums.length) return null;
  return nums.reduce((acc, n) => acc + n, 0);
});
function addBudgetRow() {
  form.value.budget_breakdown.push({
    component: '',
    resource: '',
    limits: [],
    budget_usd: '',
  });
}
function removeBudgetRow(index: number) {
  form.value.budget_breakdown.splice(index, 1);
}
function addBudgetLimit(rowIndex: number) {
  form.value.budget_breakdown[rowIndex]?.limits.push({ metric: '', value: '' });
}
function removeBudgetLimit(rowIndex: number, limitIndex: number) {
  form.value.budget_breakdown[rowIndex]?.limits.splice(limitIndex, 1);
}
function syncBreakdownTotal() {
  if (breakdownUsdSum.value !== null) {
    form.value.budget_usd = String(Number(breakdownUsdSum.value.toFixed(6)));
  }
}
function insertAgentTemplate() {
  if (!form.value.agent_instructions.trim()) {
    form.value.agent_instructions = AGENT_INSTRUCTIONS_TEMPLATE;
  }
}
async function copyAgentBrief(task: Task) {
  const lines = [
    `请使用 $research-workbench 执行「${task.title}」。`,
    `- project_id: ${task.project_id}`,
    `- task_id: ${task.id}`,
    '先按任务 ID 读取最新的 agent_instructions、任务说明和预算。',
    `任务为「${taskStatusNames.queued}」（queued）时调用 client.claim_task(task_id)，核对返回的指令。任务为「${taskStatusNames.running}」（running）时先检查认领记录和关联运行。已有活动运行时先汇报进度，避免重复启动。`,
    '网页认领后使用领取者的个人凭证，Token 认领后使用原凭证。创建运行时传入 task_id，SDK 支持 task_version 时一并传入核对后的 task["version"]。创建成功后再启动实验，上报心跳、费用和结果。',
  ];
  if (task.budget_usd !== null) lines.push(`预算上限为 ${task.budget_usd} 美元。`);
  if (task.agent_instructions?.trim()) {
    lines.push('', '### Agent 执行指令', task.agent_instructions.trim());
  }
  try {
    await navigator.clipboard.writeText(lines.join('\n'));
    copyInstructionsStatus.value = '已复制到剪贴板';
  } catch {
    copyInstructionsStatus.value = '复制失败，请手动选中复制。';
  }
}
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
const refreshing = ref(false);
async function load() {
  const seq = ++request;
  refreshing.value = true;
  void pins.refresh();
  try {
    const [nextTasks, nextRuns, nextMilestones, nextMembers] = await Promise.all([
      api<Task[]>(`/tasks?project_id=${props.projectId}`),
      api<Run[]>(`/runs?project_id=${props.projectId}`),
      api<Milestone[]>(`/milestones?project_id=${props.projectId}`),
      api<{ id: string; display_name: string }[]>(`/projects/${props.projectId}/assignable-members`),
    ]);
    if (seq !== request) return;
    tasks.value = nextTasks;
    runs.value = nextRuns;
    milestones.value = nextMilestones;
    members.value = nextMembers;
    error.value = '';
    loading.value = false;
    syncSelection();
  } catch (e: any) {
    if (seq === request) error.value = e.message;
  } finally {
    if (seq === request) loading.value = refreshing.value = false;
  }
}
function populate(task?: Task) {
  editing.value = task ?? null;
  conflict.value = null;
  transferTo.value = '';
  copyInstructionsStatus.value = '';
  form.value = task
    ? {
        title: task.title,
        description: task.description,
        agent_instructions: task.agent_instructions ?? '',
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
        budget_breakdown: (task.budget_breakdown ?? []).map(toBudgetDraft),
        milestone_id: task.milestone_id ?? null,
        assignee_user_id: task.assignee_user_id ?? '',
      }
    : { ...empty(), milestone_id: milestoneNames.value.has(milestoneFilter.value) ? milestoneFilter.value : null };
  baseline.value = JSON.stringify(normalizeFormSnapshot(form.value));
  formOpen.value = true;
  error.value = '';
}
function syncSelection() {
  if (!props.itemId) {
    formOpen.value = false;
    editing.value = null;
    return;
  }
  if (loading.value) return;
  if (formOpen.value && (editing.value?.id ?? 'new') === props.itemId) return;
  if (props.itemId === 'new' && canEdit.value) {
    populate();
    return;
  }
  const task = tasks.value.find((t) => t.id === props.itemId);
  if (task) populate(task);
  else error.value = '此任务不存在或当前账号无权访问。';
}
watch(() => props.projectId, () => { loading.value = true; void load(); }, { immediate: true });
let reloadOnReturn = false;
watch(() => props.itemId, (id) => {
  syncSelection();
  if (!id && reloadOnReturn) {
    reloadOnReturn = false;
    void load();
  }
});
watch(canEdit, () => {
  if (props.itemId === 'new') syncSelection();
});
function refreshIfIdle() {
  if (!document.hidden && !refreshing.value && !formOpen.value && !busy.value && !bulkBusy.value && !selected.value.size) void load();
}
const timer = setInterval(refreshIfIdle, 5000);
document.addEventListener('visibilitychange', refreshIfIdle);
onUnmounted(() => {
  request++;
  clearInterval(timer);
  document.removeEventListener('visibilitychange', refreshIfIdle);
  window.removeEventListener('beforeunload', beforeUnload);
});
function beforeUnload(e: BeforeUnloadEvent) {
  if (dirty.value || bulkBusy.value) {
    e.preventDefault();
    e.returnValue = '';
  }
}
window.addEventListener('beforeunload', beforeUnload);
const focusInstructions = ref(false);
const instructionsInput = ref<HTMLTextAreaElement>();
function focusTaskField(event: Event) {
  if (!focusInstructions.value) return;
  event.preventDefault();
  instructionsInput.value?.focus();
  focusInstructions.value = false;
}
async function open(task?: Task, instructions = false) {
  focusInstructions.value = instructions;
  listState.captureScroll();
  await router.push(taskLocation(task?.id ?? 'new'));
}
function returnToList() {
  const list = taskLocation();
  if (window.history.state?.back === router.resolve(list).fullPath) router.back();
  else void router.replace(list);
}
function finishEdit() {
  formOpen.value = false;
  editing.value = null;
  reloadOnReturn = true;
  returnToList();
}
function parseOptionalFloat(raw: string | number, label: string): number | null {
  const trimmed = normalizeDraftScalar(raw);
  if (!trimmed) return null;
  const n = Number(trimmed);
  if (!Number.isFinite(n) || n < 0) {
    throw new Error(`${label}必须是非负有限数字。`);
  }
  return n;
}
function serializeBudgetBreakdown(rows: BudgetDraftRow[]): BudgetItem[] | null {
  if (!rows.length) return null;
  return rows.map((row, idx) => {
    const component = normalizeDraftScalar(row.component);
    const resource = normalizeDraftScalar(row.resource);
    if (!component || !resource) {
      throw new Error(`子项 ${idx + 1} 必须填写组件和资源标识。`);
    }
    const limits: Record<string, number> = {};
    for (const [lIdx, entry] of row.limits.entries()) {
      const metric = normalizeDraftScalar(entry.metric);
      const rawVal = normalizeDraftScalar(entry.value);
      if (!metric && !rawVal) continue;
      if (!metric) throw new Error(`子项 ${idx + 1} 第 ${lIdx + 1} 个计量上限缺少指标名。`);
      if (Object.hasOwn(limits, metric)) {
        throw new Error(`子项 ${idx + 1} 包含重复计量指标「${metric}」。`);
      }
      const val = parseOptionalFloat(rawVal, `子项 ${idx + 1} 指标「${metric}」上限`);
      if (val === null) throw new Error(`子项 ${idx + 1} 指标「${metric}」上限不能为空。`);
      limits[metric] = val;
    }
    return {
      component,
      resource,
      limits,
      budget_usd: parseOptionalFloat(row.budget_usd, `子项 ${idx + 1} 美元预算`),
    };
  });
}
async function save() {
  if (!canEdit.value || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    const serializedBreakdown = serializeBudgetBreakdown(form.value.budget_breakdown);
    const explicitBudget = parseOptionalFloat(form.value.budget_usd, '预计总预算（USD）');
    const body: Record<string, unknown> = {
      title: form.value.title,
      description: form.value.description,
      agent_instructions: form.value.agent_instructions,
      status: form.value.status,
      priority: form.value.priority,
      milestone_id: form.value.milestone_id,
      assignee_user_id: form.value.assignee_user_id || null,
      due_at: form.value.due_at
        ? new Date(form.value.due_at).toISOString()
        : null,
      budget_usd: explicitBudget,
      budget_breakdown: serializedBreakdown,
    };
    if (editing.value) {
      const original = editing.value;
      const changes = Object.fromEntries(
        Object.entries(body).filter(([key, value]) => {
          const prior = original[key as keyof Task];
          if (key === 'due_at') return form.value.due_at !== JSON.parse(baseline.value).due_at;
          if (key === 'budget_breakdown')
            return JSON.stringify(value ?? null) !== JSON.stringify(prior ?? null);
          if (key === 'agent_instructions')
            return value !== (prior ?? '');
          return value !== prior;
        }),
      );
      if (explicitBudget === null && breakdownUsdSum.value !== null) {
        const autoSum = Number(breakdownUsdSum.value.toFixed(6));
        if (autoSum !== original.budget_usd) {
          changes.budget_usd = autoSum;
        } else {
          delete changes.budget_usd;
        }
      } else if ('budget_breakdown' in changes && explicitBudget !== null) {
        changes.budget_usd = explicitBudget;
      }
      if (Object.keys(changes).length)
        await patch(`/tasks/${original.id}`, { ...changes, version: original.version });
    } else await post('/tasks', { ...body, project_id: props.projectId });
    finishEdit();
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
    notice.value = '任务已移入回收站。';
    finishEdit();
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
    const claimed = await post<Task>(`/tasks/${editing.value.id}/claim`, {});
    populate(claimed);
    await load();
    copyAgentButton.value?.focus();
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
const fieldLabels: Record<string, string> = {
  title: '任务名称',
  description: '任务说明',
  agent_instructions: 'Agent 执行指令',
  status: '状态',
  priority: '优先级',
  due_at: '截止时间',
  budget_usd: '预算',
  budget_breakdown: '子项预算',
  milestone_id: '里程碑',
  assignee_user_id: '负责人',
};
const draftChanges = computed(() => {
  const original = JSON.parse(baseline.value);
  const current = normalizeFormSnapshot(form.value);
  return Object.entries(current).filter(
    ([key, value]) => JSON.stringify(value) !== JSON.stringify(original[key]),
  );
});
function fieldValue(key: string, value: unknown): string {
  if (key === 'assignee_user_id') return members.value.find(member => member.id === value)?.display_name || (value ? '原负责人' : '未分配');
  if (key === 'milestone_id') return milestoneNames.value.get(String(value)) || '未关联';
  if (key === 'status') return taskStatusNames[value as Task['status']] || String(value);
  if (key === 'priority') return { p0: '高', p1: '普通', p2: '低' }[String(value)] || String(value);
  if (key === 'due_at') return value ? date(String(value)) : '未设定';
  if (key === 'budget_breakdown') {
    if (!Array.isArray(value) || !value.length) return '未设定';
    return value
      .map((item: any) => {
        const parts: string[] = [];
        if (item.budget_usd !== '' && item.budget_usd != null) parts.push(`$${item.budget_usd}`);
        if (Array.isArray(item.limits)) {
          for (const l of item.limits) {
            if (l.metric) parts.push(`${l.metric}≤${l.value}`);
          }
        } else if (item.limits && typeof item.limits === 'object') {
          for (const [m, v] of Object.entries(item.limits)) {
            parts.push(`${m}≤${v}`);
          }
        }
        return `${item.component || '?'}/${item.resource || '?'}${parts.length ? ` (${parts.join(', ')})` : ''}`;
      })
      .join('；');
  }
  return value === null || value === '' || value === undefined ? '未设定' : String(value);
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
const allSelected = computed(() => visible.value.length > 0 && visible.value.length === selected.value.size);
const selectedFailureCount = computed(() => bulkFailures.value.filter(item => selected.value.has(item.id)).length);
function revealSelection(event: Event) {
  const input = event.currentTarget as HTMLInputElement;
  if (input.checked) void nextTick(() => input.scrollIntoView({ block: 'nearest', inline: 'nearest' }));
}
function toggleAll(event: Event) {
  const input = event.currentTarget as HTMLInputElement;
  selected.value = new Set(input.checked ? visible.value.map(task => task.id) : []);
  revealSelection(event);
}
async function bulk(action: 'status' | 'assignee' | 'trash') {
  if (!canEdit.value || bulkBusy.value) return;
  const snapshot = visible.value.filter(task => selected.value.has(task.id));
  if (!snapshot.length) return;
  if (action === 'status' && !bulkStatus.value) return;
  if (action === 'assignee' && !bulkAssignee.value) return;
  if (action === 'trash' && !confirm(`将选中的 ${snapshot.length} 项任务移入回收站？实验运行、结果和费用会保留。`)) return;
  bulkBusy.value = true;
  ++request;
  const failed: { id: string; title: string; message: string }[] = [];
  let succeeded = 0;
  for (const task of snapshot) {
    try {
      if (action === 'trash') await api(`/tasks/${task.id}?version=${task.version}`, { method: 'DELETE' });
      else await patch(`/tasks/${task.id}`, { version: task.version, ...(action === 'status' ? { status: bulkStatus.value } : { assignee_user_id: bulkAssignee.value === 'none' ? null : bulkAssignee.value }) });
      succeeded++;
    } catch (cause) { failed.push({ id: task.id, title: task.title, message: cause instanceof Error ? cause.message : '操作失败' }); }
  }
  selected.value = new Set(failed.filter(task => selected.value.has(task.id)).map(task => task.id));
  bulkFailures.value = failed;
  notice.value = succeeded ? `已处理 ${succeeded} 项。` : '';
  await load();
  bulkBusy.value = false;
}

function drop(event: DragEvent, status: Task['status']) {
  const task = tasks.value.find(
    (t) => t.id === event.dataTransfer?.getData('text/plain'),
  );
  if (task) void move(task, status);
}
const hasFilters = computed(() => filter.value !== 'all' || milestoneFilter.value !== 'all' || ownership.value !== 'all');
const visible = computed(() =>
  tasks.value
    .filter(
      (t) =>
        (filter.value === 'all' || t.status === filter.value) &&
        (ownership.value === 'all' || t.assignee_user_id === accountId?.value || t.claimed_by_user_id === accountId?.value || t.claimed_by_member_user_id === accountId?.value) &&
        (milestoneFilter.value === 'all' || (milestoneFilter.value === 'none' ? !t.milestone_id : t.milestone_id === milestoneFilter.value)) &&
        `${t.title} ${t.description} ${t.agent_instructions ?? ''}`
          .toLowerCase()
          .includes(search.value.toLowerCase()),
    )
    .sort(
      (a, b) =>
        pins.compare('task', a, b) || a.priority.localeCompare(b.priority) ||
        (a.due_at ?? '9999').localeCompare(b.due_at ?? '9999'),
    ),
);
watch(visible, (items) => {
  if (!selected.value.size) return;
  const ids = new Set(items.map(task => task.id));
  for (const id of selected.value) if (!ids.has(id)) selected.value.delete(id);
});
const taskRuns = computed(() =>
  runs.value.filter((r) => r.task_id === editing.value?.id),
);
</script>
<template>
  <main class="page wide tasks-page">
    <PageHeading title="任务">
      <template v-if="tasks.length" #meta>
        <span v-if="search || hasFilters" role="status">匹配 {{ visible.length }} / {{ tasks.length }}</span>
        <span v-else>已完成 {{ tasks.filter(t => t.status === 'done').length }} / {{ tasks.length }}</span>
      </template>
      <button type="button" class="icon-button" aria-label="刷新任务" title="刷新任务" :disabled="refreshing || bulkBusy" @click="load">
        <RefreshCw :size="16" />
      </button>
      <button v-if="canEdit" class="primary compact-action" aria-label="新建任务" title="新建任务" :disabled="loading" @click="open()">
        <Plus :size="16" /><span>新建任务</span>
      </button>
    </PageHeading>
    <PinFeedback />
    <ActionNotice v-model="notice" />
    <p v-if="error && !formOpen" class="error" role="alert">{{ error }}</p>
    <ListToolbar v-model="search" label="搜索任务" :active="hasFilters" @clear="clearFilters">
      <AppSelect v-model="ownership" aria-label="任务归属" :class="{ 'is-filtered': ownership !== 'all' }"
        :options="[{ value: 'all', label: '全部任务' }, { value: 'mine', label: '我的任务' }]" />
      <AppSelect v-model="filter" aria-label="筛选状态" :class="{ 'is-filtered': filter !== 'all' }"
        :options="[{ value: 'all', label: '全部状态' }, ...statusOptions]" />
      <AppSelect :model-value="milestoneFilter" :options="milestoneOptions" aria-label="筛选里程碑"
        class="wide-filter" :class="{ 'is-filtered': milestoneFilter !== 'all' }" @update:model-value="setMilestoneFilter" />
      <template #actions>
        <div class="view-switch" role="group" aria-label="任务视图">
          <button :class="{ selected: view === 'list' }" :aria-pressed="view === 'list'"
            aria-label="列表" title="列表" @click="setView('list')">
            <List :size="16" /><span>列表</span>
          </button>
          <button :class="{ selected: view === 'board' }" :aria-pressed="view === 'board'"
            aria-label="看板" title="看板" @click="setView('board')">
            <Columns3 :size="16" /><span>看板</span>
          </button>
        </div>
      </template>
    </ListToolbar>
    <div v-if="canEdit && selected.size" class="selection-actions task-bulk" role="group" aria-label="批量任务操作">
      <span>已选 {{ selected.size }} 项</span>
      <div class="action-pair">
        <AppSelect v-model="bulkStatus" aria-label="批量状态" :disabled="bulkBusy"
          :options="[{ value: '', label: '选择状态' }, ...statusOptions]" />
        <button :disabled="bulkBusy || !bulkStatus" @click="bulk('status')">修改状态</button>
      </div>
      <div class="action-pair">
        <AppSelect v-model="bulkAssignee" aria-label="批量负责人" :disabled="bulkBusy"
          :options="[{ value: '', label: '选择负责人' }, { value: 'none', label: '取消分配' }, ...members.map(member => ({ value: member.id, label: member.display_name }))]" />
        <button :disabled="bulkBusy || !bulkAssignee" @click="bulk('assignee')">分配负责人</button>
      </div>
      <button class="trash-action" :disabled="bulkBusy" @click="bulk('trash')"><Trash2 :size="16" />移入回收站</button>
      <button class="icon-button" aria-label="取消选择" title="取消选择" :disabled="bulkBusy"
        @click="selected.clear(); bulkFailures = []"><X :size="16" /></button>
    </div>
    <div v-if="bulkFailures.length" class="error" role="alert">
      {{ bulkFailures.length }} 项未完成。
      <span v-if="selectedFailureCount">其中 {{ selectedFailureCount }} 项已选中。</span>
      <button class="icon-button" aria-label="关闭批量操作错误" @click="bulkFailures = []"><X :size="16" /></button>
      <ul><li v-for="failure in bulkFailures" :key="failure.id">{{ failure.title }}：{{ failure.message }}</li></ul>
    </div>
    <p v-if="loading" class="muted">正在读取任务…</p>
    <template v-else>
      <div v-if="switchedView || view === 'list'" v-show="view === 'list'" ref="listScroll" class="task-list-scroll list-table">
        <table class="task-table">
          <thead>
            <tr>
              <th v-if="canEdit" class="selection-col"><input type="checkbox" aria-label="选择当前列表全部任务" :checked="allSelected" :disabled="bulkBusy" @change="toggleAll" /></th>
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
              <td v-if="canEdit" class="selection-col"><input v-model="selected" type="checkbox" @change="revealSelection" :value="task.id" :aria-label="`选择任务 ${task.title}`" :disabled="bulkBusy" /></td>
              <td>
                <div class="task-title-actions">
                  <PinControl kind="task" :resource-id="task.id" :title="task.title" />
                  <div class="task-title-copy">
                    <div class="task-label">
                      <button class="task-name list-title" @click="open(task)">{{ task.title }}</button>
                      <button v-if="task.agent_instructions?.trim()" class="agent-pill"
                        :aria-label="(canEdit ? '编辑' : '查看') + task.title + '的 Agent 指令'"
                        :title="canEdit ? '编辑 Agent 指令' : '查看 Agent 指令'" @click="open(task, true)">Agent 指令</button>
                      <span class="task-mobile-people list-meta">
                        {{ task.assignee_name || '未分配' }}<span v-if="task.claimed_at"> · {{ task.claimed_by_token_id ? 'Token · ' : '' }}{{ task.claimant_name }} 领取</span><span v-if="task.due_at"> · {{ date(task.due_at) }}</span>
                      </span>
                    </div>
                    <p v-if="task.milestone_id" class="task-milestone list-meta">
                      <RouterLink v-if="milestoneNames.has(task.milestone_id)" :to="`/projects/${projectId}/roadmap/${task.milestone_id}`">{{ milestoneNames.get(task.milestone_id) }}</RouterLink>
                      <span v-else>里程碑暂不可用</span>
                    </p>
                    <p v-if="task.description" class="task-summary list-meta">{{ task.description }}</p>
                  </div>
                </div>
              </td>
              <td class="task-people"><span>{{ task.assignee_name || '未分配' }}</span><small v-if="task.claimed_at">{{ task.claimed_by_token_id ? 'Token · ' : '' }}{{ task.claimant_name || '领取者' }} · {{ date(task.claimed_at) }}</small></td>
              <td>
                <span :class="['status', task.status]">{{
                  taskStatusNames[task.status]
                }}</span>
              </td>
              <td class="task-priority-col">
                <span :class="['priority', task.priority]">{{
                  { p0: '高', p1: '普通', p2: '低' }[task.priority]
                }}</span>
              </td>
              <td class="task-deadline list-meta">
                {{ task.due_at ? date(task.due_at) : '—' }}
              </td>
              <td class="task-budget-col">
                {{ money(task.budget_usd) }}
                <small v-if="task.budget_breakdown?.length" class="budget-subcount">{{ task.budget_breakdown.length }} 项拆分</small>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!visible.length" class="list-empty">
          {{ tasks.length ? '没有符合筛选条件的任务。' : '暂无任务。' }}
        </p>
      </div>
      <div v-if="switchedView || view === 'board'" v-show="view === 'board'" class="board">
        <section
          v-for="state in states"
          :key="state"
          class="board-column"
          @dragover.prevent
          @drop.prevent="drop($event, state)"
        >
          <header>
            <span :class="['status-dot', state]" />
            <h2>{{ taskStatusNames[state] }}</h2>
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
              <div class="task-meta"><input v-if="canEdit" v-model="selected" type="checkbox" @change="revealSelection" :value="task.id" :aria-label="`选择任务 ${task.title}`" :disabled="bulkBusy" /><PinControl kind="task" :resource-id="task.id" :title="task.title" />
                <span :class="['priority', task.priority]">{{
                  { p0: '高优先级', p1: '普通', p2: '低优先级' }[task.priority]
                }}</span
                ><GripVertical v-if="canEdit" :size="14" />
              </div>
              <button class="task-card-open" @click="open(task)"><strong class="list-title">{{ task.title }}</strong></button>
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
    <DialogRoot :open="formOpen" @update:open="(value) => { if (!value && !busy) returnToList(); }">
      <DialogPortal>
        <DialogOverlay class="drawer-backdrop" />
        <DialogContent class="edit-drawer task-drawer" @open-auto-focus="focusTaskField">
          <DialogDescription class="visually-hidden">查看任务信息、实验状态与预算。</DialogDescription>
          <header>
            <DialogTitle class="dialog-title" as="h2">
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
                  rows="4"
                  placeholder="背景与目标（面向研究团队）"
                />
              </label>
            </fieldset>
            <div class="agent-instructions-block">
              <div class="agent-instructions-header">
                <label for="task-agent-instructions" class="agent-instructions-label">Agent 执行指令</label>
                <div class="agent-instructions-actions">
                  <button
                    v-if="canEdit && !form.agent_instructions.trim()"
                    type="button"
                    class="text-button"
                    :disabled="busy"
                    @click="insertAgentTemplate"
                  >
                    插入实验模板
                  </button>
                  <button
                    v-if="editing"
                    ref="copyAgentButton"
                    type="button"
                    class="text-button"
                    @click="copyAgentBrief(editing)"
                  >
                    <Copy :size="13" />复制给 Agent
                  </button>
                </div>
              </div>
              <textarea
                ref="instructionsInput" id="task-agent-instructions"
                v-model="form.agent_instructions"
                rows="6"
                class="agent-instructions-input"
                :readonly="!canEdit || busy"
                placeholder="运行命令、环境与参数、预算、上报要求和验收标准"
              />
              <p v-if="editing && dirty" class="help agent-instructions-help">复制给 Agent 时使用已保存的任务内容。</p>
              <p v-else-if="editing?.claimed_by_user_id && editing.claimed_by_user_id === accountId" class="help agent-instructions-help">
                {{ assignedElsewhere ? '你已代领此任务，个人凭证仅可执行分配给自己的任务。' : '你已认领此任务。点击「复制给 Agent」，用绑定你账号的个人凭证启动实验。' }}
              </p>
              <p v-if="copyInstructionsStatus" role="status" class="help agent-instructions-help">{{ copyInstructionsStatus }}</p>
            </div>
            <fieldset :disabled="!canEdit || busy" class="form-fields">
              <h3 class="task-form-heading">负责人和排期</h3>
              <label>负责人<AppSelect v-model="form.assignee_user_id" aria-label="负责人" :disabled="busy || !canEdit" :options="assigneeOptions" /></label>
              <p v-if="editing?.claimed_at" class="help">当前领取者：{{ editing.claimed_by_token_id ? 'Token · ' : '' }}{{ editing.claimant_name }} · {{ date(editing.claimed_at) }}</p>
              <label>里程碑<MilestonePicker v-model="form.milestone_id" :project-id="projectId" :disabled="!canEdit || busy" /></label>
              <div class="form-grid">
                <label
                  >状态<AppSelect v-model="form.status" aria-label="状态" :disabled="busy || !canEdit" :options="statusOptions" /></label
                ><label
                  >优先级<AppSelect v-model="form.priority" aria-label="优先级" :disabled="busy || !canEdit" :options="[{ value: 'p0', label: '高' }, { value: 'p1', label: '普通' }, { value: 'p2', label: '低' }]" /></label
                >
              </div>
              <label
                >截止时间<input
                  v-model="form.due_at"
                  type="datetime-local" /></label
              >
              <h3 class="task-form-heading">预算</h3>
              <label
                >预计总预算（USD）<input
                  v-model="form.budget_usd"
                  type="text"
                  inputmode="decimal"
                  placeholder="留空时汇总子项预算"
              /></label>
              <section class="budget-breakdown-editor" aria-label="子项预算拆分">
                <div class="breakdown-editor-head">
                  <h3>子项预算与用量上限</h3>
                  <button
                    v-if="canEdit"
                    type="button"
                    class="mini-button"
                    :disabled="busy || form.budget_breakdown.length >= 200"
                    @click="addBudgetRow"
                  >
                    <Plus :size="14" />添加预算子项
                  </button>
                </div>
                <p v-if="breakdownUsdSum !== null" class="breakdown-sum-bar">
                  <span>子项美元预算合计：<strong>{{ money(breakdownUsdSum) }}</strong></span>
                  <span v-if="normalizeDraftScalar(form.budget_usd) === ''" class="muted">保存时将自动汇总为任务总预算</span>
                  <button
                    v-else-if="canEdit && Math.abs(Number(normalizeDraftScalar(form.budget_usd)) - breakdownUsdSum) > 1e-6"
                    type="button"
                    class="text-button"
                    :disabled="busy"
                    @click="syncBreakdownTotal"
                  >
                    同步为总预算
                  </button>
                </p>
                <div v-if="form.budget_breakdown.length" class="breakdown-rows">
                  <div v-for="(row, index) in form.budget_breakdown" :key="index" class="breakdown-row-card">
                    <div class="breakdown-row-title">
                      <span>子项 {{ index + 1 }}</span>
                      <button
                        v-if="canEdit"
                        type="button"
                        class="icon-button"
                        :aria-label="`移除预算子项 ${index + 1}`"
                        :disabled="busy"
                        @click="removeBudgetRow(index)"
                      >
                        <Trash2 :size="15" />
                      </button>
                    </div>
                    <div class="breakdown-grid-3">
                      <label>
                        阶段 / 组件
                        <input
                          v-model="row.component"
                          :aria-label="`子项 ${index + 1} 组件`"
                          required
                          maxlength="120"
                          placeholder="如 train / judge"
                        />
                      </label>
                      <label>
                        资源
                        <input
                          v-model="row.resource"
                          :aria-label="`子项 ${index + 1} 资源`"
                          required
                          maxlength="120"
                          placeholder="如 a100-gpu / gpt-6"
                        />
                      </label>
                      <label>
                        预算 (USD)
                        <input
                          v-model="row.budget_usd"
                          :aria-label="`子项 ${index + 1} 美元预算`"
                          type="text"
                          inputmode="decimal"
                          placeholder="可选"
                        />
                      </label>
                    </div>
                    <div class="limit-list">
                      <div class="limit-list-head">
                        <span>计量上限（可选）</span>
                        <button
                          v-if="canEdit"
                          type="button"
                          class="text-button"
                          :disabled="busy || row.limits.length >= 30"
                          @click="addBudgetLimit(index)"
                        >
                          <Plus :size="12" />添加计量上限
                        </button>
                      </div>
                      <div v-for="(limit, lIndex) in row.limits" :key="lIndex" class="limit-row">
                        <input
                          v-model="limit.metric"
                          :aria-label="`子项 ${index + 1} 指标名 ${lIndex + 1}`"
                          maxlength="120"
                          placeholder="指标名（如 gpu_hour / calls）"
                        />
                        <input
                          v-model="limit.value"
                          :aria-label="`子项 ${index + 1} 指标上限 ${lIndex + 1}`"
                          type="text"
                          inputmode="decimal"
                          placeholder="上限值"
                        />
                        <button
                          v-if="canEdit"
                          type="button"
                          class="icon-button"
                          :aria-label="`移除子项 ${index + 1} 指标 ${lIndex + 1}`"
                          :disabled="busy"
                          @click="removeBudgetLimit(index, lIndex)"
                        >
                          <Trash2 :size="14" />
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              </section>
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
            <p class="help">释放或转交后，任务回到「{{ taskStatusNames.queued }}」。释放会保留当前负责人，转交后由新负责人认领。</p>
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
              认领后任务进入「{{ taskStatusNames.running }}」，{{ editing.assignee_user_id ? '保留当前负责人' : '你将成为负责人' }}。实验脚本由你或你的 Agent 启动。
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
  </main>
</template>

<style scoped>
@container tasks (max-width: 800px) {
  .task-bulk .action-pair { flex: 1 1 252px; }
  .task-bulk .action-pair :deep(.app-select-trigger) { flex: 1; }
  .task-bulk .action-pair > button:last-child { width: 96px; }
}
.task-mobile-people { display: none; }
.task-table { overflow-wrap: anywhere; }
.task-table th.selection-col { width: 40px; }
.task-table th.task-title-col { width: 34%; }
.task-table th.task-people-col { width: 20%; }
.task-table th.task-priority-col { width: 9%; }
.task-table th.task-budget-col { width: 10%; }
.selection-col input, .task-meta input { width: 16px; height: 16px; accent-color: var(--accent); scroll-margin-bottom: var(--space-8); }
.task-meta input { position: relative; z-index: 1; }
.task-people { min-width: 115px; }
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
.task-title-actions { display: flex; align-items: flex-start; gap: var(--space-1); }
.task-title-copy { flex: 1; min-width: 0; }
.task-label { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-1) var(--space-2); }
.task-title-actions :deep(.pin-control), .task-title-actions :deep(.pin-indicator) { margin: -5px 0 -5px -8px; }
.task-card { position: relative; }
.task-card-open { padding: 0; border: 0; background: transparent; white-space: normal; text-align: left; }
.task-card-open::after { content: ''; position: absolute; inset: 0; }
.task-card :deep(.pin-control) { position: relative; z-index: 1; }
.task-card .task-meta { width: 100%; align-items: center; gap: 6px; margin-bottom: 6px; }
.task-card .task-meta :deep(.pin-control), .task-card .task-meta :deep(.pin-indicator) { margin: -4px auto -4px -2px; }

.task-milestone { margin: 4px 0; color: var(--muted); font-size: 12px; }
.task-milestone a { color: var(--muted); }
.task-delete-area { margin-top: var(--space-6); padding-top: var(--space-4); border-top: 1px solid var(--border); }
.delete-task { display: inline-flex; align-items: center; gap: var(--space-2); padding-inline: 8px; border-color: transparent; background: transparent; color: var(--danger, #b83a3a); }
.delete-task:hover:not(:disabled) { background: #fdf1f2; border-color: transparent; }
.task-delete-area .help { margin-bottom: 0; }

.task-drawer { width: min(500px, 100%); }
.agent-pill:hover { color: var(--accent); background: var(--accent-soft); }
.task-form-heading, .agent-instructions-block { margin: 0; padding-top: 16px; border-top: 1px solid var(--divider); }
.task-form-heading { font-size: 15px; }
.agent-pill { min-height: 24px; border: 0; display: inline-flex; align-items: center; font: var(--font-meta); padding: 1px 6px; border-radius: 4px; background: #e9edf2; color: #536575; white-space: nowrap; flex-shrink: 0; }
.budget-subcount { display: block; margin-top: 2px; font: var(--font-meta); color: var(--muted); }
.agent-instructions-block { display: grid; gap: 6px; }
.agent-instructions-header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; }
.agent-instructions-label { display: inline; font-size: 15px; font-weight: 600; color: #37414c; margin: 0; }
.agent-instructions-actions { display: flex; align-items: center; gap: 12px; }
.agent-instructions-actions .text-button { font: var(--font-action); gap: 4px; }
.agent-instructions-input { font-family: 'SFMono-Regular', Consolas, monospace; font-size: 13px; line-height: 1.55; }
.agent-instructions-help { margin: 2px 0 0; }
.mini-button { min-height: 32px; padding: 5px 10px; font-size: 12px; }
.budget-breakdown-editor { display: grid; gap: var(--space-3); padding-top: var(--space-5); border-top: 1px solid var(--border); }
.breakdown-editor-head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; }
.breakdown-editor-head h3 { margin: 0; font-size: 14px; font-weight: 600; color: var(--ink); }
.breakdown-sum-bar { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; margin: 0; font-size: 12px; color: var(--ink); font-variant-numeric: tabular-nums; }
.breakdown-sum-bar .text-button { font-size: 12px; }
.breakdown-rows { display: grid; border-top: 1px solid var(--border); }
.breakdown-row-card { display: grid; gap: var(--space-3); padding: var(--space-4) 0; border-bottom: 1px solid var(--border); }
.breakdown-row-title { display: flex; align-items: center; justify-content: space-between; font-size: 12px; font-weight: 500; color: var(--muted); }
.breakdown-row-title .icon-button, .limit-row .icon-button { color: var(--muted); }
.breakdown-row-card label { font-size: 12px; }
.breakdown-row-card input { min-height: 36px; padding: 6px 10px; font-size: 13px; }
.breakdown-grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-2); }
.breakdown-grid-3 { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1.2fr) minmax(0, 0.85fr); gap: var(--space-2); }
.limit-list { display: grid; gap: 6px; }
.limit-list-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12px; color: var(--muted); }
.limit-list-head .text-button { font-size: 12px; gap: 4px; }
.limit-row { display: grid; grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr) 32px; gap: var(--space-2); align-items: center; }
@media (max-width: 560px) {
  .breakdown-grid-2, .breakdown-grid-3 { grid-template-columns: 1fr; }
}
@media (max-width: 850px) {
  .task-title-actions :deep(.pin-control), .task-title-actions :deep(.pin-indicator) { margin: -9px 0 -9px -8px; }
}
@container tasks (max-width: 760px) {
  .task-table th.task-title-col { width: auto; }
  .task-table th.task-status-col { width: 76px; }
  .task-table th.selection-col { width: 34px; }
  .task-people-col, .task-table .task-people, .task-deadline-col, .task-deadline { display: none; }
  .task-table tbody td { vertical-align: top; }
  .task-name { flex-basis: 100%; }
  .task-mobile-people { display: block; overflow-wrap: anywhere; }
}
</style>
