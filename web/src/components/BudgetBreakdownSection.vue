<script setup lang="ts">
import { computed } from 'vue';
import { money } from '../lib/api';
import type { BudgetBreakdownRow } from '../lib/types';

const props = withDefaults(
  defineProps<{
    projectId: string;
    components?: BudgetBreakdownRow[];
    resources?: BudgetBreakdownRow[];
    canEditPricing?: boolean;
    compact?: boolean;
  }>(),
  {
    components: () => [],
    resources: () => [],
    canEditPricing: false,
    compact: false,
  },
);

const hasData = computed(() => props.components.length > 0 || props.resources.length > 0);

function formatMetricValue(value: number): string {
  if (Math.abs(value) >= 1_000_000) return `${(value / 1_000_000).toFixed(Math.abs(value) >= 10_000_000 ? 1 : 2)}M`;
  if (Math.abs(value) >= 10_000) return `${(value / 1_000).toFixed(Math.abs(value) >= 100_000 ? 0 : 1)}K`;
  return Number.isInteger(value) ? value.toLocaleString() : Number(value.toFixed(4)).toString();
}

function barSegments(row: BudgetBreakdownRow) {
  if (row.budget_usd === null || row.budget_usd <= 0) {
    if (row.total_cost_usd <= 0) {
      return {
        reportedPct: 0,
        estimatedPct: 0,
        exceeded: false,
        percentText: row.budget_usd === 0 ? '0%' : '',
      };
    }
    const reportedPct = (row.reported_cost_usd / row.total_cost_usd) * 100;
    const estimatedPct = (row.estimated_cost_usd / row.total_cost_usd) * 100;
    return {
      reportedPct,
      estimatedPct,
      exceeded: row.budget_usd === 0 && row.total_cost_usd > 0,
      percentText: row.budget_usd === 0 ? '超出 $0 预算' : '未设子项预算',
    };
  }
  const ratio = row.total_cost_usd / row.budget_usd;
  let reportedPct: number;
  let estimatedPct: number;
  if (row.total_cost_usd > row.budget_usd) {
    reportedPct = (row.reported_cost_usd / row.total_cost_usd) * 100;
    estimatedPct = (row.estimated_cost_usd / row.total_cost_usd) * 100;
  } else {
    reportedPct = (row.reported_cost_usd / row.budget_usd) * 100;
    estimatedPct = (row.estimated_cost_usd / row.budget_usd) * 100;
  }
  const pct = Math.round(ratio * 100);
  return {
    reportedPct,
    estimatedPct,
    exceeded: row.total_cost_usd > row.budget_usd,
    percentText: ratio > 1 ? `已用 ${pct}%（超支）` : `${pct}%`,
  };
}

function usageMetrics(row: BudgetBreakdownRow): string[] {
  const metrics = row.metrics ?? {};
  const limits = row.limits ?? {};
  const keys = [...new Set([...Object.keys(metrics), ...Object.keys(limits)])].sort();
  return keys.map((key) => {
    const used = metrics[key];
    const limit = limits[key];
    const usedText = used != null ? formatMetricValue(used) : '0';
    const limitText = limit != null ? ` / ${formatMetricValue(limit)}` : '';
    return `${key}: ${usedText}${limitText}`;
  });
}

const componentEntries = computed(() =>
  props.components.map((row) => ({
    row,
    bar: barSegments(row),
    usage: usageMetrics(row),
  })),
);

const resourceEntries = computed(() =>
  props.resources.map((row) => ({
    row,
    bar: barSegments(row),
    usage: usageMetrics(row),
  })),
);
</script>

<template>
  <div v-if="hasData" :class="['breakdown-wrapper', { compact }]">
    <div class="breakdown-legend" aria-label="费用来源图例">
      <span><i class="swatch reported" />实报费用</span>
      <span><i class="swatch estimated" />按费率表估算</span>
      <span><i class="swatch unpriced" />无费率待补充</span>
      <RouterLink
        v-if="canEditPricing"
        class="legend-link"
        :to="`/projects/${projectId}/settings#pricing`"
        >配置项目费率表</RouterLink
      >
    </div>

    <section v-if="components.length" class="breakdown-group" aria-label="按组件聚合预算消耗">
      <h3 v-if="compact">按组件（component）</h3>
      <header v-else class="group-heading">
        <div>
          <h2>按组件预算消耗（component）</h2>
          <p class="help">按任务子项预算与运行分项用量中的 component 标签动态汇总。</p>
        </div>
      </header>
      <ul class="breakdown-list">
        <li v-for="{ row, bar, usage } in componentEntries" :key="row.key" class="breakdown-item">
          <div class="item-head">
            <div class="item-title">
              <strong>{{ row.key }}</strong>
              <span v-if="row.resources?.length && !compact" class="peer-list">{{
                row.resources.join(' · ')
              }}</span>
            </div>
            <div class="item-amounts">
              <template v-if="row.total_cost_usd === 0 && row.unpriced_items > 0">
                <span class="cost-badge unpriced">无费率待补充</span>
              </template>
              <template v-else>
                <span class="amount-primary" :class="{ exceeded: bar.exceeded }">
                  {{ money(row.total_cost_usd) }}
                </span>
              </template>
              <span v-if="row.budget_usd !== null" class="amount-budget">
                / {{ money(row.budget_usd) }}
              </span>
              <span
                v-if="row.reported_cost_usd > 0 && row.estimated_cost_usd === 0"
                class="cost-badge reported"
                >实报</span
              >
              <span
                v-else-if="row.estimated_cost_usd > 0 && row.reported_cost_usd === 0"
                class="cost-badge estimated"
                >估算</span
              >
              <span
                v-else-if="row.reported_cost_usd > 0 && row.estimated_cost_usd > 0"
                class="cost-badge mixed"
                >实报 {{ money(row.reported_cost_usd) }} + 估算 {{ money(row.estimated_cost_usd) }}</span
              >
              <span v-if="row.unpriced_items > 0 && row.total_cost_usd > 0" class="cost-badge unpriced">
                含 {{ row.unpriced_items }} 项待补费率
              </span>
            </div>
          </div>

          <div
            class="bar-track"
            role="meter"
            :aria-label="`${row.key} 预算消耗`"
            aria-valuemin="0"
            :aria-valuenow="row.total_cost_usd"
            :aria-valuemax="Math.max(row.budget_usd ?? 0, row.total_cost_usd, 1)"
          >
            <div
              v-if="bar.reportedPct > 0"
              class="bar-fill reported"
              :class="{ exceeded: bar.exceeded }"
              :style="{ width: `${bar.reportedPct}%` }"
            />
            <div
              v-if="bar.estimatedPct > 0"
              class="bar-fill estimated"
              :class="{ exceeded: bar.exceeded }"
              :style="{ width: `${bar.estimatedPct}%` }"
            />
          </div>

          <div class="item-meta">
            <span :class="{ exceeded: bar.exceeded }">
              {{
                row.total_cost_usd === 0 && row.unpriced_items > 0
                  ? `${row.unpriced_items} 项用量缺少费率`
                  : row.budget_usd !== null
                    ? bar.percentText
                    : '未设子项预算'
              }}
            </span>
            <span v-if="!compact && usage.length" class="usage-summary">
              {{ usage.join(' · ') }}
            </span>
            <RouterLink
              v-if="row.unpriced_items > 0 && canEditPricing"
              class="pricing-cta"
              :to="`/projects/${projectId}/settings#pricing`"
              >补充费率</RouterLink
            >
          </div>
        </li>
      </ul>
    </section>

    <section v-if="resources.length" class="breakdown-group" aria-label="按模型与资源聚合预算消耗">
      <h3 v-if="compact">按模型 / 资源（resource）</h3>
      <header v-else class="group-heading">
        <div>
          <h2>按模型 / 资源预算消耗（resource）</h2>
          <p class="help">按实际出现的模型或通用资源标识汇总消耗、预算上限与费率状态。</p>
        </div>
      </header>
      <ul class="breakdown-list">
        <li v-for="{ row, bar, usage } in resourceEntries" :key="row.key" class="breakdown-item">
          <div class="item-head">
            <div class="item-title">
              <strong>{{ row.key }}</strong>
              <span v-if="row.components?.length && !compact" class="peer-list">{{
                row.components.join(' · ')
              }}</span>
              <span v-if="!compact && row.has_pricing && row.unpriced_items === 0" class="rate-tag">已配费率</span>
              <span v-else-if="!compact && row.has_pricing && row.unpriced_items > 0" class="rate-tag partial">费率不完整</span>
            </div>
            <div class="item-amounts">
              <template v-if="row.total_cost_usd === 0 && row.unpriced_items > 0">
                <span class="cost-badge unpriced">无费率待补充</span>
              </template>
              <template v-else>
                <span class="amount-primary" :class="{ exceeded: bar.exceeded }">
                  {{ money(row.total_cost_usd) }}
                </span>
              </template>
              <span v-if="row.budget_usd !== null" class="amount-budget">
                / {{ money(row.budget_usd) }}
              </span>
              <span
                v-if="row.reported_cost_usd > 0 && row.estimated_cost_usd === 0"
                class="cost-badge reported"
                >实报</span
              >
              <span
                v-else-if="row.estimated_cost_usd > 0 && row.reported_cost_usd === 0"
                class="cost-badge estimated"
                >估算</span
              >
              <span
                v-else-if="row.reported_cost_usd > 0 && row.estimated_cost_usd > 0"
                class="cost-badge mixed"
                >实报 {{ money(row.reported_cost_usd) }} + 估算 {{ money(row.estimated_cost_usd) }}</span
              >
              <span v-if="row.unpriced_items > 0 && row.total_cost_usd > 0" class="cost-badge unpriced">
                含 {{ row.unpriced_items }} 项待补费率
              </span>
            </div>
          </div>

          <div
            class="bar-track"
            role="meter"
            :aria-label="`${row.key} 预算消耗`"
            aria-valuemin="0"
            :aria-valuenow="row.total_cost_usd"
            :aria-valuemax="Math.max(row.budget_usd ?? 0, row.total_cost_usd, 1)"
          >
            <div
              v-if="bar.reportedPct > 0"
              class="bar-fill reported"
              :class="{ exceeded: bar.exceeded }"
              :style="{ width: `${bar.reportedPct}%` }"
            />
            <div
              v-if="bar.estimatedPct > 0"
              class="bar-fill estimated"
              :class="{ exceeded: bar.exceeded }"
              :style="{ width: `${bar.estimatedPct}%` }"
            />
          </div>

          <div class="item-meta">
            <span :class="{ exceeded: bar.exceeded }">
              {{
                row.total_cost_usd === 0 && row.unpriced_items > 0
                  ? `${row.unpriced_items} 项用量缺少费率`
                  : row.budget_usd !== null
                    ? bar.percentText
                    : '未设子项预算'
              }}
            </span>
            <span v-if="!compact && usage.length" class="usage-summary">
              {{ usage.join(' · ') }}
            </span>
            <RouterLink
              v-if="row.unpriced_items > 0 && canEditPricing"
              class="pricing-cta"
              :to="`/projects/${projectId}/settings#pricing`"
              >补充费率</RouterLink
            >
          </div>
        </li>
      </ul>
    </section>
  </div>
</template>

<style scoped>
.breakdown-wrapper {
  display: grid;
  gap: var(--space-6);
}
.breakdown-wrapper.compact {
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--border);
  gap: var(--space-4);
}
.breakdown-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
  font-size: 12px;
  color: var(--muted);
}
.breakdown-legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.legend-link {
  margin-left: auto;
  font-size: 12px;
}
.swatch {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
}
.swatch.reported {
  background: var(--accent);
}
.swatch.estimated {
  background: #c77c1f;
}
.swatch.unpriced {
  background: #d9d0c1;
  border: 1px dashed #8a6d3b;
}
.group-heading {
  margin-bottom: 12px;
}
.group-heading h2 {
  margin: 0 0 4px;
  font-size: 16px;
}
.group-heading p {
  margin: 0;
}
.breakdown-group h3 {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--muted);
}
.breakdown-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 12px;
}
.compact .breakdown-list {
  gap: 10px;
}
.breakdown-item {
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
  display: grid;
  gap: 8px;
}
.compact .breakdown-item {
  padding: 9px 10px;
  gap: 6px;
}
.item-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px 12px;
}
.item-title {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px 8px;
  min-width: 0;
}
.item-title strong {
  font-weight: 600;
  overflow-wrap: anywhere;
}
.peer-list {
  font-size: 12px;
  color: var(--muted);
  overflow-wrap: anywhere;
}
.rate-tag {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 999px;
  background: #edf5f7;
  color: var(--accent);
}
.rate-tag.partial {
  background: #fdf2e9;
  color: #8a4b08;
}
.item-amounts {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-variant-numeric: tabular-nums;
  font-size: 13px;
}
.amount-primary {
  font-weight: 600;
  color: var(--ink);
}
.amount-budget {
  color: var(--muted);
}
.cost-badge {
  display: inline-flex;
  align-items: center;
  font-size: 11px;
  line-height: 1.4;
  padding: 1px 6px;
  border-radius: 4px;
  font-weight: 500;
}
.cost-badge.reported {
  background: #e6f2f5;
  color: #12566d;
}
.cost-badge.estimated {
  background: #fef3e2;
  color: #9a5b13;
}
.cost-badge.mixed {
  background: #f3f5f8;
  color: var(--ink);
}
.cost-badge.unpriced {
  background: #fdf2e9;
  color: #8a4b08;
  border: 1px solid #f0cfa9;
}
.bar-track {
  display: flex;
  width: 100%;
  height: 8px;
  border-radius: 999px;
  background: #edf0f3;
  overflow: hidden;
}
.compact .bar-track {
  height: 6px;
}
.bar-fill {
  height: 100%;
  transition: width 180ms ease;
}
.bar-fill.reported {
  background: var(--accent);
}
.bar-fill.estimated {
  background: #d08826;
}
.bar-fill.exceeded.reported {
  background: var(--danger);
}
.bar-fill.exceeded.estimated {
  background: #d9777f;
}
.item-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.usage-summary {
  color: var(--muted);
}
.pricing-cta {
  margin-left: auto;
  font-size: 12px;
}
.exceeded {
  color: var(--danger);
}
</style>
