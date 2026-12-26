<script setup lang="ts">
import { computed } from 'vue';
import { Activity, ChartNoAxesCombined, ChevronRight, Pencil, Plus, CornerDownRight } from 'lucide-vue-next';
import { date, money } from '../lib/api';
import type { Experiment } from '../lib/types';

const props = defineProps<{
  rows: Experiment[];
  children?: Map<string, Experiment[]>;
  canEdit?: boolean;
  editing?: boolean;
  editorRowId?: string;
  searching?: boolean;
}>();
defineEmits<{ create: [parent: Experiment]; edit: [row: Experiment] }>();
const expanded = defineModel<string[]>('expanded', { default: () => [] });
function toggle(id: string) {
  expanded.value = expanded.value.includes(id)
    ? expanded.value.filter(value => value !== id)
    : [...expanded.value, id];
}
const visible = computed(() => props.rows.flatMap(row => {
  const children = props.children?.get(row.id) ?? [];
  const open = expanded.value.includes(row.id);
  const listed = open ? children : [];
  return [
    { row, count: children.length, open, nested: false },
    ...listed.map(child => ({ row: child, count: 0, open: false, nested: true })),
  ];
}));
</script>

<template>
  <div class="experiment-grid">
    <div class="list-labels list-header" aria-hidden="true">
      <span>{{ children ? '实验名称' : '子实验名称' }}</span>
      <span>目标达成</span><span>执行情况</span><span>支出</span><span>操作</span>
    </div>
    <ul class="experiment-list" :class="{ 'child-list': !children }">
      <li v-for="{ row, count, open, nested } in visible" :key="row.id" :class="{ nested }">
        <div class="experiment-row">
          <div class="experiment-row-main">
            <button v-if="count" class="icon-button expand" :disabled="editing" :aria-expanded="open"
              :aria-label="`${open ? '收起' : '展开'}${row.title}的子实验`"
              :title="open ? '收起子实验' : '展开子实验'" @click="toggle(row.id)">
              <ChevronRight :size="16" />
            </button>
            <CornerDownRight v-else-if="nested" :size="15" class="branch" />
            <div :class="{ indent: children && !nested && !count }">
              <RouterLink class="experiment-name list-title" :to="`/projects/${row.project_id}/experiments/${row.id}`">{{ row.title }}</RouterLink>
              <span v-if="count && !searching" class="count list-meta">{{ count }} 个子实验</span>
              <p v-if="row.description" class="list-meta" :title="row.description">{{ row.description }}</p>
              <small v-if="row.due_at">截止 {{ date(row.due_at) }}</small>
            </div>
          </div>
          <div class="experiment-row-progress list-meta">
            <template v-if="row.summary.target_runs">
              <span>{{ row.summary.achieved_runs }} / {{ row.summary.target_runs }}</span>
              <progress :value="row.summary.achieved_runs" :max="row.summary.target_runs"
                :aria-label="`${row.title} 完成进度`" />
            </template>
            <span v-else>待设目标</span>
          </div>
          <div class="execution">
            <span v-if="row.summary.stale" class="status failed">{{ row.summary.stale }} 等待心跳</span>
            <span v-if="row.summary.running > row.summary.stale" class="status running">{{ row.summary.running - row.summary.stale }} 运行中</span>
            <span v-if="row.summary.failed" class="status failed">{{ row.summary.failed }} 失败</span>
            <span v-if="row.summary.cancelled" class="status">{{ row.summary.cancelled }} 取消</span>
            <span v-if="!row.summary.runs_total" class="muted">尚未运行</span>
            <span v-else-if="row.summary.completed === row.summary.runs_total" class="status completed">{{ row.summary.completed }} 已完成</span>
            <small v-else>共 {{ row.summary.runs_total }} 次运行</small>
          </div>
          <div class="cost">
            <span>{{ money(row.summary.cost_usd) }}</span>
            <span v-if="row.summary.cost_cny">CN¥{{ row.summary.cost_cny.toFixed(2) }}</span>
            <small v-if="row.summary.estimated_cost_usd">另估 {{ money(row.summary.estimated_cost_usd) }}</small>
            <small v-if="row.summary.unreported_runs">{{ row.summary.unreported_runs }} 次待上报</small>
          </div>
          <div class="row-links">
            <button v-if="canEdit" :disabled="editing" :id="`experiment-edit-${row.id}`" class="icon-button" title="编辑" :aria-label="`编辑${row.title}`" @click="$emit('edit', row)">
              <Pencil :size="16" />
            </button>
            <button v-if="canEdit && !row.parent_id" :disabled="editing" :id="`experiment-new-${row.id}`" class="icon-button add-child" title="新建子实验"
              :aria-label="`为${row.title}新建子实验`" @click="$emit('create', row)">
              <Plus :size="17" />
            </button>
            <RouterLink class="button icon-button" title="查看运行" :aria-label="`查看${row.title}的运行`"
              :to="{ path: `/projects/${row.project_id}/runs`, query: { experiment_id: row.id } }">
              <Activity :size="17" />
            </RouterLink>
            <RouterLink class="button icon-button" title="结果与对比" :aria-label="`查看${row.title}的结果`"
              :to="{ path: `/projects/${row.project_id}/results`, query: { experiment_id: row.id } }">
              <ChartNoAxesCombined :size="17" />
            </RouterLink>
          </div>
        </div>
        <div v-if="editorRowId === row.id" class="row-editor"><slot /></div>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.row-editor { padding-inline: var(--row-inset); background: var(--surface); border-top: 1px solid var(--border); }
.experiment-grid { --toggle-width: 32px; --row-inset: var(--space-3); border-block: 1px solid var(--border); }
.list-labels, .experiment-row {
  display: grid;
  grid-template-columns: minmax(0, 2.2fr) minmax(92px, 1fr) minmax(96px, .85fr) minmax(76px, .7fr) var(--actions-width, 136px);
  gap: clamp(14px, 2cqi, 30px);
  align-items: center;
}
.list-labels > span:last-child { text-align: center; }
ul { margin: 0; padding: 0; list-style: none; }
.experiment-row { font: var(--font-data); font-variant-numeric: tabular-nums; padding: var(--space-3) var(--row-inset); overflow-wrap: anywhere; }
li + li { border-top: 1px solid var(--divider); }
.experiment-row:hover { background: var(--canvas); }
.experiment-row-main { display: flex; align-items: flex-start; gap: var(--space-1); min-width: 0; }
.expand { flex: none; width: var(--toggle-width); color: var(--muted); margin-block: calc((22px - var(--toggle-width)) / 2); }
.expand[aria-expanded="true"] svg { transform: rotate(90deg); }
.indent { padding-left: calc(var(--toggle-width) + var(--space-1)); }
.nested { background: #f8fafb; }
.nested .experiment-row-main { padding-left: var(--toggle-width); }
.branch { flex: none; color: var(--muted); margin-top: 3px; }
.count { margin-left: 10px; white-space: nowrap; }
p { margin: 4px 0 0; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
small { display: block; color: var(--muted); }
.experiment-row-main small { margin-top: 4px; }
.experiment-row-progress, .cost { display: grid; gap: 5px; }
.execution { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.row-links { display: flex; justify-content: center; gap: 2px; }
.row-links .icon-button { color: var(--muted); }
.row-links .icon-button:hover { color: var(--accent); background: var(--accent-soft); }
@container lab (max-width: 710px) {
  .list-labels { display: none; }
  .experiment-grid { --row-inset: var(--space-2); }
  .experiment-row { grid-template-columns: minmax(0, 1fr) auto; gap: var(--space-2); }
  .row-links { grid-column: 2; grid-row: 1; align-self: start; margin-top: calc((24px - var(--toggle-width)) / 2); }
  .experiment-row-main { grid-column: 1; grid-row: 1; }
  .experiment-row-progress { grid-column: 1 / -1; grid-row: 2; grid-template-columns: auto minmax(0, 1fr); gap: 12px; align-items: center; }
  .cost { justify-items: end; }
  .nested .experiment-row-main { padding-left: 0; }
  .branch { width: var(--toggle-width); }
  .count { display: block; margin: 2px 0 0; }
}
@media (max-width: 850px) {
  .experiment-grid { --actions-width: 182px; --toggle-width: 44px; }
}
@container lab (max-width: 480px) {
  .row-links .add-child { display: none; }
  .experiment-row-main p { display: none; }
}
</style>
