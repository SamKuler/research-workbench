<script setup lang="ts">
import PageHeading from '../components/PageHeading.vue';
import { computed, inject, ref, watch, onMounted, onUnmounted } from 'vue';
import {
  ChevronRight,
  CalendarDays,
  Plus,
  RefreshCw,
  Wallet,
  FileText,
  Presentation,
  Activity,
  Library,
  ExternalLink,
} from 'lucide-vue-next';
import { materialPath } from '../lib/materials';
import RunProgress from '../components/RunProgress.vue';
import PageLoading from '../components/PageLoading.vue';
import OverviewPins from '../components/OverviewPins.vue';
import BudgetBreakdownSection from '../components/BudgetBreakdownSection.vue';
import { ApiError, api, money, date, statusNames, taskStatusNames } from '../lib/api';
import { canEditProject, projectRoleKey } from '../lib/access';
import type { OverviewRun, ProjectOverview } from '../lib/types';

function liveRunCost(run: OverviewRun): string {
  const reported = run.reported_cost_usd ?? run.cost_usd;
  const estimated = run.estimated_cost_usd ?? 0;
  const unpriced = run.unpriced_usage_items ?? 0;
  if (run.cost_reported && estimated === 0 && unpriced === 0) {
    return [
      reported > 0 || !run.cost_cny ? money(reported) : '',
      run.cost_cny ? `CNY ${run.cost_cny.toFixed(2)}` : '',
    ]
      .filter(Boolean)
      .join(' + ');
  }
  const parts: string[] = [];
  if (reported > 0) parts.push(`实报 ${money(reported)}`);
  if (run.cost_cny > 0) parts.push(`CNY ${run.cost_cny.toFixed(2)}`);
  if (estimated > 0) parts.push(`估算 ${money(estimated)}`);
  if (parts.length) {
    const suffix =
      unpriced > 0
        ? ` · ${unpriced} 项待补费率`
        : run.cost_reported || estimated > 0
          ? ''
          : '（部分）';
    return `${parts.join(' + ')}${suffix}`;
  }
  if (unpriced > 0) return `无费率待补充（${unpriced} 项）`;
  if (run.cost_reported) return money(reported);
  return '费用未上报';
}

const ACTIVE_POLL_MS = 5000;
const IDLE_POLL_MS = 30000;

const props = defineProps<{ projectId?: string }>();
const emit = defineEmits<{ 'overview-loaded': [project: ProjectOverview['project']] }>();
const role = inject(projectRoleKey);
const overview = ref<ProjectOverview>(),
  error = ref(''),
  loading = ref(true),
  refreshing = ref(false);

const updatedAt = ref('');
const expanded = ref(false);
const visibleRuns = computed(() => {
  const runs = overview.value?.running_runs ?? [];
  const prioritized = [...runs].sort((a, b) => Number(b.is_stale) - Number(a.is_stale));
  return expanded.value ? prioritized : prioritized.slice(0, 3);
});
const budget = computed(() => overview.value?.budget);
const provisional = computed(() => Boolean(
  budget.value?.unconverted_items || budget.value?.unreported_runs || budget.value?.unpriced_usage_items,
));
const canEdit = computed(() => canEditProject(role?.value));

let request = 0;
let disposed = false;
let controller: AbortController | undefined;
let timer: ReturnType<typeof setTimeout> | undefined;

function clearRefreshTimer() {
  if (timer !== undefined) {
    clearTimeout(timer);
    timer = undefined;
  }
}

function scheduleRefresh() {
  clearRefreshTimer();
  if (disposed || !props.projectId || document.hidden || !overview.value) return;
  const delay = !error.value && overview.value.running_runs.length ? ACTIVE_POLL_MS : IDLE_POLL_MS;
  timer = setTimeout(() => {
    timer = undefined;
    if (!disposed && !document.hidden && !refreshing.value) {
      void load();
    }
  }, delay);
}

async function load(manual = false) {
  const projectId = props.projectId;
  if (!projectId) {
    loading.value = false;
    return;
  }
  if (refreshing.value && !manual) return;
  clearRefreshTimer();
  const seq = ++request;
  controller?.abort();
  controller = new AbortController();
  if (!overview.value) loading.value = true;
  refreshing.value = true;
  try {
    const data = await api<ProjectOverview>(
      `/projects/${encodeURIComponent(projectId)}/overview`,
      { signal: controller.signal },
    );
    if (disposed || seq !== request) return;
    emit('overview-loaded', data.project);
    overview.value = data;
    updatedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false });
    error.value = '';
  } catch (e: any) {
    if (disposed || seq !== request) return;
    error.value = e?.message || '请求失败，请重试。';
    if (e instanceof ApiError && [401, 403, 404].includes(e.status)) {
      overview.value = undefined;
    }
  } finally {
    if (!disposed && seq === request) {
      loading.value = false;
      refreshing.value = false;
      scheduleRefresh();
    }
  }
}

function handleVisibilityChange() {
  if (document.hidden) {
    clearRefreshTimer();
  } else if (props.projectId && !refreshing.value && (!error.value || overview.value)) {
    void load();
  }
}

watch(
  () => props.projectId,
  () => {
    request++;
    clearRefreshTimer();
    controller?.abort();
    controller = undefined;
    overview.value = undefined;
    error.value = '';
    refreshing.value = false;
    expanded.value = false;
    loading.value = Boolean(props.projectId);
    void load(true);
  },
  { immediate: true },
);

onMounted(() => {
  document.addEventListener('visibilitychange', handleVisibilityChange);
});
onUnmounted(() => {
  disposed = true;
  request++;
  clearRefreshTimer();
  controller?.abort();
  document.removeEventListener('visibilitychange', handleVisibilityChange);
});
</script>
<template>
  <main class="page overview-page">
    <PageHeading :title="overview?.project.name || '项目概览'" truncate>
      <template v-if="overview">
        <span class="sync-time">{{ updatedAt }} 更新</span>
        <button class="icon-button" aria-label="刷新项目概览" title="刷新项目概览"
          :disabled="refreshing" @click="load(true)">
          <RefreshCw :size="16" />
        </button>
        <RouterLink v-if="canEdit" class="button primary compact-action" title="新建任务" aria-label="新建任务" :to="`/projects/${projectId}/tasks/new`">
          <Plus :size="16" /><span>新建任务</span>
        </RouterLink>
      </template>
    </PageHeading>
    <div v-if="overview && (overview.project.description || overview.project.external_links?.length)" class="project-intro">
      <p v-if="overview.project.description">{{ overview.project.description }}</p>
      <div v-if="overview.project.external_links?.length" class="project-external-links">
        <a v-for="(link, index) in overview.project.external_links" :key="index"
          :href="link.url" target="_blank" rel="noopener noreferrer">
          {{ link.label }}<ExternalLink :size="13" />
        </a>
      </div>
    </div>
    <p v-if="error" class="error" role="alert">
      {{ overview ? '更新失败，当前显示上次读取的数据。' : '无法读取项目。' }}
      {{ error }} <button :disabled="refreshing" @click="load(true)">重试</button>
    </p>
    <PageLoading v-if="loading" label="正在读取项目…" />
    <div v-else-if="overview && budget" class="overview-layout">
      <div class="activity-panel">
        <section>
          <header class="section-heading">
            <h2><Activity :size="18" />实验运行 <span v-if="overview.running_runs.length">{{ overview.running_runs.length }}</span></h2>
            <RouterLink :to="`/projects/${projectId}/runs`">全部运行<ChevronRight :size="14" /></RouterLink>
          </header>
          <p v-if="!overview.running_runs.length" class="overview-empty">
            暂无运行中的实验。<RouterLink :to="`/projects/${projectId}/experiments`">查看实验计划</RouterLink>
          </p>
          <RouterLink v-for="run in visibleRuns" :key="run.id"
            :to="`/projects/${projectId}/runs/${run.id}`" class="live-run">
            <div class="run-name">
              <strong class="list-title" :title="run.name">{{ run.name }}</strong>
              <small :title="run.stage">{{ run.stage || '等待阶段信息' }}</small>
            </div>
            <span :class="['status', run.is_stale ? 'failed' : 'running']">
              {{ run.is_stale ? '等待心跳' : statusNames.running }}
            </span>
            <RunProgress :run="run" />
            <span class="run-cost">{{ liveRunCost(run) }}</span>
          </RouterLink>
          <button v-if="overview.running_runs.length > 3" class="text-button run-expand"
            :aria-expanded="expanded" @click="expanded = !expanded">
            {{ expanded ? '收起' : `再显示 ${overview.running_runs.length - 3} 条运行` }}
          </button>
        </section>
        <section class="budget-block">
          <header class="section-heading">
            <h2><Wallet :size="18" />预算与费用</h2>
            <RouterLink :to="`/projects/${projectId}/budget`">查看明细<ChevronRight :size="14" /></RouterLink>
          </header>
          <div class="budget-amount">
            <span>{{ provisional ? '暂计支出' : '已支出' }}</span>
            <strong class="metric-value">{{ money(budget.spent_usd) }}</strong>
            <span v-if="budget.budget_usd !== null">/ {{ money(budget.budget_usd) }}</span>
          </div>
          <progress v-if="budget.budget_usd" aria-label="项目预算使用比例"
            :max="budget.budget_usd" :value="budget.spent_usd"
            :class="{ exceeded: budget.spent_usd > budget.budget_usd }" />
          <div class="budget-caption">
            <span v-if="budget.budget_usd === null">项目预算未设定</span>
            <span v-else-if="budget.spent_usd > budget.budget_usd" class="overspend">
              超出预算 {{ money(budget.spent_usd - budget.budget_usd) }}
            </span>
            <span v-else-if="budget.remaining_usd === null">余额待折算</span>
            <span v-else>剩余 {{ money(budget.remaining_usd) }}</span>
            <span v-if="budget.budget_usd">已用 {{ (budget.spent_usd / budget.budget_usd * 100).toFixed(1) }}%</span>
          </div>
          <p v-if="budget.estimated_cost_usd" class="help">
            含实报 {{ money(budget.reported_cost_usd ?? 0) }} · 按费率表估算
            {{ money(budget.estimated_cost_usd) }}
          </p>
          <p v-if="budget.native_costs.CNY > 0" class="help">
            原币：{{ money(budget.native_costs.USD) }} + CNY
            {{ budget.native_costs.CNY.toFixed(2) }}
          </p>
          <p v-if="budget.unconverted_items" class="help">
            {{ budget.unconverted_items }} 笔 CNY
            费用待填写汇率，汇总与余额待补齐。
          </p>
          <p v-if="budget.unpriced_usage_items" class="help">
            {{ budget.unpriced_usage_items }} 项资源用量无费率待补充，暂未计入金额。<RouterLink
              v-if="canEdit"
              :to="`/projects/${projectId}/settings#pricing`"
              >配置费率表</RouterLink
            >
          </p>
          <p v-if="budget.unreported_runs" class="help">
            {{ budget.unreported_runs }} 次运行尚未上报费用，支出总额待补齐。
          </p>
        </section>
      </div>

      <div class="overview-columns">
        <div class="overview-column">
          <section>
            <header class="section-heading">
              <h2>近期任务<span v-if="overview.task_counts.total">{{ overview.task_counts.done }} / {{ overview.task_counts.total }} 项完成</span></h2>
              <RouterLink :to="`/projects/${projectId}/tasks`">全部任务<ChevronRight :size="14" /></RouterLink>
            </header>
            <p v-if="!overview.upcoming_tasks.length" class="overview-empty">
              {{ overview.task_counts.total ? '全部任务已完成。' : '暂无待办任务。' }}
            </p>
            <RouterLink v-for="task in overview.upcoming_tasks" :key="task.id"
              :to="`/projects/${projectId}/tasks/${task.id}`" class="overview-row task-row">
              <span :class="['status', task.status]">{{ taskStatusNames[task.status] }}</span>
              <strong class="list-title">{{ task.title }}</strong>
              <small v-if="task.due_at"><CalendarDays :size="14" /><span class="visually-hidden">截止</span>{{ date(task.due_at) }}</small>
            </RouterLink>
          </section>
          <section>
            <header class="section-heading">
              <h2>近期材料</h2>
              <RouterLink :to="`/projects/${projectId}/materials`">全部材料<ChevronRight :size="14" /></RouterLink>
            </header>
            <p v-if="!overview.documents.length" class="overview-empty">暂无文档或演示稿。</p>
            <RouterLink v-for="doc in overview.documents" :key="doc.id"
              :to="materialPath(projectId!, doc.id, doc.kind)" class="overview-row document-row">
              <span class="material-symbol" :class="doc.kind">
                <component :is="doc.kind === 'deck' ? Presentation : FileText" :size="17" />
                <span class="visually-hidden">{{ doc.kind === 'deck' ? '演示稿' : '文档' }}</span>
              </span>
              <strong class="list-title">{{ doc.title }}</strong>
              <small>{{ date(doc.updated_at) }}</small>
            </RouterLink>
          </section>
        </div>

        <div class="overview-column">
          <OverviewPins v-if="projectId" :key="projectId" :project-id="projectId" />
          <section>
            <header class="section-heading">
              <h2>近期文献</h2>
              <RouterLink :to="`/projects/${projectId}/references`">全部文献<ChevronRight :size="14" /></RouterLink>
            </header>
            <p v-if="!overview.references.length" class="overview-empty">
              暂无文献。<RouterLink v-if="canEdit" :to="`/projects/${projectId}/references/new`">添加论文</RouterLink>
            </p>
            <RouterLink v-for="entry in overview.references" :key="entry.id"
              :to="`/projects/${projectId}/references/${entry.id}`" class="overview-row reference-row">
              <Library :size="17" />
              <div>
                <strong class="list-title">{{ entry.title }}</strong>
                <small v-if="entry.authors || entry.year">{{ [entry.authors, entry.year].filter(Boolean).join(' · ') }}</small>
              </div>
            </RouterLink>
          </section>
          <BudgetBreakdownSection v-if="projectId" compact :project-id="projectId"
            :components="budget.component_breakdown" :resources="budget.resource_breakdown"
            :can-edit-pricing="canEdit" />
        </div>
      </div>
    </div>
  </main>
</template>

<style scoped>
.overview-page {
  container-type: inline-size;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
}
.project-intro {
  margin: 0 0 var(--space-5);
  color: var(--muted);
  max-width: 76ch;
  overflow-wrap: anywhere;
}
.project-intro p { margin: 0; }
.project-external-links, .project-external-links a { display: flex; align-items: center; }
.sync-time { font-size: 12px; color: var(--muted); }
.project-external-links {
  flex-wrap: wrap;
  gap: 6px 20px;
  margin-top: 4px;
}
.project-external-links a, .section-heading a {
  gap: 5px;
  font-size: 13px;
  text-decoration: none;
}
.project-external-links a:hover, .section-heading a:hover { text-decoration: underline; }
.overview-layout {
  --columns: minmax(0, 1.85fr) minmax(290px, 1fr);
  --gutter: clamp(24px, 3.5cqi, 56px);
}
.activity-panel, .overview-columns {
  display: grid;
  grid-template-columns: var(--columns);
  column-gap: var(--gutter);
}
.activity-panel {
  background: #f3f8fa;
  border: 1px solid #dae8ee;
  border-radius: 12px;
  padding: 16px 22px;
}
.overview-columns { margin-top: var(--space-6); }
.overview-column {
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
  min-width: 0;
}
.section-heading {
  min-height: 36px;
  margin-bottom: var(--space-1);
}
.section-heading h2, .section-heading a {
  display: inline-flex;
  align-items: center;
}
.section-heading h2 { gap: 9px; }
.section-heading h2 svg { color: var(--accent); }
.section-heading h2 span {
  font-size: 13px;
  font-weight: 400;
  color: var(--muted);
  letter-spacing: 0;
}
.section-heading a { flex: none; gap: 2px; min-height: 32px; }
.overview-empty {
  color: var(--muted);
  font-size: 13px;
  padding: 12px 0;
  margin: 0;
}
.overview-empty a { margin-left: 4px; }
.overview-column .section-heading { border-bottom: 1px solid var(--border); padding-bottom: 8px; margin: 0; }
.live-run, .overview-row {
  display: grid;
  gap: 14px;
  text-decoration: none;
  color: var(--ink);
  align-items: center;
  padding: 11px 0;
}
.live-run + .live-run { border-top: 1px solid #dfe9ee; }
.live-run {
  grid-template-columns: minmax(0, 1fr) auto minmax(105px, 24%) minmax(66px, 17%);
  gap: clamp(10px, 1.8cqi, 28px);
}
.live-run strong, .overview-row strong { display: block; }
.live-run small, .overview-row small { display: block; color: var(--muted); }
.live-run .run-name strong, .live-run .run-name small {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}
.run-name small, .reference-row small { margin-top: 3px; }
.run-cost { text-align: right; font: var(--font-data); font-variant-numeric: tabular-nums; }
.run-expand { font-size: 13px; }
.budget-block {
  position: relative;
  font-size: 13px;
  color: var(--muted);
}
.budget-block::before {
  content: '';
  position: absolute;
  inset: 4px auto 4px calc(var(--gutter) / -2);
  width: 1px;
  background: #d5e4eb;
}
.budget-block h2 { color: var(--ink); }
.budget-amount, .budget-caption {
  display: flex;
  align-items: baseline;
  gap: 4px 8px;
  flex-wrap: wrap;
}
.budget-amount { margin: 12px 0; }
.budget-block progress { height: 7px; }
.budget-block progress.exceeded::-webkit-progress-value { background: var(--danger); }
.budget-block progress.exceeded::-moz-progress-bar { background: var(--danger); }
.overspend { color: var(--danger); font-weight: 600; }
.budget-caption { justify-content: space-between; margin: 10px 0 4px; }
.budget-block p:last-child { margin-bottom: 0; }
.overview-row {
  grid-template-columns: auto minmax(0, 1fr) auto;
  min-height: 50px;
}
.overview-row + .overview-row { border-top: 1px solid var(--divider); }
.overview-row:hover { background: var(--canvas); }
.task-row .status { min-width: 54px; justify-content: center; }
.task-row small { display: flex; align-items: center; gap: 6px; }
.reference-row {
  grid-template-columns: auto minmax(0, 1fr);
  gap: 10px;
  align-items: start;
}
.reference-row svg { margin-top: 3px; color: var(--muted); }
@container (max-width: 940px) {
  .live-run {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 8px 16px;
  }
  .live-run .status { justify-self: end; }
  .live-run .run-progress { flex-direction: row; align-items: center; gap: 10px; }
  .run-progress :deep(progress) { flex: 1; }
  .run-cost { max-width: 140px; }
  .activity-panel { padding: 12px 16px; }
}
@container (max-width: 760px) {
  .activity-panel, .overview-columns { grid-template-columns: minmax(0, 1fr); row-gap: var(--space-6); }
  .activity-panel { row-gap: 8px; }
  .budget-block { border-top: 1px solid #d5e4eb; padding-top: 10px; }
  .budget-block::before, .sync-time { display: none; }
  .budget-amount { margin: 6px 0 10px; }
}
@container (max-width: 560px) {
  .project-intro { font-size: 13px; margin-bottom: var(--space-4); }
  .overview-row:not(.reference-row) { grid-template-columns: auto minmax(0, 1fr); gap: 3px 12px; }
  .overview-row small { grid-column: 2; }
  .overview-row > span { grid-row: 1 / 3; }
  .task-row small svg { display: none; }
  .task-row .visually-hidden { position: static; width: auto; height: auto; clip-path: none; margin: 0; }
}
@container (max-width: 340px) {
  .activity-panel { padding-inline: 12px; }
}
@media (max-width: 850px) {
  .section-heading a { min-height: 40px; }
}
</style>
