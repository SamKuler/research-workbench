<script setup lang="ts">
import { useProjectPins } from '../lib/projectPins';
import PinControl from '../components/PinControl.vue';
import PinFeedback from '../components/PinFeedback.vue';
import ReferenceImport from '../components/ReferenceImport.vue';
import { useListState } from '../lib/useListState';
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRouter } from 'vue-router';
import { ArrowLeft, Copy, ExternalLink, Plus, RefreshCw, Save, Search, Trash2 } from 'lucide-vue-next';
import { api, ApiError, date, post, put } from '../lib/api';
import { canEditProject, projectRoleKey } from '../lib/access';
import AppSelect from '../components/ui/AppSelect.vue';
import { readingStatusLabels, referenceCitation, referenceSource } from '../lib/references';
import type { ReadingStatus, Reference, ReferenceFields } from '../lib/references';

const props = defineProps<{ projectId: string; itemId?: string }>();
const pins = useProjectPins(() => props.projectId);
const router = useRouter();
const role = inject(projectRoleKey);
const canEdit = computed(() => canEditProject(role?.value));
const references = ref<Reference[]>([]);
const current = ref<Reference>();
const listElement = ref<HTMLElement>();
const listReady = ref(false);
const listState = useListState('references', () => props.projectId, () => listReady.value && (!props.itemId || !window.matchMedia('(max-width: 700px)').matches), () => window.matchMedia('(max-width: 700px)').matches ? document.scrollingElement as HTMLElement | null : listElement.value ?? null);
const search = ref('');
const status = ref<ReadingStatus | ''>('');
const readingOptions = Object.entries(readingStatusLabels).map(([value, label]) => ({ value: value as ReadingStatus, label }));
const listLoading = ref(false);
const loading = ref(false);
const saving = ref(false);
const deleting = ref(false);
const importOpen = ref(false);
const importBusy = ref(false);
const batchBusy = ref(false);
const selected = ref<string[]>([]);
const batchStatus = ref<ReadingStatus>('read');
const batchFeedback = ref<{ id: string; title: string; status: string; detail?: string }[]>([]);
const exportFormat = ref<'bibtex' | 'ris'>('bibtex');
const exporting = ref(false);
const usages = ref<{ document_id: string; title: string; kind: string; archived: boolean; count: number; citation_versions: number[] }[]>([]);
const usagesError = ref('');
const usagesLoading = ref(false);
const listError = ref('');
const error = ref('');
const message = ref('');
const conflict = ref(false);
const form = ref<HTMLFormElement>();
const freshDraft = () => ({
  title: '', authors: '', year: '' as string | number, venue: '', url: '', doi: '', notes: '',
  reading_status: 'unread' as ReadingStatus,
});
const draft = ref(freshDraft());
const baseline = ref(JSON.stringify(draft.value));
const isNew = computed(() => props.itemId === 'new');
const hasDetail = computed(() => Boolean(props.itemId));
const dirty = computed(() => hasDetail.value && JSON.stringify(draft.value) !== baseline.value);
const busy = computed(() => saving.value || deleting.value || importBusy.value || batchBusy.value);
const filtered = computed(() => {
  const query = search.value.trim().toLocaleLowerCase();
  return references.value.filter((entry) =>
    (!status.value || entry.reading_status === status.value) &&
    (!query || [entry.title, entry.authors, entry.notes].some((text) => text.toLocaleLowerCase().includes(query))),
  ).sort((a, b) => pins.compare('reference', a, b));
});
const selectedEntries = computed(() => references.value.filter(entry => selected.value.includes(entry.id)));
const allVisibleSelected = computed(() => filtered.value.length > 0 && filtered.value.every(entry => selected.value.includes(entry.id)));
const exportUrl = computed(() => `/api/references/export?${new URLSearchParams({ project_id: props.projectId, format: exportFormat.value })}`);
async function downloadReferences(selectedOnly: boolean) {
  if (exporting.value) return;
  const project = props.projectId;
  exporting.value = true;
  listError.value = '';
  try {
    const response = await fetch(`${exportUrl.value}${selectedOnly ? `&ids=${selected.value.join(',')}` : ''}`, { credentials: 'same-origin' });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(typeof body.detail === 'string' ? body.detail : '导出失败，请刷新后重试。');
    }
    const blob = await response.blob();
    if (disposed || props.projectId !== project) return;
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `references.${exportFormat.value === 'bibtex' ? 'bib' : 'ris'}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (e: any) { if (!disposed && props.projectId === project) listError.value = e.message; }
  finally { exporting.value = false; }
}
function toggleVisible() {
  const visible = new Set(filtered.value.map(entry => entry.id));
  selected.value = allVisibleSelected.value ? selected.value.filter(id => !visible.has(id)) : [...new Set([...selected.value, ...visible])];
}
async function runBatch(action: 'trash' | 'reading_status') {
  if (!canEdit.value || busy.value || !selectedEntries.value.length || !canLeave()) return;
  if (action === 'trash' && !window.confirm(`将选中的 ${selectedEntries.value.length} 条文献移入回收站？`)) return;
  const entries = [...selectedEntries.value];
  const project = props.projectId;
  batchBusy.value = true;
  listError.value = '';
  batchFeedback.value = [];
  try {
    const response = await post<{ results: { id: string; status: string; detail?: string; reference?: Reference }[] }>('/references/batch', {
      project_id: project, items: entries.map(entry => ({ id: entry.id, version: entry.version })), action, reading_status: action === 'reading_status' ? batchStatus.value : undefined,
    });
    if (disposed || props.projectId !== project) return;
    batchFeedback.value = response.results.map(item => ({ ...item, title: entries.find(entry => entry.id === item.id)?.title ?? item.id }));
    selected.value = response.results.filter(item => ['conflict', 'error'].includes(item.status)).map(item => item.id);
    const changed = response.results.find(item => item.id === current.value?.id);
    if (changed?.reference) accept(changed.reference);
    if (changed?.status === 'trashed') { accept(); batchBusy.value = false; await navigate(); }
    await loadList();
  } catch (e: any) { if (!disposed && props.projectId === project) listError.value = e.message; }
  finally { batchBusy.value = false; }
}
async function loadUsages(id: string, session: number) {
  usagesLoading.value = true;
  usagesError.value = '';
  try {
    const response = await api<typeof usages.value>(`/references/${id}/usages`);
    if (session === detailSession && !disposed) usages.value = response;
  } catch (e: any) { if (session === detailSession && !disposed) usagesError.value = e.message; }
  finally { if (session === detailSession && !disposed) usagesLoading.value = false; }
}
const fields = computed<ReferenceFields>(() => ({
  ...draft.value,
  title: draft.value.title.trim(),
  authors: draft.value.authors.trim(),
  year: draft.value.year === '' ? null : Number(draft.value.year),
  venue: draft.value.venue.trim(),
  url: draft.value.url.trim(),
  doi: draft.value.doi.trim(),
}));
const citation = computed(() => referenceCitation(fields.value));
const source = computed(() => referenceSource(fields.value));
let detailSession = 0;
let listSession = 0;
let disposed = false;

function accept(entry?: Reference) {
  current.value = entry;
  draft.value = entry ? {
    title: entry.title, authors: entry.authors, year: entry.year ?? '',
    venue: entry.venue, url: entry.url, doi: entry.doi, notes: entry.notes,
    reading_status: entry.reading_status,
  } : freshDraft();
  baseline.value = JSON.stringify(draft.value);
}

async function loadList() {
  const session = ++listSession;
  listLoading.value = true;
  listError.value = '';
  try {
    const entries = await api<Reference[]>(`/references?project_id=${encodeURIComponent(props.projectId)}`);
    if (session === listSession && !disposed) { references.value = entries; selected.value = selected.value.filter(id => entries.some(entry => entry.id === id)); listReady.value = true; }
  } catch (e: any) {
    if (session === listSession && !disposed) listError.value = e.message;
  } finally {
    if (session === listSession && !disposed) listLoading.value = false;
  }
}

async function loadDetail() {
  const session = ++detailSession;
  accept();
  usages.value = [];
  usagesError.value = '';
  usagesLoading.value = false;
  error.value = '';
  message.value = '';
  conflict.value = false;
  const id = props.itemId;
  loading.value = Boolean(id && id !== 'new');
  if (!id || id === 'new') return;
  try {
    const entry = await api<Reference>(`/references/${encodeURIComponent(id)}`);
    if (session !== detailSession || disposed) return;
    if (entry.project_id !== props.projectId) throw new Error('这条文献属于其他项目，请从对应项目打开。');
    accept(entry);
    void loadUsages(entry.id, session);
  } catch (e: any) {
    if (session === detailSession && !disposed) error.value = e.message;
  } finally {
    if (session === detailSession && !disposed) loading.value = false;
  }
}

watch(() => props.projectId, () => {
  references.value = [];
  listReady.value = false;
  search.value = listState.filters.value.search ?? '';
  const savedStatus = listState.filters.value.status;
  status.value = savedStatus && savedStatus in readingStatusLabels ? savedStatus as ReadingStatus : '';
  selected.value = [];
  batchFeedback.value = [];
  importOpen.value = false;
  void loadList();
}, { immediate: true });
watch([search, status], () => { listState.setFilters({ search: search.value, status: status.value }); if (listReady.value) listState.resetScroll(); });
watch(() => [props.projectId, props.itemId], loadDetail, { immediate: true, flush: 'sync' });

function canLeave() {
  if (busy.value) {
    message.value = '正在处理文献，请稍候。';
    return false;
  }
  return !dirty.value || window.confirm('当前文献有尚未保存的修改。确定离开并丢弃这些修改？');
}

function navigate(id?: string) {
  listState.captureScroll();
  return router.push(`/projects/${props.projectId}/references${id ? `/${id}` : ''}`);
}

async function reloadDetail() {
  if (canLeave()) await loadDetail();
}

async function save() {
  if (!canEdit.value || busy.value || (!current.value && !isNew.value) || (current.value && !dirty.value)) return;
  if (!form.value?.reportValidity()) return;
  if (!fields.value.title) {
    error.value = '请填写论文标题。';
    return;
  }
  if (fields.value.url && !/^https?:\/\//i.test(fields.value.url)) {
    error.value = '来源链接请使用 http:// 或 https:// 开头的地址。';
    return;
  }
  const session = detailSession;
  saving.value = true;
  error.value = '';
  message.value = '';
  try {
    const entry = current.value
      ? await put<Reference>(`/references/${current.value.id}`, { ...fields.value, version: current.value.version })
      : await post<Reference>('/references', { ...fields.value, project_id: props.projectId });
    if (session !== detailSession || disposed) return;
    references.value = [entry, ...references.value.filter((item) => item.id !== entry.id)];
    void loadList();
    const created = isNew.value;
    accept(entry);
    conflict.value = false;
    message.value = '已保存';
    saving.value = false;
    if (created) await navigate(entry.id);
  } catch (e: any) {
    if (session !== detailSession || disposed) return;
    conflict.value = e instanceof ApiError && e.status === 409;
    error.value = conflict.value
      ? '这条文献已被其他人更新。当前草稿已保留，可先复制草稿，再重新载入最新内容。'
      : e.message;
  } finally {
    if (session === detailSession && !disposed) saving.value = false;
  }
}

async function remove() {
  if (!current.value || !canEdit.value || busy.value) return;
  if (!window.confirm(`将“${current.value.title}”及阅读笔记移入回收站？可在回收站恢复。${dirty.value ? '当前草稿也会被丢弃。' : ''}`)) return;
  const session = detailSession;
  const id = current.value.id;
  deleting.value = true;
  error.value = '';
  try {
    await api(`/references/${id}?version=${current.value.version}`, { method: 'DELETE' });
    if (session !== detailSession || disposed) return;
    references.value = references.value.filter((entry) => entry.id !== id);
    void loadList();
    accept();
    deleting.value = false;
    await navigate();
  } catch (e: any) {
    if (session === detailSession && !disposed) error.value = e.message;
  } finally {
    if (session === detailSession && !disposed) deleting.value = false;
  }
}

async function copy(text: string, success: string) {
  const session = detailSession;
  try {
    await navigator.clipboard.writeText(text);
    if (session === detailSession && !disposed) message.value = success;
  } catch {
    if (session === detailSession && !disposed) {
      message.value = '剪贴板暂时不可用，请选中文字后手动复制。';
    }
  }
}
function copyDraft() {
  return copy([
    `标题：${draft.value.title}`, `作者：${draft.value.authors}`, `年份：${draft.value.year}`,
    `发表来源：${draft.value.venue}`, `链接：${draft.value.url}`, `DOI：${draft.value.doi}`,
    `阅读状态：${readingStatusLabels[draft.value.reading_status]}`, `阅读笔记：\n${draft.value.notes}`,
  ].join('\n'), '草稿已复制');
}
function beforeUnload(event: BeforeUnloadEvent) {
  if (dirty.value || busy.value) { event.preventDefault(); event.returnValue = ''; }
}
function keyboard(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's' && hasDetail.value && canEdit.value) {
    event.preventDefault();
    void save();
  }
}
onMounted(() => {
  window.addEventListener('beforeunload', beforeUnload);
  window.addEventListener('keydown', keyboard);
});
onBeforeUnmount(() => {
  disposed = true;
  detailSession++;
  listSession++;
  window.removeEventListener('beforeunload', beforeUnload);
  window.removeEventListener('keydown', keyboard);
});
onBeforeRouteUpdate((to, from) =>
  to.params.itemId === from.params.itemId && to.params.projectId === from.params.projectId ? true : canLeave(),
);
onBeforeRouteLeave(canLeave);
</script>

<template>
  <section class="page references-page" :class="{ importing: importOpen, 'has-detail': hasDetail }">
    <header class="page-heading reference-heading">
      <div><h1>文献库</h1><PinFeedback /></div>
      <div class="reference-heading-actions"><button v-if="canEdit" :disabled="busy" @click="importOpen = !importOpen">{{ importOpen ? '收起导入' : '导入文献' }}</button><button v-if="canEdit" class="primary" :disabled="busy || isNew" @click="navigate('new')">
        <Plus :size="16" />添加文献
      </button></div>
    </header>
    <ReferenceImport v-if="importOpen && canEdit" :key="projectId" :project-id="projectId" @busy="importBusy = $event" @imported="loadList" />
    <div class="reference-workspace" :class="{ 'has-detail': hasDetail }">
      <section ref="listElement" class="reference-list" aria-label="文献列表">
        <div class="reference-filters">
          <label class="reference-search"><span class="sr-label">搜索标题、作者或笔记</span><Search :size="16" aria-hidden="true" /><input v-model="search" type="search" placeholder="搜索标题、作者或笔记" /></label>
          <label class="reference-status"><span class="sr-label">阅读状态</span><AppSelect v-model="status" aria-label="阅读状态" :options="[{ value: '', label: '全部状态' }, ...readingOptions]" /></label>
        </div>
        <div class="reference-export"><AppSelect v-model="exportFormat" aria-label="导出格式" :options="[{value:'bibtex', label:'BibTeX'}, {value:'ris', label:'RIS'}]" /><button class="text-button" :disabled="exporting" @click="downloadReferences(false)">导出全部</button><button v-if="selected.length" class="text-button" :disabled="exporting" @click="downloadReferences(true)">导出选中 {{ selected.length }} 条</button></div>
        <div v-if="references.length" class="batch-controls">
          <label class="select-visible"><input type="checkbox" :checked="allVisibleSelected" :disabled="busy || !filtered.length" @change="toggleVisible" />选择筛选结果</label><span v-if="selected.length" class="muted">已选 {{ selected.length }} 条</span>
          <template v-if="selected.length && canEdit"><AppSelect v-model="batchStatus" aria-label="批量阅读状态" :disabled="busy" :options="readingOptions" /><button :disabled="busy" @click="runBatch('reading_status')">设置状态</button><button :disabled="busy" @click="runBatch('trash')">移入回收站</button></template>
          <button v-if="selected.length" class="text-button" :disabled="busy" @click="selected = []">清空选择</button>
        </div>
        <div v-if="batchFeedback.length" class="batch-results" role="status"><p>{{ batchFeedback.filter(item => ['updated','trashed'].includes(item.status)).length }} 条操作成功，{{ batchFeedback.filter(item => ['conflict','error'].includes(item.status)).length }} 条需要处理。</p><ul><li v-for="item in batchFeedback.filter(item => ['conflict','error'].includes(item.status))" :key="item.id">{{ item.title }}：{{ item.detail }}</li></ul></div>
        <div class="list-caption"><span>{{ filtered.length }} 篇文献<span v-if="search || status"> · 共 {{ references.length }} 篇</span></span><button class="icon-button" aria-label="刷新文献列表" :disabled="listLoading || busy" @click="pins.refresh(); loadList()"><RefreshCw :size="15" /></button></div>
        <div v-if="listError" class="error" role="alert">{{ listError }} <button class="text-button" @click="pins.refresh(); loadList()">重试</button></div>
        <p v-if="listLoading && !references.length" class="reference-empty" role="status">正在加载文献…</p>
        <p v-else-if="!filtered.length && !listError" class="reference-empty">{{ search || status ? '没有匹配的文献，试试其他关键词或阅读状态。' : '暂无文献。' }}</p>
        <ul v-else class="reference-rows">
          <li v-for="entry in filtered" :key="entry.id" :class="{ 'is-selected': entry.id === itemId }">
            <input v-model="selected" class="row-checkbox" type="checkbox" :value="entry.id" :aria-label="`选择 ${entry.title}`" :disabled="busy" />
            <PinControl kind="reference" :resource-id="entry.id" :title="entry.title" />
            <button class="reference-row" :class="{ selected: entry.id === itemId }" :aria-current="entry.id === itemId ? 'page' : undefined" :disabled="busy" @click="navigate(entry.id)">
              <strong>{{ entry.title }}</strong>
              <span class="reference-authors">{{ entry.authors || '作者待补充' }}</span>
              <span class="reference-meta"><span>{{ [entry.year, entry.venue].filter(Boolean).join(' · ') || '发表信息待补充' }}</span><span class="reading-state">{{ readingStatusLabels[entry.reading_status] }}</span></span>
            </button>
          </li>
        </ul>
      </section>
      <section class="reference-detail" aria-label="文献详情">
        <template v-if="hasDetail">
          <div class="detail-toolbar"><button class="text-button" :disabled="busy" @click="navigate()"><ArrowLeft :size="16" />返回列表</button><span v-if="current" class="muted">更新于 {{ date(current.updated_at) }}</span><PinControl v-if="current" kind="reference" :resource-id="current.id" :title="current.title" /></div>
          <p v-if="loading" class="reference-empty" role="status">正在加载文献详情…</p>
          <div v-if="error" class="error" role="alert">{{ error }}<div v-if="conflict" class="conflict-actions"><button @click="copyDraft"><Copy :size="15" />复制草稿</button><button @click="reloadDetail"><RefreshCw :size="15" />重新载入</button></div><button v-else-if="!current && !isNew && !loading" class="text-button" @click="reloadDetail">重试</button></div>
          <template v-if="!loading && (current || isNew)">
            <div class="detail-title"><h2>{{ isNew ? '添加文献' : '文献信息' }}</h2><span v-if="dirty || !canEdit" class="muted">{{ canEdit ? '有未保存的修改' : '只读' }}</span></div>
            <form v-if="canEdit" ref="form" class="reference-form" @submit.prevent="save" @input="message = ''" @change="message = ''">
              <fieldset :disabled="busy">
                <label>论文标题 <span class="required">必填</span><textarea v-model="draft.title" required maxlength="300" rows="2" placeholder="填写论文原始标题" /></label>
                <label>作者<input v-model="draft.authors" maxlength="100000" placeholder="按论文署名顺序填写" /></label>
                <div class="reference-form-grid"><label>年份<input v-model="draft.year" type="number" min="1" max="9999" step="1" placeholder="如 2026" /></label><label>阅读状态<AppSelect v-model="draft.reading_status" :disabled="busy" :options="readingOptions" /></label></div>
                <label>期刊 / 会议<input v-model="draft.venue" maxlength="100000" placeholder="期刊、会议或预印本平台" /></label>
                <label>来源链接<input v-model="draft.url" type="url" maxlength="2083" placeholder="https://…" /></label>
                <label>DOI<input v-model="draft.doi" maxlength="100000" placeholder="10.… 或 DOI 链接" /></label>
                <label class="notes-label">阅读笔记<textarea v-model="draft.notes" maxlength="100000" rows="9" placeholder="研究问题、方法、主要结论，以及与当前项目的联系" /></label>
              </fieldset>
              <div class="form-footer"><button class="primary" type="submit" :disabled="busy || (!dirty && !isNew)"><Save :size="16" />{{ saving ? '保存中…' : '保存文献' }}</button><button v-if="current" class="delete-reference" type="button" :disabled="busy" @click="remove"><Trash2 :size="15" />{{ deleting ? '正在移入…' : '移入回收站' }}</button></div>
            </form>
            <div v-else-if="current" class="reference-readonly"><h3>{{ current.title }}</h3><p>{{ current.authors || '作者待补充' }}</p><p class="muted">{{ [current.year, current.venue, readingStatusLabels[current.reading_status]].filter(Boolean).join(' · ') }}</p><h3 class="notes-heading">阅读笔记</h3><p class="readonly-notes">{{ current.notes || '暂无阅读笔记。' }}</p></div>
            <p v-else class="reference-empty">当前项目角色可查看文献，请联系项目管理员添加条目。</p>
            <section v-if="current || canEdit" class="citation-section" aria-label="引用文本">
              <div class="citation-heading"><h3>引用文本</h3><a v-if="source" :href="source" target="_blank" rel="noopener noreferrer"><ExternalLink :size="14" />打开来源</a></div>
              <p v-if="draft.title.trim()" class="citation-text">{{ citation }}</p><p v-else class="muted">填写论文信息后生成引用文本。</p>
              <button :disabled="!draft.title.trim()" @click="copy(citation, '引用已复制')"><Copy :size="15" />复制引用</button>
            </section>
            <section v-if="current" class="citation-section" aria-label="引用位置">
              <h3>引用位置</h3><p v-if="usagesLoading" class="muted">正在加载引用位置…</p><p v-else-if="usagesError" class="error">{{ usagesError }} <button @click="loadUsages(current.id, detailSession)">重试</button></p>
              <ul v-else-if="usages.length" class="usage-list"><li v-for="usage in usages" :key="usage.document_id"><RouterLink :to="`/projects/${projectId}/materials/${usage.kind}/${usage.document_id}`">{{ usage.title }}</RouterLink><span class="muted"> · {{ usage.count }} 处 · v{{ usage.citation_versions.join(' / v') }}{{ usage.archived ? ' · 已归档' : '' }}</span></li></ul>
              <p v-else class="muted">当前项目尚无材料引用这条文献。</p>
            </section>
          </template>
          <p v-if="message" class="reference-message" role="status">{{ message }}</p>
        </template>
        <p v-else class="reference-empty detail-empty">选择一篇文献。</p>
      </section>
    </div>
  </section>
</template>

<style scoped>
.reference-heading-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.reference-export, .batch-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 12px; font-size: 12px; }
.reference-export :deep(.app-select-trigger), .batch-controls :deep(.app-select-trigger) { width: 100px; }
.reference-export a { font-size: 12px; }
.select-visible { display: inline-flex; flex-direction: row; align-items: center; gap: 5px; margin: 0; font-size: 12px; }
.select-visible input, .row-checkbox { width: 15px; height: 15px; flex: 0 0 15px; }
.row-checkbox { margin: 18px 2px 0 0; }
.batch-controls button { font-size: 12px; padding: 5px 8px; }
.batch-results { font-size: 12px; line-height: 1.7; overflow-wrap: anywhere; }
.usage-list { padding-left: 18px; font-size: 13px; line-height: 1.9; overflow-wrap: anywhere; }
.reference-heading { margin-bottom: var(--space-6); }
.reference-heading p { margin-bottom: 0; font-size: 13px; }
.reference-workspace { display: grid; grid-template-columns: minmax(260px, 0.85fr) minmax(320px, 1.15fr); border-top: 1px solid var(--border); }
.reference-list { min-width: 0; padding: var(--space-6) var(--space-6) var(--space-6) 0; }
.reference-filters { display: flex; gap: 8px; }
.reference-search { position: relative; flex: 1; min-width: 0; }
.reference-search svg { position: absolute; top: 50%; left: 10px; transform: translateY(-50%); pointer-events: none; color: var(--muted); }
.reference-search input { padding-left: 33px; min-width: 0; font-size: 13px; }
.reference-status { width: 112px; flex-shrink: 0; }
.sr-label { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.list-caption { display: flex; justify-content: space-between; align-items: center; margin: var(--space-3) 0 var(--space-1); color: var(--muted); font-size: 12px; }
.reference-rows { list-style: none; padding: 0; margin: 0; }
.reference-rows li { display: flex; align-items: flex-start; gap: 4px; border-bottom: 1px solid var(--border); padding: 0 8px; transition: background-color 120ms ease; }
.reference-rows li:hover { background: #f3f5f7; }
.reference-rows li.is-selected { background: #e8f0f4; }
.reference-rows li > :deep(.pin-control), .reference-rows li > :deep(.pin-indicator) { margin-top: 11px; }
.reference-row { min-width: 0; flex: 1; display: flex; flex-direction: column; align-items: stretch; width: 100%; gap: 6px; border: 0; border-radius: 0; padding: var(--space-4) var(--space-2); text-align: left; white-space: normal; background: transparent; font-weight: 400; }
.reference-row:hover { background: transparent; border-color: transparent; }
.reference-row.selected { background: transparent; }
.reference-row strong { font-size: 14px; line-height: 1.55; font-weight: 600; overflow-wrap: anywhere; }
.reference-authors { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
.reference-meta { display: flex; justify-content: space-between; align-items: baseline; gap: var(--control-gap); color: var(--muted); font-size: 12px; }
.reference-meta > :first-child { overflow-wrap: anywhere; }
.reading-state { flex-shrink: 0; }
.reference-detail { min-width: 0; border-left: 1px solid var(--border); padding: var(--space-6) 0 var(--space-6) var(--space-6); }
.detail-toolbar { display: flex; align-items: center; gap: var(--control-gap); margin-bottom: var(--space-6); font-size: 12px; }
.detail-toolbar button { font-size: 12px; }
.detail-toolbar > .muted { margin-left: auto; }
.detail-title { display: flex; justify-content: space-between; gap: var(--control-gap); align-items: baseline; margin-bottom: var(--space-6); }
.detail-title h2 { margin: 0; font-size: 17px; }
.detail-title > span { font-size: 12px; }
.reference-form fieldset { display: grid; gap: var(--form-gap); padding: 0; margin: 0; border: 0; min-width: 0; }
.reference-form label { position: relative; }
.reference-form input, .reference-form textarea { font-size: 14px; }
.reference-form fieldset:disabled { opacity: 0.7; }
.required { position: absolute; top: 0; right: 0; color: var(--muted); font-weight: 400; font-size: 12px; }
.reference-form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-4); }
.notes-label { margin-top: var(--space-2); }
.notes-label textarea { line-height: 1.8; }
.form-footer { display: flex; align-items: center; flex-wrap: wrap; gap: var(--control-gap); margin-top: var(--space-5); padding-top: var(--space-4); border-top: 1px solid var(--border); }
.form-footer .primary { min-width: 112px; }
.delete-reference { margin-left: auto; color: var(--danger); border-color: transparent; background: transparent; }
.delete-reference:hover:not(:disabled) { background: #fdf1f2; border-color: transparent; }
.citation-section { margin-top: var(--section-gap); padding-top: var(--space-6); border-top: 1px solid var(--border); }
.citation-heading { display: flex; align-items: baseline; justify-content: space-between; gap: var(--control-gap); }
.citation-heading h3 { font-size: 14px; font-weight: 500; }
.citation-heading a { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; text-decoration: none; }
.citation-text { font-size: 13px; line-height: 1.8; overflow-wrap: anywhere; user-select: text; }
.citation-section > .muted { font-size: 13px; }
.citation-section > button { font-size: 12px; }
.reference-empty { padding: 32px 8px; color: var(--muted); font-size: 13px; line-height: 1.8; }
.detail-empty { padding: var(--section-gap) var(--space-3); }
.reference-message { color: var(--accent); margin: 14px 0 0; font-size: 13px; }
.conflict-actions { display: flex; flex-wrap: wrap; gap: var(--control-gap); margin-top: 12px; }
.conflict-actions button { font-size: 12px; }
.reference-detail > .error { margin-bottom: var(--space-6); }
.reference-readonly h3 { font-size: 18px; line-height: 1.65; overflow-wrap: anywhere; }
.reference-readonly p { overflow-wrap: anywhere; }
.reference-readonly .notes-heading { margin-top: 32px; font-size: 14px; }
.readonly-notes { white-space: pre-wrap; line-height: 1.85; font-size: 14px; }
@media (min-width: 701px) {
  .references-page {
    height: calc(100dvh - var(--workspace-header-height));
    display: grid;
    grid-template-rows: auto minmax(0, 1fr);
    overflow: hidden;
  }
  .references-page.importing { grid-template-rows: auto auto minmax(0, 1fr); }
  .reference-workspace { min-height: 0; overflow: hidden; }
  .reference-list, .reference-detail { min-height: 0; overflow-y: auto; overscroll-behavior: contain; }
}
@media (max-width: 1100px) {
  .reference-workspace { grid-template-columns: minmax(230px, 0.8fr) minmax(280px, 1.2fr); }
  .reference-list { padding-right: 16px; }
  .reference-detail { padding-left: var(--space-4); }
  .reference-filters { flex-wrap: wrap; }
  .reference-search { flex-basis: 100%; }
  .reference-status { width: 100%; }
}
@media (max-width: 850px) {
  .reference-rows li > :deep(.pin-control), .reference-rows li > :deep(.pin-indicator) { margin-top: 7px; }
}
@media (max-width: 700px) {
  .references-page.has-detail:not(.importing) .reference-heading { display: none; }
  .reference-workspace { display: block; }
  .references-page.has-detail .reference-workspace { border-top: 0; }
  .reference-list { padding-right: 0; }
  .reference-detail { display: none; border: 0; padding: 0 0 var(--space-4); }
  .has-detail .reference-list { display: none; }
  .has-detail .reference-detail { display: block; }
  .reference-filters { flex-wrap: nowrap; }
  .reference-search { flex-basis: auto; }
  .reference-status { width: 112px; }
  .detail-toolbar { flex-wrap: wrap; border-bottom: 1px solid var(--border); padding-bottom: var(--space-2); margin-bottom: var(--space-4); }
  .detail-toolbar .text-button { min-height: 44px; font-size: 14px; }
  .reference-heading { margin-bottom: var(--space-6); }
}
</style>
