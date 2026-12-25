<script setup lang="ts">
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import MarkdownIt from 'markdown-it';
import { ArrowLeft, ChevronRight, Code, Copy, Link, Pencil, Plus, RefreshCw, Search, Trash2 } from 'lucide-vue-next';
import { api, ApiError, date, money, statusNames } from '../lib/api';
import { projectRoleKey, canEditProject, canRun } from '../lib/access';
import type { Experiment, ExperimentDetail, Run } from '../lib/types';
import PageLoading from '../components/PageLoading.vue';
import ExperimentForm from '../components/ExperimentForm.vue';
import ExperimentSummary from '../components/ExperimentSummary.vue';
import AssignExperimentRuns from '../components/AssignExperimentRuns.vue';
const props = defineProps<{ projectId: string; itemId?: string }>();
const router = useRouter(), role = inject(projectRoleKey);
const canEdit = computed(() => canEditProject(role?.value)), canAssign = computed(() => canRun(role?.value));
const rows = ref<Experiment[]>([]), detail = ref<ExperimentDetail>(), runs = ref<Run[]>([]);
const loading = ref(true), refreshing = ref(false), loaded = ref(false), error = ref(''), runError = ref(''), runsLoading = ref(false), busy = ref(false), notice = ref('');
const search = ref(''), page = ref(0), more = ref(false), formOpen = ref(false), editing = ref<Experiment>(), newParent = ref<Experiment>(), assignOpen = ref(false), showCode = ref(false);
let generation = 0, runGeneration = 0, controller: AbortController | undefined;
const roots = computed(() => rows.value.filter(row => !row.parent_id && (!search.value.trim() || row.title.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()) || rows.value.some(child => child.parent_id === row.id && child.title.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase())))));
const parent = computed(() => rows.value.find(row => row.id === detail.value?.parent_id));
const base = computed(() => `/projects/${props.projectId}`);
const path = (id?: string) => `${base.value}/experiments${id ? '/' + id : ''}`;
const instructions = computed(() => detail.value?.task?.agent_instructions ?? '');
const markdown = new MarkdownIt({ html: false, linkify: false, breaks: true }).disable('image');
const formattedInstructions = computed(() => markdown.render(instructions.value));
const copyStatus = ref('');
watch([() => detail.value?.task?.id, instructions], () => { copyStatus.value = ''; });
async function copyInstructions() {
  const text = instructions.value;
  try {
    await navigator.clipboard.writeText(text);
    copyStatus.value = '已复制到剪贴板';
  } catch {
    copyStatus.value = '复制失败，请手动选中指令复制。';
  }
}
const snippet = computed(() => detail.value?.parent_id ? `from research_workbench import Client

with Client.from_env() as client:
    with client.run(
        project_id=${JSON.stringify(props.projectId)},
        name="seed-1",
        experiment_id=${JSON.stringify(detail.value.id)},
        config={"seed": 1},
    ) as run:
        execute_experiment(run=run, config={"seed": 1})` : '');
async function loadRuns() {
  if (!props.itemId) return;
  const seq = ++runGeneration; runsLoading.value = true; runError.value = '';
  try {
    const data = await api<Run[]>(`/runs?${new URLSearchParams({ project_id: props.projectId, experiment_id: props.itemId, limit: '21', offset: String(page.value * 20) })}`);
    if (seq === runGeneration) { runs.value = data.slice(0,20); more.value = data.length > 20; }
  } catch (cause) { if (seq === runGeneration) { runError.value = cause instanceof Error ? cause.message : '运行读取失败'; if (cause instanceof ApiError && [401,403,404].includes(cause.status)) runs.value = []; } }
  finally { if (seq === runGeneration) runsLoading.value = false; }
}
async function load() {
  const seq = ++generation; controller?.abort(); controller = new AbortController(); refreshing.value = true;
  if (!loaded.value) loading.value = true;
  try {
    const [items, selected] = await Promise.all([api<Experiment[]>(`/experiments?project_id=${props.projectId}`, { signal: controller.signal }), props.itemId ? api<ExperimentDetail>(`/experiments/${props.itemId}`, { signal: controller.signal }) : Promise.resolve(undefined)]);
    if (seq !== generation) return;
    if (selected && selected.project_id !== props.projectId) throw new ApiError(404, '此实验不属于当前项目。');
    rows.value = items; detail.value = selected; loaded.value = true; error.value = '';
    if (selected) await loadRuns();
  } catch (cause) { if (seq === generation && !(cause instanceof DOMException && cause.name === 'AbortError')) { error.value = cause instanceof Error ? cause.message : '实验读取失败'; if (cause instanceof ApiError && [401,403,404].includes(cause.status)) { detail.value = undefined; rows.value = []; runs.value = []; loaded.value = false; } } }
  finally { if (seq === generation) { loading.value = false; refreshing.value = false; } }
}
watch(() => [props.projectId, props.itemId], () => { generation++; runGeneration++; controller?.abort(); loaded.value = false; rows.value = []; detail.value = undefined; runs.value = []; page.value = 0; more.value = false; formOpen.value = assignOpen.value = showCode.value = false; notice.value = ''; void load(); }, { immediate: true });
function openForm(row?: Experiment, parent?: Experiment) { editing.value = row; newParent.value = parent; formOpen.value = true; }
async function saved(row: Experiment) { notice.value = '实验已保存'; if (row.id !== props.itemId) await router.push(path(row.id)); else await load(); }
async function remove() {
  if (!detail.value || busy.value) return;
  const row = detail.value;
  if (!window.confirm(`将「${row.title}」移至回收站？运行、结果和材料引用继续保留。`)) return;
  const seq = generation; busy.value = true; error.value = '';
  try {
    await api(`/experiments/${row.id}?version=${row.version}`, { method: 'DELETE' });
    if (seq === generation) await router.push(path(row.parent_id || undefined));
  } catch (cause) { if (seq === generation) error.value = cause instanceof Error ? cause.message : '移至回收站失败'; }
  finally { busy.value = false; }
}
const timer = setInterval(() => { if (!document.hidden && loaded.value && !refreshing.value && !formOpen.value && !assignOpen.value && !error.value) void load(); }, 10000);
onBeforeUnmount(() => { generation++; runGeneration++; controller?.abort(); clearInterval(timer); });
</script>
<template>
  <section class="page experiments-page">
    <header class="page-heading"><div class="experiment-title"><nav v-if="itemId" aria-label="实验导航"><RouterLink :to="path()"><ArrowLeft :size="15" />全部实验</RouterLink><template v-if="parent"><ChevronRight :size="14" /><RouterLink :to="path(parent.id)">{{ parent.title }}</RouterLink></template></nav><h1>{{ itemId ? detail?.title || '实验' : '实验' }}</h1></div><div class="heading-actions"><button class="icon-button" :disabled="refreshing" aria-label="刷新实验" @click="load"><RefreshCw :size="17" /></button><template v-if="canEdit"><button v-if="detail" @click="openForm(detail)"><Pencil :size="16" />编辑</button><button v-if="!itemId || (detail && !detail.parent_id)" class="primary" @click="openForm(undefined, detail)"><Plus :size="17" />{{ detail ? '新建子实验' : '新建实验' }}</button></template></div></header>
    <p v-if="notice" role="status" class="notice-text">{{ notice }}</p><p v-if="error" class="error" role="alert">{{ error }} <button :disabled="refreshing" @click="load">重试</button></p>
    <PageLoading v-if="loading" label="读取实验…" />
    <template v-else-if="!itemId && loaded"><label class="experiment-search"><Search :size="16" aria-hidden="true" /><input v-model="search" type="search" aria-label="搜索实验" placeholder="搜索实验或子实验" /></label>
      <div v-if="!roots.length" class="experiment-empty"><h2>{{ rows.length ? '没有匹配的实验' : '规划第一个实验' }}</h2><p>{{ rows.length ? '试试其他名称。' : '按数据集、基线或消融条件建立子实验，再关联每次运行。' }}</p><button v-if="canEdit && !rows.length" @click="openForm()"><Plus :size="16" />新建实验</button></div>
      <ul v-else class="experiment-list"><li v-for="row in roots" :key="row.id"><div class="experiment-row-main"><RouterLink class="experiment-name" :to="path(row.id)">{{ row.title }}</RouterLink><p v-if="row.description">{{ row.description }}</p><div class="experiment-row-meta"><span>{{ rows.filter(child => child.parent_id === row.id).length }} 个子实验</span><span>{{ row.summary.runs_total }} 次运行</span><span v-if="row.due_at">截止 {{ date(row.due_at) }}</span></div></div><div class="experiment-row-progress"><span>{{ row.summary.achieved_runs }} / {{ row.summary.target_runs || '—' }} 目标达成</span><progress v-if="row.summary.target_runs" :value="row.summary.achieved_runs" :max="row.summary.target_runs" :aria-label="`${row.title} 完成进度`" /><span>{{ money(row.summary.cost_usd) }}<template v-if="row.summary.cost_cny"> · CN¥{{ row.summary.cost_cny.toFixed(2) }}</template></span><span v-if="row.summary.estimated_cost_usd">另有估算 {{ money(row.summary.estimated_cost_usd) }}</span><span v-if="row.summary.unreported_runs">{{ row.summary.unreported_runs }} 次费用待上报</span></div><RouterLink class="icon-button" :to="path(row.id)" :aria-label="`查看 ${row.title}`"><ChevronRight :size="18" /></RouterLink></li></ul>
      <RouterLink class="unassigned-link" :to="{path: `${base}/runs`, query: {unassigned: 'true'}}">查看未归属运行</RouterLink>
    </template>
    <template v-else-if="detail">
      <p v-if="detail.description" class="experiment-description">{{ detail.description }}</p>
      <div v-if="detail.task_id || detail.milestone_id" class="experiment-links">
        <RouterLink v-if="detail.task" :to="`${base}/tasks/${detail.task.id}`">关联任务 · {{ detail.task.title }}</RouterLink>
        <span v-else-if="detail.task_id" class="help">关联任务已不可用</span>
        <RouterLink v-if="detail.milestone_id" :to="`${base}/roadmap/${detail.milestone_id}`">关联里程碑</RouterLink>
      </div>
      <ExperimentSummary :experiment="detail" />
      <section v-if="detail.task" class="experiment-section" aria-labelledby="agent-instructions">
        <div class="section-heading">
          <h2 id="agent-instructions">Agent 执行指令</h2>
          <div v-if="instructions.trim()" class="section-actions">
            <span v-if="copyStatus" class="help" role="status">{{ copyStatus }}</span>
            <button @click="copyInstructions"><Copy :size="15" />复制指令</button>
          </div>
        </div>
        <div v-if="instructions.trim()" class="agent-instructions" v-html="formattedInstructions"></div>
        <p v-else class="help">关联任务尚未填写执行指令。<RouterLink :to="`${base}/tasks/${detail.task.id}`">查看任务</RouterLink></p>
      </section>
      <section v-if="!detail.parent_id" class="experiment-section"><div class="section-heading"><h2>子实验 <span>{{ detail.children.length }}</span></h2></div><p v-if="!detail.children.length" class="help">添加子实验，分别记录实验条件与运行目标。</p><ul v-else class="experiment-list child-list"><li v-for="child in detail.children" :key="child.id"><div class="experiment-row-main"><RouterLink class="experiment-name" :to="path(child.id)">{{ child.title }}</RouterLink><p v-if="child.description">{{ child.description }}</p><div class="experiment-row-meta"><span>{{ child.summary.running }} 运行中</span><span v-if="child.summary.failed">{{ child.summary.failed }} 失败</span><span v-if="child.due_at">截止 {{ date(child.due_at) }}</span></div></div><div class="experiment-row-progress"><span>{{ child.summary.achieved_runs }} / {{ child.summary.target_runs }} 目标达成</span><progress :value="child.summary.achieved_runs" :max="child.summary.target_runs" :aria-label="`${child.title} 完成进度`" /><span>{{ money(child.summary.cost_usd) }}<template v-if="child.summary.cost_cny"> · CN¥{{ child.summary.cost_cny.toFixed(2) }}</template></span><span v-if="child.summary.estimated_cost_usd">另有估算 {{ money(child.summary.estimated_cost_usd) }}</span><span v-if="child.summary.unreported_runs">{{ child.summary.unreported_runs }} 次费用待上报</span></div><RouterLink class="icon-button" :to="path(child.id)" :aria-label="`查看 ${child.title}`"><ChevronRight :size="18" /></RouterLink></li></ul></section>
      <section class="experiment-section"><div class="section-heading"><h2>运行记录</h2><div class="section-actions"><button v-if="detail.parent_id && canAssign" @click="assignOpen = true"><Link :size="15" />关联已有运行</button><button v-if="detail.parent_id" @click="showCode = !showCode" :aria-expanded="showCode"><Code :size="15" />Python 接入</button><RouterLink :to="{path: `${base}/results`, query: {experiment_id: detail.id}}">结果与对比</RouterLink></div></div>
        <div v-if="showCode" class="experiment-code"><pre><code>{{ snippet }}</code></pre></div>
        <p v-if="runError" class="error" role="alert">{{ runError }} <button @click="loadRuns">重试运行</button></p><PageLoading v-if="runsLoading && !runs.length" label="读取运行…" /><p v-else-if="!runs.length && !runError" class="help">暂无运行。通过 Python SDK 上报，或关联已有运行。</p>
        <ul v-if="runs.length" class="experiment-run-list"><li v-for="run in runs" :key="run.id"><div><RouterLink :to="`${base}/runs/${run.id}`">{{ run.name }}</RouterLink><span>{{ date(run.created_at) }}<template v-if="!detail.parent_id"> · {{ rows.find(row => row.id === run.experiment_id)?.title || '已移至回收站的子实验' }}</template></span></div><span :class="['status',run.is_stale ? 'failed' : run.status]">{{ run.is_stale ? '心跳中断' : statusNames[run.status] }}</span><span class="run-progress">{{ run.completed }} / {{ run.total ?? '—' }}</span><RouterLink class="run-results-link" :to="{path:`${base}/results`,query:{run:run.id}}">结果</RouterLink></li></ul>
        <footer v-if="page || more" class="experiment-pagination"><button :disabled="!page || runsLoading" @click="page--; loadRuns()">上一页</button><span>第 {{ page + 1 }} 页</span><button :disabled="!more || runsLoading" @click="page++; loadRuns()">下一页</button></footer>
      </section>
      <details v-if="Object.keys(detail.config).length" class="experiment-config"><summary>实验配置</summary><pre>{{ JSON.stringify(detail.config,null,2) }}</pre></details>
      <footer v-if="canEdit" class="experiment-footer"><button class="text-button danger" :disabled="busy || (!detail.parent_id && !!detail.children.length)" @click="remove"><Trash2 :size="15" />移至回收站</button><span v-if="!detail.parent_id && detail.children.length">先处理子实验后可移除本实验。</span></footer>
    </template>
    <ExperimentForm :project-id="projectId" v-model:open="formOpen" :experiment="editing" :parent="newParent" @saved="saved" />
    <AssignExperimentRuns v-if="detail?.parent_id" :experiment="detail" v-model:open="assignOpen" @changed="load" />
  </section>
</template>
<style scoped>
.experiment-links { flex-wrap: wrap; overflow-wrap: anywhere; }
.agent-instructions { overflow-wrap: anywhere; line-height: 1.7; font-size: 14px; }
.agent-instructions :deep(:is(h1, h2, h3, h4, h5, h6)) { font-size: 14px; margin: var(--space-4) 0 var(--space-1); font-weight: 600; }
.agent-instructions :deep(p) { margin: 0 0 var(--space-2); }
.agent-instructions :deep(pre) { white-space: pre-wrap; padding: var(--space-3); background: var(--canvas); }
.agent-instructions :deep(code) { font-size: 13px; }
.agent-instructions :deep(table) { display: block; max-width: 100%; overflow-x: auto; }
.experiments-page { min-width: 0; }.experiment-title { min-width: 0; }.experiment-title h1 { overflow-wrap: anywhere; }.experiment-title nav { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin-bottom: var(--space-3); font-size: 12px; }.experiment-title nav a { display: inline-flex; align-items: center; gap: var(--space-2); overflow-wrap: anywhere; }.heading-actions,.section-actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--control-gap); }.experiment-search { display: flex; flex-direction: row; align-items: center; gap: var(--space-2); max-width: 440px; margin-bottom: var(--space-4); }.experiment-search input { width: 100%; }.experiment-list,.experiment-run-list { list-style: none; padding: 0; margin: 0; }.experiment-list > li { display: flex; align-items: center; gap: var(--space-5); border-bottom: 1px solid var(--border); padding-block: var(--space-5); }.experiment-row-main { min-width: 0; flex: 1; }.experiment-name { font-size: 15px; font-weight: 500; overflow-wrap: anywhere; }.experiment-row-main > p { color: var(--muted); font-size: 13px; line-height: 1.6; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; margin: var(--space-2) 0; }.experiment-row-meta { display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-4); color: var(--muted); font-size: 12px; margin-top: var(--space-2); }.experiment-row-progress { display: grid; gap: var(--space-2); width: 165px; flex-shrink: 0; font-variant-numeric: tabular-nums; font-size: 12px; color: var(--muted); }.experiment-row-progress progress { width: 100%; height: 5px; accent-color: var(--accent); }.experiment-list > li > .icon-button { flex-shrink: 0; }.experiment-description { white-space: pre-wrap; overflow-wrap: anywhere; max-width: 75ch; color: var(--muted); line-height: 1.7; }.experiment-links { display: flex; gap: var(--space-4); margin-block: var(--space-4); font-size: 13px; }.experiment-section { margin-top: var(--space-6); }.section-heading { flex-wrap: wrap; }.section-heading h2 { margin: 0; font-size: 16px; }.section-heading h2 span { color: var(--muted); font-weight: 400; font-size: 13px; margin-left: var(--space-2); }.section-actions > a { font-size: 13px; }.experiment-run-list li { display: grid; grid-template-columns: minmax(0,1fr) auto 90px auto; align-items: center; gap: var(--space-4); padding-block: var(--space-4); border-bottom: 1px solid var(--border); }.experiment-run-list li > div { min-width: 0; }.experiment-run-list a { overflow-wrap: anywhere; }.experiment-run-list li > div > span { display: block; color: var(--muted); font-size: 12px; margin-top: var(--space-1); overflow-wrap: anywhere; }.run-progress { font-variant-numeric: tabular-nums; color: var(--muted); font-size: 12px; }.run-results-link { font-size: 13px; }.experiment-pagination { display: flex; gap: var(--space-4); align-items: center; justify-content: end; margin-top: var(--space-4); font-size: 12px; }.experiment-code,.experiment-config pre { background: var(--canvas); border-radius: 6px; padding: var(--space-4); margin-block: var(--space-4); }.experiment-code pre { margin: 0; overflow: auto; }.experiment-code code,.experiment-config pre { font-size: 12px; }.experiment-config { margin-block: var(--space-6); }.experiment-config summary { cursor: pointer; font-size: 13px; }.experiment-config pre { overflow: auto; }.experiment-empty { padding-block: calc(var(--space-6) * 2); }.experiment-empty h2 { font-size: 18px; }.experiment-empty p { color: var(--muted); max-width: 65ch; }.unassigned-link { display: inline-block; margin-top: var(--space-5); font-size: 13px; }.experiment-footer { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-3); border-top: 1px solid var(--border); margin-top: var(--space-6); padding-top: var(--space-4); }.experiment-footer > span { color: var(--muted); font-size: 12px; }.notice-text { color: var(--accent); font-size: 13px; }
@media(max-width: 700px) { .experiment-list > li { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: var(--space-3); }.experiment-row-main { grid-column: 1; grid-row: 1; }.experiment-list > li > .icon-button { grid-column: 2; grid-row: 1; align-self: start; }.experiment-row-progress { width: auto; grid-column: 1 / -1; grid-template-columns: auto minmax(0,1fr); align-items: center; }.experiment-row-progress progress { min-width: 70px; }.experiment-run-list li { grid-template-columns: minmax(0,1fr) auto; gap: var(--space-2) var(--space-3); }.run-progress { grid-column: 1; }.run-results-link { grid-column: 2; justify-self: end; }.section-actions { width: 100%; }.section-heading { gap: var(--space-3); }.experiment-pagination { justify-content: space-between; } }
</style>
