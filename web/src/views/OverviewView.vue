<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted } from 'vue';
import { useRouter } from 'vue-router';
import {
  ArrowUpRight,
  FileText,
  Presentation,
  Activity,
  Library,
  ExternalLink,
} from 'lucide-vue-next';
import { materialPath } from '../lib/materials';
import PageLoading from '../components/PageLoading.vue';
import OverviewPins from '../components/OverviewPins.vue';
import BudgetBreakdownSection from '../components/BudgetBreakdownSection.vue';
import { ApiError, api, money, date, statusNames } from '../lib/api';
import { canEditProject } from '../lib/access';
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

const props = defineProps<{ projectId?: string }>(),
  router = useRouter();
const overview = ref<ProjectOverview>(),
  error = ref(''),
  loading = ref(true),
  refreshing = ref(false);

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
  if (disposed || !props.projectId || document.hidden || error.value) return;
  const delay = overview.value?.running_runs.length ? ACTIVE_POLL_MS : IDLE_POLL_MS;
  timer = setTimeout(() => {
    timer = undefined;
    if (!disposed && !document.hidden && !refreshing.value && !error.value) {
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
    overview.value = data;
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
  } else if (props.projectId && !refreshing.value && !error.value) {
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
  <section class="page">
    <header class="page-heading">
      <div>
        <h1>{{ overview?.project.name || '项目概览' }}</h1>
        <p v-if="overview?.project.description">{{ overview.project.description }}</p>
        <div
          v-if="overview?.project.external_links?.length"
          class="project-external-links"
        >
          <a
            v-for="(link, index) in overview.project.external_links"
            :key="index"
            :href="link.url"
            target="_blank"
            rel="noopener noreferrer"
            >{{ link.label }}<ExternalLink :size="13"
          /></a>
        </div>
      </div>
      <button @click="router.push(`/projects/${projectId}/tasks`)">
        安排任务<ArrowUpRight :size="17" />
      </button>
    </header>
    <p v-if="error" class="error" role="alert">
      {{ overview ? '更新失败，当前显示上次读取的数据。' : '无法读取项目。' }}
      {{ error }} <button :disabled="refreshing" @click="load(true)">重试</button>
    </p>
    <OverviewPins v-if="projectId" :key="projectId" :project-id="projectId" />
    <PageLoading v-if="loading" label="正在读取项目…" />
    <div v-else-if="overview" class="overview-layout">
      <section class="research-shelf">
        <div class="section-heading">
          <h2>研究材料</h2>
          <RouterLink :to="`/projects/${projectId}/materials`"
            >全部材料</RouterLink
          >
        </div>
        <div v-if="!overview.documents.length" class="empty compact">
          <FileText :size="28" />
          <h3>暂无研究材料</h3>
          <RouterLink
            class="button primary"
            :to="`/projects/${projectId}/materials`"
            >新建材料</RouterLink
          >
        </div>
        <RouterLink
          v-for="d in overview.documents"
          :key="d.id"
          class="document-row"
          :to="materialPath(projectId!, d.id, d.kind)"
          ><component
            :is="d.kind === 'deck' ? Presentation : FileText"
            :size="22" />
          <div>
            <strong>{{ d.title }}</strong
            ><small
              >{{ d.kind === 'deck' ? '幻灯片' : '研究文档' }} /
              {{ date(d.updated_at) }}</small
            >
          </div>
          <ArrowUpRight :size="17"
        /></RouterLink>
        <div class="section-heading second">
          <h2>近期任务</h2>
          <span class="muted"
            >{{ overview.task_counts.done }} /
            {{ overview.task_counts.total }} 项完成</span
          >
        </div>
        <div v-if="!overview.upcoming_tasks.length" class="empty compact">
          <p>当前没有待办任务。</p>
        </div>
        <RouterLink
          v-for="t in overview.upcoming_tasks"
          :key="t.id"
          class="task-row"
          :to="`/projects/${projectId}/tasks/${t.id}`"
          ><span :class="['status-dot', t.status]"></span>
          <div>
            <strong>{{ t.title }}</strong
            ><small v-if="t.due_at">截止 {{ date(t.due_at) }}</small>
          </div>
          <span :class="['status', t.status]">{{
            statusNames[t.status]
          }}</span></RouterLink
        >
      </section>
      <aside class="project-activity">
        <section class="overview-references">
          <div class="section-heading">
            <h2>文献</h2>
            <RouterLink :to="`/projects/${projectId}/references`"
              >文献库</RouterLink
            >
          </div>
          <RouterLink
            v-for="entry in overview.references"
            :key="entry.id"
            class="overview-reference"
            :to="`/projects/${projectId}/references/${entry.id}`"
            ><Library :size="16" />
            <div>
              <strong>{{ entry.title }}</strong
              ><small>{{
                [entry.authors, entry.year].filter(Boolean).join(' · ')
              }}</small>
            </div></RouterLink
          >
          <p v-if="!overview.references.length" class="muted">
            尚未添加文献。<RouterLink
              :to="`/projects/${projectId}/references/new`"
              >添加论文</RouterLink
            >
          </p>
        </section>
        <section class="budget-block">
          <div class="section-heading">
            <h2>预算与费用</h2>
            <RouterLink :to="`/projects/${projectId}/budget`"
              >查看明细</RouterLink
            >
          </div>
          <dl>
            <div>
              <dt>项目总预算</dt>
              <dd>{{ money(overview.budget.budget_usd) }}</dd>
            </div>
            <div>
              <dt>已折算支出（USD）</dt>
              <dd>{{ money(overview.budget.spent_usd) }}</dd>
            </div>
            <div>
              <dt>剩余额度</dt>
              <dd>{{ money(overview.budget.remaining_usd) }}</dd>
            </div>
          </dl>
          <p v-if="overview.budget.estimated_cost_usd" class="help">
            含实报 {{ money(overview.budget.reported_cost_usd ?? 0) }} · 按费率表估算
            {{ money(overview.budget.estimated_cost_usd) }}
          </p>
          <p v-if="overview.budget.native_costs.CNY > 0" class="help">
            原币：{{ money(overview.budget.native_costs.USD) }} + CNY
            {{ overview.budget.native_costs.CNY.toFixed(2) }}
          </p>
          <p v-if="overview.budget.unconverted_items" class="help">
            {{ overview.budget.unconverted_items }} 笔 CNY
            费用待填写汇率，汇总与余额待补齐。
          </p>
          <p v-if="overview.budget.unpriced_usage_items" class="help">
            {{ overview.budget.unpriced_usage_items }} 项资源用量无费率待补充，暂未计入金额。<RouterLink
              v-if="canEditProject(overview.project.role)"
              :to="`/projects/${projectId}/settings#pricing`"
              >配置费率表</RouterLink
            >
          </p>
          <p v-if="overview.budget.unreported_runs" class="help">
            {{ overview.budget.unreported_runs }} 次运行尚未上报费用，支出总额待补齐。
          </p>
          <p
            v-if="
              overview.budget.budget_usd !== null &&
              overview.budget.spent_usd > overview.budget.budget_usd
            "
            class="error"
          >
            已超过项目预算。
          </p>
          <BudgetBreakdownSection
            v-if="projectId"
            compact
            :project-id="projectId"
            :components="overview.budget.component_breakdown"
            :resources="overview.budget.resource_breakdown"
            :can-edit-pricing="canEditProject(overview.project.role)"
          />
        </section>
        <section class="live-runs">
          <div class="section-heading">
            <h2>进行中的实验</h2>
            <Activity :size="18" />
          </div>
          <p v-if="!overview.running_runs.length" class="muted">
            暂无运行中的实验。
          </p>
          <RouterLink
            v-for="run in overview.running_runs"
            :key="run.id"
            :to="`/projects/${projectId}/runs/${run.id}`"
            class="live-run"
            ><strong>{{ run.name }}</strong
            ><span :class="['status', run.is_stale ? 'failed' : 'running']">{{
              run.is_stale ? '等待心跳' : '运行中'
            }}</span>
            <p>{{ run.stage || '等待阶段信息' }}</p>
            <progress
              :value="run.completed"
              :max="Math.max(run.total ?? 0, run.completed, 1)"
            />
            <div class="muted small">
              {{ run.completed }} / {{ run.total || '—' }} 题
              <span>{{ liveRunCost(run) }}</span>
            </div></RouterLink
          >
        </section>
      </aside>
    </div>
  </section>
</template>
