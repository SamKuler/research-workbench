<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { FileText, Presentation, Library, ChartNoAxesCombined, ListTodo, Flag, RefreshCw } from 'lucide-vue-next';
import { useProjectPins, type PinKind, type ProjectPin } from '../lib/projectPins';
import { materialPath } from '../lib/materials';
import { taskStatusNames } from '../lib/api';
import type { Task } from '../lib/types';
import PinControl from './PinControl.vue';
import PinFeedback from './PinFeedback.vue';
import PageLoading from './PageLoading.vue';
import AppSelect from './ui/AppSelect.vue';
const props = defineProps<{ projectId: string }>();
const pins = useProjectPins(() => props.projectId, { includeDetails: true });
const filter = ref('all'), expanded = ref(false);
const labels: Record<PinKind, string> = { document: '材料', reference: '文献', result: '结果', task: '任务', milestone: '里程碑' };
const options = computed(() => [{ value: 'all', label: `全部类型（${pins.items.value.length}）` }, ...Object.entries(labels).map(([value, label]) => ({ value, label: `${label}（${pins.items.value.filter(item => item.kind === value).length}）` }))]);
const filtered = computed(() => pins.items.value.filter(item => filter.value === 'all' || item.kind === filter.value)
  .sort((a, b) => (b.pinned_at || '').localeCompare(a.pinned_at || '') || a.kind.localeCompare(b.kind) || a.resource_id.localeCompare(b.resource_id)));
const visible = computed(() => expanded.value ? filtered.value : filtered.value.slice(0, 6));
watch([() => props.projectId, filter], () => { expanded.value = false; });
watch(() => props.projectId, () => { filter.value = 'all'; });
const timer = setInterval(() => { if (!document.hidden) void pins.refresh(); }, 10000);
onBeforeUnmount(() => clearInterval(timer));
function path(item: ProjectPin) {
  if (item.kind === 'document') return materialPath(props.projectId, item.resource_id, item.resource_kind === 'deck' ? 'deck' : 'doc');
  const routes = { reference: 'references', result: 'results', task: 'tasks', milestone: 'roadmap' };
  return `/projects/${props.projectId}/${routes[item.kind]}/${item.resource_id}`;
}
function label(item: ProjectPin) {
  if (item.kind === 'document') return item.resource_kind === 'deck' ? '演示稿' : '文档';
  return labels[item.kind];
}
function icon(item: ProjectPin) {
  if (item.kind === 'document') return item.resource_kind === 'deck' ? Presentation : FileText;
  return { reference: Library, result: ChartNoAxesCombined, task: ListTodo, milestone: Flag }[item.kind];
}
function metadata(item: ProjectPin) {
  return [label(item), ['document', 'result'].includes(item.kind) && item.version ? `v${item.version}` : '',
    item.archived_at ? '已归档' : '', item.kind === 'task' && item.status ? taskStatusNames[item.status as Task['status']] || item.status : ''].filter(Boolean).join(' · ');
}
</script>
<template>
  <section class="overview-pins" aria-label="项目置顶">
    <header class="section-heading pin-heading">
      <h2>已置顶 <span v-if="pins.items.value.length" class="pin-count">{{ pins.items.value.length }}</span></h2>
      <div class="pin-tools">
        <AppSelect v-if="pins.items.value.length" v-model="filter" :options="options" aria-label="置顶类型" />
        <button type="button" class="icon-button" aria-label="刷新项目置顶" title="刷新项目置顶"
          :disabled="pins.loading.value" @click="pins.refresh">
          <RefreshCw :size="15" />
        </button>
      </div>
    </header>
    <PinFeedback />
    <PageLoading v-if="!pins.ready.value && pins.loading.value" compact label="正在读取置顶内容…" />
    <template v-else-if="pins.ready.value">
      <ul v-if="visible.length" class="pin-list">
        <li v-for="item in visible" :key="`${item.kind}:${item.resource_id}`" class="overview-pin-row">
          <RouterLink :to="path(item)" class="overview-pin-link">
            <component :is="icon(item)" :size="18" aria-hidden="true" />
            <span class="pin-title list-title">{{ item.title }}</span><span class="pin-meta list-meta">{{ metadata(item) }}</span>
          </RouterLink>
          <PinControl v-if="pins.canEdit.value" :kind="item.kind" :resource-id="item.resource_id" :title="item.title || label(item)" />
        </li>
      </ul>
      <p v-else class="pin-empty">{{ pins.items.value.length ? '此类型暂无置顶内容。' : pins.canEdit.value ? '点击图钉置顶常用内容。' : '暂无置顶内容。' }}</p>
      <button v-if="filtered.length > 6" type="button" class="text-button pin-expand" :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? '收起' : `展开全部（${filtered.length}）` }}</button>
    </template>
  </section>
</template>
<style scoped>
.pin-heading {
  gap: 8px;
  min-height: 36px;
  padding-bottom: 8px;
  margin: 0;
  border-bottom: 1px solid var(--border);
}
.pin-heading h2 { display: flex; align-items: baseline; gap: 8px; flex: none; }
.pin-count { color: var(--muted); font-size: 13px; font-weight: 400; }
.pin-tools { display: flex; align-items: center; gap: var(--toolbar-gap); min-width: 0; }
.pin-tools :deep(.app-select-trigger) {
  width: 126px;
  padding: 4px 8px;
  font-size: 13px;
  color: var(--muted);
  border-color: transparent;
  gap: 4px;
}
.pin-tools :deep(.app-select-trigger:hover) { background: var(--control-hover); }
.pin-tools button { color: var(--muted); width: var(--control-height); min-height: var(--control-height); }
.pin-list { list-style: none; margin: 0; padding: 0; }
.overview-pin-row { display: flex; align-items: center; gap: 8px; }
.overview-pin-row + .overview-pin-row { border-top: 1px solid var(--divider); }
.overview-pin-link {
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr);
  gap: 3px 10px;
  min-width: 0;
  flex: 1;
  padding: 11px 0;
  color: var(--ink);
  text-decoration: none;
}
.overview-pin-link > svg { color: var(--muted); margin-top: 2px; }
.pin-meta { grid-column: 2; }
.pin-empty { color: var(--muted); margin: 12px 0; line-height: 1.7; font-size: 13px; }
.pin-expand { margin-top: 8px; font-size: 13px; }
</style>
