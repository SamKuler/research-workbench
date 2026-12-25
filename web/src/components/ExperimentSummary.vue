<script setup lang="ts">
import { computed } from 'vue';
import { Info } from 'lucide-vue-next';
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent } from 'reka-ui';
import type { Experiment } from '../lib/types';
import { money, date } from '../lib/api';

const props = defineProps<{ experiment: Experiment }>();
const summary = computed(() => props.experiment.summary);
const costScope = computed(() => props.experiment.parent_id ? '含重跑费用' : '含重跑和回收站中子实验的历史费用');
const cny = new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' });
</script>

<template>
  <section class="experiment-summary" aria-label="实验概况">
    <dl>
      <div>
        <dt>目标达成</dt>
        <dd v-if="summary.target_runs">
          <strong class="metric-value">{{ summary.achieved_runs }} / {{ summary.target_runs }}</strong>
          <span>{{ summary.percent }}%</span>
          <progress :value="summary.achieved_runs" :max="summary.target_runs" aria-label="实验目标完成进度" />
        </dd>
        <dd v-else>待设目标</dd>
      </div>
      <div>
        <dt>运行次数</dt>
        <dd>
          <strong class="metric-value">{{ summary.runs_total }}</strong>
          <small>{{ summary.completed }} 成功 · {{ summary.running }} 运行中 · {{ summary.failed }} 失败<template v-if="summary.cancelled"> · {{ summary.cancelled }} 取消</template></small>
        </dd>
      </div>
      <div>
        <dt>美元支出
          <PopoverRoot>
            <PopoverTrigger class="cost-info" aria-label="支出统计范围" title="支出统计范围"><Info :size="14" /></PopoverTrigger>
            <PopoverPortal>
              <PopoverContent as-child side="top" aria-label="支出统计范围" :side-offset="4" :collision-padding="12">
                <div class="cost-scope">美元和人民币支出均{{ costScope }}。</div>
              </PopoverContent>
            </PopoverPortal>
          </PopoverRoot>
        </dt>
        <dd>
          <strong class="metric-value">{{ money(summary.cost_usd) }}</strong>
          <small v-if="experiment.budget_usd != null">预算 {{ money(experiment.budget_usd) }}</small>
        </dd>
      </div>
      <div v-if="experiment.budget_cny != null || summary.cost_cny">
        <dt>人民币支出</dt>
        <dd><strong class="metric-value">{{ cny.format(summary.cost_cny) }}</strong>
          <small v-if="experiment.budget_cny != null">预算 {{ cny.format(experiment.budget_cny) }}</small>
        </dd>
      </div>
    </dl>
    <div class="summary-notes">
      <span v-if="summary.stale" class="stale">{{ summary.stale }} 次等待心跳</span>
      <span v-if="experiment.due_at">截止 {{ date(experiment.due_at) }}</span>
      <span v-if="summary.estimated_cost_usd">另有估算 {{ money(summary.estimated_cost_usd) }}</span>
      <span v-if="summary.unreported_runs">{{ summary.unreported_runs }} 次费用待上报</span>
      <span v-if="summary.unconverted_runs">{{ summary.unconverted_runs }} 次费用待折算</span>
      <span v-else-if="summary.cost_cny">折合 {{ money(summary.total_cost_usd) }}</span>
    </div>
  </section>
</template>

<style scoped>
.experiment-summary { background: #f3f8fa; border: 1px solid #dae8ee; border-radius: 10px; padding: 18px 22px 14px; }
dl { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); margin: 0; gap: 16px; }
dl > div + div { border-left: 1px solid #d5e4eb; padding-left: 22px; }
dt { color: var(--muted); font: var(--font-data); }
small, .summary-notes, dd span { color: var(--muted); font: var(--font-meta); }
.cost-info { width: 32px; min-height: 32px; padding: 0; margin: -7px 0 -7px -5px; vertical-align: middle; border: 0; color: var(--muted); background: transparent; }
.cost-info:hover, .cost-info[aria-expanded="true"] { color: var(--accent); }
.cost-scope { max-width: min(260px, 90vw); padding: var(--space-3); background: var(--surface); border: 1px solid var(--border); border-radius: var(--popup-radius); box-shadow: var(--popup-shadow); font-size: 13px; z-index: 20; }
dd { margin: 4px 0 0; overflow-wrap: anywhere; }
dd span { margin-left: 10px; }
small { margin-top: 4px; display: block; }
progress { max-width: 85%; margin: 10px 0 6px; }
.summary-notes { display: flex; flex-wrap: wrap; gap: 6px 16px; padding-top: 12px; margin-top: 14px; border-top: 1px solid #dae8ee; }
.summary-notes:empty { display: none; }
.stale { color: var(--danger); }
@container lab (max-width: 680px) {
  .experiment-summary { padding: 14px; }
  dl { grid-auto-flow: row; grid-template-columns: repeat(2,minmax(0,1fr)); }
  dl > div + div { padding: 0; border: 0; }
}
</style>
