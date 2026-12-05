<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { FileText, Presentation, Library, ChartNoAxesCombined, ListTodo, Flag, ArrowUpRight, RefreshCw } from 'lucide-vue-next';
import { useProjectPins, type PinKind, type ProjectPin } from '../lib/projectPins';
import { materialPath } from '../lib/materials';
import { statusNames } from '../lib/api';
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
    item.archived_at ? '已归档' : '', item.kind === 'task' && item.status ? statusNames[item.status] || item.status : ''].filter(Boolean).join(' · ');
}
</script>
<template>
  <section class="overview-pins" aria-label="项目置顶">
    <header class="section-heading pin-heading">
      <h2>已置顶 <span v-if="pins.ready.value" class="pin-count">{{ pins.items.value.length }}</span></h2>
      <div class="pin-tools"><AppSelect v-if="pins.items.value.length" v-model="filter" :options="options" aria-label="置顶类型" /><button type="button" class="icon-button" aria-label="刷新项目置顶" :disabled="pins.loading.value" @click="pins.refresh"><RefreshCw :size="15" /></button></div>
    </header>
    <PinFeedback />
    <PageLoading v-if="!pins.ready.value && pins.loading.value" label="正在读取置顶内容…" />
    <template v-else-if="pins.ready.value">
      <ul v-if="visible.length" class="pin-list">
        <li v-for="item in visible" :key="`${item.kind}:${item.resource_id}`" class="overview-pin-row">
          <RouterLink :to="path(item)" class="overview-pin-link">
            <component :is="icon(item)" :size="18" aria-hidden="true" />
            <span class="pin-title">{{ item.title }}</span><span class="pin-meta">{{ metadata(item) }}</span><ArrowUpRight :size="15" aria-hidden="true" />
          </RouterLink>
          <PinControl v-if="pins.canEdit.value" :kind="item.kind" :resource-id="item.resource_id" :title="item.title || label(item)" />
        </li>
      </ul>
      <p v-else class="pin-empty">{{ pins.items.value.length ? '此类型暂无置顶内容。' : '在材料、文献、结果、任务或里程碑中点击图钉，即可在这里查看。' }}</p>
      <button v-if="filtered.length > 6" type="button" class="text-button pin-expand" :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? '收起' : `展开全部（${filtered.length}）` }}</button>
    </template>
  </section>
</template>
<style scoped>
.overview-pins { margin-bottom: var(--section-gap); padding-bottom: var(--space-5); border-bottom: 1px solid var(--border); }
.pin-heading { gap: var(--space-3); }
.pin-heading h2 { display: flex; align-items: baseline; gap: var(--space-2); }
.pin-count { color: var(--muted); font-size: 12px; font-weight: 400; font-variant-numeric: tabular-nums; }
.pin-tools { display: flex; align-items: center; gap: var(--space-2); }
.pin-tools :deep(.app-select-trigger) { min-height: 32px; width: 154px; font-size: 12px; }
.pin-list { list-style: none; margin: 0; padding: 0; }
.overview-pin-row { display: flex; align-items: center; border-bottom: 1px solid var(--border); gap: var(--space-2); }
.overview-pin-row:last-child { border-bottom: 0; }
.overview-pin-link { display: grid; grid-template-columns: 18px minmax(0, 1fr) auto 15px; align-items: center; gap: var(--space-3); min-width: 0; flex: 1; padding: var(--space-3) 0; color: var(--ink); text-decoration: none; }
.overview-pin-link > svg { color: var(--muted); }
.overview-pin-link:hover .pin-title { color: var(--accent); text-decoration: underline; text-underline-offset: 3px; }
.pin-title { overflow-wrap: anywhere; font-weight: 500; }
.pin-meta { color: var(--muted); font-size: 12px; }
.pin-empty { color: var(--muted); margin: var(--space-3) 0 0; line-height: 1.7; font-size: 13px; }
.pin-expand { margin-top: var(--space-3); font-size: 12px; }
@media (max-width: 700px) {
  .overview-pin-link { grid-template-columns: 18px minmax(0, 1fr) 15px; gap: var(--space-1) var(--space-2); }
  .pin-meta { grid-column: 2; grid-row: 2; }
  .overview-pin-link > svg:last-child { grid-column: 3; grid-row: 1 / 3; }
  .overview-pin-row > :deep(.pin-control) { align-self: center; }
}
</style>
