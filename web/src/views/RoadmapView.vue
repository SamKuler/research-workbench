<script setup lang="ts">
import ListToolbar from '../components/ListToolbar.vue';
import PageHeading from '../components/PageHeading.vue';
import ActionNotice from '../components/ui/ActionNotice.vue';
import { useListState } from '../lib/useListState';
import { useProjectPins } from '../lib/projectPins';
import PinControl from '../components/PinControl.vue';
import PinFeedback from '../components/PinFeedback.vue';
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router';
import { ArrowLeft, ArrowUpRight, CalendarDays, Flag, Pencil, Plus, RefreshCw, Trash2, X } from 'lucide-vue-next';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui';
import { api, ApiError, patch, post, statusNames, taskStatusNames } from '../lib/api';
import { canEditProject, projectRoleKey } from '../lib/access';
import type { Milestone, MilestoneDetail } from '../lib/types';
import AppSelect from '../components/ui/AppSelect.vue';
import PageLoading from '../components/PageLoading.vue';
const props = defineProps<{ projectId: string; itemId?: string }>();
const pins = useProjectPins(() => props.projectId);
const route = useRoute(), router = useRouter(), role = inject(projectRoleKey);
const canEdit = computed(() => canEditProject(role?.value));
const milestones = ref<Milestone[]>([]), detail = ref<MilestoneDetail>();
const loading = ref(true), loaded = ref(false), detailLoading = ref(false), busy = ref(false);
const error = ref(''), detailError = ref(''), notice = ref('');
const search = ref(''), statusFilter = ref('all');
const listState = useListState('roadmap', () => props.projectId, () => loaded.value && !props.itemId);
let initializedListProject = '';
const listLocation = computed(() => ({ path: `/projects/${props.projectId}/roadmap`, query: { ...route.query } }));
function updateFilters(values: Record<string, string | undefined>) {
  listState.resetScroll();
  void router.replace({ query: { ...route.query, ...values } });
}
function clearFilters() {
  listState.setFilters({ search: '', status: 'all' });
  updateFilters({ search: undefined, status: undefined });
}
watch(() => [props.projectId, props.itemId, route.query.search, route.query.status], () => {
  if (!props.itemId && initializedListProject !== props.projectId) {
    initializedListProject = props.projectId;
    if (!['search', 'status'].some(key => Object.hasOwn(route.query, key))) {
      const saved = listState.filters.value, query: Record<string, string> = {};
      if (saved.search) query.search = saved.search;
      if (['todo', 'running', 'done', 'overdue'].includes(saved.status || '')) query.status = saved.status!;
      if (Object.keys(query).length) { void router.replace({ query: { ...route.query, ...query } }); return; }
    }
  }
  search.value = typeof route.query.search === 'string' ? route.query.search : '';
  statusFilter.value = typeof route.query.status === 'string' && ['todo', 'running', 'done', 'overdue'].includes(route.query.status) ? route.query.status : 'all';
  if (!props.itemId) {
    const filters = { search: search.value, status: statusFilter.value };
    if (Object.entries(filters).some(([key, value]) => key in listState.filters.value && listState.filters.value[key] !== value)) listState.resetScroll();
    listState.setFilters(filters);
  }
}, { immediate: true });
const formOpen = ref(false), editing = ref<Milestone>(), formError = ref('');
const empty = () => ({ title: '', description: '', deliverable: '', start_date: '', due_date: '' });
const form = ref(empty()), baseline = ref(JSON.stringify(empty()));
const dirty = computed(() => formOpen.value && JSON.stringify(form.value) !== baseline.value);
const milestoneLabels = { todo: '未开始', running: '进行中', done: '已完成' };
let listRequest = 0, detailRequest = 0, disposed = false;
function canLeave() { return !busy.value && (!dirty.value || window.confirm('里程碑修改尚未保存，是否离开？')); }
onBeforeRouteLeave(canLeave);
onBeforeRouteUpdate((to, from) => {
  if (to.fullPath !== from.fullPath && !canLeave()) return false;
  if (!from.params.itemId && to.params.itemId) listState.captureScroll();
});
const unload = (event: BeforeUnloadEvent) => { if (dirty.value) { event.preventDefault(); event.returnValue = ''; } };
window.addEventListener('beforeunload', unload);
async function loadList() {
  const seq = ++listRequest;
  loading.value = true;
  void pins.refresh();
  try {
    const rows = await api<Milestone[]>(`/milestones?project_id=${props.projectId}`);
    if (seq !== listRequest) return;
    milestones.value = rows; loaded.value = true; error.value = '';
  } catch (cause) {
    if (seq !== listRequest) return;
    error.value = cause instanceof Error ? cause.message : '路线图读取失败';
    if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) { milestones.value = []; loaded.value = false; }
  }
  finally { if (seq === listRequest) loading.value = false; }
}
async function loadDetail() {
  const seq = ++detailRequest;
  detailLoading.value = true;
  try {
    const value = await api<MilestoneDetail>(`/milestones/${props.itemId}`);
    if (seq !== detailRequest) return;
    if (value.project_id !== props.projectId) { detail.value = undefined; throw new Error('此里程碑不属于当前项目。'); }
    detail.value = value; detailError.value = '';
  } catch (cause) {
    if (seq !== detailRequest) return;
    detailError.value = cause instanceof ApiError && cause.status === 404 ? '此里程碑已移入回收站，或当前账号无权访问。' : cause instanceof Error ? cause.message : '里程碑读取失败';
    if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) detail.value = undefined;
  } finally { if (seq === detailRequest) detailLoading.value = false; }
}
watch(() => props.projectId, () => {
  milestones.value = []; loaded.value = false; error.value = ''; notice.value = '';
});
watch([() => props.projectId, () => props.itemId], () => {
  detail.value = undefined; detailError.value = ''; formOpen.value = false;
  if (props.itemId) {
    listRequest++;
    loading.value = false;
    void loadDetail();
  } else {
    detailRequest++;
    detailLoading.value = false;
    void loadList();
  }
}, { immediate: true });
const timer = setInterval(() => {
  if (document.hidden || formOpen.value || busy.value) return;
  if (props.itemId) {
    if (!detailLoading.value) void loadDetail();
  } else if (!loading.value) void loadList();
}, 10000);
onBeforeUnmount(() => { disposed = true; listRequest++; detailRequest++; clearInterval(timer); window.removeEventListener('beforeunload', unload); });
const visible = computed(() => milestones.value.filter(item => (statusFilter.value === 'all' || (statusFilter.value === 'overdue' ? item.overdue : item.status === statusFilter.value)) && `${item.title} ${item.description} ${item.deliverable}`.toLocaleLowerCase().includes(search.value.toLocaleLowerCase().trim())).sort((a, b) => pins.compare('milestone', a, b) || (a.start_date || a.due_date || '9999').localeCompare(b.start_date || b.due_date || '9999') || a.title.localeCompare(b.title, 'zh-CN')));
const groups = computed(() => {
  const result: { label: string; items: Milestone[] }[] = [];
  for (const item of visible.value) {
    const month = (item.start_date || item.due_date)?.slice(0, 7);
    const label = pins.isPinned('milestone', item.id) ? '已置顶' : month ? `${month.slice(0, 4)} 年 ${Number(month.slice(5))} 月` : '待排期';
    const group = result.find(value => value.label === label);
    if (group) group.items.push(item); else result.push({ label, items: [item] });
  }
  return result;
});
const dateLabel = (value: string | null) => value?.replaceAll('-', '.') || '未设定';
const schedule = (item: Milestone) => item.start_date && item.due_date ? `${dateLabel(item.start_date)} — ${dateLabel(item.due_date)}` : item.due_date ? `${dateLabel(item.due_date)} 截止` : item.start_date ? `${dateLabel(item.start_date)} 开始` : '待排期';
const taskUrl = (id?: string) => `/projects/${props.projectId}/tasks${id ? `/${id}` : ''}`;
const linkedTasksUrl = computed(() => `${taskUrl()}?milestone=${props.itemId || ''}`);
function openForm(item?: Milestone) {
  if (!canEdit.value) return;
  editing.value = item;
  form.value = item ? { title: item.title, description: item.description, deliverable: item.deliverable, start_date: item.start_date || '', due_date: item.due_date || '' } : empty();
  baseline.value = JSON.stringify(form.value); formError.value = ''; formOpen.value = true;
}
function closeForm() { if (canLeave()) formOpen.value = false; }
async function save() {
  if (!canEdit.value || busy.value) return;
  if (form.value.start_date && form.value.due_date && form.value.start_date > form.value.due_date) { formError.value = '截止日期须晚于或等于开始日期。'; return; }
  const projectId = props.projectId;
  const originPath = router.currentRoute.value.fullPath;
  busy.value = true; formError.value = '';
  try {
    const body = { ...form.value, start_date: form.value.start_date || null, due_date: form.value.due_date || null };
    const saved = editing.value ? await patch<Milestone>(`/milestones/${editing.value.id}`, { ...body, version: editing.value.version }) : await post<Milestone>('/milestones', { ...body, project_id: projectId });
    if (disposed || projectId !== props.projectId) return;
    formOpen.value = false; notice.value = '里程碑已保存。'; busy.value = false;
    if (!props.itemId) await loadList();
    if (disposed || props.projectId !== projectId || router.currentRoute.value.fullPath !== originPath) return;
    if (props.itemId === saved.id) await loadDetail(); else await router.push({ path: `/projects/${projectId}/roadmap/${saved.id}`, query: { ...route.query } });
  } catch (cause) { if (!disposed) formError.value = cause instanceof ApiError && cause.status === 409 ? '里程碑已被其他成员修改。请关闭表单并刷新后重试。' : cause instanceof Error ? cause.message : '保存失败'; }
  finally { if (!disposed) busy.value = false; }
}
async function remove() {
  const current = detail.value;
  if (!current || !canEdit.value || busy.value || !window.confirm(`将「${current.title}」移入回收站？关联任务与实验会保留。`)) return;
  busy.value = true;
  try {
    await api(`/milestones/${current.id}?version=${current.version}`, { method: 'DELETE' });
    if (disposed) return;
    busy.value = false; detail.value = undefined; milestones.value = milestones.value.filter(item => item.id !== current.id); notice.value = '里程碑已移入回收站。';
    await router.replace(listLocation.value);
  } catch (cause) { if (!disposed) detailError.value = cause instanceof ApiError && cause.status === 409 ? '里程碑已更新，请刷新后重试。' : cause instanceof Error ? cause.message : '操作失败'; }
  finally { if (!disposed) busy.value = false; }
}
</script>
<template>
  <section class="page roadmap-page">
    <PageHeading v-if="!itemId" title="路线图">
      <template v-if="loaded && milestones.length" #meta>{{ milestones.length }} 项</template>
      <button class="icon-button" :disabled="loading" aria-label="刷新路线图" title="刷新路线图" @click="loadList"><RefreshCw :size="17" /></button>
      <button v-if="canEdit" class="primary" @click="openForm()"><Plus :size="16" />新建里程碑</button>
    </PageHeading>
    <PageHeading v-else :title="detail?.title || '里程碑'">
      <template #back>
        <RouterLink :to="listLocation" class="button icon-button" aria-label="返回路线图" title="返回路线图"><ArrowLeft :size="18" /></RouterLink>
      </template>
      <button class="icon-button" :disabled="detailLoading" aria-label="刷新里程碑" title="刷新里程碑" @click="pins.refresh(); loadDetail()"><RefreshCw :size="17" /></button>
      <PinControl v-if="detail" kind="milestone" :resource-id="detail.id" :title="detail.title" />
      <button v-if="detail && canEdit" :disabled="busy" @click="openForm(detail)"><Pencil :size="15" />编辑</button>
    </PageHeading>
    <PinFeedback />
    <ActionNotice v-model="notice" />
    <template v-if="!itemId">
      <ListToolbar v-model="search" label="搜索里程碑" placeholder="搜索目标或交付物" :active="statusFilter !== 'all'"
        @update:model-value="updateFilters({ search: $event || undefined })" @clear="clearFilters">
        <AppSelect :model-value="statusFilter" aria-label="里程碑状态" :class="{ 'is-filtered': statusFilter !== 'all' }"
          :options="[{ value: 'all', label: '全部状态' }, { value: 'todo', label: '未开始' }, { value: 'running', label: '进行中' }, { value: 'done', label: '已完成' }, { value: 'overdue', label: '已延期' }]"
          @update:model-value="updateFilters({ status: $event === 'all' ? undefined : $event })" />
      </ListToolbar>
      <p v-if="error" class="error" role="alert">{{ error }} <button :disabled="loading" @click="loadList">重试</button></p>
      <PageLoading v-if="loading && !loaded" label="正在读取路线图…" />
      <div v-else-if="loaded && !visible.length" class="roadmap-empty"><Flag :size="28" /><h2>{{ milestones.length ? '当前筛选下暂无里程碑' : canEdit ? '安排第一个里程碑' : '暂无里程碑' }}</h2></div>
      <div v-else-if="loaded" class="roadmap-timeline" :aria-busy="loading">
        <section v-for="group in groups" :key="group.label" class="roadmap-month"><h2>{{ group.label }}</h2><div class="milestone-list"><article v-for="item in group.items" :key="item.id" class="milestone-row"><div class="milestone-main"><div class="milestone-title"><RouterLink class="list-title" :to="{ path: `/projects/${projectId}/roadmap/${item.id}`, query: { ...route.query } }">{{ item.title }}</RouterLink><span class="milestone-status status" :class="item.status">{{ milestoneLabels[item.status] }}</span><span v-if="item.overdue" class="status failed">已延期</span><PinControl kind="milestone" :resource-id="item.id" :title="item.title" /></div><p v-if="item.description" class="milestone-description list-meta">{{ item.description }}</p><p v-if="item.deliverable" class="milestone-deliverable"><span>交付物</span>{{ item.deliverable }}</p><div class="milestone-schedule list-meta"><CalendarDays :size="13" />{{ schedule(item) }}</div></div><div class="milestone-progress"><span>{{ item.progress.total ? `${item.progress.done} / ${item.progress.total} 项完成` : '尚未关联任务' }}</span><progress v-if="item.progress.percent !== null" :value="item.progress.done" :max="item.progress.total" :aria-label="`${item.title}：${item.progress.done} / ${item.progress.total} 项完成`" /><span v-else class="muted">—</span></div></article></div></section>
      </div>
    </template>
    <template v-else>
      <p v-if="detailError" class="error" role="alert">{{ detailError }} <button :disabled="detailLoading" @click="loadDetail">重试</button></p>
      <PageLoading v-if="detailLoading && !detail" label="正在读取里程碑…" />
      <template v-if="detail">
        <div class="milestone-meta">
          <span class="milestone-status status" :class="detail.status">{{ milestoneLabels[detail.status] }}</span>
          <span v-if="detail.overdue" class="status failed">已延期</span>
          <span>{{ schedule(detail) }}</span>
        </div>
        <div v-if="detail.description || detail.deliverable" class="milestone-brief"><div v-if="detail.description"><h2>阶段目标</h2><p>{{ detail.description }}</p></div><div v-if="detail.deliverable"><h2>交付物</h2><p>{{ detail.deliverable }}</p></div></div>
        <section class="milestone-tasks"><header><div><h2>关联任务</h2><span class="muted">{{ detail.progress.total ? `${detail.progress.done} / ${detail.progress.total} 项完成` : '尚未关联任务' }}<template v-if="detail.progress.failed"> · {{ detail.progress.failed }} 项失败</template></span></div><RouterLink :to="linkedTasksUrl">{{ canEdit ? '管理关联任务' : '查看任务' }}<ArrowUpRight :size="14" /></RouterLink></header>
          <p v-if="!detail.tasks.length" class="empty-tasks">在任务详情中选择所属里程碑，进度会随任务状态更新。</p>
          <article v-for="task in detail.tasks" :key="task.id" class="milestone-task"><div class="task-title-row"><RouterLink class="list-title" :to="taskUrl(task.id)">{{ task.title }}</RouterLink><span :class="['status',task.status]">{{ taskStatusNames[task.status] || task.status }}</span></div><p v-if="task.description" class="task-description">{{ task.description }}</p><details v-if="task.runs.length" class="task-evidence"><summary>{{ task.runs.length }} 次实验运行 · {{ task.runs.reduce((sum,run)=>sum+run.results.length,0) }} 份结果</summary><div v-for="run in task.runs" :key="run.id" class="linked-run"><div><RouterLink :to="`/projects/${projectId}/runs/${run.id}`">{{ run.name }}</RouterLink><span>{{ statusNames[run.status] || run.status }}</span></div><ul v-if="run.results.length"><li v-for="result in run.results" :key="result.id"><RouterLink :to="`/projects/${projectId}/results/${result.id}?revision=${result.revision}`">{{ result.title }} <small>v{{ result.revision }}</small></RouterLink></li></ul><p v-else class="muted">暂无上报结果。</p></div></details><p v-else class="muted task-no-runs">尚未启动实验。</p></article>
        </section>
        <footer v-if="canEdit" class="milestone-footer"><button class="delete-milestone" :disabled="busy" @click="remove"><Trash2 :size="15" />移入回收站</button></footer>
      </template>
    </template>
    <DialogRoot :open="formOpen" @update:open="!$event && closeForm()"><DialogPortal><DialogOverlay class="drawer-backdrop" /><DialogContent class="edit-drawer"><DialogDescription class="visually-hidden">设置里程碑目标、交付物和计划日期。</DialogDescription><header><DialogTitle class="dialog-title" as="h2">{{ editing ? '编辑里程碑' : '新建里程碑' }}</DialogTitle><DialogClose class="icon-button" aria-label="关闭里程碑表单" :disabled="busy"><X :size="18" /></DialogClose></header><form @submit.prevent="save"><fieldset class="form-fields" :disabled="busy"><label>名称<input v-model="form.title" required maxlength="180" placeholder="例如：完成主要对照实验" /></label><label>阶段目标<textarea v-model="form.description" rows="4" /></label><label>交付物<textarea v-model="form.deliverable" rows="3" placeholder="这一阶段完成后可以检查的材料或结果" /></label><div class="form-grid"><label>开始日期<input v-model="form.start_date" type="date" :max="form.due_date || undefined" /></label><label>截止日期<input v-model="form.due_date" type="date" :min="form.start_date || undefined" /></label></div></fieldset><p v-if="formError" class="error" role="alert">{{ formError }}</p><div class="roadmap-form-actions"><button type="button" :disabled="busy" @click="closeForm">取消</button><button class="primary" :disabled="busy || !form.title.trim()">{{ busy ? '正在保存…' : '保存里程碑' }}</button></div></form></DialogContent></DialogPortal></DialogRoot>
  </section>
</template>
<style scoped>
.milestone-title, .milestone-schedule, .milestone-meta, .milestone-tasks > header, .milestone-tasks > header a, .task-title-row, .linked-run > div, .roadmap-form-actions { display: flex; align-items: center; }
.roadmap-month { display: grid; grid-template-columns: 140px minmax(0,1fr); gap: 24px; margin-bottom: 28px; }
.roadmap-month > h2 { padding-top: 23px; margin: 0; }
.milestone-list { border-left: 1px solid var(--border); padding-left: 24px; }
.milestone-row { position: relative; display: grid; grid-template-columns: minmax(0,1fr) 135px; gap: 28px; padding: 22px 0; border-bottom: 1px solid var(--border); }
.milestone-row::before { content: ''; width: 7px; height: 7px; border: 1px solid var(--muted); background: var(--surface); border-radius: 50%; position: absolute; left: -29px; top: 28px; }
.milestone-title { flex-wrap: wrap; gap: 8px; }
.milestone-title :deep(.pin-control), .milestone-title :deep(.pin-indicator) { margin: -4px 0; }
.milestone-description { margin: var(--space-1) 0; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.milestone-deliverable { margin: 8px 0 0; font-size: 13px; line-height: 1.6; color: var(--muted); overflow-wrap: anywhere; }
.milestone-deliverable > span { margin-right: 8px; color: var(--ink); }
.milestone-schedule { gap: 6px; margin-top: var(--space-1); }
.milestone-progress { padding-top: 2px; display: flex; flex-direction: column; gap: 12px; font-size: 12px; font-variant-numeric: tabular-nums; color: var(--muted); }
.milestone-progress progress { width: 100%; height: 4px; appearance: none; border: 0; background: var(--border); border-radius: 2px; overflow: hidden; }
.milestone-progress progress::-webkit-progress-bar { background: var(--border); }
.milestone-progress progress::-webkit-progress-value { background: var(--accent); }
.milestone-progress progress::-moz-progress-bar { background: var(--accent); }
.roadmap-empty { padding: 70px 0; text-align: center; color: var(--muted); }
.roadmap-empty h2 { color: var(--ink); margin-top: 18px; }
.milestone-meta { gap: var(--space-3); flex-wrap: wrap; font-size: 13px; color: var(--muted); margin-bottom: var(--space-5); }
.milestone-brief { display: grid; grid-template-columns: 1fr 1fr; gap: 32px; padding: 0 0 28px; border-bottom: 1px solid var(--border); margin-bottom: 28px; }
.milestone-brief h2 { font-size: 13px; color: var(--muted); font-weight: 500; margin: 0 0 10px; }
.milestone-brief p { margin: 0; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.milestone-tasks > header { justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: 20px; }
.milestone-tasks > header h2 { margin: 0 0 7px; }
.milestone-tasks > header span { font-size: 13px; }
.milestone-tasks > header a { gap: 4px; font-size: 13px; }
.empty-tasks { padding: 32px 0; color: var(--muted); }
.milestone-task { padding: 18px 0; border-top: 1px solid var(--border); }
.task-title-row { gap: 16px; justify-content: space-between; }
.task-description { margin: 8px 0; color: var(--muted); line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
.task-evidence { margin-top: 12px; font-size: 13px; }
.task-evidence summary { color: var(--muted); cursor: pointer; }
.linked-run { margin: 14px 0 0; padding-left: 16px; }
.linked-run > div { gap: 16px; flex-wrap: wrap; }
.linked-run > div span { color: var(--muted); font-size: 12px; }
.linked-run ul { list-style: none; padding: 0; margin: 10px 0 0; display: grid; gap: 7px; }
.linked-run small { color: var(--muted); margin-left: 6px; }
.linked-run a { overflow-wrap: anywhere; }
.task-no-runs { margin: 10px 0 0; font-size: 12px; }
.milestone-footer { margin-top: 24px; padding-top: 20px; border-top: 1px solid var(--border); }
.delete-milestone { display: inline-flex; gap: 7px; align-items: center; padding-inline: 8px; border-color: transparent; background: transparent; color: #b83a3a; }
.delete-milestone:hover:not(:disabled) { background: #fdf1f2; border-color: transparent; }
.roadmap-form-actions { justify-content: flex-end; gap: 12px; margin-top: 20px; }
@media (max-width: 700px) { .roadmap-month { display: block; margin-bottom: 24px; } .roadmap-month > h2 { padding: 0 0 8px; } .milestone-list { margin-left: 4px; padding-left: 18px; } .milestone-row { grid-template-columns: minmax(0,1fr); gap: 14px; padding-block: 18px; } .milestone-row::before { left: -23px; top: 24px; } .milestone-progress { flex-direction: row; align-items: center; gap: 14px; } .milestone-progress progress { max-width: 100px; } .milestone-brief { grid-template-columns: 1fr; gap: 24px; } }
</style>
