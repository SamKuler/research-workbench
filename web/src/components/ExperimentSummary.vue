<script setup lang="ts">
import type { Experiment } from '../lib/types';
import { money, date } from '../lib/api';
defineProps<{ experiment: Experiment }>();
const cny = (value: number) => new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY', maximumFractionDigits: 2 }).format(value);
</script>
<template>
  <div class="experiment-summary">
    <dl><div><dt>目标达成</dt><dd>{{ experiment.summary.achieved_runs }} / {{ experiment.summary.target_runs || '—' }}<span v-if="experiment.summary.percent != null">{{ experiment.summary.percent }}%</span></dd></div><div><dt>执行情况</dt><dd>{{ experiment.summary.runs_total }} 次<span>{{ experiment.summary.completed }} 成功 · {{ experiment.summary.running }} 运行中 · {{ experiment.summary.failed }} 失败</span></dd></div><div><dt>USD 支出 / 预算</dt><dd>{{ money(experiment.summary.cost_usd) }}<span>/ {{ money(experiment.budget_usd) }}</span></dd></div><div><dt>CNY 支出 / 预算</dt><dd>{{ cny(experiment.summary.cost_cny) }}<span>/ {{ experiment.budget_cny == null ? '未设定' : cny(experiment.budget_cny) }}</span></dd></div></dl>
    <div class="summary-notes"><span v-if="experiment.due_at">截止 {{ date(experiment.due_at) }}</span><span>费用含重跑{{ experiment.parent_id ? '' : '及回收站子实验的历史运行' }}</span><span v-if="experiment.summary.estimated_cost_usd">另有估算 {{ money(experiment.summary.estimated_cost_usd) }}</span><span v-if="experiment.summary.unreported_runs">{{ experiment.summary.unreported_runs }} 次费用待上报</span><span v-if="experiment.summary.unconverted_runs">{{ experiment.summary.unconverted_runs }} 次费用待折算</span><span v-else-if="experiment.summary.cost_cny">折合 {{ money(experiment.summary.total_cost_usd) }}</span><span v-if="experiment.summary.stale" class="error">{{ experiment.summary.stale }} 次心跳中断</span></div>
  </div>
</template>
<style scoped>
.experiment-summary { padding-block: var(--space-5); border-block: 1px solid var(--border); }dl { margin: 0; display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: var(--space-4); }dt { color: var(--muted); font-size: 12px; margin-bottom: var(--space-2); }dd { margin: 0; font-weight: 500; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }dd span { display: block; color: var(--muted); font-size: 12px; font-weight: 400; margin-top: var(--space-1); }.summary-notes { display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-4); color: var(--muted); font-size: 12px; margin-top: var(--space-4); }.summary-notes .error { margin: 0; }@media(max-width: 800px) { dl { grid-template-columns: repeat(2,minmax(0,1fr)); } }
</style>
