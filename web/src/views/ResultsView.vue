<script setup lang="ts">
import ListToolbar from '../components/ListToolbar.vue';
import PageHeading from '../components/PageHeading.vue';
import ActionNotice from '../components/ui/ActionNotice.vue';
import { useListState } from '../lib/useListState';
import { useProjectPins } from '../lib/projectPins';
import ResultDownload from '../components/ResultDownload.vue';
import CopyButton from '../components/ui/CopyButton.vue';
import { kindLabels } from '../lib/resultTypes';
import PinControl from '../components/PinControl.vue';
import PinFeedback from '../components/PinFeedback.vue';
import { ref, watch, onBeforeUnmount, inject, computed } from 'vue';
import { onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router';
import { Activity, Archive, CornerDownRight, ChevronDown, ChevronLeft, ChevronRight, File, FileText, Gauge, Image, Table2, ChartLine, FoldVertical, UnfoldVertical, ArrowUpRight, ChartNoAxesCombined, Plus, Download, X, GitCompareArrows, RefreshCw, ArrowLeft, Ellipsis, Pencil, ChartColumn, RotateCw } from 'lucide-vue-next';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose, DropdownMenuRoot, DropdownMenuTrigger, DropdownMenuPortal, DropdownMenuContent, DropdownMenuItem } from 'reka-ui';
import { api, ApiError, date, statusNames } from '../lib/api';
import { projectRoleKey, canRun } from '../lib/access';
import type { Result, Artifact, Run } from '../lib/types';
import ResultCard from '../components/ResultCard.vue';
import ResultComparison from '../components/ResultComparison.vue';
import ResultComposer from '../components/ResultComposer.vue';
import ResultAggregate from '../components/ResultAggregate.vue';
import AppSelect from '../components/ui/AppSelect.vue';
import PageLoading from '../components/PageLoading.vue';
const props = defineProps<{ projectId: string; itemId?: string }>();
const emit = defineEmits<{ accessChanged: [] }>();
const route = useRoute(), router = useRouter(), detailError = ref('');
type ListedResult = Result & {
  parent_id: string | null; parent_title: string | null;
  experiment_id: string | null; experiment_title: string | null;
  run_name: string; is_archive: boolean;
};
const results = ref<ListedResult[]>([]), artifacts = ref<Artifact[]>([]), runs = ref<Run[]>([]), error = ref(''), contextError = ref(''), loading = ref(true), contextLoading = ref(false), loaded = ref(false);
const search = ref(''), appliedSearch = ref(''), kind = ref(''), runId = ref(''), page = ref(0), hasNext = ref(false), selected = ref<string[]>([]), comparing = ref(false), notice = ref('');
const composer = ref<{ resultId?: string }>(), aggregate = ref<{ resultId: string; revision: number; outputResultId?: string }>();
const detail = ref<{ resultId: string; revision?: number }>(), detailResult = ref<Result>();
const detailCard = ref<InstanceType<typeof ResultCard>>(), editing = computed(() => !!(composer.value || aggregate.value));
let savedResult: Result | undefined;
const pins = useProjectPins(() => props.projectId, {
  onChange(pin) {
    if (props.itemId) return;
    void loadResults(pin.pinned_at ? 0 : page.value);
  },
});
const pageSize = 20, detailReload = ref(0), listReady = ref(false);
const routePage = ref(0), failedPage = ref<number>(), unavailable = ref(false);
const listState = useListState('results', () => props.projectId, () => listReady.value && !props.itemId);
let initializedListProject = '';
const experimentId = computed(() => typeof route.query.experiment_id === 'string' ? route.query.experiment_id : '');
const supportsEmpty = computed(() => !kind.value || kind.value === 'classification');
const showEmpty = computed(() => supportsEmpty.value && route.query.show_empty === '1');
const filterKeys = ['show_empty', 'search', 'kind', 'run', 'page', 'experiment_id'] as const;
onBeforeRouteUpdate((to, from) => {
  if (!from.params.itemId && to.params.itemId) listState.captureScroll();
});
const role = inject(projectRoleKey), canManage = computed(() => !unavailable.value && canRun(role?.value));
const kinds = [
  { value: '', label: '全部类型' },
  ...Object.entries(kindLabels).map(([value, label]) => ({ value, label })),
];
const icons = {
  metrics: Gauge, classification: ChartColumn, chart: ChartLine, table: Table2,
  text: FileText, image: Image, file: File,
};
const revisionLink = computed(() => {
  const result = detailResult.value;
  return result ? new URL(`/projects/${props.projectId}/results/${result.id}?revision=${result.revision}`, window.location.origin).href : '';
});
const runOptions = computed(() => [{ value: '', label: '全部运行' }, ...runs.value.map(run => ({ value: run.id, label: run.name }))]);
const runNames = computed(() => new Map(runs.value.map(run => [run.id, run.name])));
type Condition = { id: string; title: string; deleted: boolean; results: ListedResult[] };
type ResultGroup = { id: string; title: string; experiment: boolean; deleted: boolean; conditions: Condition[]; count: number };
const groups = computed(() => {
  const list: ResultGroup[] = [];
  for (const row of results.value) {
    const id = row.parent_id ?? (row.is_archive ? 'archive' : 'unassigned');
    let group = list.at(-1);
    if (!group || group.id !== id) {
      group = {
        id, experiment: !!row.parent_id, deleted: !!row.parent_id && row.parent_title == null,
        title: row.parent_id ? row.parent_title ?? '已移至回收站的实验' : row.is_archive ? '历史预实验' : '未归属实验',
        conditions: [], count: 0,
      };
      list.push(group);
    }
    const conditionId = row.experiment_id ?? row.run_id;
    let condition = group.conditions.at(-1);
    if (!condition || condition.id !== conditionId) {
      condition = {
        id: conditionId, deleted: !!row.experiment_id && row.experiment_title == null,
        title: row.experiment_id ? row.experiment_title ?? '已移至回收站的子实验' : row.run_name ?? runNames.value.get(row.run_id) ?? '来源运行',
        results: [],
      };
      group.conditions.push(condition);
    }
    condition.results.push(row);
    group.count++;
  }
  return list;
});
const groupOverrides = ref(new Map<string, boolean>());
watch([() => props.projectId, experimentId, appliedSearch, runId, kind, showEmpty, page], () => {
  groupOverrides.value.clear();
});
const collapsed = computed(() => {
  const targeted = appliedSearch.value.trim() || runId.value || showEmpty.value;
  const hidden = new Set<string>();
  for (const group of groups.value) {
    const defaultHidden = group.id === 'archive' && !targeted &&
      !group.conditions.some(condition => condition.results.some(row => pins.isPinned('result', row.id)));
    if (groupOverrides.value.get(group.id) ?? defaultHidden) hidden.add(group.id);
  }
  return hidden;
});
function toggleGroup(id: string) {
  groupOverrides.value.set(id, !collapsed.value.has(id));
}
const allCollapsed = computed(() => groups.value.length > 0 && groups.value.every(group => collapsed.value.has(group.id)));
function togglePage() {
  const hide = !allCollapsed.value;
  for (const group of groups.value) groupOverrides.value.set(group.id, hide);
}
const isEditable = (result: Result) => result.kind !== 'classification' && result.key !== 'summary' && !result.key?.startsWith('metric:');
const lineage = computed(() => {
  const value = detailResult.value?.source_config.lineage as { result_id?: string; revision?: number } | undefined;
  return value?.result_id && value.revision ? value : undefined;
});
let listGeneration = 0, contextGeneration = 0, searchTimer: ReturnType<typeof setTimeout> | undefined, listController: AbortController | undefined;
const listParams = computed(() => {
  const params = new URLSearchParams({ project_id: props.projectId, pinned_first: 'true', group_by_experiment: 'true', hide_empty_summaries: String(!showEmpty.value), limit: String(pageSize + 1) });
  if (kind.value) params.set('kind', kind.value);
  if (runId.value) params.set('run_id', runId.value);
  if (experimentId.value) params.set('experiment_id', experimentId.value);
  if (appliedSearch.value.trim()) params.set('search', appliedSearch.value.trim());
  return params.toString();
});
function clearList() {
  results.value = []; loaded.value = false; listReady.value = false; hasNext.value = false;
  failedPage.value = undefined; error.value = '';
}
function clearUnavailable(reason: unknown) {
  if (!(reason instanceof ApiError) || ![401, 403, 404].includes(reason.status)) return false;
  listGeneration++; listController?.abort(); contextGeneration++;
  clearList();
  runs.value = []; artifacts.value = []; selected.value = []; comparing.value = false;
  composer.value = undefined; aggregate.value = undefined; notice.value = '';
  loading.value = contextLoading.value = false; contextError.value = '';
  unavailable.value = true;
  error.value = '结果或关联资源已不可访问，请检查项目权限或筛选条件。';
  if (props.itemId) {
    detailResult.value = undefined;
    detailError.value = error.value;
  }
  emit('accessChanged');
  return true;
}
async function loadResults(target = routePage.value): Promise<void> {
  const request = ++listGeneration;
  listController?.abort(); listController = new AbortController();
  loading.value = true;
  const params = new URLSearchParams(listParams.value);
  params.set('offset', String(target * pageSize));
  try {
    const [data] = await Promise.all([api<ListedResult[]>(`/results?${params}`, { signal: listController.signal }), pins.refresh()]);
    if (request !== listGeneration) return;
    if (!data.length && target > 0) return loadResults(0);
    page.value = target; failedPage.value = undefined; unavailable.value = false; error.value = '';
    results.value = data.slice(0, pageSize); hasNext.value = data.length > pageSize; loaded.value = true; listReady.value = true;
    if (target !== routePage.value) updateListQuery({ page: target ? String(target + 1) : undefined });
  } catch (reason) {
    if (request !== listGeneration || clearUnavailable(reason)) return;
    failedPage.value = loaded.value && target !== page.value ? target : undefined;
    error.value = reason instanceof Error ? reason.message : '读取结果失败';
  }
  finally { if (request === listGeneration) loading.value = false; }
}
async function loadContext() {
  const request = ++contextGeneration;
  contextLoading.value = true; contextError.value = '';
  try {
    const [nextRuns, nextArtifacts] = await Promise.all([api<Run[]>(`/runs?project_id=${encodeURIComponent(props.projectId)}${experimentId.value ? '&experiment_id=' + encodeURIComponent(experimentId.value) : ''}`), api<Artifact[]>(`/artifacts?project_id=${encodeURIComponent(props.projectId)}`)]);
    if (request !== contextGeneration) return;
    runs.value = nextRuns; artifacts.value = nextArtifacts;
  } catch (reason) {
    if (request !== contextGeneration || clearUnavailable(reason)) return;
    contextError.value = reason instanceof Error ? reason.message : '读取运行和附件失败';
  }
  finally { if (request === contextGeneration) contextLoading.value = false; }
}
function updateListQuery(values: Record<string, string | undefined>) {
  listState.resetScroll();
  void router.replace({ query: { ...route.query, ...values } });
}
function filter(value: string, field: 'kind' | 'run' | 'show_empty') {
  clearTimeout(searchTimer);
  updateListQuery({ search: search.value || undefined, [field]: value || undefined, page: undefined,
    ...(field === 'kind' && value && value !== 'classification' && { show_empty: undefined }) });
}
function toggleSelection(id: string, checked: boolean) { if (checked && selected.value.length < 6) selected.value = [...selected.value, id]; else if (!checked) selected.value = selected.value.filter(value => value !== id); }
function detailLocation(resultId: string, revision?: number) {
  return { path: `/projects/${props.projectId}/results/${resultId}`, query: { ...route.query, revision: revision ? String(revision) : undefined } };
}
function selectRevision(revision?: number) {
  void router.replace(detailLocation(props.itemId!, revision));
}
function closeDetail() {
  const location = { path: `/projects/${props.projectId}/results`, query: { ...route.query, revision: undefined } };
  if (window.history.state?.back === router.resolve(location).fullPath) router.back();
  else void router.push(location);
}
function clearFilters() {
  clearTimeout(searchTimer);
  search.value = '';
  updateListQuery({ show_empty: undefined, search: undefined, kind: undefined, run: undefined, page: undefined });
}
function openRouteDetail() {
  const initial = savedResult;
  savedResult = undefined;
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
  if (!revision && initial?.id === props.itemId && initial.project_id === props.projectId) detailResult.value = initial;
}
function saved(result: Result) {
  notice.value = `已保存“${result.title}” v${result.revision}`;
  composer.value = undefined; aggregate.value = undefined;
  if (detail.value?.resultId === result.id && !detail.value.revision) {
    detailResult.value = result;
    detailReload.value++;
  } else {
    savedResult = result;
    void router.push(detailLocation(result.id));
  }
}
function editResult(result: Result) {
  if (!runs.value.length && !contextLoading.value) void loadContext();
  composer.value = { resultId: result.id };
}
function recalculate(result: Result) { aggregate.value = { resultId: result.id, revision: result.revision, outputResultId: result.id }; }
function aggregateResult(result: Result) { aggregate.value = { resultId: result.id, revision: result.revision }; }
watch(search, value => {
  clearTimeout(searchTimer);
  if (value === appliedSearch.value) return;
  searchTimer = setTimeout(() => updateListQuery({ search: value || undefined, page: undefined }), 300);
});
watch([() => props.projectId, experimentId], () => {
  contextGeneration++; contextLoading.value = false; contextError.value = '';
  clearList(); unavailable.value = false;
  clearTimeout(searchTimer); search.value = ''; appliedSearch.value = ''; kind.value = ''; runId.value = ''; page.value = 0;
  runs.value = []; artifacts.value = []; selected.value = []; notice.value = '';
}, { immediate: true });
watch([() => props.projectId, experimentId, () => props.itemId], () => {
  composer.value = undefined; aggregate.value = undefined; comparing.value = false;
});
watch([() => props.projectId, experimentId, () => !!props.itemId], () => {
  if (!props.itemId) void loadContext();
  else { contextGeneration++; contextLoading.value = false; }
}, { immediate: true });
watch([() => props.projectId, () => props.itemId, () => route.query.search, () => route.query.kind,
  () => route.query.run, () => route.query.page, experimentId, showEmpty], () => {
  clearTimeout(searchTimer);
  if (!props.itemId && initializedListProject !== props.projectId) {
    initializedListProject = props.projectId;
    if (!filterKeys.some(key => Object.hasOwn(route.query, key))) {
      const saved = listState.filters.value, query: Record<string, string> = {};
      if (saved.search) query.search = saved.search;
      if (saved.kind && kinds.some(item => item.value === saved.kind)) query.kind = saved.kind;
      if (saved.run) query.run = saved.run;
      if (saved.show_empty === '1') query.show_empty = '1';
      const savedPage = Number(saved.page);
      if (Number.isSafeInteger(savedPage) && savedPage > 1) query.page = String(savedPage);
      if (Object.keys(query).length) { void router.replace({ query: { ...route.query, ...query } }); return; }
    }
  }
  search.value = appliedSearch.value = typeof route.query.search === 'string' ? route.query.search : '';
  kind.value = typeof route.query.kind === 'string' && kinds.some(item => item.value === route.query.kind) ? route.query.kind : '';
  runId.value = typeof route.query.run === 'string' ? route.query.run : '';
  const pageNumber = typeof route.query.page === 'string' && /^[1-9]\d*$/.test(route.query.page) ? Number(route.query.page) : 1;
  routePage.value = Number.isSafeInteger(pageNumber) ? pageNumber - 1 : 0;
  if (!props.itemId) {
    const filters = { search: appliedSearch.value, kind: kind.value, run: runId.value, page: String(routePage.value + 1), show_empty: showEmpty.value ? '1' : '' };
    if (Object.entries(filters).some(([key, value]) => key in listState.filters.value && listState.filters.value[key] !== value)) {
      listReady.value = false;
      listState.resetScroll();
    }
    listState.setFilters(filters);
  }
}, { immediate: true });
watch([() => props.projectId, () => props.itemId, () => route.query.revision], openRouteDetail, { immediate: true });
watch([listParams, routePage, () => props.itemId], ([params, target, item], [previousParams]) => {
  if (item) {
    listGeneration++; listController?.abort(); clearList();
    return;
  }
  if (params !== previousParams) clearList();
  if (!loaded.value || target !== page.value) void loadResults(target);
  else listReady.value = true;
}, { immediate: true });
const timer = setInterval(() => {
  if (!document.hidden && !props.itemId && !editing.value && !comparing.value && !loading.value &&
      !unavailable.value && failedPage.value === undefined) void loadResults();
}, 8000);
onBeforeUnmount(() => { clearInterval(timer); listGeneration++; contextGeneration++; listController?.abort(); clearTimeout(searchTimer); });
</script>
<template>
  <main class="page lab-page results-page">
    <PageHeading v-if="detail" :title="detailResult?.title || '结果与图表'">
      <template #back>
        <button class="icon-button" title="返回结果列表" aria-label="返回结果列表" @click="closeDetail"><ArrowLeft :size="18" /></button>
      </template>
      <template v-if="detailResult">
        <button class="icon-button" aria-label="刷新结果" title="刷新结果" :disabled="detailCard?.loading" @click="detailCard?.refresh()"><RefreshCw :size="17" /></button>
        <PinControl kind="result" :resource-id="detailResult.id" :title="detailResult.title" />
        <CopyButton :text="revisionLink" :label="`复制固定版本链接 v${detailResult.revision}`" icon-only />
        <template v-if="canManage">
          <button v-if="isEditable(detailResult)" class="icon-button" title="编辑最新版本"
            aria-label="编辑最新版本" @click="editResult(detailResult)"><Pencil :size="16" /></button>
          <button v-if="detailResult.kind === 'table'" class="icon-button"
            :title="`基于 v${detailResult.revision} 分组统计`" :aria-label="`基于 v${detailResult.revision} 分组统计`"
            @click="aggregateResult(detailResult)"><ChartColumn :size="17" /></button>
          <button v-if="detailResult.kind === 'table' && lineage" class="icon-button"
            title="重新计算" aria-label="重新计算" @click="recalculate(detailResult)"><RotateCw :size="16" /></button>
        </template>
        <ResultDownload :result="detailResult" class="compact-action" />
      </template>
    </PageHeading>
    <PageHeading v-else title="结果与图表">
      <button class="icon-button" aria-label="刷新结果" title="刷新结果" :disabled="loading" @click="loadResults(failedPage); loadContext()"><RefreshCw :size="17" /></button>
      <button v-if="canManage" class="primary" :disabled="contextLoading || !runs.length" @click="composer = {}">
        <Plus :size="17" />添加结果
      </button>
    </PageHeading>
    <PinFeedback v-if="!unavailable" />
    <ActionNotice v-model="notice" />
    <template v-if="detail">
      <p v-if="detailError" class="error" role="alert">{{ detailError }}</p>
      <ResultCard v-else ref="detailCard" hide-title :key="`${detail.resultId}:${detail.revision ?? 'latest'}:${detailReload}`" :result-id="detail.resultId"
        :project-id="projectId" :revision="detail.revision" :initial-result="detailResult" :select-revision="selectRevision"
        :auto-refresh="!editing" @loaded="detailResult = $event" />
      <p v-if="lineage" class="result-lineage">统计来源 <RouterLink :to="detailLocation(lineage.result_id!, lineage.revision)">来源数据表 v{{ lineage.revision }}</RouterLink></p>
    </template>
    <template v-else>
      <nav v-if="experimentId" class="lab-context" aria-label="实验结果导航">
        <RouterLink :to="`/projects/${projectId}/experiments/${experimentId}`"><ArrowLeft :size="15" />返回所属实验</RouterLink>
        <button class="text-button" @click="updateListQuery({ experiment_id: undefined, run: undefined, page: undefined })">查看全部结果</button>
      </nav>
      <p v-if="contextError" class="error" role="alert">运行与附件读取失败：{{ contextError }} <button @click="loadContext">重试</button></p>
      <ListToolbar v-model="search" label="搜索结果" placeholder="搜索标题或标识"
        :active="!!(appliedSearch || kind || runId || showEmpty)" @clear="clearFilters">
        <AppSelect aria-label="结果类型" :model-value="kind" :options="kinds" :class="{ 'is-filtered': kind }"
          @update:model-value="filter($event, 'kind')" />
        <AppSelect aria-label="来源运行" :model-value="runId" :options="runOptions" :class="{ 'is-filtered': runId }"
          @update:model-value="filter($event, 'run')" />
        <label class="empty-summaries" :title="supportsEmpty ? undefined : '仅适用于分类结果'">
          <input type="checkbox" :checked="showEmpty" :disabled="!supportsEmpty" @change="filter(showEmpty ? '' : '1', 'show_empty')" />
          显示空摘要
        </label>
        <template #actions>
          <button class="filter-toggle" :disabled="!groups.length" @click="togglePage">
            <UnfoldVertical v-if="allCollapsed" :size="16" /><FoldVertical v-else :size="16" />
            {{ allCollapsed ? '展开本页' : '折叠本页' }}
          </button>
        </template>
      </ListToolbar>
      <div v-if="selected.length" class="comparison-bar selection-actions">
        <span role="status">已选 {{ selected.length }} / 6 份</span>
        <button class="primary" :disabled="selected.length < 2" @click="comparing = true"><GitCompareArrows :size="16" />比较所选</button>
        <button class="icon-button" aria-label="清空选择" title="清空选择" @click="selected = []"><X :size="16" /></button>
      </div>
      <p v-if="error && failedPage === undefined" class="error" role="alert">
        <template v-if="loaded">更新失败，当前显示上次读取的结果。</template>
        {{ error }} <button :disabled="loading" @click="loadResults(); loadContext()">重试</button>
      </p>
      <PageLoading v-if="loading && !loaded" label="正在读取结果…" />
      <div v-else-if="loaded && !results.length" class="empty">
        <ChartNoAxesCombined :size="36" />
        <h2>{{ appliedSearch || kind || runId || experimentId ? '当前筛选下暂无结果' : '暂无实验结果' }}</h2>
        <p v-if="!showEmpty && (!kind || kind === 'classification') && runs.length">勾选“显示空摘要”可查看尚无逐题记录的自动摘要。</p>
        <p v-else-if="!appliedSearch && !kind && !runId">通过 SDK 上报，或为已有运行添加结果。</p>
        <RouterLink v-if="!appliedSearch && !kind && !runId && !runs.length" class="button" :to="`/projects/${projectId}/runs`">查看实验接入</RouterLink>
      </div>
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
            <span class="group-count list-meta">{{ page || hasNext ? '本页 ' : '' }}{{ group.conditions.length }} {{ group.experiment ? '个子实验' : '次运行' }} · {{ group.count }} 份结果</span>
            <RouterLink v-if="group.experiment && !group.deleted" class="group-link" :to="`/projects/${projectId}/experiments/${group.id}`">
              查看实验<ArrowUpRight :size="14" />
            </RouterLink>
          </div>
          <p v-if="collapsed.has(group.id)" class="group-preview">{{ group.conditions.map(c => c.title).join('  ·  ') }}</p>
          <template v-else>
            <section v-for="condition in group.conditions" :key="condition.id" class="result-condition" :class="{ 'by-run': !group.experiment }">
              <div class="condition-heading">
                <CornerDownRight :size="15" aria-hidden="true" />
                <h3>
                  <span v-if="condition.deleted" class="list-title">{{ condition.title }}</span>
                  <RouterLink v-else class="list-title" :to="`/projects/${projectId}/${group.experiment ? 'experiments' : 'runs'}/${condition.id}`">{{ condition.title }}</RouterLink>
                </h3>
                <span>{{ condition.results.length }} 份</span>
              </div>
              <article v-for="result in condition.results" :key="result.id" class="result-row" :class="{ selected: selected.includes(result.id) }">
                <label class="select-result">
                  <input type="checkbox" :checked="selected.includes(result.id)"
                    :disabled="selected.length >= 6 && !selected.includes(result.id)" :aria-label="`选择 ${result.title} 进行比较`"
                    @change="toggleSelection(result.id, ($event.target as HTMLInputElement).checked)" />
                </label>
                <div class="result-summary">
                  <span class="result-symbol" :class="result.kind" :title="kindLabels[result.kind]">
                    <component :is="icons[result.kind]" :size="17" />
                  </span>
                  <RouterLink class="result-title list-title" :to="detailLocation(result.id)">{{ result.title }}</RouterLink>
                </div>
                <div class="result-metadata">
                  <span class="result-kind list-meta">
                    {{ kindLabels[result.kind] }} <span>v{{ result.revision }}</span>
                    <small v-if="result.status !== 'final'">{{ statusNames[result.status] || result.status }}</small>
                  </span>
                  <RouterLink v-if="group.experiment" class="result-source list-meta" :to="`/projects/${projectId}/runs/${result.run_id}`">
                    <Activity :size="14" />{{ result.run_name || runNames.get(result.run_id) || '来源运行' }}
                  </RouterLink>
                  <time class="list-meta" :datetime="result.created_at">{{ date(result.created_at) }}</time>
                </div>
                <div class="result-actions lab-actions">
                  <PinControl kind="result" :resource-id="result.id" :title="result.title" />
                  <button v-if="canManage && isEditable(result)" class="icon-button" title="编辑最新版本"
                    :aria-label="`编辑最新版本：${result.title}`" @click="editResult(result)"><Pencil :size="16" /></button>
                  <ResultDownload :result="result" icon-only />
                  <DropdownMenuRoot>
                    <DropdownMenuTrigger class="icon-button" title="更多操作" :aria-label="`${result.title}的更多操作`">
                      <Ellipsis :size="17" />
                    </DropdownMenuTrigger>
                    <DropdownMenuPortal>
                      <DropdownMenuContent class="results-row-menu" align="end" :side-offset="4" :collision-padding="12">
                        <DropdownMenuItem v-if="canManage && result.kind === 'table'" class="results-row-menu-item" @select="aggregateResult(result)">
                          <ChartColumn :size="15" />分组统计
                        </DropdownMenuItem>
                        <DropdownMenuItem v-if="canManage && result.kind === 'table' && result.source_config.lineage" class="results-row-menu-item" @select="recalculate(result)">
                          <RotateCw :size="15" />重新计算
                        </DropdownMenuItem>
                        <DropdownMenuItem as-child>
                          <RouterLink class="results-row-menu-item" :to="`/projects/${projectId}/runs/${result.run_id}`">
                            <Activity :size="15" />查看来源运行
                          </RouterLink>
                        </DropdownMenuItem>
                        <DropdownMenuItem as-child>
                          <a class="results-row-menu-item" :href="`/api/results/${result.id}/export?format=json&revision=${result.revision}`" download>
                            <Download :size="15" />导出 JSON
                          </a>
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenuPortal>
                  </DropdownMenuRoot>
                </div>
              </article>
            </section>
          </template>
        </section>
      </div>
      <nav v-if="loaded && (page > 0 || hasNext)" class="lab-pages result-pagination" aria-label="结果分页">
        <div v-if="failedPage !== undefined" class="error" role="alert">
          第 {{ failedPage + 1 }} 页读取失败。{{ error }}
          <button type="button" :disabled="loading" @click="loadResults(failedPage)">重试</button>
        </div>
        <span>第 {{ page + 1 }} 页 · 每页 {{ pageSize }} 份</span>
        <button class="icon-button" title="上一页" aria-label="上一页" :disabled="page === 0 || loading" @click="loadResults(page - 1)"><ChevronLeft :size="16" /></button>
        <button class="icon-button" title="下一页" aria-label="下一页" :disabled="!hasNext || loading" @click="loadResults(page + 1)"><ChevronRight :size="16" /></button>
      </nav>
    <p v-if="canManage && loaded && !contextLoading && !runs.length && results.length" class="help">创建实验运行后即可添加结果。<RouterLink :to="`/projects/${projectId}/runs`">查看实验接入</RouterLink></p>
    <details v-if="artifacts.length" class="project-artifacts"><summary>项目附件 · {{ artifacts.length }}</summary><div class="artifact-list"><a v-for="artifact in artifacts" :key="artifact.id" :href="artifact.mime === 'image/png' || artifact.mime === 'image/jpeg' ? artifact.url : `/api/artifacts/${artifact.id}/content?download=true`" target="_blank" rel="noopener" class="artifact-item"><img v-if="artifact.mime === 'image/png' || artifact.mime === 'image/jpeg'" :src="artifact.url" :alt="artifact.name" loading="lazy" /><Download v-else :size="20" /><span>{{ artifact.name }}<small>{{ (artifact.size / 1024).toFixed(1) }} KiB</small></span></a></div></details>
    </template>
    <ResultComposer v-if="composer" :initial-run-id="runId" :open="true" :project-id="projectId" :runs="runs" :result-id="composer.resultId" @update:open="!$event && (composer = undefined)" @saved="saved" />
    <ResultAggregate v-if="aggregate" :open="true" :result-id="aggregate.resultId" :revision="aggregate.revision" :output-result-id="aggregate.outputResultId" @update:open="!$event && (aggregate = undefined)" @saved="saved" />
    <DialogRoot :open="comparing" @update:open="comparing = $event"><DialogPortal><DialogOverlay class="result-overlay" /><DialogContent class="result-detail-dialog comparison-dialog"><header class="result-detail-heading"><div><DialogTitle class="dialog-title">比较实验结果</DialogTitle><DialogDescription class="visually-hidden">各份结果可独立选择版本，按指标与单位对照。</DialogDescription></div><DialogClose class="icon-button" aria-label="关闭结果比较"><X :size="18" /></DialogClose></header><div class="result-detail-body"><ResultComparison v-if="comparing" :result-ids="selected" /></div></DialogContent></DialogPortal></DialogRoot>
  </main>
</template>
<style scoped>
.empty-summaries, .group-header, .group-toggle, .group-link, .condition-heading, .result-source {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.empty-summaries { flex: none; flex-direction: row; min-height: var(--control-height); cursor: pointer; color: var(--muted); font-weight: 400; }
.empty-summaries:has(input:disabled) { cursor: default; opacity: .6; }
.empty-summaries input, .select-result input { margin: 0; }
.result-pagination .error { flex: 1 0 100%; min-width: 0; }
.comparison-bar {
  position: sticky;
  top: var(--workspace-sticky-offset);
  z-index: 8;
}
.result-group { border-top: 1px solid var(--border); padding-bottom: 16px; }
.group-header { flex-wrap: wrap; gap: 4px 16px; padding: 12px 0; }
.group-header h2, .condition-heading h3 { margin: 0; min-width: 0; }
.group-toggle {
  border: 0;
  max-width: 100%;
  padding: 4px 0;
  background: transparent;
  font: inherit;
  letter-spacing: inherit;
  white-space: normal;
  text-align: left;
}
.group-toggle :deep(svg), .result-source svg { flex-shrink: 0; color: var(--muted); }
.group-toggle:hover, .group-toggle:hover :deep(svg) { color: var(--accent); }
.group-link { margin-left: auto; font-size: 13px; gap: 3px; }
.group-count, .condition-heading > span { color: var(--muted); font-size: 12px; flex: none; }
.group-preview { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; color: var(--muted); margin: 0 0 4px 24px; line-height: 1.65; font-size: 13px; }
.group-preview, .group-toggle span, .condition-heading h3 { overflow-wrap: anywhere; }
.condition-heading { background: var(--canvas); padding: 9px 12px; border-block: 1px solid var(--divider); }
.condition-heading > svg { flex-shrink: 0; color: var(--muted); }
.condition-heading .list-title { color: var(--ink); }
.condition-heading a.list-title:hover { color: var(--accent); }
.condition-heading h3 { font: inherit; }
.condition-heading a, .group-link, .result-title, .result-source { text-decoration: none; }
.result-row {
  display: grid;
  grid-template-columns: 30px minmax(0, 1.8fr) 96px minmax(0, 1fr) 107px 132px;
  gap: 12px;
  align-items: center;
  padding: 10px 6px;
  min-height: 58px;
  scroll-margin-top: calc(var(--workspace-sticky-offset) + 68px);
}
.by-run .result-row { grid-template-columns: 30px minmax(0, 1fr) 96px 107px 132px; }
.result-row + .result-row { border-top: 1px solid var(--divider); }
.result-row:hover { background: #f7fafc; }
.result-row.selected { background: #edf7fa; }
.select-result { align-self: stretch; align-items: center; justify-content: center; cursor: pointer; }
.result-summary { display: flex; gap: 10px; align-items: center; min-width: 0; }
.result-symbol {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 6px;
  color: var(--accent);
  background: #e9f3f7;
}
.result-symbol.table { color: #2b735e; background: #e8f4ed; }
.result-symbol.chart { color: #75518c; background: #f4eef7; }
.result-metadata { display: contents; }
.result-metadata > * { min-width: 0; overflow-wrap: anywhere; }
.result-kind span { margin-left: 4px; }
.result-kind small { display: block; color: var(--accent); }
.result-source { gap: 5px; }
.result-actions { justify-content: flex-end; flex-wrap: nowrap; gap: 0; }
.result-actions :deep(.icon-button) { color: var(--muted); }
.result-actions :deep(.icon-button:hover) { color: var(--accent); background: var(--accent-soft); }
.result-row a:hover, .condition-heading a:hover, .group-link:hover { color: var(--accent); text-decoration: underline; }
@container lab (max-width: 860px) {
  .result-row, .by-run .result-row {
    grid-template-columns: 28px minmax(0, 1fr) auto;
    gap: 3px 8px;
    padding-inline: 0;
  }
  .select-result { grid-row: 1 / 3; }
  .result-summary { grid-column: 2; grid-row: 1; }
  .result-actions { grid-column: 3; grid-row: 1 / 3; }
  .result-metadata { grid-column: 2; grid-row: 2; display: flex; flex-wrap: wrap; gap: 4px 14px; padding-left: 38px; }
  .result-kind small { display: inline; margin-left: 4px; }
}
@container lab (max-width: 600px) {
  .group-header h2 { flex-basis: 100%; }
  .group-count { margin-left: 24px; }
  .group-header { gap: 4px; }
  .result-summary { grid-column: 2 / -1; }
  .result-actions { grid-row: 2; }
  .result-metadata { padding-left: 0; }
  .select-result { align-self: start; min-height: 32px; }
}
@container lab (max-width: 405px) {
  .result-row, .by-run .result-row { grid-template-columns: 24px minmax(0, 1fr) auto; }
  .result-metadata { grid-column: 2 / -1; grid-row: 2; }
  .result-actions { grid-row: 3; }
  .result-summary { gap: 6px; }
  .result-symbol { width: 22px; height: 24px; }
  .result-row { padding-block: 8px 3px; }
}
.project-artifacts { margin-top: var(--section-gap); border-top: 1px solid var(--border); padding-top: var(--space-4); }
.project-artifacts summary { cursor: pointer; font-weight: 500; }
.artifact-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr)); gap: var(--space-3); margin-top: var(--space-4); }
.artifact-item { display: flex; align-items: center; gap: var(--space-3); overflow-wrap: anywhere; padding: var(--space-2); }
.artifact-item img { width: 56px; height: 56px; object-fit: contain; flex-shrink: 0; }
.artifact-item svg { flex-shrink: 0; }
.artifact-item small { display: block; color: var(--muted); font-size: 11px; }
.result-lineage { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
:global(.results-row-menu) { z-index: 120; min-width: 176px; max-width: calc(100vw - 24px); padding: var(--popup-padding); border: 1px solid var(--border); border-radius: var(--popup-radius); background: var(--surface); box-shadow: var(--popup-shadow); }
:global(.results-row-menu-item) { display: flex; align-items: center; gap: var(--menu-item-gap); padding: var(--menu-item-padding); min-height: var(--menu-item-height); border-radius: var(--menu-item-radius); color: var(--ink); font-size: 13px; cursor: pointer; outline: none; text-decoration: none; }
:global(.results-row-menu-item[data-highlighted]) { background: var(--control-hover); }
:global(.result-overlay) { position: fixed; inset: 0; z-index: 110; background: rgb(20 28 36 / 32%); }
:global(.result-detail-dialog) { position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%); z-index: 111; width: min(1320px, calc(100vw - 32px)); max-height: calc(100dvh - 32px); display: flex; flex-direction: column; background: var(--surface); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }
.result-detail-heading { padding: var(--panel-padding); border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; gap: var(--space-4); }
.result-detail-heading h2 { margin: 0; }
.result-detail-heading p { font-size: 13px; color: var(--muted); margin: var(--space-2) 0 0; }
.result-detail-body { padding: var(--panel-padding); overflow: auto; overscroll-behavior: contain; min-height: 0; }
</style>
