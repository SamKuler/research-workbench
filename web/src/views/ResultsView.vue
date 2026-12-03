<script setup lang="ts">
import { ref, watch, onBeforeUnmount, inject, computed } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ChartNoAxesCombined, Plus, Search, Download, X, GitCompareArrows, RefreshCw } from 'lucide-vue-next';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui';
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
const results = ref<Result[]>([]), artifacts = ref<Artifact[]>([]), runs = ref<Run[]>([]), error = ref(''), contextError = ref(''), loading = ref(true), contextLoading = ref(false), loaded = ref(false);
const search = ref(''), appliedSearch = ref(''), kind = ref(''), runId = ref(''), page = ref(0), hasNext = ref(false), selected = ref<string[]>([]), comparing = ref(false), notice = ref('');
const composer = ref<{ resultId?: string }>(), aggregate = ref<{ resultId: string; revision: number; outputResultId?: string }>(), detail = ref<{ resultId: string; revision?: number }>(), detailResult = ref<Result>();
const pageSize = 20;
const role = inject(projectRoleKey), canManage = computed(() => canRun(role?.value));
const kinds = [{ value: '', label: '全部类型' }, { value: 'classification', label: '评估汇总' }, { value: 'metrics', label: '指标' }, { value: 'table', label: '数据表' }, { value: 'chart', label: '图表' }, { value: 'text', label: '文本' }, { value: 'image', label: '图片' }, { value: 'file', label: '文件' }];
const runOptions = computed(() => [{ value: '', label: '全部运行' }, ...runs.value.map(run => ({ value: run.id, label: run.name }))]);
const runNames = computed(() => new Map(runs.value.map(run => [run.id, run.name])));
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
  const params = new URLSearchParams({ project_id: props.projectId, limit: String(pageSize + 1), offset: String(page.value * pageSize) });
  if (kind.value) params.set('kind', kind.value);
  if (runId.value) params.set('run_id', runId.value);
  if (appliedSearch.value.trim()) params.set('search', appliedSearch.value.trim());
  try {
    const data = await api<Result[]>(`/results?${params}`, { signal: listController.signal });
    if (request !== listGeneration) return;
    results.value = data.slice(0, pageSize); hasNext.value = data.length > pageSize; loaded.value = true;
  } catch (reason) { if (request === listGeneration && !(reason instanceof DOMException && reason.name === 'AbortError')) error.value = reason instanceof Error ? reason.message : '读取结果失败'; }
  finally { if (request === listGeneration) loading.value = false; }
}
async function loadContext() {
  const request = ++contextGeneration;
  contextLoading.value = true; contextError.value = '';
  try {
    const [nextRuns, nextArtifacts] = await Promise.all([api<Run[]>(`/runs?project_id=${encodeURIComponent(props.projectId)}`), api<Artifact[]>(`/artifacts?project_id=${encodeURIComponent(props.projectId)}`)]);
    if (request !== contextGeneration) return;
    runs.value = nextRuns; artifacts.value = nextArtifacts;
  } catch (reason) { if (request === contextGeneration) contextError.value = reason instanceof Error ? reason.message : '读取运行和附件失败'; }
  finally { if (request === contextGeneration) contextLoading.value = false; }
}
function filter(value: string, field: 'kind' | 'run') { page.value = 0; if (field === 'kind') kind.value = value; else runId.value = value; }
function toggleSelection(id: string, checked: boolean) { if (checked && selected.value.length < 6) selected.value = [...selected.value, id]; else if (!checked) selected.value = selected.value.filter(value => value !== id); }
function openDetail(resultId: string, revision?: number) {
  detailError.value = ''; detailResult.value = undefined; detail.value = { resultId, revision };
  if (props.itemId) void router.replace({ path: `/projects/${props.projectId}/results/${resultId}`, query: revision ? { revision: String(revision) } : {} });
}
function closeDetail() {
  detail.value = undefined; detailResult.value = undefined; detailError.value = '';
  if (props.itemId) void router.replace(`/projects/${props.projectId}/results`);
}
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
  composer.value = undefined; aggregate.value = undefined;
  void loadResults(); void loadContext(); openDetail(result.id);
}
function editResult(result: Result) { closeDetail(); composer.value = { resultId: result.id }; }
function recalculate(result: Result) { closeDetail(); aggregate.value = { resultId: result.id, revision: result.revision, outputResultId: result.id }; }
function aggregateResult(result: Result) { closeDetail(); aggregate.value = { resultId: result.id, revision: result.revision }; }
watch(search, value => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { page.value = 0; appliedSearch.value = value; }, 300); });
watch(() => props.projectId, () => {
  clearTimeout(searchTimer); search.value = ''; appliedSearch.value = ''; kind.value = ''; runId.value = ''; page.value = 0; results.value = []; runs.value = []; artifacts.value = []; loaded.value = false; selected.value = []; composer.value = undefined; aggregate.value = undefined; detail.value = undefined; detailResult.value = undefined; detailError.value = ''; comparing.value = false; notice.value = '';
  void loadContext();
}, { immediate: true });
watch(() => [props.projectId, props.itemId, route.query.revision], openRouteDetail, { immediate: true });
watch(() => [props.projectId, appliedSearch.value, kind.value, runId.value, page.value], () => loadResults(), { immediate: true });
const timer = setInterval(() => { if (!document.hidden) void loadResults(true); }, 8000);
onBeforeUnmount(() => { clearInterval(timer); listGeneration++; contextGeneration++; listController?.abort(); clearTimeout(searchTimer); });
</script>
<template>
  <section class="page results-page">
    <header class="page-heading"><div><h1>结果与图表</h1></div><div class="heading-actions"><button aria-label="刷新结果" :disabled="loading" @click="loadResults(); loadContext()"><RefreshCw :size="16" /></button><button v-if="canManage" class="primary" :disabled="contextLoading || !runs.length" @click="composer = {}"><Plus :size="17" />添加结果</button></div></header>
    <p v-if="notice" role="status" class="save-notice">{{ notice }} <button class="text-button" @click="notice = ''" aria-label="关闭保存提示"><X :size="14" /></button></p>
    <p v-if="contextError" class="error" role="alert">运行与附件读取失败：{{ contextError }} <button @click="loadContext">重试</button></p>
    <div class="result-filters"><label class="search-field"><span>搜索结果</span><div><Search :size="16" aria-hidden="true" /><input v-model="search" type="search" placeholder="搜索标题或标识" /></div></label><label>类型<AppSelect :model-value="kind" :options="kinds" @update:model-value="filter($event, 'kind')" /></label><label>运行<AppSelect :model-value="runId" :options="runOptions" @update:model-value="filter($event, 'run')" /></label></div>
    <div v-if="selected.length" class="comparison-bar"><span>已选 {{ selected.length }} / 6 份结果</span><button :disabled="selected.length < 2" @click="comparing = true"><GitCompareArrows :size="16" />比较所选</button><button class="text-button" @click="selected = []">清空选择</button></div>
    <p v-if="error" class="error" role="alert">{{ loaded ? '更新失败，当前显示上次读取的结果。' : '' }}{{ error }} <button @click="loadResults(); loadContext()">重试</button></p>
    <PageLoading v-if="loading && !loaded" label="正在读取结果…" />
    <div v-else-if="loaded && !results.length" class="empty"><ChartNoAxesCombined :size="36" /><h2>{{ appliedSearch || kind || runId ? '当前筛选下暂无结果' : '暂无实验结果' }}</h2><p v-if="!appliedSearch && !kind && !runId">通过 SDK 上报，或为已有运行添加结果。</p><button v-if="appliedSearch || kind || runId" @click="search = ''; appliedSearch = ''; kind = ''; runId = ''; page = 0">清除筛选</button><RouterLink v-else-if="!runs.length" class="button" :to="`/projects/${projectId}/runs`">查看实验接入</RouterLink><button v-else-if="canManage" class="primary" @click="composer = {}">添加结果</button></div>
    <div v-else-if="loaded" class="result-list" :aria-busy="loading"><article v-for="result in results" :key="result.id" class="result-row"><input type="checkbox" :checked="selected.includes(result.id)" :disabled="selected.length >= 6 && !selected.includes(result.id)" :aria-label="`选择 ${result.title} 进行比较`" @change="toggleSelection(result.id, ($event.target as HTMLInputElement).checked)" /><div class="result-summary"><button class="result-title" @click="openDetail(result.id)">{{ result.title }}</button><div class="result-meta"><span class="kind-label">{{ kindName(result.kind) }}</span><span>v{{ result.revision }}</span><span>{{ statusNames[result.status] || result.status }}</span><RouterLink :to="`/projects/${projectId}/runs/${result.run_id}`">{{ runNames.get(result.run_id) || '来源运行' }}</RouterLink><span>{{ date(result.created_at) }}</span></div><span class="result-key">{{ result.key }}</span></div><div class="result-actions"><button @click="openDetail(result.id)">查看</button><button v-if="canManage && isEditable(result)" @click="editResult(result)">编辑最新版本</button><button v-if="canManage && result.kind === 'table'" @click="aggregateResult(result)">分组统计</button><button v-if="canManage && result.kind === 'table' && result.source_config.lineage" @click="recalculate(result)">重新计算</button><a class="download-result" :href="`/api/results/${result.id}/export?format=${result.kind === 'table' ? 'csv' : 'json'}&revision=${result.revision}`" :download="`${result.title}-v${result.revision}.${result.kind === 'table' ? 'csv' : 'json'}`" :aria-label="`下载 ${result.title} v${result.revision}`"><Download :size="16" /><span>{{ result.kind === 'table' ? 'CSV' : 'JSON' }}</span></a></div></article></div>
    <nav v-if="loaded && (page > 0 || hasNext)" class="result-pagination" aria-label="结果分页"><span>第 {{ page + 1 }} 页 · 每页 {{ pageSize }} 份</span><button :disabled="page === 0 || loading" @click="page--">上一页</button><button :disabled="!hasNext || loading" @click="page++">下一页</button></nav>
    <p v-if="canManage && loaded && !contextLoading && !runs.length && results.length" class="help">创建实验运行后即可添加结果。<RouterLink :to="`/projects/${projectId}/runs`">查看实验接入</RouterLink></p>
    <details v-if="artifacts.length" class="project-artifacts"><summary>项目附件 · {{ artifacts.length }}</summary><div class="artifact-list"><a v-for="artifact in artifacts" :key="artifact.id" :href="artifact.mime === 'image/png' || artifact.mime === 'image/jpeg' ? artifact.url : `/api/artifacts/${artifact.id}/content?download=true`" target="_blank" rel="noopener" class="artifact-item"><img v-if="artifact.mime === 'image/png' || artifact.mime === 'image/jpeg'" :src="artifact.url" :alt="artifact.name" loading="lazy" /><Download v-else :size="20" /><span>{{ artifact.name }}<small>{{ (artifact.size / 1024).toFixed(1) }} KiB</small></span></a></div></details>
    <ResultComposer v-if="composer" :open="true" :project-id="projectId" :runs="runs" :result-id="composer.resultId" @update:open="!$event && (composer = undefined)" @saved="saved" />
    <ResultAggregate v-if="aggregate" :open="true" :result-id="aggregate.resultId" :revision="aggregate.revision" :output-result-id="aggregate.outputResultId" @update:open="!$event && (aggregate = undefined)" @saved="saved" />
    <DialogRoot :open="!!detail" @update:open="!$event && closeDetail()"><DialogPortal><DialogOverlay class="result-overlay" /><DialogContent class="result-detail-dialog" :aria-describedby="undefined"><header class="result-detail-heading"><div><DialogTitle>结果详情</DialogTitle></div><DialogClose aria-label="关闭结果详情"><X :size="18" /></DialogClose></header><div class="result-detail-body"><p v-if="detailError" class="error" role="alert">{{ detailError }}</p><ResultCard v-if="detail && !detailError" :key="`${detail.resultId}:${detail.revision ?? 'latest'}`" :result-id="detail.resultId" :project-id="projectId" :revision="detail.revision" @loaded="detailResult = $event" /><p v-if="lineage" class="result-lineage">统计来源：<button class="text-button" @click="openDetail(lineage.result_id!, lineage.revision)">查看来源数据表 v{{ lineage.revision }}</button></p><div v-if="detailResult && canManage" class="detail-actions"><button v-if="isEditable(detailResult)" @click="editResult(detailResult)">编辑最新版本</button><button v-if="detailResult.kind === 'table'" @click="aggregateResult(detailResult)">基于 v{{ detailResult.revision }} 分组统计</button><button v-if="detailResult.kind === 'table' && lineage" @click="recalculate(detailResult)">重新计算</button></div></div></DialogContent></DialogPortal></DialogRoot>
    <DialogRoot :open="comparing" @update:open="comparing = $event"><DialogPortal><DialogOverlay class="result-overlay" /><DialogContent class="result-detail-dialog comparison-dialog"><header class="result-detail-heading"><div><DialogTitle>比较实验结果</DialogTitle><DialogDescription>各份结果可独立选择版本，指标按名称与单位对照。</DialogDescription></div><DialogClose aria-label="关闭结果比较"><X :size="18" /></DialogClose></header><div class="result-detail-body"><ResultComparison v-if="comparing" :result-ids="selected" /></div></DialogContent></DialogPortal></DialogRoot>
  </section>
</template>
<style scoped>
.heading-actions { display: flex; gap: var(--control-gap); }.result-filters { display: grid; grid-template-columns: minmax(180px, 1.5fr) minmax(130px, .7fr) minmax(160px, 1fr); gap: var(--space-3); margin-bottom: var(--space-5); }.result-filters label { min-width: 0; }.result-filters .search-field { width: auto; min-width: 0; max-width: none; }.search-field > div { display: flex; position: relative; align-items: center; }.search-field svg { position: absolute; left: 10px; color: var(--muted); }.search-field input { padding-left: 34px; width: 100%; }.comparison-bar { display: flex; flex-wrap: wrap; align-items: center; gap: var(--control-gap); padding-block: var(--space-3); border-block: 1px solid var(--border); margin-bottom: var(--space-3); }.comparison-bar > span { margin-right: auto; font-size: 13px; }.result-list { border-top: 1px solid var(--border); }.result-row { display: flex; align-items: flex-start; gap: var(--space-3); padding: var(--space-4) 0; border-bottom: 1px solid var(--border); }.result-row > input { width: 16px; min-height: 16px; height: 16px; margin: 6px 0 0; flex-shrink: 0; accent-color: var(--accent); }.result-summary { flex: 1; min-width: 0; }.result-title { display: block; max-width: 100%; white-space: normal; line-height: 1.5; background: transparent; border: 0; padding: 0; color: var(--ink); text-align: left; font-size: 15px; font-weight: 600; overflow-wrap: anywhere; }.result-title:hover { color: var(--accent); background: transparent; text-decoration: underline; }.result-meta { display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-3); font-size: 12px; color: var(--muted); margin-top: var(--space-2); }.result-meta a { overflow-wrap: anywhere; }.kind-label { color: var(--ink); }.result-key { display: block; margin-top: var(--space-1); font-size: 11px; color: var(--muted); overflow-wrap: anywhere; }.result-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; align-items: center; gap: var(--space-2); max-width: 440px; }.result-actions button { font-size: 12px; }.download-result { display: inline-flex; gap: var(--space-1); align-items: center; padding: var(--space-2); font-size: 12px; }.result-pagination { display: flex; justify-content: flex-end; align-items: center; gap: var(--control-gap); padding-top: var(--space-4); }.result-pagination span { margin-right: auto; color: var(--muted); font-size: 12px; }.save-notice { display: flex; align-items: center; gap: var(--space-2); color: var(--accent); overflow-wrap: anywhere; }.project-artifacts { margin-top: var(--section-gap); border-top: 1px solid var(--border); padding-top: var(--space-4); }.project-artifacts summary { cursor: pointer; font-weight: 500; }.artifact-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: var(--space-3); margin-top: var(--space-4); }.artifact-item { display: flex; align-items: center; gap: var(--space-3); overflow-wrap: anywhere; padding: var(--space-2); }.artifact-item img { width: 56px; height: 56px; object-fit: contain; flex-shrink: 0; }.artifact-item svg { flex-shrink: 0; }.artifact-item small { display: block; color: var(--muted); font-size: 11px; }.result-overlay { position: fixed; inset: 0; z-index: 110; background: rgb(20 28 36 / 32%); }.result-detail-dialog { position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%); z-index: 111; width: min(980px, calc(100vw - 32px)); max-height: calc(100dvh - 32px); display: flex; flex-direction: column; background: var(--surface); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }.comparison-dialog { width: min(1320px, calc(100vw - 32px)); }.result-detail-heading { padding: var(--panel-padding); border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; gap: var(--space-4); }.result-detail-heading h2 { font-size: 19px; margin: 0; }.result-detail-heading p { font-size: 13px; color: var(--muted); margin: var(--space-2) 0 0; }.result-detail-body { padding: var(--panel-padding); overflow: auto; min-height: 0; }.detail-actions { display: flex; flex-wrap: wrap; gap: var(--control-gap); margin-top: var(--space-4); }.result-lineage { color: var(--muted); font-size: 12px; }
@media(max-width: 760px) { .result-filters { grid-template-columns: 1fr 1fr; }.search-field { grid-column: 1 / -1; }.result-row { flex-wrap: wrap; }.result-summary { flex-basis: calc(100% - 32px); }.result-actions { margin-left: 28px; max-width: none; justify-content: flex-start; }.page-heading { flex-wrap: wrap; }.result-meta { gap: var(--space-1) var(--space-2); } }
</style>
