<script setup lang="ts">
import { ref, watch, onUnmounted, computed, inject } from 'vue';
import { useRouter, useRoute } from 'vue-router';
import { Activity, Code, ArrowLeft, RotateCcw, Copy, RefreshCw, Search } from 'lucide-vue-next';
import { api, ApiError, patch, date, money, statusNames } from '../lib/api';
import { projectRoleKey, canRun, canEditProject } from '../lib/access';
import type { Run, Task } from '../lib/types';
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
const showCode = ref(false), showRerun = ref(false), copyStatus = ref('');
const role = inject(projectRoleKey);
const canRecordRate = computed(() => canRun(role?.value));
const canEditPricing = computed(() => canEditProject(role?.value));
const editingRate = ref(false), rateValue = ref<number | string>(''), rateBusy = ref(false), rateError = ref(''), comparisonRefresh = ref(0);
const tasks = ref<Task[]>([]), tasksError = ref('');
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
const filtered = computed(() => Boolean(queryText('search') || status.value || taskId.value));
const listQuery = computed(() => ({ ...route.query }));
const listState = useListState('runs', () => props.projectId, () => loaded.value && !props.itemId);
let request = 0, rateRequest = 0, relatedRequest = 0, tasksRequest = 0;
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
  try {
    const data = await api<Task[]>(`/tasks?project_id=${encodeURIComponent(props.projectId)}`);
    if (seq === tasksRequest) { tasks.value = data; tasksError.value = ''; }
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
  const offset = more ? relatedRows.value.length : 0;
  try {
    const data = await api<Run[]>(`/runs/${encodeURIComponent(id)}/related?limit=51&offset=${offset}`);
    if (seq !== relatedRequest) return;
    relatedRows.value = more ? [...relatedRows.value, ...data.slice(0, 50)] : data.slice(0, 50);
    relatedMore.value = data.length > 50;
    relatedError.value = '';
  } catch (reason) {
    if (seq === relatedRequest) {
      relatedError.value = reason instanceof Error ? reason.message : '关联运行读取失败';
      if (unavailable(reason)) { relatedRows.value = []; parent.value = undefined; relatedMore.value = false; }
    }
  } finally { if (seq === relatedRequest) relatedLoading.value = false; }
}
async function loadParent(run: Run) {
  if (!run.parent_run_id) return;
  const seq = request;
  try {
    const data = await api<Run>(`/runs/${encodeURIComponent(run.parent_run_id)}`);
    if (seq === request && data.project_id === props.projectId) parent.value = data;
  } catch { /* The lineage link remains available when the ancestor cannot be read. */ }
}
async function load() {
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
      if (!previous) { void loadParent(data); void loadRelated(); }
      if (previous && active(previous) && !active(data)) comparisonRefresh.value++;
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
    }
    loaded.value = true;
    error.value = '';
  } catch (reason) {
    if (seq === request) {
      error.value = reason instanceof Error ? reason.message : '运行读取失败';
      if (unavailable(reason)) {
        runs.value = []; current.value = undefined; relatedRows.value = []; parent.value = undefined;
        loaded.value = false; hasMore.value = false; relatedRequest++; tasksRequest++; tasks.value = [];
      }
    }
  } finally { if (seq === request) { loading.value = false; refreshing.value = false; } }
}
async function refresh() {
  const projectId = props.projectId, itemId = props.itemId;
  await load();
  if (projectId !== props.projectId || itemId !== props.itemId) return;
  if (current.value && !error.value) { comparisonRefresh.value++; void loadRelated(); }
}
function changeFilters(changes: Record<string, string | undefined>) {
  listState.resetScroll();
  const query = { ...route.query, page: undefined, ...changes };
  void router.push({ path: `/projects/${props.projectId}/runs`, query });
}
function submitSearch() { changeFilters({ search: search.value.trim() || undefined }); }
function changePage(value: number) { listState.resetScroll(); void router.push({ query: { ...route.query, page: value > 1 ? String(value) : undefined } }); }
watch(() => props.projectId, () => { tasks.value = []; tasksError.value = ''; if (!props.itemId) void loadTasks(); }, { immediate: true });
watch(() => [props.projectId, props.itemId, queryText('search'), status.value, taskId.value, page.value, queryText('experiment_id'), queryText('unassigned')], () => {
  if (!props.itemId && initializedListProject !== props.projectId) {
    initializedListProject = props.projectId;
    if (!filterKeys.some(key => Object.hasOwn(route.query, key))) {
      const saved = listState.filters.value, query: Record<string, string> = {};
      if (saved.search?.trim()) query.search = saved.search.trim();
      if (saved.status && statuses.includes(saved.status)) query.status = saved.status;
      if (saved.task_id) query.task_id = saved.task_id;
      const savedPage = Number(saved.page);
      if (Number.isSafeInteger(savedPage) && savedPage > 1) query.page = String(savedPage);
      if (Object.keys(query).length) {
        void router.replace({ query: { ...route.query, ...query } });
        return;
      }
    }
  }
  request++; controller?.abort(); relatedRequest++; rateRequest++;
  runs.value = []; current.value = undefined; relatedRows.value = []; parent.value = undefined;
  loaded.value = false; loading.value = true; error.value = ''; hasMore.value = false;
  if (!props.itemId) {
    const filters = { search: queryText('search'), status: status.value, task_id: taskId.value, page: String(page.value) };
    if (Object.entries(filters).some(([key, value]) => listState.filters.value[key] !== value)) listState.resetScroll();
    listState.setFilters(filters);
  }
  relatedError.value = ''; relatedMore.value = false; relatedLoading.value = false;
  editingRate.value = false; rateBusy.value = false; rateError.value = '';
  showRerun.value = false; copyStatus.value = ''; search.value = queryText('search');
  void load();
}, { immediate: true });
watch(() => props.itemId, (value, old) => { if (!value && old && !tasks.value.length && !tasksError.value) void loadTasks(); });
const timer = setInterval(() => {
  if (document.hidden || refreshing.value || error.value) return;
  if (props.itemId ? active(current.value) : (status.value === 'running' || runs.value.some(active))) void load();
}, 4000);
onUnmounted(() => { request++; rateRequest++; relatedRequest++; tasksRequest++; controller?.abort(); clearInterval(timer); });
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
async function copyRerun() {
  try { await navigator.clipboard.writeText(rerunSnippet.value); copyStatus.value = '已复制'; }
  catch { copyStatus.value = '复制失败，请选中下方代码手动复制。'; }
}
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
  <section class="page">
    <header class="page-heading">
      <div>
        <button
          v-if="itemId"
          class="text-button back"
          @click="router.push({ path: `/projects/${projectId}/runs`, query: listQuery })"
        >
          <ArrowLeft :size="16" />全部运行
        </button>
        <h1>{{ current?.name || '实验运行' }}</h1>
      </div>
      <div class="run-actions">
        <button :disabled="refreshing" aria-label="刷新运行" @click="refresh"><RefreshCw :size="17" />{{ refreshing ? '读取中…' : '刷新' }}</button>
        <button v-if="current" :aria-expanded="showRerun" @click="showRerun = !showRerun"><RotateCcw :size="17" />准备重跑</button>
        <button @click="showCode = !showCode"><Code :size="17" />Python 接入</button>
      </div>
    </header>
    <p v-if="error" class="error" role="alert">
      {{ loaded ? '更新失败，当前显示上次读取的运行。' : '无法读取运行。' }}
      {{ error }} <button @click="refresh">重试</button>
    </p>
    <section v-if="showCode" class="integration-panel">
      <h2>连接实验脚本</h2>
      <p>
        安装项目中的 Python SDK，并设置 <code>WORKBENCH_URL</code> 和
        <code>WORKBENCH_TOKEN</code>。
      </p>
      <pre><code>{{snippet}}</code></pre>
      <p class="help">示例使用合成数据，请替换为实验产物。</p>
    </section>
    <section v-if="showRerun && current" class="integration-panel rerun-panel">
      <div class="section-heading"><h2>准备重跑</h2><button @click="copyRerun"><Copy :size="15" />复制 SDK 片段</button></div>
      <p>沿用当前任务与配置。执行下方代码会新建运行，保留原有结果和引用。</p>
      <pre><code>{{ rerunSnippet }}</code></pre>
      <p class="help">在实验机器上执行，并设置超时、预算与上报逻辑。</p>
      <p v-if="copyStatus" role="status">{{ copyStatus }}</p>
    </section>
    <p v-if="!itemId && (queryText('experiment_id') || queryText('unassigned') === 'true')" class="help">{{ queryText('experiment_id') ? '当前实验的运行' : '未归属运行' }} <button class="text-button" @click="changeFilters({experiment_id: undefined, unassigned: undefined})">查看全部运行</button></p>
    <form v-if="!itemId" class="run-filters" role="search" @submit.prevent="submitSearch">
      <label class="run-search">搜索运行<div><input v-model="search" type="search" aria-label="搜索运行" placeholder="按运行名称搜索" /><button type="submit" aria-label="应用运行搜索"><Search :size="16" /></button></div></label>
      <label>运行状态<AppSelect :model-value="status" :options="statusOptions" aria-label="运行状态" @update:model-value="changeFilters({ status: $event || undefined })" /></label>
      <label>关联任务<AppSelect :model-value="taskId" :options="taskOptions" aria-label="关联任务" @update:model-value="changeFilters({ task_id: $event || undefined })" /></label>
      <button v-if="filtered" type="button" @click="changeFilters({ search: undefined, status: undefined, task_id: undefined })">清除筛选</button>
    </form>
    <p v-if="!itemId && tasksError" class="error" role="alert">任务选项读取失败：{{ tasksError }} <button @click="loadTasks">重试任务选项</button></p>
    <PageLoading v-if="loading" label="正在读取运行…" />
    <p v-else-if="loaded && itemId && !current" class="error" role="alert">
      此运行不存在或当前账号无权访问。
    </p>
    <template v-else-if="current"
      ><div v-if="current.config.demo" class="notice">
        合成样例运行，用于验证上报和结果引用流程。
      </div>
      <RunExperimentLink :run="current" @changed="refresh" />
      <p v-if="current.parent_run_id" class="run-origin">基于运行
        <RouterLink :to="{ path: `/projects/${projectId}/runs/${current.parent_run_id}`, query: listQuery }">{{ parent?.name || current.parent_run_id }}</RouterLink>
      </p>
      <p v-if="current.task_id" class="help">关联任务：<RouterLink :to="`/projects/${projectId}/tasks/${current.task_id}`">{{ current.task_id }}</RouterLink></p>
      <div class="run-detail">
        <section class="run-state">
          <div class="section-heading">
            <h2>运行进度</h2>
            <span
              :class="['status', current.is_stale ? 'failed' : current.status]"
              >{{
                current.is_stale ? '等待心跳' : statusNames[current.status]
              }}</span
            >
          </div>
          <p>{{ current.stage || '阶段信息尚未上报' }}</p>
          <progress
            :value="current.completed"
            :max="Math.max(current.total ?? 0, current.completed, 1)"
          />
          <div class="progress-caption">
            {{ current.completed }} / {{ current.total || '—' }} 题
          </div>
          <dl class="detail-list">
            <div>
              <dt>实际费用</dt>
              <dd>{{ runCost(current) }}</dd>
            </div>
            <div v-if="(current.estimated_cost_usd ?? 0) > 0 || (current.unpriced_usage_items ?? 0) > 0">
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
            <div v-if="current.input_tokens > 0 || current.output_tokens > 0 || !current.usage_breakdown?.length">
              <dt>输入 / 输出 tokens</dt>
              <dd>
                {{ current.input_tokens.toLocaleString() }} /
                {{ current.output_tokens.toLocaleString() }}
              </dd>
            </div>
            <div>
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
            <p class="help">按结算记录填写；保存生成新的结果版本，固定的历史版本继续保留。</p>
            <div class="run-actions"><button type="submit" :disabled="rateBusy">{{ rateBusy ? '保存中…' : '保存汇率' }}</button><button type="button" :disabled="rateBusy" @click="editingRate = false">取消</button></div>
            <p v-if="rateError" class="error" role="alert">{{ rateError }}</p>
          </form>
          <p v-if="current.is_stale" class="notice" role="status">
            超过两分钟没有收到心跳，请检查执行端进程和网络。
          </p>
          <p v-if="current.error" class="error" role="alert">{{ current.error }}</p>
        </section>
        <section class="run-config">
          <h2>运行配置</h2>
          <pre><code>{{JSON.stringify(current.config,null,2)}}</code></pre>
          <p class="help">运行 ID：{{ current.id }}</p>
        </section>
      </div>
      <section v-if="current.usage_breakdown?.length" class="usage-breakdown-section" aria-labelledby="usage-breakdown-heading">
        <div class="section-heading">
          <div>
            <h2 id="usage-breakdown-heading">分项用量明细</h2>
            <p class="help">按 <code>component × resource</code> 与实际出现的自由计量指标动态展示累计用量及实报/估算费用。</p>
          </div>
          <RouterLink v-if="canEditPricing" :to="`/projects/${projectId}/settings#pricing`" class="button">管理项目费率表</RouterLink>
        </div>
        <div class="table-scroll" tabindex="0" role="region" aria-label="分项用量明细表">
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
      <RunResults :key="current.id" :run-id="current.id" :running="active(current)" :refresh-key="comparisonRefresh" />
      <p v-if="relatedError" class="error" role="alert">关联运行读取失败：{{ relatedError }} <button @click="loadRelated()">重试关联运行</button></p>
      <RunComparison :key="current.id" :runs="related" :current-id="current.id" :refresh-key="comparisonRefresh" />
      <PageLoading v-if="relatedLoading" label="正在读取关联运行…" compact />
      <button v-else-if="relatedMore" @click="loadRelated(true)">加载更多关联运行</button>
    </template>
    <template v-else-if="loaded && !itemId"
      ><div v-if="!runs.length" class="empty">
        <Activity :size="34" />
        <h2>{{ filtered ? '没有匹配的运行' : page > 1 ? '本页暂无运行' : '暂无实验运行' }}</h2>
        <p>{{ filtered ? '调整搜索或筛选条件后重试。' : page > 1 ? '可以返回上一页查看。' : '通过 Python SDK 上报实验进度与结果。' }}</p>
        <button v-if="!filtered && page === 1" class="primary" @click="showCode = true">查看接入示例</button>
      </div>
      <div v-else class="table-scroll run-table">
        <table>
          <thead>
            <tr>
              <th>运行</th>
              <th class="run-status-col">状态</th>
              <th class="run-progress-col">进度</th>
              <th class="run-cost-col">费用</th>
              <th class="run-updated-col">最近更新</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="run in runs" :key="run.id">
              <td>
                <RouterLink
                  class="run-title"
                  :title="run.name"
                  :to="{ path: `/projects/${projectId}/runs/${run.id}`, query: listQuery }"
                  @click="listState.captureScroll()"
                  >{{ run.name }}</RouterLink
                ><small
                  >{{ run.stage || '—'
                  }}<span v-if="run.config.demo"> / 合成样例</span></small
                ><small class="run-mobile-meta">{{ run.completed }} / {{ run.total || '—' }} · {{ runCost(run) }} · {{ date(run.heartbeat_at) }}</small>
              </td>
              <td class="run-status-col">
                <span
                  :class="['status', run.is_stale ? 'failed' : run.status]"
                  >{{
                    run.is_stale ? '等待心跳' : statusNames[run.status]
                  }}</span
                >
              </td>
              <td class="run-progress-col">
                <progress
                  :value="run.completed"
                  :max="Math.max(run.total ?? 0, run.completed, 1)"
                  :aria-label="`${run.name} 进度 ${run.completed} / ${run.total || '未知'}`"
                /><small>{{ run.completed }} / {{ run.total || '—' }}</small>
              </td>
              <td class="run-cost-col">{{ runCost(run) }}</td>
              <td class="run-updated-col">{{ date(run.heartbeat_at) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav v-if="runs.length || page > 1" class="run-pages" aria-label="运行分页">
        <span>第 {{ page }} 页 · 本页 {{ runs.length }} 条</span>
        <button :disabled="refreshing || page === 1" @click="changePage(page - 1)">上一页</button>
        <button :disabled="refreshing || !hasMore" @click="changePage(page + 1)">下一页</button>
      </nav>
    </template>
  </section>
</template>

<style scoped>
.page-heading > div:first-child { min-width: 0; }
h1, .run-origin, .run-config .help { overflow-wrap: anywhere; }
.run-filters { display: flex; flex-wrap: wrap; gap: var(--space-3); align-items: flex-end; margin-bottom: var(--space-5); }
.run-filters > label { display: grid; gap: var(--space-2); flex: 1 1 160px; min-width: 0; font-size: 12px; color: var(--muted); }
.run-filters > .run-search { flex: 2 1 240px; }
.run-search > div { display: flex; gap: var(--space-2); }
.run-search input { min-width: 0; width: 100%; }
.run-pages { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: var(--space-3); margin-top: var(--space-4); font-size: 12px; }
.run-table table { table-layout: fixed; min-width: 680px; }
.run-table th:first-child { width: 36%; }
.run-table .run-title, .run-table td:first-child small { white-space: normal; overflow-wrap: anywhere; }
.run-table .run-title { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
.run-table progress { max-width: 100%; }
.run-mobile-meta { display: none; }
@media (max-width: 700px) {
  .run-table table { min-width: 0; }
  .run-table th:first-child { width: auto; }
  .run-table th.run-status-col { width: 92px; }
  .run-progress-col, .run-cost-col, .run-updated-col { display: none; }
  .run-mobile-meta { display: block; margin-top: 4px; font-variant-numeric: tabular-nums; }
}
@media (max-width: 640px) { .page-heading { align-items: flex-start; flex-wrap: wrap; } .run-actions { width: 100%; } .run-filters > label { flex-basis: 140px; } .run-filters > .run-search { flex-basis: 100%; } }

.run-actions { display: flex; flex-wrap: wrap; gap: 8px; }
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
