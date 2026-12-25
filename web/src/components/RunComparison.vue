<script setup lang="ts">
import { computed, onUnmounted, reactive, watch } from 'vue';
import { api, ApiError, metricNames, money, statusNames } from '../lib/api';
import type { Result, Run } from '../lib/types';
import AppSelect from './ui/AppSelect.vue';
import PageLoading from './PageLoading.vue';

const props = defineProps<{ runs: Run[]; currentId: string; refreshKey?: number }>();
const sides = reactive([
  { runId: '', revision: '', result: undefined as Result | undefined, loading: false, error: '', unavailable: false },
  { runId: '', revision: '', result: undefined as Result | undefined, loading: false, error: '', unavailable: false },
]);
const requests = [0, 0];
const options = computed(() => props.runs.map(run => ({
  value: run.id, label: `${run.name} · ${statusNames[run.status] || run.status}`,
})));
watch(() => props.currentId, () => {
  sides[0]!.runId = props.currentId;
  sides[1]!.runId = props.runs.find(run => run.id !== props.currentId)?.id || '';
}, { immediate: true });
watch(() => props.runs.map(run => run.id).join(','), () => {
  for (const [index, side] of sides.entries()) {
    if (!props.runs.some(run => run.id === side.runId)) {
      side.runId = index === 0 ? props.currentId : props.runs.find(run => run.id !== sides[0]!.runId)?.id || '';
    }
  }
});
async function load(index: number) {
  const side = sides[index]!;
  const seq = ++requests[index]!;
  const run = props.runs.find(run => run.id === side.runId);
  if (!run?.result_id) { side.result = undefined; side.loading = false; side.error = ''; side.unavailable = false; return; }
  side.loading = !side.result;
  try {
    const result = await api<Result>(`/results/${run.result_id}${side.revision ? `?revision=${side.revision}` : ''}`);
    if (seq === requests[index]) { side.result = result; side.error = ''; side.unavailable = false; }
  } catch (e: any) {
    if (seq === requests[index]) {
      side.unavailable = e instanceof ApiError && e.status === 404;
      side.error = side.unavailable ? '' : e.message;
      side.result = undefined;
    }
  } finally {
    if (seq === requests[index]) side.loading = false;
  }
}
for (let index = 0; index < sides.length; index++) {
  watch(() => sides[index]!.runId, () => { sides[index]!.revision = ''; });
  watch([() => sides[index]!.runId, () => sides[index]!.revision,
    () => props.runs.find(run => run.id === sides[index]!.runId)?.result_id], () => {
    sides[index]!.result = undefined;
    sides[index]!.error = '';
    sides[index]!.unavailable = false;
    void load(index);
  }, { immediate: true });
}
watch(() => props.refreshKey, () => sides.forEach((side, index) => { if (!side.revision) void load(index); }));
const timer = setInterval(() => {
  if (!document.hidden) sides.forEach((side, index) => {
    const run = props.runs.find(run => run.id === side.runId);
    const status = String(side.result?.source_config.run_status || run?.status || '');
    if (!side.revision && !side.loading && !side.error && run && status === 'running') void load(index);
  });
}, 5000);
onUnmounted(() => { requests[0]!++; requests[1]!++; clearInterval(timer); });
const metricKeys = computed(() => [...new Set(sides.flatMap(side => Object.keys(side.result?.metrics || {})).filter(key => !['cost_usd', 'cost_cny', 'total_cost_usd'].includes(key))), 'cost_usd', 'cost_cny', 'total_cost_usd']);
const comparisonLabels: Record<string, string> = { ...metricNames, cost_usd: '美元原币', cost_cny: '人民币原币', total_cost_usd: '折合 USD' };
const countLabels: Record<string, string> = { records: '样本记录', labeled: '标签与预测齐全', total: '计划样本', scored_samples: '原生分数样本', weighted_samples: '加权样本' };
function metric(result: Result, key: string): number | null | undefined {
  const value = key === 'cost_cny' ? Number(result.source_config.cost_cny || 0)
    : key === 'total_cost_usd' && !Object.hasOwn(result.metrics, key) ? result.metrics.cost_usd
      : result.metrics[key];
  return ['cost_usd', 'cost_cny', 'total_cost_usd'].includes(key) && !result.source_config.cost_reported && !result.metrics.cost_usd && !result.source_config.cost_cny ? null : value;
}
const format = (key: string, value: number | null | undefined) => {
  if (value == null) return '—';
  if (key === 'cost_cny') return new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY', maximumFractionDigits: 4 }).format(value);
  return ['cost_usd', 'total_cost_usd'].includes(key) ? money(value) : Number(value.toPrecision(6)).toString();
};
function displayMetric(result: Result, key: string) {
  const value = metric(result, key);
  if (value == null && key === 'total_cost_usd' && Number(result.source_config.cost_cny) > 0 && result.source_config.cny_usd_rate == null) return '待折算';
  if (value == null && ['cost_usd', 'cost_cny', 'total_cost_usd'].includes(key)) return '未上报';
  return format(key, value);
}
function setRevision(index: number, event: Event) {
  const input = event.target as HTMLInputElement;
  if (input.reportValidity()) sides[index]!.revision = input.value;
  else input.value = sides[index]!.revision;
}
function delta(key: string, a: number | null | undefined, b: number | null | undefined) {
  if (a == null || b == null) return '—';
  const difference = b - a;
  return `${difference > 0 ? '+' : ''}${format(key, difference)}`;
}
function canonical(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonical);
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b)).map(([key, item]) => [key, canonical(item)]));
  return value;
}
const configs = computed(() => sides.map(side => props.runs.find(run => run.id === side.runId)?.config || {}));
const configDifferences = computed(() => [...new Set(configs.value.flatMap(Object.keys))].sort().filter(key => JSON.stringify(canonical(configs.value[0]?.[key])) !== JSON.stringify(canonical(configs.value[1]?.[key]))));
const configText = (index: number, key: string) => Object.hasOwn(configs.value[index]!, key) ? JSON.stringify(configs.value[index]![key], null, 2) : '未设置';
</script>

<template>
  <section class="run-comparison">
    <h2>运行对比</h2>
    <p v-if="runs.length < 2" class="help">同一任务或重跑链中至少需要两次运行。</p>
    <div v-else>
      <div class="comparison-selectors">
        <div v-for="(side, index) in sides" :key="index" class="comparison-side">
          <label :for="`comparison-run-${index}`">{{ index === 0 ? '基准运行' : '对照运行' }}</label>
          <AppSelect :id="`comparison-run-${index}`" v-model="side.runId" :options="options" />
          <div class="revision-controls">
            <span>{{ side.revision ? `固定 v${side.revision}` : '跟随最新结果' }}</span>
            <button v-if="!side.revision" :disabled="!side.result" @click="side.revision = String(side.result!.revision)">固定当前版本</button>
            <template v-else>
              <label class="revision-input">版本<input :value="side.revision" type="number" min="1" step="1" required @change="setRevision(index, $event)" :aria-label="`${index === 0 ? '基准' : '对照'}结果版本`" /></label>
              <button @click="side.revision = ''">跟随最新</button>
            </template>
          </div>
          <PageLoading v-if="side.loading" label="正在读取结果…" compact />
          <p v-else-if="side.unavailable" class="help" role="status">{{ side.revision ? `汇总 v${side.revision} 当前不可用。可切换到最新结果。` : '此运行当前没有可用汇总。' }}</p>
          <p v-else-if="side.error" class="error" role="alert">{{ side.error }} <button @click="load(index)">重试</button></p>
          <p v-else-if="side.result" class="help result-version">
            <RouterLink :to="{ path: `/projects/${side.result.project_id}/results/${side.result.id}`, query: { revision: side.result.revision } }"
              :title="`查看结果 · ${side.result.id}`">{{ statusNames[side.result.status] || side.result.status }} v{{ side.result.revision }}</RouterLink>
            <template v-if="side.result.source_config.run_status"> · {{ statusNames[String(side.result.source_config.run_status)] || side.result.source_config.run_status }}</template>
            <small v-if="Number(side.result.source_config.cost_cny) > 0">{{ side.result.source_config.cny_usd_rate == null ? '人民币费用待折算' : `记录汇率：1 CNY = ${side.result.source_config.cny_usd_rate} USD` }}</small>
          </p>
          <p v-else class="help">暂无汇总。</p>
        </div>
      </div>
      <template v-if="sides[0]!.result && sides[1]!.result">
        <div class="table-scroll">
          <table class="comparison-table">
            <thead><tr><th scope="col">指标 / 样本</th><th scope="col">基准</th><th scope="col">对照</th><th scope="col">差值（对照 − 基准）</th></tr></thead>
            <tbody>
              <tr v-for="key in metricKeys" :key="key"><th scope="row">{{ comparisonLabels[key] || key }}</th><td>{{ displayMetric(sides[0]!.result, key) }}</td><td>{{ displayMetric(sides[1]!.result, key) }}</td><td>{{ delta(key, metric(sides[0]!.result, key), metric(sides[1]!.result, key)) }}</td></tr>
              <tr v-for="(label, key) in countLabels" :key="key"><th scope="row">{{ label }}</th><td>{{ format(key, sides[0]!.result.counts[key]) }}</td><td>{{ format(key, sides[1]!.result.counts[key]) }}</td><td>{{ delta(key, sides[0]!.result.counts[key], sides[1]!.result.counts[key]) }}</td></tr>
            </tbody>
          </table>
        </div>
        <h3>配置差异</h3>
        <p v-if="!configDifferences.length" class="help">两次运行的配置相同。</p>
        <div v-else class="table-scroll">
          <table class="config-comparison"><thead><tr><th>配置项</th><th>基准</th><th>对照</th></tr></thead><tbody><tr v-for="key in configDifferences" :key="key"><th scope="row">{{ key }}</th><td><pre>{{ configText(0, key) }}</pre></td><td><pre>{{ configText(1, key) }}</pre></td></tr></tbody></table>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.run-comparison { margin-top: 28px; padding-top: 24px; border-top: 1px solid var(--border); }
.comparison-selectors { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px; margin: 20px 0; }
.comparison-side { min-width: 0; }
.comparison-side > label { display: block; margin-bottom: 8px; font-weight: 600; }
.revision-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 10px; font-size: 12px; }
.revision-input { display: flex; gap: 6px; align-items: center; }
.revision-input input { width: 76px; }
.result-version small { display: block; overflow-wrap: anywhere; margin-top: 4px; }
.comparison-table { font-variant-numeric: tabular-nums; }
.comparison-table td { text-align: right; }
.comparison-table th { text-align: left; }
.run-comparison h3 { margin: 24px 0 12px; }
.config-comparison { table-layout: fixed; width: 100%; }
.config-comparison th, .config-comparison td { overflow-wrap: anywhere; }
.config-comparison pre { white-space: pre-wrap; margin: 0; }
@media (max-width: 620px) { .comparison-selectors { grid-template-columns: 1fr; gap: 18px; } }
</style>
