<script setup lang="ts">
import { useListState } from '../lib/useListState';
import { useProjectPins } from '../lib/projectPins';
import PinControl from '../components/PinControl.vue';
import PinFeedback from '../components/PinFeedback.vue';
import { ref, watch, onBeforeUnmount, inject, computed } from 'vue';
import { onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router';
import { Archive, ChevronDown, ChevronRight, ArrowUpRight, ChartNoAxesCombined, Plus, Search, Download, X, GitCompareArrows, RefreshCw, ArrowLeft, Ellipsis, Pencil, ChartColumn, RotateCw } from 'lucide-vue-next';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose, DropdownMenuRoot, DropdownMenuTrigger, DropdownMenuPortal, DropdownMenuContent, DropdownMenuItem } from 'reka-ui';
import { api, date, statusNames } from '../lib/api';
import { projectRoleKey, canRun } from '../lib/access';
import type { Result, Artifact, Run } from '../lib/types';
import ResultCard from '../components/ResultCard.vue';
import ResultComparison from '../components/ResultComparison.vue';
import ResultComposer from '../components/ResultComposer.vue';
import ResultAggregate from '../components/ResultAggregate.vue';
import AppSelect from '../components/ui/AppSelect.vue';
import PageLoading from '../components/PageLoading.vue';
const props = defineProps<{ projectId: string; itemId?: string }>();
const route = useRoute(), router = useRouter(), detailError = ref('');
type ListedResult = Result & {
  parent_id: string | null; parent_title: string | null;
  experiment_id: string | null; experiment_title: string | null;
  run_name: string; is_archive: boolean;
};
const results = ref<ListedResult[]>([]), artifacts = ref<Artifact[]>([]), runs = ref<Run[]>([]), error = ref(''), contextError = ref(''), loading = ref(true), contextLoading = ref(false), loaded = ref(false);
const search = ref(''), appliedSearch = ref(''), kind = ref(''), runId = ref(''), page = ref(0), hasNext = ref(false), selected = ref<string[]>([]), comparing = ref(false), notice = ref('');
const composer = ref<{ resultId?: string }>(), aggregate = ref<{ resultId: string; revision: number; outputResultId?: string }>(), detail = ref<{ resultId: string; revision?: number }>(), detailResult = ref<Result>();
const pins = useProjectPins(() => props.projectId, { onChange: () => { if (page.value) updateListQuery({ page: undefined }); else void loadResults(); } });
const pageSize = 20, detailReload = ref(0), listReady = ref(false);
const listState = useListState('results', () => props.projectId, () => listReady.value && !props.itemId);
let initializedListProject = '';
const experimentId = computed(() => typeof route.query.experiment_id === 'string' ? route.query.experiment_id : '');
const showEmpty = computed(() => route.query.show_empty === '1');
const filterKeys = ['show_empty', 'search', 'kind', 'run', 'page', 'experiment_id'] as const;
onBeforeRouteUpdate((to, from) => {
  if (!from.params.itemId && to.params.itemId) listState.captureScroll();
});
const role = inject(projectRoleKey), canManage = computed(() => canRun(role?.value));
const kinds = [{ value: '', label: '全部类型' }, { value: 'classification', label: '评估汇总' }, { value: 'metrics', label: '指标' }, { value: 'table', label: '数据表' }, { value: 'chart', label: '图表' }, { value: 'text', label: '文本' }, { value: 'image', label: '图片' }, { value: 'file', label: '文件' }];
const runOptions = computed(() => [{ value: '', label: '全部运行' }, ...runs.value.map(run => ({ value: run.id, label: run.name }))]);
const runNames = computed(() => new Map(runs.value.map(run => [run.id, run.name])));
type Condition = { id: string; title: string; results: ListedResult[] };
type ResultGroup = { id: string; title: string; experiment: boolean; conditions: Condition[]; count: number };
const groups = computed(() => {
  const list: ResultGroup[] = [];
  for (const row of results.value) {
    const id = row.parent_id ?? (row.is_archive ? 'archive' : 'unassigned');
    let group = list.at(-1);
    if (!group || group.id !== id) {
      group = { id, title: row.parent_title ?? (row.is_archive ? '历史预实验' : '未归属实验'),
        experiment: !!row.parent_id, conditions: [], count: 0 };
      list.push(group);
    }
    const conditionId = row.experiment_id ?? row.run_id;
    let condition = group.conditions.at(-1);
    if (!condition || condition.id !== conditionId) {
      condition = { id: conditionId, title: row.experiment_title ?? row.run_name ?? runNames.value.get(row.run_id) ?? '来源运行', results: [] };
      group.conditions.push(condition);
    }
    condition.results.push(row);
    group.count++;
  }
  return list;
});
const collapsed = ref(new Set<string>());
watch([() => props.projectId, experimentId, appliedSearch, runId, kind, showEmpty], () => {
  const targeted = appliedSearch.value.trim() || runId.value || showEmpty.value;
  collapsed.value = new Set(targeted ? [] : ['archive']);
}, { immediate: true });
function toggleGroup(id: string) {
  if (collapsed.value.has(id)) collapsed.value.delete(id);
  else collapsed.value.add(id);
}
const kindName = (value: string) => kinds.find(item => item.value === value)?.label ?? value;
const isEditable = (result: Result) => result.kind !== 'classification' && result.key !== 'summary' && !result.key?.startsWith('metric:');
const lineage = computed(() => {
  const value = detailResult.value?.source_config.lineage as { result_id?: string; revision?: number } | undefined;
  return value?.result_id && value.revision ? value : undefined;
});
let listGeneration = 0, contextGeneration = 0, searchTimer: ReturnType<typeof setTimeout> | undefined, listController: AbortController | undefined;
async function loadResults(quiet = false) {
  if (quiet && loading.value) return;
  const request = ++listGeneration;
  listController?.abort(); listController = new AbortController();
  loading.value = true; error.value = '';
  const params = new URLSearchParams({ project_id: props.projectId, pinned_first: 'true', group_by_experiment: 'true', hide_empty_summaries: String(!showEmpty.value), limit: String(pageSize + 1), offset: String(page.value * pageSize) });
  if (kind.value) params.set('kind', kind.value);
  if (runId.value) params.set('run_id', runId.value);
  if (experimentId.value) params.set('experiment_id', experimentId.value);
  if (appliedSearch.value.trim()) params.set('search', appliedSearch.value.trim());
  try {
    const [data] = await Promise.all([api<ListedResult[]>(`/results?${params}`, { signal: listController.signal }), pins.refresh()]);
    if (request !== listGeneration) return;
    if (!data.length && page.value > 0 && !props.itemId) {
      updateListQuery({ page: undefined });
      return;
    }
    results.value = data.slice(0, pageSize); hasNext.value = data.length > pageSize; loaded.value = true; listReady.value = true;
  } catch (reason) { if (request === listGeneration && !(reason instanceof DOMException && reason.name === 'AbortError')) error.value = reason instanceof Error ? reason.message : '读取结果失败'; }
  finally { if (request === listGeneration) loading.value = false; }
}
async function loadContext() {
  const request = ++contextGeneration;
  contextLoading.value = true; contextError.value = '';
  try {
    const [nextRuns, nextArtifacts] = await Promise.all([api<Run[]>(`/runs?project_id=${encodeURIComponent(props.projectId)}${experimentId.value ? '&experiment_id=' + encodeURIComponent(experimentId.value) : ''}`), api<Artifact[]>(`/artifacts?project_id=${encodeURIComponent(props.projectId)}`)]);
    if (request !== contextGeneration) return;
    runs.value = nextRuns; artifacts.value = nextArtifacts;
  } catch (reason) { if (request === contextGeneration) contextError.value = reason instanceof Error ? reason.message : '读取运行和附件失败'; }
  finally { if (request === contextGeneration) contextLoading.value = false; }
}
function updateListQuery(values: Record<string, string | undefined>) {
  listState.resetScroll();
  void router.replace({ query: { ...route.query, ...values } });
}
function filter(value: string, field: 'kind' | 'run') { updateListQuery({ [field]: value || undefined, page: undefined }); }
function toggleSelection(id: string, checked: boolean) { if (checked && selected.value.length < 6) selected.value = [...selected.value, id]; else if (!checked) selected.value = selected.value.filter(value => value !== id); }
function detailLocation(resultId: string, revision?: number) {
  return { path: `/projects/${props.projectId}/results/${resultId}`, query: { ...route.query, revision: revision ? String(revision) : undefined } };
}
function openDetail(resultId: string, revision?: number) { void router.push(detailLocation(resultId, revision)); }
function closeDetail() {
  const location = { path: `/projects/${props.projectId}/results`, query: { ...route.query, revision: undefined } };
  if (window.history.state?.back === router.resolve(location).fullPath) router.back();
  else void router.push(location);
}
function clearFilters() { listState.setFilters({ search: '', kind: '', run: '', page: '1' }); updateListQuery({ show_empty: undefined, search: undefined, kind: undefined, run: undefined, page: undefined }); }
function openRouteDetail() {
  detailError.value = ''; detailResult.value = undefined;
  if (!props.itemId) { detail.value = undefined; return; }
  const value = route.query.revision;
  const revision = typeof value === 'string' && /^[1-9]\d*$/.test(value) ? Number(value) : undefined;
  detail.value = { resultId: props.itemId };
  if (value !== undefined && (!revision || !Number.isSafeInteger(revision))) {
    detailError.value = '结果链接中的版本号须为正整数，请检查链接。';
    return;
  }
  detail.value.revision = revision;
}
function saved(result: Result) {
  notice.value = `已保存“${result.title}” v${result.revision}`;
  composer.value = undefined; aggregate.value = undefined; detailReload.value++;
  void loadResults(); void loadContext(); openDetail(result.id);
}
function editResult(result: Result) { composer.value = { resultId: result.id }; }
function recalculate(result: Result) { aggregate.value = { resultId: result.id, revision: result.revision, outputResultId: result.id }; }
function aggregateResult(result: Result) { aggregate.value = { resultId: result.id, revision: result.revision }; }
watch(search, value => {
  clearTimeout(searchTimer);
  if (value === appliedSearch.value) return;
  searchTimer = setTimeout(() => updateListQuery({ search: value || undefined, page: undefined }), 300);
});
watch(() => [props.projectId, experimentId.value], () => {
  clearTimeout(searchTimer); search.value = ''; appliedSearch.value = ''; kind.value = ''; runId.value = ''; page.value = 0; results.value = []; runs.value = []; artifacts.value = []; loaded.value = false; listReady.value = false; selected.value = []; composer.value = undefined; aggregate.value = undefined; detail.value = undefined; detailResult.value = undefined; detailError.value = ''; comparing.value = false; notice.value = '';
  void loadContext();
}, { immediate: true });
watch(() => [props.projectId, props.itemId, route.query.search, route.query.kind, route.query.run, route.query.page, experimentId.value], () => {
  clearTimeout(searchTimer);
  if (!props.itemId && initializedListProject !== props.projectId) {
    initializedListProject = props.projectId;
    if (!filterKeys.some(key => Object.hasOwn(route.query, key))) {
      const saved = listState.filters.value, query: Record<string, string> = {};
      if (saved.search) query.search = saved.search;
      if (saved.kind && kinds.some(item => item.value === saved.kind)) query.kind = saved.kind;
      if (saved.run) query.run = saved.run;
      const savedPage = Number(saved.page);
      if (Number.isSafeInteger(savedPage) && savedPage > 1) query.page = String(savedPage);
      if (Object.keys(query).length) { void router.replace({ query: { ...route.query, ...query } }); return; }
    }
  }
  search.value = appliedSearch.value = typeof route.query.search === 'string' ? route.query.search : '';
  kind.value = typeof route.query.kind === 'string' && kinds.some(item => item.value === route.query.kind) ? route.query.kind : '';
  runId.value = typeof route.query.run === 'string' ? route.query.run : '';
  const routePage = typeof route.query.page === 'string' && /^[1-9]\d*$/.test(route.query.page) ? Number(route.query.page) : 1;
  page.value = Number.isSafeInteger(routePage) ? routePage - 1 : 0;
  if (!props.itemId) {
    const filters = { search: appliedSearch.value, kind: kind.value, run: runId.value, page: String(page.value + 1) };
    if (Object.entries(filters).some(([key, value]) => key in listState.filters.value && listState.filters.value[key] !== value)) {
      listReady.value = false;
      listState.resetScroll();
    }
    listState.setFilters(filters);
  }
}, { immediate: true });
watch(() => [props.projectId, props.itemId, route.query.revision], openRouteDetail, { immediate: true });
watch(() => [props.projectId, appliedSearch.value, kind.value, runId.value, page.value, experimentId.value, showEmpty.value], () => loadResults(), { immediate: true });
const timer = setInterval(() => { if (!document.hidden) void loadResults(true); }, 8000);
onBeforeUnmount(() => { clearInterval(timer); listGeneration++; contextGeneration++; listController?.abort(); clearTimeout(searchTimer); });
</script>
<template>
  <section class="page results-page">
    <PinFeedback />
    <p v-if="notice" role="status" class="save-notice">{{ notice }} <button class="text-button" @click="notice = ''" aria-label="关闭保存提示"><X :size="14" /></button></p>
    <template v-if="detail">
      <nav class="detail-navigation" aria-label="结果导航"><button class="text-button" @click="closeDetail"><ArrowLeft :size="16" />返回结果列表</button><PinControl v-if="detailResult" kind="result" :resource-id="detailResult.id" :title="detailResult.title" /></nav>
      <p v-if="detailError" class="error" role="alert">{{ detailError }}</p>
      <ResultCard v-else :key="`${detail.resultId}:${detail.revision ?? 'latest'}:${detailReload}`" :result-id="detail.resultId" :project-id="projectId" :revision="detail.revision" @loaded="detailResult = $event" />
      <p v-if="lineage" class="result-lineage">统计来源：<RouterLink :to="detailLocation(lineage.result_id!, lineage.revision)">来源数据表 v{{ lineage.revision }}</RouterLink></p>
      <div v-if="detailResult && canManage" class="detail-actions" aria-label="结果管理">
        <button v-if="isEditable(detailResult)" @click="editResult(detailResult)"><Pencil :size="14" />编辑最新版本</button>
        <button v-if="detailResult.kind === 'table'" @click="aggregateResult(detailResult)"><ChartColumn :size="14" />基于 v{{ detailResult.revision }} 分组统计</button>
        <button v-if="detailResult.kind === 'table' && lineage" @click="recalculate(detailResult)"><RotateCw :size="14" />重新计算</button>
      </div>
    </template>
    <template v-else>
    <header class="page-heading"><div><h1>结果与图表</h1></div><div class="heading-actions"><button class="icon-button" aria-label="刷新结果" :disabled="loading" @click="pins.refresh(); loadResults(); loadContext()"><RefreshCw :size="16" /></button><button v-if="canManage" class="primary" :disabled="contextLoading || !runs.length" @click="composer = {}"><Plus :size="17" />添加结果</button></div></header>
    <p v-if="contextError" class="error" role="alert">运行与附件读取失败：{{ contextError }} <button @click="loadContext">重试</button></p>
    <p v-if="experimentId" class="help"><RouterLink :to="`/projects/${projectId}/experiments/${experimentId}`">返回所属实验</RouterLink> · 当前展示该实验的结果 <button class="text-button" @click="updateListQuery({experiment_id: undefined, page: undefined}); selected = []">查看全部结果</button></p>
    <div class="result-filters"><label class="search-field"><span>搜索结果</span><div><Search :size="16" aria-hidden="true" /><input v-model="search" type="search" placeholder="搜索标题或标识" /></div></label><label>类型<AppSelect :model-value="kind" :options="kinds" @update:model-value="filter($event, 'kind')" /></label><label>运行<AppSelect :model-value="runId" :options="runOptions" @update:model-value="filter($event, 'run')" /></label></div>
    <div class="result-options">
      <label v-if="!kind || kind === 'classification'" class="empty-summaries">
        <input type="checkbox" :checked="showEmpty" @change="updateListQuery({ show_empty: showEmpty ? undefined : '1', page: undefined })" />
        显示空摘要
      </label>
      <button v-if="appliedSearch || kind || runId || showEmpty" class="text-button" @click="clearFilters">清除筛选</button>
    </div>
    <div v-if="selected.length" class="comparison-bar"><span>已选 {{ selected.length }} / 6 份结果</span><button :disabled="selected.length < 2" @click="comparing = true"><GitCompareArrows :size="16" />比较所选</button><button class="text-button" @click="selected = []">清空选择</button></div>
    <p v-if="error" class="error" role="alert">{{ loaded ? '更新失败，当前显示上次读取的结果。' : '' }}{{ error }} <button @click="pins.refresh(); loadResults(); loadContext()">重试</button></p>
    <PageLoading v-if="loading && !loaded" label="正在读取结果…" />
    <div v-else-if="loaded && !results.length" class="empty"><ChartNoAxesCombined :size="36" /><h2>{{ appliedSearch || kind || runId || experimentId ? '当前筛选下暂无结果' : '暂无实验结果' }}</h2><p v-if="!showEmpty && (!kind || kind === 'classification') && runs.length">尚无逐题记录的自动摘要已隐藏。</p><p v-else-if="!appliedSearch && !kind && !runId">通过 SDK 上报，或为已有运行添加结果。</p><RouterLink v-if="!appliedSearch && !kind && !runId && !runs.length" class="button" :to="`/projects/${projectId}/runs`">查看实验接入</RouterLink><button v-else-if="!appliedSearch && !kind && !runId && canManage" class="primary" @click="composer = {}">添加结果</button></div>
    <div v-else-if="loaded" class="result-list" :aria-busy="loading">
      <section v-for="group in groups" :key="group.id" class="result-group" :aria-label="group.title">
        <div class="group-header">
          <h2>
            <button class="group-toggle" :aria-expanded="!collapsed.has(group.id)" @click="toggleGroup(group.id)">
              <component :is="collapsed.has(group.id) ? ChevronRight : ChevronDown" :size="16" />
              <Archive v-if="group.id === 'archive'" :size="16" />
              <span>{{ group.title }}</span>
            </button>
          </h2>
          <span class="group-count">{{ page || hasNext ? '本页 ' : '' }}{{ group.conditions.length }} {{ group.experiment ? '个子实验' : '次运行' }} · {{ group.count }} 份结果</span>
          <RouterLink v-if="group.experiment" class="group-link" :to="`/projects/${projectId}/experiments/${group.id}`">查看实验<ArrowUpRight :size="14" /></RouterLink>
        </div>
        <p v-if="collapsed.has(group.id)" class="group-preview">{{ group.conditions.map(c => c.title).join('  ·  ') }}</p>
        <template v-else>
          <section v-for="condition in group.conditions" :key="condition.id" class="result-condition" :class="{ 'by-run': !group.experiment }">
            <div class="condition-heading">
              <h3><RouterLink :to="`/projects/${projectId}/${group.experiment ? 'experiments' : 'runs'}/${condition.id}`">{{ condition.title }}</RouterLink></h3>
              <span>{{ condition.results.length }} 份</span>
            </div>
            <div class="result-columns" aria-hidden="true"><span></span><span>结果</span><span>类型</span><span v-if="group.experiment">来源运行</span><span>版本</span><span>更新时间</span><span></span></div>
            <article v-for="result in condition.results" :key="result.id" class="result-row">
              <input type="checkbox" :checked="selected.includes(result.id)" :disabled="selected.length >= 6 && !selected.includes(result.id)" :aria-label="`选择 ${result.title} 进行比较`" @change="toggleSelection(result.id, ($event.target as HTMLInputElement).checked)" />
              <div class="result-summary"><RouterLink class="result-title" :to="detailLocation(result.id)">{{ result.title }}</RouterLink><span v-if="result.status !== 'final'" class="result-status">{{ statusNames[result.status] || result.status }}</span></div>
              <div class="result-metadata"><span class="kind-label">{{ kindName(result.kind) }}</span><RouterLink v-if="group.experiment" class="result-source" :to="`/projects/${projectId}/runs/${result.run_id}`">{{ result.run_name || runNames.get(result.run_id) || '来源运行' }}</RouterLink><span>v{{ result.revision }}</span><time :datetime="result.created_at">{{ date(result.created_at) }}</time></div>
              <div class="result-actions"><PinControl kind="result" :resource-id="result.id" :title="result.title" /><DropdownMenuRoot><DropdownMenuTrigger class="row-menu-trigger" :aria-label="`${result.title}的更多操作`"><Ellipsis :size="18" /></DropdownMenuTrigger><DropdownMenuPortal><DropdownMenuContent class="results-row-menu" align="end" :side-offset="4" :collision-padding="12">
                <DropdownMenuItem v-if="canManage && isEditable(result)" class="results-row-menu-item" @select="editResult(result)"><Pencil :size="15" />编辑最新版本</DropdownMenuItem>
                <DropdownMenuItem v-if="canManage && result.kind === 'table'" class="results-row-menu-item" @select="aggregateResult(result)"><ChartColumn :size="15" />分组统计</DropdownMenuItem>
                <DropdownMenuItem v-if="canManage && result.kind === 'table' && result.source_config.lineage" class="results-row-menu-item" @select="recalculate(result)"><RotateCw :size="15" />重新计算</DropdownMenuItem>
                <DropdownMenuItem as-child><a class="results-row-menu-item" :href="`/api/results/${result.id}/export?format=${result.kind === 'table' ? 'csv' : 'json'}&revision=${result.revision}`" :download="`${result.title}-v${result.revision}.${result.kind === 'table' ? 'csv' : 'json'}`"><Download :size="15" />导出 {{ result.kind === 'table' ? 'CSV' : 'JSON' }}</a></DropdownMenuItem>
              </DropdownMenuContent></DropdownMenuPortal></DropdownMenuRoot></div>
            </article>
          </section>
        </template>
      </section>
    </div>
    <nav v-if="loaded && (page > 0 || hasNext)" class="result-pagination" aria-label="结果分页"><span>第 {{ page + 1 }} 页 · 每页 {{ pageSize }} 份</span><button :disabled="page === 0 || loading" @click="updateListQuery({ page: page > 1 ? String(page) : undefined })">上一页</button><button :disabled="!hasNext || loading" @click="updateListQuery({ page: String(page + 2) })">下一页</button></nav>
    <p v-if="canManage && loaded && !contextLoading && !runs.length && results.length" class="help">创建实验运行后即可添加结果。<RouterLink :to="`/projects/${projectId}/runs`">查看实验接入</RouterLink></p>
    <details v-if="artifacts.length" class="project-artifacts"><summary>项目附件 · {{ artifacts.length }}</summary><div class="artifact-list"><a v-for="artifact in artifacts" :key="artifact.id" :href="artifact.mime === 'image/png' || artifact.mime === 'image/jpeg' ? artifact.url : `/api/artifacts/${artifact.id}/content?download=true`" target="_blank" rel="noopener" class="artifact-item"><img v-if="artifact.mime === 'image/png' || artifact.mime === 'image/jpeg'" :src="artifact.url" :alt="artifact.name" loading="lazy" /><Download v-else :size="20" /><span>{{ artifact.name }}<small>{{ (artifact.size / 1024).toFixed(1) }} KiB</small></span></a></div></details>
    </template>
    <ResultComposer v-if="composer" :open="true" :project-id="projectId" :runs="runs" :result-id="composer.resultId" @update:open="!$event && (composer = undefined)" @saved="saved" />
    <ResultAggregate v-if="aggregate" :open="true" :result-id="aggregate.resultId" :revision="aggregate.revision" :output-result-id="aggregate.outputResultId" @update:open="!$event && (aggregate = undefined)" @saved="saved" />
    <DialogRoot :open="comparing" @update:open="comparing = $event"><DialogPortal><DialogOverlay class="result-overlay" /><DialogContent class="result-detail-dialog comparison-dialog"><header class="result-detail-heading"><div><DialogTitle>比较实验结果</DialogTitle><DialogDescription>各份结果可独立选择版本，指标按名称与单位对照。</DialogDescription></div><DialogClose class="icon-button" aria-label="关闭结果比较"><X :size="18" /></DialogClose></header><div class="result-detail-body"><ResultComparison v-if="comparing" :result-ids="selected" /></div></DialogContent></DialogPortal></DialogRoot>
  </section>
</template>
<style scoped>
.result-options, .empty-summaries, .group-header, .group-toggle, .group-link, .condition-heading {
  display: flex; align-items: center; gap: var(--space-2);
}
.result-options { justify-content: space-between; margin-bottom: var(--space-4); }
.empty-summaries { flex-direction: row; cursor: pointer; font-size: 13px; color: var(--muted); }
.empty-summaries input { width: 15px; height: 15px; min-height: 0; margin: 0; accent-color: var(--accent); }
.result-group { padding-block: var(--space-3); border-bottom: 1px solid var(--border); }
.group-header { flex-wrap: wrap; column-gap: var(--space-4); }
.group-header h2, .condition-heading h3 { margin: 0; min-width: 0; }
.group-toggle { border: 0; padding: 4px 0; background: transparent; font-size: 16px; font-weight: 600; text-align: left; line-height: 1.5; }
.group-toggle :deep(svg) { flex-shrink: 0; color: var(--muted); }
.group-toggle:hover, .group-toggle:hover :deep(svg) { color: var(--accent); }
.group-link { margin-left: auto; font-size: 13px; gap: 3px; }
.group-count, .condition-heading span { color: var(--muted); font-size: 12px; white-space: nowrap; }
.group-preview { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; color: var(--muted); margin: var(--space-1) 0 var(--space-2) 24px; line-height: 1.65; font-size: 13px; }
.group-preview, .group-toggle span, .condition-heading h3 { overflow-wrap: anywhere; }
.condition-heading { background: var(--canvas); padding: var(--space-3); margin-top: var(--space-3); }
.condition-heading h3 { font-weight: 500; font-size: 14px; }
.result-condition:last-child .result-row:last-child { border: 0; }
.heading-actions { display: flex; gap: var(--control-gap); }
.result-filters { display: grid; grid-template-columns: minmax(180px, 1.5fr) minmax(130px, .7fr) minmax(160px, 1fr); gap: var(--space-3); margin-bottom: var(--space-3); }
.result-filters label { min-width: 0; }
.result-filters .search-field { width: auto; min-width: 0; max-width: none; }
.search-field > div { display: flex; position: relative; align-items: center; }
.search-field svg { position: absolute; left: 10px; color: var(--muted); }
.search-field input { padding-left: 34px; width: 100%; }
.comparison-bar { display: flex; flex-wrap: wrap; align-items: center; gap: var(--control-gap); padding-block: var(--space-3); border-block: 1px solid var(--border); margin-bottom: var(--space-3); }
.comparison-bar > span { margin-right: auto; font-size: 13px; }
.result-list { border-top: 1px solid var(--border); }
.result-columns, .result-row { display: grid; grid-template-columns: 18px minmax(160px, 2fr) minmax(66px, .6fr) minmax(100px, 1fr) 46px 108px 68px; gap: var(--space-3); align-items: center; }
.result-columns { color: var(--muted); font-size: 11px; padding-block: var(--space-3); border-bottom: 1px solid var(--border); }
.result-row { padding-block: var(--space-4); border-bottom: 1px solid var(--border); }
.result-row > input { width: 16px; min-height: 16px; height: 16px; margin: 0; accent-color: var(--accent); }
.result-actions { display: flex; align-items: center; justify-content: flex-end; }
.result-summary { min-width: 0; }
.result-title { display: block; color: var(--ink); line-height: 1.5; font-size: 14px; font-weight: 600; overflow-wrap: anywhere; }
.result-title:hover { color: var(--accent); text-decoration: underline; }
.result-status { display: block; color: var(--muted); font-size: 11px; margin-top: var(--space-1); }
.result-metadata { display: contents; }
.result-metadata > * { min-width: 0; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
.result-source:hover { color: var(--accent); }
.row-menu-trigger { min-width: 34px; padding: 6px; border-color: transparent; background: transparent; color: var(--muted); }
.row-menu-trigger:hover, .row-menu-trigger[data-state='open'] { color: var(--ink); background: var(--canvas); border-color: var(--border); }
.result-pagination { display: flex; flex-wrap: wrap; justify-content: flex-end; align-items: center; gap: var(--control-gap); padding-top: var(--space-4); }
.result-pagination span { margin-right: auto; color: var(--muted); font-size: 12px; }
.save-notice { display: flex; align-items: center; gap: var(--space-2); color: var(--accent); overflow-wrap: anywhere; }
.project-artifacts { margin-top: var(--section-gap); border-top: 1px solid var(--border); padding-top: var(--space-4); }
.project-artifacts summary { cursor: pointer; font-weight: 500; }
.artifact-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr)); gap: var(--space-3); margin-top: var(--space-4); }
.artifact-item { display: flex; align-items: center; gap: var(--space-3); overflow-wrap: anywhere; padding: var(--space-2); }
.artifact-item img { width: 56px; height: 56px; object-fit: contain; flex-shrink: 0; }
.artifact-item svg { flex-shrink: 0; }
.artifact-item small { display: block; color: var(--muted); font-size: 11px; }
.detail-navigation { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); margin-bottom: var(--space-5); }
.detail-navigation button { display: inline-flex; align-items: center; gap: var(--space-2); font-size: 13px; }
.detail-actions { display: flex; flex-wrap: wrap; gap: var(--control-gap); margin-top: var(--space-4); padding-top: var(--space-4); border-top: 1px solid var(--border); }
.detail-actions button { font-size: 12px; }
.result-lineage { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
:global(.results-row-menu) { z-index: 120; min-width: 176px; max-width: calc(100vw - 24px); padding: var(--popup-padding); border: 1px solid var(--border); border-radius: var(--popup-radius); background: var(--surface); box-shadow: var(--popup-shadow); }
:global(.results-row-menu-item) { display: flex; align-items: center; gap: var(--menu-item-gap); padding: var(--menu-item-padding); min-height: var(--menu-item-height); border-radius: var(--menu-item-radius); color: var(--ink); font-size: 13px; cursor: pointer; outline: none; text-decoration: none; }
:global(.results-row-menu-item[data-highlighted]) { background: var(--control-hover); }
:global(.result-overlay) { position: fixed; inset: 0; z-index: 110; background: rgb(20 28 36 / 32%); }
:global(.result-detail-dialog) { position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%); z-index: 111; width: min(1320px, calc(100vw - 32px)); max-height: calc(100dvh - 32px); display: flex; flex-direction: column; background: var(--surface); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }
.result-detail-heading { padding: var(--panel-padding); border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; gap: var(--space-4); }
.result-detail-heading h2 { font-size: 19px; margin: 0; }
.result-detail-heading p { font-size: 13px; color: var(--muted); margin: var(--space-2) 0 0; }
.result-detail-body { padding: var(--panel-padding); overflow: auto; overscroll-behavior: contain; min-height: 0; }
@media(min-width: 1101px) {
  .by-run .result-columns, .by-run .result-row {
    grid-template-columns: 18px minmax(160px, 1fr) 90px 46px 108px 68px;
  }
}
@media(max-width: 1100px) {
  .result-columns { display: none; }
  .result-row { grid-template-columns: 18px minmax(0, 1fr) 68px; gap: var(--space-2) var(--space-3); }
  .result-row > input { grid-row: 1; }
  .result-actions { display: flex; align-items: center; justify-content: flex-end; }
.result-summary { grid-column: 2; }
  .result-actions { grid-column: 3; grid-row: 1; }
  .result-metadata { grid-column: 2 / -1; display: flex; flex-wrap: wrap; gap: var(--space-1) var(--space-3); }
  .result-source { max-width: 100%; }
}
@media(max-width: 760px) {
  .group-header h2 { flex-basis: 100%; }
  .group-count { margin-left: 24px; }
  .group-header { row-gap: var(--space-1); }
  .result-filters { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
  .search-field { grid-column: 1 / -1; }
  .page-heading { flex-wrap: wrap; }
}
</style>
