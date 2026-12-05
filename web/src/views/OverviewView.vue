<script setup lang="ts">
import { ref, watch, onUnmounted, computed } from 'vue';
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
import { api, money, date, statusNames } from '../lib/api';
import type { Project, Task, Run, Document } from '../lib/types';
const props = defineProps<{ projectId?: string }>(),
  router = useRouter();
const budget = ref<{
  budget_usd: number | null;
  allocated_usd: number;
  spent_usd: number;
  remaining_usd: number | null;
  unreported_runs: number;
  unconverted_items: number;
  native_costs: { USD: number; CNY: number };
}>();
const project = ref<Project>(),
  tasks = ref<Task[]>([]),
  runs = ref<Run[]>([]),
  docs = ref<Document[]>([]),
  references = ref<
    Array<{ id: string; title: string; authors: string; year: number | null }>
  >([]),
  error = ref(''),
  loading = ref(true);
async function load() {
  if (!props.projectId) return;
  if (!project.value) loading.value = true;
  try {
    const [p, t, r, d, literature, budgetData] = await Promise.all([
      api<Project>(`/projects/${props.projectId}`),
      api<Task[]>(`/tasks?project_id=${props.projectId}`),
      api<Run[]>(`/runs?project_id=${props.projectId}`),
      api<Document[]>(`/documents?project_id=${props.projectId}`),
      api<
        Array<{
          id: string;
          title: string;
          authors: string;
          year: number | null;
        }>
      >(`/references?project_id=${props.projectId}`),
      api<NonNullable<typeof budget.value>>(
        `/budget?project_id=${props.projectId}`,
      ),
    ]);
    project.value = p;
    tasks.value = t;
    runs.value = r;
    docs.value = d;
    references.value = literature;
    budget.value = budgetData;
    error.value = '';
  } catch (e: any) {
    error.value = e.message;
  } finally {
    loading.value = false;
  }
}
watch(() => props.projectId, load, { immediate: true });
const timer = setInterval(() => {
  if (!document.hidden) void load();
}, 5000);
onUnmounted(() => clearInterval(timer));
const running = computed(() =>
  runs.value.filter((r) => r.status === 'running'),
);
const upcoming = computed(() =>
  tasks.value
    .filter((t) => t.status !== 'done')
    .sort((a, b) => (a.due_at ?? '9999').localeCompare(b.due_at ?? '9999'))
    .slice(0, 6),
);
</script>
<template>
  <section class="page">
    <header class="page-heading">
      <div>
        <h1>{{ project?.name || '项目概览' }}</h1>
        <p v-if="project?.description">{{ project.description }}</p>
        <div
          v-if="project?.external_links?.length"
          class="project-external-links"
        >
          <a
            v-for="(link, index) in project.external_links"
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
      {{ project ? '更新失败，当前显示上次读取的数据。' : '无法读取项目。' }}
      {{ error }} <button @click="load">重试</button>
    </p>
    <OverviewPins v-if="projectId" :key="projectId" :project-id="projectId" />
    <PageLoading v-if="loading" label="正在读取项目…" />
    <div v-else-if="project" class="overview-layout">
      <section class="research-shelf">
        <div class="section-heading">
          <h2>研究材料</h2>
          <RouterLink :to="`/projects/${projectId}/materials`"
            >全部材料</RouterLink
          >
        </div>
        <div v-if="!docs.length" class="empty compact">
          <FileText :size="28" />
          <h3>暂无研究材料</h3>
          <RouterLink
            class="button primary"
            :to="`/projects/${projectId}/materials`"
            >新建材料</RouterLink
          >
        </div>
        <RouterLink
          v-for="d in docs.slice(0, 5)"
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
            >{{ tasks.filter((t) => t.status === 'done').length }} /
            {{ tasks.length }} 项完成</span
          >
        </div>
        <div v-if="!upcoming.length" class="empty compact">
          <p>当前没有待办任务。</p>
        </div>
        <RouterLink
          v-for="t in upcoming"
          :key="t.id"
          class="task-row"
          :to="`/projects/${projectId}/tasks/${t.id}`"
          ><span :class="['status-dot', t.status]"></span>
          <div>
            <strong>{{ t.title }}</strong
            ><small>{{
              t.due_at ? `截止 ${date(t.due_at)}` : '尚未设置截止时间'
            }}</small>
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
            v-for="entry in references.slice(0, 3)"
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
          <p v-if="!references.length" class="muted">
            尚未添加文献。<RouterLink
              :to="`/projects/${projectId}/references/new`"
              >添加论文</RouterLink
            >
          </p>
        </section>
        <section class="budget-block" v-if="budget">
          <div class="section-heading">
            <h2>预算与费用</h2>
            <RouterLink :to="`/projects/${projectId}/budget`"
              >查看明细</RouterLink
            >
          </div>
          <dl>
            <div>
              <dt>项目总预算</dt>
              <dd>{{ money(budget.budget_usd) }}</dd>
            </div>
            <div>
              <dt>已折算支出（USD）</dt>
              <dd>{{ money(budget.spent_usd) }}</dd>
            </div>
            <div>
              <dt>剩余额度</dt>
              <dd>{{ money(budget.remaining_usd) }}</dd>
            </div>
          </dl>
          <p v-if="budget.native_costs.CNY > 0" class="help">
            原币：{{ money(budget.native_costs.USD) }} + CNY
            {{ budget.native_costs.CNY.toFixed(2) }}
          </p>
          <p v-if="budget.unconverted_items" class="help">
            {{ budget.unconverted_items }} 笔 CNY
            费用待填写汇率，汇总与余额待补齐。
          </p>
          <p v-if="budget.unreported_runs" class="help">
            {{ budget.unreported_runs }} 次运行尚未上报费用，支出总额待补齐。
          </p>
          <p
            v-if="
              budget.budget_usd !== null && budget.spent_usd > budget.budget_usd
            "
            class="error"
          >
            已超过项目预算。
          </p>
        </section>
        <section class="live-runs">
          <div class="section-heading">
            <h2>进行中的实验</h2>
            <Activity :size="18" />
          </div>
          <p v-if="!running.length" class="muted">
            暂无运行中的实验。
          </p>
          <RouterLink
            v-for="run in running"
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
              <span>{{
                run.cost_reported
                  ? [
                      run.cost_usd > 0 || !run.cost_cny
                        ? money(run.cost_usd)
                        : '',
                      run.cost_cny ? `CNY ${run.cost_cny.toFixed(2)}` : '',
                    ]
                      .filter(Boolean)
                      .join(' + ')
                  : '费用未上报'
              }}</span>
            </div></RouterLink
          >
        </section>
      </aside>
    </div>
  </section>
</template>
