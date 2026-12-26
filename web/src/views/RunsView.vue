<script setup lang="ts">
import ListToolbar from '../components/ListToolbar.vue';
import PageHeading from '../components/PageHeading.vue';
import { ref, watch, onUnmounted, computed, inject } from 'vue';
import { useRouter, useRoute } from 'vue-router';
import { Activity, Code, ArrowLeft, RotateCcw, RefreshCw, ChevronLeft, ChevronRight, ChartNoAxesCombined, FolderOpen, ListTodo, X } from 'lucide-vue-next';
import { api, ApiError, patch, date, money, statusNames } from '../lib/api';
import { projectRoleKey, canRun, canEditProject } from '../lib/access';
import type { Run, Task } from '../lib/types';
import CopyButton from '../components/ui/CopyButton.vue';
import RunProgress from '../components/RunProgress.vue';
import RunComparison from '../components/RunComparison.vue';
import RunResults from '../components/RunResults.vue';
import RunExperimentLink from '../components/RunExperimentLink.vue';
import PageLoading from '../components/PageLoading.vue';
import AppSelect from '../components/ui/AppSelect.vue';
import { useListState } from '../lib/useListState';
const props = defineProps<{ projectId: string; itemId?: string }>();
const router = useRouter(), route = useRoute();
const runs = ref<Run[]>([]), current = ref<Run>(), relatedRows = ref<Run[]>([]), parent = ref<Run>();
const error = ref(''), loading = ref(true), refreshing = ref(false), loaded = ref(false), hasMore = ref(false);
const panel = ref<'' | 'connect' | 'rerun'>('');
function togglePanel(value: 'connect' | 'rerun') {
  panel.value = panel.value === value ? '' : value;
}
const role = inject(projectRoleKey);
const canRecordRate = computed(() => canRun(role?.value));
const canEditPricing = computed(() => canEditProject(role?.value));
const editingRate = ref(false), rateValue = ref<number | string>(''), rateBusy = ref(false), rateError = ref(''), refreshKey = ref(0);
const runPage = ref<HTMLElement>();
const minPageHeight = ref<string>();
function preserveViewport() {
  // A shorter result must still leave enough document height for the current scroll offset.
  const top = runPage.value!.getBoundingClientRect().top;
  minPageHeight.value = top < 0 ? `calc(100dvh + ${Math.ceil(-top)}px)` : undefined;
}
const tasks = ref<Task[]>([]), tasksError = ref('');
const taskPath = computed(() => {
  if (!props.itemId) return `/tasks?project_id=${encodeURIComponent(props.projectId)}`;
  if (current.value?.task_id) return `/tasks/${encodeURIComponent(current.value.task_id)}`;
});
const relatedError = ref(''), relatedLoading = ref(false), relatedMore = ref(false);
const queryText = (key: string) => typeof route.query[key] === 'string' ? route.query[key] as string : '';
const search = ref(queryText('search')), taskId = computed(() => queryText('task_id'));
const statuses = ['', 'running', 'completed', 'failed', 'cancelled'];
const status = computed(() => statuses.includes(queryText('status')) ? queryText('status') : '');
const page = computed(() => { const value = Number(queryText('page')); return Number.isSafeInteger(value) && value > 0 ? value : 1; });
const statusOptions = statuses.map(value => ({ value, label: value ? statusNames[value] || value : '全部状态' }));
const taskOptions = computed(() => [
  { value: '', label: '全部任务' },
  ...tasks.value.map(task => ({ value: task.id, label: task.title })),
  ...(taskId.value && !tasks.value.some(task => task.id === taskId.value) ? [{ value: taskId.value, label: taskId.value }] : []),
]);
const experimentId = computed(() => queryText('experiment_id'));
const unassigned = computed(() => queryText('unassigned') === 'true');
const filtered = computed(() => Boolean(queryText('search') || status.value || taskId.value || unassigned.value));
function resultPath(run: Run, scope?: string) {
  return {
    path: `/projects/${props.projectId}/results`,
    query: { run: run.id, experiment_id: scope || undefined },
  };
}
const listQuery = computed(() => ({ ...route.query }));
const listState = useListState('runs', () => props.projectId, () => loaded.value && !props.itemId);
let request = 0, rateRequest = 0, relatedRequest = 0, parentRequest = 0, tasksRequest = 0;
let initializedListProject = '';
const filterKeys = ['search', 'status', 'task_id', 'page', 'experiment_id', 'unassigned'] as const;
let controller: AbortController | undefined;
const active = (run?: Run) => run?.status === 'running';
const unavailable = (reason: unknown) => reason instanceof ApiError && [401, 403, 404].includes(reason.status);
const related = computed(() => {
  const items = new Map(relatedRows.value.map(run => [run.id, run]));
  if (parent.value) items.set(parent.value.id, parent.value);
  if (current.value) items.set(current.value.id, current.value);
  return [...items.values()];
});
async function loadTasks() {
  const seq = ++tasksRequest;
  if (!taskPath.value) return;
  try {
    const data = await api<Task | Task[]>(taskPath.value);
    if (seq === tasksRequest) { tasks.value = Array.isArray(data) ? data : [data]; tasksError.value = ''; }
  } catch (reason) {
    if (seq === tasksRequest) {
      tasksError.value = reason instanceof Error ? reason.message : '任务读取失败';
      if (unavailable(reason)) tasks.value = [];
    }
  }
}
async function loadRelated(more = false) {
  if (!current.value) return;
  const seq = ++relatedRequest, id = current.value.id;
  relatedLoading.value = true;
  const rows = more ? [...relatedRows.value] : [];
  const target = more ? rows.length + 50 : relatedRows.value.length;
  try {
    // Replace all open pages together so a pinned comparison keeps its selected run.
    let hasNext;
    do {
      const data = await api<Run[]>(`/runs/${encodeURIComponent(id)}/related?limit=51&offset=${rows.length}`);
      if (seq !== relatedRequest) return;
      rows.push(...data.slice(0, 50));
      hasNext = data.length > 50;
    } while (hasNext && rows.length < target);
    relatedRows.value = rows;
    relatedMore.value = hasNext;
    relatedError.value = '';
  } catch (reason) {
    if (seq === relatedRequest) {
      relatedError.value = reason instanceof Error ? reason.message : '关联运行读取失败';
      if (unavailable(reason)) { relatedRows.value = []; parentRequest++; parent.value = undefined; relatedMore.value = false; }
    }
  } finally { if (seq === relatedRequest) relatedLoading.value = false; }
}
async function loadParent(run: Run) {
  if (!run.parent_run_id) return;
  const seq = ++parentRequest;
  try {
    const data = await api<Run>(`/runs/${encodeURIComponent(run.parent_run_id)}`);
    if (seq === parentRequest && data.project_id === props.projectId) parent.value = data;
  } catch {
    if (seq === parentRequest) parent.value = undefined;
  }
}
function resetRun() {
  relatedRequest++; parentRequest++; rateRequest++;
  current.value = undefined; relatedRows.value = []; parent.value = undefined;
  relatedError.value = ''; relatedMore.value = false; relatedLoading.value = false;
  editingRate.value = false; rateBusy.value = false; rateError.value = '';
  minPageHeight.value = undefined;
  if (panel.value === 'rerun') panel.value = '';
}
async function load(manual = false) {
  const seq = ++request;
  controller?.abort();
  controller = new AbortController();
  if (!loaded.value) loading.value = true;
  refreshing.value = true;
  try {
    if (props.itemId) {
      const data = await api<Run>(`/runs/${encodeURIComponent(props.itemId)}`, { signal: controller.signal });
      if (seq !== request) return;
      if (data.project_id !== props.projectId) throw new ApiError(404, '此运行不属于当前项目。');
      const previous = current.value;
      current.value = data;
      if (!previous || manual || previous.task_id !== data.task_id || (active(previous) && !active(data))) {
        if (previous) refreshKey.value++;
        void loadParent(data);
        void loadRelated();
      }
    } else {
      const params = new URLSearchParams({ project_id: props.projectId, limit: '51', offset: String((page.value - 1) * 50) });
      if (queryText('search').trim()) params.set('search', queryText('search').trim());
      if (status.value) params.set('status', status.value);
      if (taskId.value) params.set('task_id', taskId.value);
      if (queryText('experiment_id')) params.set('experiment_id', queryText('experiment_id'));
      else if (queryText('unassigned') === 'true') params.set('unassigned', 'true');
      const data = await api<Run[]>(`/runs?${params}`, { signal: controller.signal });
      if (seq !== request) return;
      runs.value = data.slice(0, 50);
      hasMore.value = data.length > 50;
      if (manual) refreshKey.value++;
    }
    loaded.value = true;
    error.value = '';
  } catch (reason) {
    if (seq === request) {
      error.value = reason instanceof Error ? reason.message : '运行读取失败';
      if (unavailable(reason)) {
        resetRun();
        runs.value = []; loaded.value = false; hasMore.value = false;
        tasksRequest++; tasks.value = []; tasksError.value = '';
      }
    }
  } finally { if (seq === request) { loading.value = false; refreshing.value = false; } }
}
const refresh = () => load(true);
let searchTimer: ReturnType<typeof setTimeout> | undefined;
function changeFilters(changes: Record<string, string | undefined>, replace = false) {
  clearTimeout(searchTimer);
  listState.resetScroll();
  const query = { ...route.query, search: search.value.trim() || undefined, page: undefined, ...changes };
  void router.push({ path: `/projects/${props.projectId}/runs`, query, replace });
}
function clearFilters() {
  search.value = '';
  changeFilters({ status: undefined, task_id: undefined, unassigned: undefined });
}
watch(search, value => {
  clearTimeout(searchTimer);
  if (value !== queryText('search')) searchTimer = setTimeout(() => changeFilters({}, true), 300);
});
function changePage(value: number) { listState.resetScroll(); void router.push({ query: { ...route.query, page: value > 1 ? String(value) : undefined } }); }
watch(() => [props.projectId, props.itemId, queryText('search'), status.value, taskId.value, page.value, queryText('experiment_id'), queryText('unassigned')], () => {
  if (!props.itemId && initializedListProject !== props.projectId) {
    initializedListProject = props.projectId;
    if (!filterKeys.some(key => Object.hasOwn(route.query, key))) {
      const saved = listState.filters.value, query: Record<string, string> = {};
      if (saved.search?.trim()) query.search = saved.search.trim();
      if (saved.status && statuses.includes(saved.status)) query.status = saved.status;
      if (saved.task_id) query.task_id = saved.task_id;
      if (saved.unassigned === 'true') query.unassigned = 'true';
      const savedPage = Number(saved.page);
      if (Number.isSafeInteger(savedPage) && savedPage > 1) query.page = String(savedPage);
      if (Object.keys(query).length) {
        void router.replace({ query: { ...route.query, ...query } });
        return;
      }
    }
  }
  request++; controller?.abort();
  resetRun();
  runs.value = [];
  loaded.value = false; loading.value = true; error.value = ''; hasMore.value = false;
  if (!props.itemId) {
    const filters = { search: queryText('search'), status: status.value, task_id: taskId.value,
      unassigned: unassigned.value && !experimentId.value ? 'true' : '', page: String(page.value) };
    if (Object.entries(filters).some(([key, value]) => listState.filters.value[key] !== value)) listState.resetScroll();
    listState.setFilters(filters);
  }
  clearTimeout(searchTimer);
  if (props.itemId) panel.value = '';
  search.value = queryText('search');
  void load();
}, { immediate: true });
watch([taskPath, refreshKey], ([path], [previousPath]) => {
  if (path !== previousPath) { tasks.value = []; tasksError.value = ''; }
  void loadTasks();
}, { immediate: true });
const timer = setInterval(() => {
  if (document.hidden || refreshing.value || error.value) return;
  if (props.itemId ? active(current.value) : (status.value === 'running' || runs.value.some(active))) void load();
}, 4000);
onUnmounted(() => { request++; rateRequest++; relatedRequest++; parentRequest++; tasksRequest++; controller?.abort(); clearTimeout(searchTimer); clearInterval(timer); });
function editRate() {
  rateValue.value = current.value?.cny_usd_rate ?? '';
  rateError.value = '';
  editingRate.value = true;
}
async function saveRate() {
  if (!current.value || rateBusy.value) return;
  const seq = ++rateRequest;
  rateBusy.value = true;
  rateError.value = '';
  try {
    await patch(`/runs/${current.value.id}`, { cny_usd_rate: rateValue.value === '' ? null : Number(rateValue.value) });
    if (seq !== rateRequest) return;
    await refresh();
    if (seq !== rateRequest) return;
    editingRate.value = false;
  } catch (e: any) { if (seq === rateRequest) rateError.value = e.message; }
  finally { if (seq === rateRequest) rateBusy.value = false; }
}
const rerunSnippet = computed(() => {
  const run = current.value;
  if (!run) return '';
  const config = JSON.stringify(JSON.stringify(run.config));
  return `import json
from research_workbench import Client
from experiment import execute_experiment  # 替换为原生实验程序的执行入口

config = json.loads(${config})
with Client.from_env() as client:
    with client.run(
        project_id=${JSON.stringify(run.project_id)},
        name=${JSON.stringify(run.name + ' · 重跑')},
        parent_run_id=${JSON.stringify(run.id)},
${run.experiment_id ? `        experiment_id=${JSON.stringify(run.experiment_id)},\n` : ''}
${run.task_id ? `        task_id=${JSON.stringify(run.task_id)},\n` : ''}        total=${run.total ?? 'None'},
        config=config,
    ) as run:
        execute_experiment(run=run, config=config)`;
});
const cny = (value: number) => new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY', maximumFractionDigits: 4 }).format(value);
const runCost = (run: Run) => {
  const reported = run.reported_cost_usd ?? run.cost_usd;
  const estimated = run.estimated_cost_usd ?? 0;
  const unpriced = run.unpriced_usage_items ?? 0;
  if (run.cost_reported && estimated === 0 && unpriced === 0) {
    return `${money(reported)}${run.cost_cny > 0 ? ` + ${cny(run.cost_cny)}` : ''}`;
  }
  const parts: string[] = [];
  if (reported > 0) parts.push(`实报 ${money(reported)}`);
  if (run.cost_cny > 0) parts.push(cny(run.cost_cny));
  if (estimated > 0) parts.push(`估算 ${money(estimated)}`);
  if (parts.length) {
    return `${parts.join(' + ')}${unpriced > 0 ? ` · ${unpriced} 项待补费率` : ''}`;
  }
  if (unpriced > 0) return `无费率待补充（${unpriced} 项）`;
  if (run.usage_breakdown?.some(item => item.resolved_cost_source === 'estimated')) {
    return `估算 ${money(0)}`;
  }
  if (run.cost_reported) return money(reported);
  return '未上报';
};
const usageMetricKeys = computed(() => {
  const keys = new Set<string>();
  for (const item of current.value?.usage_breakdown ?? []) {
    for (const key of Object.keys(item.metrics ?? {})) keys.add(key);
  }
  return [...keys].sort();
});
const formatUsageNum = (value: number) =>
  Number.isInteger(value) ? value.toLocaleString() : Number(value.toFixed(4)).toString();
const usageTotals = computed(() => {
  const run = current.value;
  const items = run?.usage_breakdown ?? [];
  const metrics: Record<string, number> = {};
  let reportedUsd = 0, estimatedUsd = 0, unpriced = 0;
  for (const item of items) {
    for (const [key, val] of Object.entries(item.metrics ?? {})) {
      metrics[key] = (metrics[key] ?? 0) + val;
    }
    if (item.resolved_cost_source === 'reported' && item.cost_usd != null) reportedUsd += item.cost_usd;
    else if (item.resolved_cost_source === 'estimated') estimatedUsd += item.estimated_cost_usd ?? item.cost_usd ?? 0;
    else if (item.resolved_cost_source === 'unpriced') unpriced += 1;
  }
  const topReported = run?.reported_cost_usd ?? run?.cost_usd ?? 0;
  const coveredByTotal = Boolean(run?.cost_reported && topReported > reportedUsd + 1e-9);
  if (coveredByTotal) {
    return { metrics, reportedUsd: topReported, estimatedUsd: 0, unpriced: 0, coveredByTotal: true };
  }
  return { metrics, reportedUsd, estimatedUsd, unpriced, coveredByTotal: false };
});
const snippet = computed(
  () =>
    `from research_workbench import Client\n\nclient = Client.from_env()\nwith client.run(\n    project_id="${props.projectId}",\n    name="示例对照实验",\n    total=100,\n) as run:\n    run.heartbeat(stage="正在执行", completed=0)\n    run.log_records([{\n        "sample_id": "case-001",\n        "y_true": True, "y_pred": True, "score": 0.92\n    }])`,
);
</script>
<template>
  <main ref="runPage" class="page lab-page" :style="{ minHeight: current && minPageHeight }">
    <PageHeading :title="current?.name || '实验运行'" :class="{ 'run-detail-heading': itemId }">
      <template v-if="itemId" #back>
        <button class="icon-button" aria-label="全部运行" title="返回运行列表" @click="router.push({ path: `/projects/${projectId}/runs`, query: listQuery })">
          <ArrowLeft :size="18" />
        </button>
      </template>
      <button class="icon-button" :disabled="refreshing" aria-label="刷新运行" title="刷新运行" @click="refresh"><RefreshCw :size="17" /></button>
      <button v-if="current" aria-label="准备重跑" title="准备重跑" :aria-expanded="panel === 'rerun'" @click="togglePanel('rerun')"><RotateCcw :size="16" /><span>准备重跑</span></button>
      <button :class="{ primary: !itemId }" aria-label="Python 接入" title="Python 接入" :aria-expanded="panel === 'connect'" @click="togglePanel('connect')"><Code :size="16" /><span>Python 接入</span></button>
      <RouterLink v-if="current" class="button primary" :to="resultPath(current)"><ChartNoAxesCombined :size="16" />查看结果</RouterLink>
    </PageHeading>
    <nav v-if="!itemId && experimentId" class="lab-context" aria-label="运行导航">
      <RouterLink :to="`/projects/${projectId}/experiments/${experimentId}`"><ArrowLeft :size="15" />返回所属实验</RouterLink>
      <button class="text-button" @click="changeFilters({ experiment_id: undefined })">查看全部运行</button>
    </nav>
    <p v-if="error" class="error" role="alert">
      {{ loaded ? '更新失败，当前显示上次读取的运行。' : '无法读取运行。' }}
      {{ error }} <button @click="refresh">重试</button>
    </p>
    <section v-if="panel" class="integration-panel" :class="{ 'rerun-panel': panel === 'rerun' }">
      <div class="section-heading">
        <h2>{{ panel === 'rerun' ? '准备重跑' : '连接实验脚本' }}</h2>
        <div class="lab-actions">
          <CopyButton :text="panel === 'rerun' ? rerunSnippet : snippet" label="复制 SDK 片段" />
          <button class="icon-button" aria-label="关闭代码示例" title="关闭" @click="panel = ''"><X :size="16" /></button>
        </div>
      </div>
      <p v-if="panel === 'rerun'">沿用当前任务与配置。执行下方代码会新建运行，保留原有结果和引用。</p>
      <p v-else>安装项目中的 Python SDK，并设置 <code>WORKBENCH_URL</code> 和 <code>WORKBENCH_TOKEN</code>。</p>
      <pre><code>{{ panel === 'rerun' ? rerunSnippet : snippet }}</code></pre>
      <p class="help">{{ panel === 'rerun' ? '在实验机器上执行，并设置超时、预算与上报逻辑。' : '示例使用合成数据，请替换为实验产物。' }}</p>
    </section>
    <ListToolbar v-if="!itemId" v-model="search" label="搜索运行" placeholder="搜索运行名称"
      submit-label="应用运行搜索" :active="filtered" @submit="changeFilters({})" @clear="clearFilters">
      <AppSelect :model-value="status" :options="statusOptions" aria-label="运行状态" :class="{ 'is-filtered': status }"
        @update:model-value="changeFilters({ status: $event || undefined })" />
      <AppSelect :model-value="taskId" :options="taskOptions" aria-label="关联任务" :class="{ 'is-filtered': taskId }"
        @update:model-value="changeFilters({ task_id: $event || undefined })" />
      <template v-if="!experimentId" #actions>
        <button type="button" class="filter-toggle" aria-label="未归属运行" :aria-pressed="unassigned"
          @click="changeFilters({ unassigned: unassigned ? undefined : 'true' })">
          <FolderOpen :size="16" /><span>未归属<span class="compact-label">运行</span></span>
        </button>
      </template>
    </ListToolbar>
    <p v-if="!itemId && tasksError" class="error" role="alert">任务选项读取失败：{{ tasksError }} <button @click="loadTasks">重试任务选项</button></p>
    <PageLoading v-if="loading" label="正在读取运行…" />
    <p v-else-if="loaded && itemId && !current" class="error" role="alert">
      此运行不存在或当前账号无权访问。
    </p>
    <template v-else-if="current"
      ><div v-if="current.config.demo" class="notice">
        合成演示数据
      </div>
      <div class="run-context">
        <RunExperimentLink :key="current.id" :run="current" :refresh-key="refreshKey" @changed="refresh" />
        <p v-if="current.parent_run_id" class="run-origin">基于运行
          <RouterLink :to="{ path: `/projects/${projectId}/runs/${current.parent_run_id}`, query: listQuery }">{{ parent?.name || current.parent_run_id }}</RouterLink>
        </p>
        <div v-if="current.task_id" class="lab-context">
          <RouterLink v-if="!tasksError || tasks.length" :to="`/projects/${projectId}/tasks/${current.task_id}`">
            <ListTodo :size="15" />{{ tasks[0]?.title || '查看关联任务' }}
          </RouterLink>
          <span v-if="tasksError" class="error" role="alert">关联任务读取失败：{{ tasksError }} <button @click="loadTasks">重试</button></span>
        </div>
      </div>
      <div class="run-detail">
        <section class="run-state">
          <div class="run-progress-heading">
            <h2>运行进度</h2>
            <span
              :class="['status', current.is_stale ? 'failed' : current.status]"
              >{{
                current.is_stale ? '等待心跳' : statusNames[current.status]
              }}</span
            >
            <span v-if="current.stage" class="run-stage">{{ current.stage }}</span>
          </div>
          <RunProgress :run="current" />
          <dl class="detail-list">
            <div>
              <dt>实际费用</dt>
              <dd>{{ runCost(current) }}</dd>
            </div>
            <div v-if="(current.estimated_cost_usd ?? 0) > 0 || (current.unpriced_usage_items ?? 0) > 0" class="cost-breakdown">
              <dt>费用来源拆分</dt>
              <dd class="cost-split-cell">
                <span v-if="(current.reported_cost_usd ?? 0) > 0">实报 {{ money(current.reported_cost_usd) }}</span>
                <span v-if="(current.estimated_cost_usd ?? 0) > 0" class="cost-badge estimated">估算 {{ money(current.estimated_cost_usd) }}</span>
                <span v-if="(current.unpriced_usage_items ?? 0) > 0" class="cost-badge unpriced">{{ current.unpriced_usage_items }} 项无费率待补充</span>
                <RouterLink v-if="(current.unpriced_usage_items ?? 0) > 0 && canEditPricing" :to="`/projects/${projectId}/settings#pricing`">配置费率</RouterLink>
              </dd>
            </div>
            <div v-if="current.cost_cny > 0">
              <dt>记录汇率</dt>
              <dd>{{ current.cny_usd_rate == null ? '待折算' : `1 CNY = ${current.cny_usd_rate} USD` }} <button v-if="canRecordRate && !editingRate" @click="editRate">记录汇率</button></dd>
            </div>
            <div v-if="current.input_tokens > 0 || current.output_tokens > 0">
              <dt>输入 / 输出 tokens</dt>
              <dd>
                {{ current.input_tokens.toLocaleString() }} /
                {{ current.output_tokens.toLocaleString() }}
              </dd>
            </div>
            <div v-if="!current.finished_at">
              <dt>最近心跳</dt>
              <dd>{{ date(current.heartbeat_at) }}</dd>
            </div>
            <div>
              <dt>开始时间</dt>
              <dd>{{ date(current.created_at) }}</dd>
            </div>
            <div v-if="current.finished_at">
              <dt>结束时间</dt>
              <dd>{{ date(current.finished_at) }}</dd>
            </div>
          </dl>
          <form v-if="editingRate && canRecordRate" class="rate-form" @submit.prevent="saveRate">
            <label>汇率（1 CNY = USD）<input v-model="rateValue" type="number" min="0" step="any" inputmode="decimal" :disabled="rateBusy" placeholder="留空为待折算" /></label>
            <p class="help">保存汇率会生成新版本，已固定的版本保持原值。</p>
            <div class="run-actions"><button type="submit" :disabled="rateBusy">{{ rateBusy ? '保存中…' : '保存汇率' }}</button><button type="button" :disabled="rateBusy" @click="editingRate = false">取消</button></div>
            <p v-if="rateError" class="error" role="alert">{{ rateError }}</p>
          </form>
          <p v-if="current.is_stale" class="notice" role="status">
            心跳中断超过 2 分钟，请检查执行进程和网络。
          </p>
          <p v-if="current.error" class="error" role="alert">{{ current.error }}</p>
        </section>
        <details class="run-config" :key="`config-${current.id}`">
          <summary>运行配置与标识</summary>
          <div class="section-heading">
            <h3>运行配置</h3>
            <CopyButton :text="JSON.stringify(current.config, null, 2)" label="复制配置" icon-only />
          </div>
          <pre><code>{{ JSON.stringify(current.config, null, 2) }}</code></pre>
          <div class="run-id help">运行 ID <code>{{ current.id }}</code>
            <CopyButton :text="current.id" label="复制运行 ID" icon-only />
          </div>
          <p v-if="current.finished_at" class="help">最近心跳 {{ date(current.heartbeat_at) }}</p>
        </details>
      </div>
      <section v-if="current.usage_breakdown?.length" class="usage-breakdown-section" aria-labelledby="usage-breakdown-heading">
        <div class="section-heading">
          <h2 id="usage-breakdown-heading">分项用量明细</h2>
          <RouterLink v-if="canEditPricing" :to="`/projects/${projectId}/settings#pricing`" class="button">管理项目费率表</RouterLink>
        </div>
        <div class="table-scroll list-table" tabindex="0" role="region" aria-label="分项用量明细表">
          <table class="usage-table">
            <thead>
              <tr>
                <th scope="col">组件 (component)</th>
                <th scope="col">资源 (resource)</th>
                <th v-for="metric in usageMetricKeys" :key="metric" scope="col" class="num">{{ metric }}</th>
                <th scope="col" class="num">费用（USD）</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in current.usage_breakdown" :key="`${item.component}::${item.resource}`">
                <td><strong>{{ item.component }}</strong></td>
                <td><code>{{ item.resource }}</code></td>
                <td v-for="metric in usageMetricKeys" :key="metric" class="num">
                  {{ item.metrics?.[metric] != null ? formatUsageNum(item.metrics[metric]) : '—' }}
                </td>
                <td class="num cost-cell">
                  <template v-if="item.resolved_cost_source === 'reported'">
                    <span>{{ money(item.cost_usd) }}</span>
                    <span class="cost-badge reported">实报</span>
                  </template>
                  <template v-else-if="item.resolved_cost_source === 'estimated'">
                    <span>{{ money(item.estimated_cost_usd ?? item.cost_usd) }}</span>
                    <span class="cost-badge estimated" :title="item.billed_metrics?.length ? `按 ${item.billed_metrics.join(', ')} 折算` : '估算'">估算</span>
                  </template>
                  <template v-else>
                    <span class="cost-badge unpriced">无费率待补充</span>
                  </template>
                </td>
              </tr>
            </tbody>
            <tfoot>
              <tr>
                <th scope="row" colspan="2">合计（{{ current.usage_breakdown.length }} 项）</th>
                <td v-for="metric in usageMetricKeys" :key="metric" class="num">
                  {{ usageTotals.metrics[metric] != null ? formatUsageNum(usageTotals.metrics[metric]) : '—' }}
                </td>
                <td class="num cost-cell">
                  <span v-if="usageTotals.reportedUsd > 0">实报 {{ money(usageTotals.reportedUsd) }}</span>
                  <span v-if="usageTotals.estimatedUsd > 0" class="cost-badge estimated">估算 {{ money(usageTotals.estimatedUsd) }}</span>
                  <span v-if="usageTotals.unpriced > 0" class="cost-badge unpriced">{{ usageTotals.unpriced }} 项待补费率</span>
                  <span v-if="usageTotals.reportedUsd === 0 && usageTotals.estimatedUsd === 0 && usageTotals.unpriced === 0">{{ money(0) }}</span>
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      </section>
      <RunResults :key="current.id" :run-id="current.id" :running="active(current)" :refresh-key="refreshKey"
        @before-switch="preserveViewport" />
      <p v-if="relatedError" class="error" role="alert">关联运行读取失败：{{ relatedError }} <button @click="loadRelated()">重试关联运行</button></p>
      <RunComparison :key="current.id" :runs="related" :current-id="current.id" :refresh-key="refreshKey" />
      <PageLoading v-if="relatedLoading" label="正在读取关联运行…" compact />
      <button v-else-if="relatedMore" @click="loadRelated(true)">加载更多关联运行</button>
    </template>
    <template v-else-if="loaded && !itemId"
      ><div v-if="!runs.length" class="empty">
        <Activity :size="34" />
        <h2>{{ filtered ? '没有匹配的运行' : page > 1 ? '本页暂无运行' : '暂无实验运行' }}</h2>
        <p v-if="!filtered && page === 1">通过 Python SDK 上报实验进度与结果。</p>
      </div>
      <div v-else class="table-scroll list-table run-table">
        <table>
          <thead>
            <tr>
              <th>运行</th>
              <th class="run-status-col">状态</th>
              <th class="run-progress-col">进度</th>
              <th class="run-cost-col">费用</th>
              <th class="run-updated-col">最近更新</th>
              <th class="row-controls">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="run in runs" :key="run.id">
              <td>
                <RouterLink
                  class="run-title list-title"
                  :title="run.name"
                  :to="{ path: `/projects/${projectId}/runs/${run.id}`, query: listQuery }"
                  @click="listState.captureScroll()"
                  >{{ run.name }}</RouterLink
                ><small class="list-meta"
                  >{{ run.stage || '—'
                  }}<span v-if="run.config.demo"> / 合成样例</span></small
                >
                <small class="run-inline-time list-meta">{{ date(run.heartbeat_at) }}</small>
                <div class="run-mobile-meta">
                  <RunProgress :run="run" />
                  <small>{{ runCost(run) }} · {{ date(run.heartbeat_at) }}</small>
                </div>
              </td>
              <td class="run-status-col">
                <span
                  :class="['status', run.is_stale ? 'failed' : run.status]"
                  >{{
                    run.is_stale ? '等待心跳' : statusNames[run.status]
                  }}</span
                >
              </td>
              <td class="run-progress-col"><RunProgress :run="run" /></td>
              <td class="run-cost-col">{{ runCost(run) }}</td>
              <td class="run-updated-col list-meta">{{ date(run.heartbeat_at) }}</td>
              <td class="row-controls">
                <div class="lab-actions">
                  <RouterLink class="button icon-button" :to="resultPath(run, experimentId)" title="查看运行结果"
                    :aria-label="`查看${run.name}的结果`"><ChartNoAxesCombined :size="17" /></RouterLink>
                  <CopyButton :text="run.id" :label="`复制运行 ID：${run.name}`" icon-only />
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav v-if="hasMore || page > 1" class="lab-pages" aria-label="运行分页">
        <span>第 {{ page }} 页 · 本页 {{ runs.length }} 条</span>
        <button class="icon-button" aria-label="上一页" title="上一页" :disabled="refreshing || page === 1" @click="changePage(page - 1)"><ChevronLeft :size="16" /></button>
        <button class="icon-button" aria-label="下一页" title="下一页" :disabled="refreshing || !hasMore" @click="changePage(page + 1)"><ChevronRight :size="16" /></button>
      </nav>
    </template>
  </main>
</template>

<style scoped>
@container lab (max-width: 410px) {
  .run-detail-heading button { min-width: 44px; }
  .run-detail-heading button span { display: none; }
}
.run-origin, .run-config .help { overflow-wrap: anywhere; }
.run-config pre { margin-top: 0; }
.run-config .section-heading { margin-bottom: 6px; }
.run-id { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.run-id code { font-size: 12px; }
.run-table { container: runs / inline-size; }
.run-table table { table-layout: fixed; }
.run-table th:first-child { width: 30%; }
.run-table th.run-cost-col { width: 21%; }
.run-table th.run-status-col { width: 118px; }
.run-table th.run-updated-col { width: 142px; }
.run-table .row-controls { width: 104px; text-align: center; }
.row-controls .lab-actions { flex-wrap: nowrap; justify-content: center; gap: 0; }
.run-table td { overflow-wrap: anywhere; padding-block: 12px; }
.run-table .run-title { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
.run-table td:first-child small { margin-top: 4px; }
.run-context { display: flex; align-items: center; flex-wrap: wrap; gap: 6px var(--space-5); margin-bottom: var(--space-4); }
.run-context > * { min-width: 0; margin-block: 0; }
.run-progress-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; margin-bottom: 10px; }
.run-progress-heading h2 { margin: 0; }
.run-stage { color: var(--muted); font: var(--font-data); overflow-wrap: anywhere; }
.run-state .run-progress { flex-direction: row; align-items: center; gap: 12px; }
.run-state .run-progress :deep(progress) { flex: 1; }
.run-config summary { font: var(--font-action); color: var(--muted); cursor: pointer; padding: 10px 0; }
.run-config summary:hover { color: var(--accent); }
.run-config h3 { margin: 0; }
.run-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.run-mobile-meta, .run-inline-time { display: none; }
@container runs (700px < width <= 980px) {
  .run-table th.run-status-col { width: 96px; }
  .run-table th.run-cost-col { width: 28%; }
  .run-inline-time { display: block; }
  .run-updated-col { display: none; }
  .run-table th:not(.row-controls), .run-table td:not(.row-controls) { padding-inline: 8px; }
}
@container runs (max-width: 700px) {
  .run-table th:first-child { width: auto; }
  .run-table th.run-status-col { width: 100px; }
  .run-progress-col, .run-cost-col, .run-updated-col { display: none; }
  .run-mobile-meta { display: block; margin-top: 8px; }
  .run-mobile-meta .run-progress { flex-direction: row; align-items: center; gap: 10px; }
  .run-mobile-meta :deep(progress) { flex: 1; }
  .run-table td.run-status-col { vertical-align: top; }
}
@container runs (max-width: 520px) {
  .run-table :is(th, td) { padding-inline: 8px; }
  .run-table th.run-status-col { width: 80px; }
  .run-table .row-controls { width: 48px; text-align: center; padding-inline: 0; }
  .row-controls .lab-actions { flex-direction: column; }
}
@media (max-width: 850px) {
  .run-table .row-controls { padding-inline: 0; }
}
.rate-form { margin: 16px 0; }
.rate-form input { max-width: 180px; }
.run-origin { margin: 18px 0; }
.rerun-panel pre { overflow: auto; }
.rerun-panel > p { max-width: 72ch; }
.cost-split-cell { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.usage-breakdown-section { margin: var(--section-gap) 0; }
.usage-breakdown-section .section-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-4); flex-wrap: wrap; margin-bottom: var(--space-4); }
.usage-breakdown-section .section-heading h2 { margin: 0 0 4px; font-size: 16px; }
.usage-breakdown-section .section-heading p { margin: 0; }
.usage-table { width: 100%; min-width: 720px; }
.usage-table th { white-space: nowrap; }
.usage-table td:nth-child(2) code { white-space: nowrap; }
.usage-table .num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.usage-table tfoot th, .usage-table tfoot td { border-top: 1px solid var(--border); border-bottom: 0; background: #f9fbfc; font-weight: 500; }
.cost-cell { display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: 6px; }
.cost-badge { display: inline-flex; align-items: center; font-size: 11px; line-height: 1.4; padding: 2px 6px; border-radius: 4px; font-weight: 400; }
.cost-badge.reported { background: #def2f2; color: #006d75; }
.cost-badge.estimated { background: #f5efd8; color: #655a21; }
.cost-badge.unpriced { background: #e9edf2; color: #536575; }
</style>
