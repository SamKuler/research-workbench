<script setup lang="ts">
import { ref, watch, onUnmounted, computed, inject } from 'vue';
import { useRouter } from 'vue-router';
import { Activity, Code, ArrowLeft, RotateCcw, Copy } from 'lucide-vue-next';
import { api, patch, date, money, statusNames } from '../lib/api';
import { projectRoleKey, canRun } from '../lib/access';
import type { Run } from '../lib/types';
import RunComparison from '../components/RunComparison.vue';
import RunResults from '../components/RunResults.vue';
import PageLoading from '../components/PageLoading.vue';
const props = defineProps<{ projectId: string; itemId?: string }>(),
  router = useRouter(),
  runs = ref<Run[]>([]),
  error = ref(''),
  loading = ref(true),
  loaded = ref(false),
  showCode = ref(false),
  showRerun = ref(false),
  copyStatus = ref('');
const role = inject(projectRoleKey);
const canRecordRate = computed(() => canRun(role?.value));
const editingRate = ref(false), rateValue = ref<number | string>(''), rateBusy = ref(false), rateError = ref(''), comparisonRefresh = ref(0);
let request = 0, rateRequest = 0;
watch(() => [props.projectId, props.itemId], () => {
  rateRequest++;
  editingRate.value = false;
  rateBusy.value = false;
  rateError.value = '';
});
async function load() {
  const seq = ++request;
  if (!loaded.value) loading.value = true;
  try {
    const data = await api<Run[]>(`/runs?project_id=${props.projectId}`);
    if (seq !== request) return;
    runs.value = data;
    loaded.value = true;
    error.value = '';
  } catch (e: any) {
    if (seq === request) error.value = e.message;
  } finally {
    if (seq === request) loading.value = false;
  }
}
watch(() => props.projectId, () => {
  runs.value = [];
  loaded.value = false;
  void load();
}, { immediate: true });
watch(() => props.itemId, () => { showRerun.value = false; copyStatus.value = ''; });
const timer = setInterval(() => {
  if (!document.hidden) void load();
}, 4000);
onUnmounted(() => { request++; rateRequest++; clearInterval(timer); });
const current = computed(() => runs.value.find((r) => r.id === props.itemId));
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
    await load();
    if (seq !== rateRequest) return;
    editingRate.value = false;
    comparisonRefresh.value++;
  } catch (e: any) { if (seq === rateRequest) rateError.value = e.message; }
  finally { if (seq === rateRequest) rateBusy.value = false; }
}
const parent = computed(() => runs.value.find(run => run.id === current.value?.parent_run_id));
function rootRunId(run: Run): string {
  let ancestor = run;
  while (ancestor.parent_run_id) {
    const next = runs.value.find(item => item.id === ancestor.parent_run_id);
    if (!next) return ancestor.parent_run_id;
    ancestor = next;
  }
  return ancestor.id;
}
const related = computed(() => {
  if (!current.value) return [];
  const chain = rootRunId(current.value);
  return runs.value.filter(run => run.id === current.value!.id ||
    (current.value!.task_id && run.task_id === current.value!.task_id) || rootRunId(run) === chain);
});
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
  if (!run.cost_reported && !run.cost_usd && !run.cost_cny) return '未上报';
  return `${money(run.cost_usd)}${run.cost_cny > 0 ? ` + ${cny(run.cost_cny)}` : ''}`;
};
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
          @click="router.push(`/projects/${projectId}/runs`)"
        >
          <ArrowLeft :size="16" />全部运行
        </button>
        <h1>{{ current?.name || '实验运行' }}</h1>
      </div>
      <div class="run-actions">
        <button v-if="current" :aria-expanded="showRerun" @click="showRerun = !showRerun"><RotateCcw :size="17" />准备重跑</button>
        <button @click="showCode = !showCode"><Code :size="17" />Python 接入</button>
      </div>
    </header>
    <p v-if="error" class="error" role="alert">
      {{ loaded ? '更新失败，当前显示上次读取的运行。' : '无法读取运行。' }}
      {{ error }} <button @click="load">重试</button>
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
    <PageLoading v-if="loading" label="正在读取运行…" />
    <p v-else-if="loaded && itemId && !current" class="error" role="alert">
      此运行不存在或当前账号无权访问。
    </p>
    <template v-else-if="current"
      ><div v-if="current.config.demo" class="notice">
        合成样例运行，用于验证上报和结果引用流程。
      </div>
      <p v-if="current.parent_run_id" class="run-origin">基于运行
        <RouterLink :to="`/projects/${projectId}/runs/${current.parent_run_id}`">{{ parent?.name || current.parent_run_id }}</RouterLink>
      </p>
      <p v-if="current.task_id" class="help">关联任务：<RouterLink :to="`/projects/${projectId}/tasks`">{{ current.task_id }}</RouterLink></p>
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
            <div v-if="current.cost_cny > 0">
              <dt>记录汇率</dt>
              <dd>{{ current.cny_usd_rate == null ? '待折算' : `1 CNY = ${current.cny_usd_rate} USD` }} <button v-if="canRecordRate && !editingRate" @click="editRate">记录汇率</button></dd>
            </div>
            <div>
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
          <p v-if="current.is_stale" class="notice">
            超过两分钟没有收到心跳，请检查执行端进程和网络。
          </p>
          <p v-if="current.error" class="error">{{ current.error }}</p>
        </section>
        <section class="run-config">
          <h2>运行配置</h2>
          <pre><code>{{JSON.stringify(current.config,null,2)}}</code></pre>
          <p class="help">运行 ID：{{ current.id }}</p>
        </section>
      </div>
      <RunResults :run-id="current.id" :running="current.status === 'running'" /><RunComparison :key="current.id" :runs="related" :current-id="current.id" :refresh-key="comparisonRefresh" /></template>
    <template v-else-if="loaded && !itemId"
      ><div v-if="!runs.length" class="empty">
        <Activity :size="34" />
        <h2>暂无实验运行</h2>
        <p>通过 Python SDK 上报实验进度与结果。</p>
        <button class="primary" @click="showCode = true">查看接入示例</button>
      </div>
      <div v-else class="table-scroll">
        <table>
          <thead>
            <tr>
              <th>运行</th>
              <th>状态</th>
              <th>进度</th>
              <th>费用</th>
              <th>最近更新</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="run in runs" :key="run.id">
              <td>
                <RouterLink
                  class="run-title"
                  :to="`/projects/${projectId}/runs/${run.id}`"
                  >{{ run.name }}</RouterLink
                ><small
                  >{{ run.stage || '—'
                  }}<span v-if="run.config.demo"> / 合成样例</span></small
                >
              </td>
              <td>
                <span
                  :class="['status', run.is_stale ? 'failed' : run.status]"
                  >{{
                    run.is_stale ? '等待心跳' : statusNames[run.status]
                  }}</span
                >
              </td>
              <td>
                <progress
                  :value="run.completed"
                  :max="Math.max(run.total ?? 0, run.completed, 1)"
                /><small>{{ run.completed }} / {{ run.total || '—' }}</small>
              </td>
              <td>{{ runCost(run) }}</td>
              <td>{{ date(run.heartbeat_at) }}</td>
            </tr>
          </tbody>
        </table>
      </div></template
    >
  </section>
</template>

<style scoped>
.run-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.rate-form { margin: 16px 0; }
.rate-form input { max-width: 180px; }
.run-origin { margin: 18px 0; }
.rerun-panel pre { overflow: auto; }
.rerun-panel > p { max-width: 72ch; }
</style>
