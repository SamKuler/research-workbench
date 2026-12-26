<script setup lang="ts">
import ListToolbar from '../components/ListToolbar.vue';
import PageHeading from '../components/PageHeading.vue';
import { useListState } from '../lib/useListState';
import { useProjectPins } from '../lib/projectPins';
import PinControl from '../components/PinControl.vue';
import PinFeedback from '../components/PinFeedback.vue';
import { computed, inject, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  FileText,
  Presentation,
  History,
  Archive,
  ArchiveRestore,
  ArrowUpRight,
  Pencil,
  Plus,
  RefreshCw,
  Ellipsis,
  Trash2,
  X,
} from 'lucide-vue-next';
import {
  DialogRoot,
  DialogPortal,
  DialogOverlay,
  DialogContent,
  DialogTitle,
  DialogDescription,
  DialogClose,
  DropdownMenuRoot,
  DropdownMenuTrigger,
  DropdownMenuPortal,
  DropdownMenuContent,
  DropdownMenuItem,
} from 'reka-ui';
import { api, ApiError, date, patch, post } from '../lib/api';
import { projectRoleKey, canEditProject, type AccessibleProject } from '../lib/access';
import { materialPath, materialKindLabel } from '../lib/materials';
import type { Document, DocumentSummary } from '../lib/types';
import AppSelect from '../components/ui/AppSelect.vue';
import PageLoading from '../components/PageLoading.vue';
import HistoryPanel from '../components/HistoryPanel.vue';
import DocumentToSlides from '../components/DocumentToSlides.vue';
const props = defineProps<{ projectId: string }>(),
  route = useRoute(),
  router = useRouter();
const emit = defineEmits<{ 'project-updated': [project: AccessibleProject] }>();
const pins = useProjectPins(() => props.projectId);
const accessDenied = ref(false);
const role = inject(projectRoleKey),
  canEdit = computed(() => !accessDenied.value && canEditProject(role?.value));
const documents = ref<DocumentSummary[]>([]),
  loaded = ref(false),
  loading = ref(false),
  error = ref(''),
  notice = ref(''),
  busy = ref(false);
const search = ref(''),
  sort = ref('updated'),
  history = ref<DocumentSummary>(),
  restoreError = ref(''),
  conversion = ref<DocumentSummary>(),
  renaming = ref<DocumentSummary>(),
  renameTitle = ref(''),
  renameError = ref(''),
  renameConflict = ref(false),
  renameInput = ref<HTMLInputElement>();
const kind = ref('all'), archived = ref(false);
const listState = useListState('materials', () => props.projectId, () => loaded.value);
const selected = ref(new Set<string>());
type BatchAction = 'archive' | 'restore' | 'trash';
const batchAction = ref<BatchAction>('archive');
const batchFailures = ref<{ id: string; title: string; message: string }[]>([]);
const batchProgress = ref({ done: 0, total: 0 });
const batchRunning = ref(false);
function readFilters() {
  const saved = listState.filters.value;
  if (['kind', 'archived', 'q', 'sort'].some(key => Object.hasOwn(route.query, key) && route.query[key] !== saved[key])) listState.resetScroll();
  const value = (key: string, fallback: string) => Object.hasOwn(route.query, key)
    ? typeof route.query[key] === 'string' ? route.query[key] as string : fallback
    : saved[key] ?? fallback;
  const nextKind = value('kind', 'all');
  kind.value = ['doc', 'deck'].includes(nextKind) ? nextKind : 'all';
  archived.value = value('archived', '0') === '1';
  search.value = value('q', '');
  sort.value = value('sort', 'updated') === 'title' ? 'title' : 'updated';
}
watch(() => route.query, readFilters);
watch([kind, archived, search, sort], () => {
  const next = { kind: kind.value, archived: archived.value ? '1' : '0', q: search.value, sort: sort.value };
  if (Object.entries(next).some(([key, value]) => key in listState.filters.value && listState.filters.value[key] !== value)) listState.resetScroll();
  listState.setFilters(next);
});
let request = 0;
let disposed = false;
const editing = computed(() => busy.value || Boolean(renaming.value || history.value || conversion.value));
watch(editing, active => {
  if (active && loading.value) {
    request++;
    loading.value = false;
  }
}, { flush: 'sync' });
async function load(refreshAccess = false) {
  const seq = ++request;
  loading.value = true;
  try {
    const [list, project] = await Promise.all([
      api<DocumentSummary[]>(`/documents?project_id=${props.projectId}&include_archived=true&include_content=false`),
      refreshAccess ? api<AccessibleProject>(`/projects/${props.projectId}`) : undefined,
    ]);
    if (seq !== request) return;
    if (project) emit('project-updated', project);
    accessDenied.value = false;
    documents.value = list;
    const ids = new Set(list.map(doc => doc.id));
    for (const id of selected.value) if (!ids.has(id)) selected.value.delete(id);
    batchFailures.value = batchFailures.value.filter(item => ids.has(item.id));
    if (!canEdit.value) clearSelection();
    loaded.value = true;
    error.value = '';
  } catch (e: any) {
    if (seq !== request) return;
    if (e instanceof ApiError && [403, 404].includes(e.status)) {
      accessDenied.value = true;
      documents.value = [];
      loaded.value = false;
      clearSelection();
      notice.value = '';
      error.value = '当前账号已无法访问此项目。';
    } else error.value = e.message;
  } finally {
    if (seq === request) loading.value = false;
  }
}
function refresh() {
  if (document.hidden || loading.value || editing.value) return;
  void pins.refresh();
  void load(true);
}
document.addEventListener('visibilitychange', refresh);
window.addEventListener('focus', refresh);
watch(
  () => props.projectId,
  () => {
    loaded.value = false;
    accessDenied.value = false;
    documents.value = [];
    history.value = undefined;
    conversion.value = undefined;
    renaming.value = undefined;
    renameTitle.value = '';
    renameError.value = '';
    renameConflict.value = false;
    readFilters();
    selected.value = new Set();
    batchFailures.value = [];
    batchProgress.value = { done: 0, total: 0 };
    batchRunning.value = false;
    busy.value = false;
    notice.value = error.value = '';
    void load();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  disposed = true;
  request++;
  document.removeEventListener('visibilitychange', refresh);
  window.removeEventListener('focus', refresh);
});
const filtered = computed(() =>
  documents.value
    .filter(
      (d) =>
        Boolean(d.archived_at) === archived.value &&
        (kind.value === 'all' || d.kind === kind.value) &&
        d.title
          .toLocaleLowerCase()
          .includes(search.value.trim().toLocaleLowerCase()),
    )
    .sort((a, b) =>
      pins.compare('document', a, b) || (sort.value === 'title'
        ? a.title.localeCompare(b.title, 'zh-CN')
        : b.updated_at.localeCompare(a.updated_at)),
    ),
);
const counts = computed(() => ({
  active: documents.value.filter((d) => !d.archived_at).length,
  archived: documents.value.filter((d) => d.archived_at).length,
}));
function setFilters(values: Record<string, string>) {
  return router.replace({ query: { ...route.query, ...values } });
}
async function create(kind: Document['kind']) {
  if (!canEdit.value || busy.value) return;
  const projectId = props.projectId;
  busy.value = true;
  error.value = '';
  try {
    const doc = await post<Document>('/documents', {
      project_id: projectId,
      kind,
      title: kind === 'doc' ? '未命名研究文档' : '未命名演示稿',
    });
    if (disposed || props.projectId !== projectId) return;
    await router.push({
      path: materialPath(projectId, doc.id, doc.kind),
      query: { new: '1' },
    });
  } catch (e: any) {
    if (!disposed && props.projectId === projectId) error.value = e.message;
  } finally {
    if (!disposed && props.projectId === projectId) busy.value = false;
  }
}
function open(doc: DocumentSummary) {
  return router.push(materialPath(props.projectId, doc.id, doc.kind));
}
const selectedDocuments = computed(() => documents.value.filter(doc => selected.value.has(doc.id)));
const allVisibleSelected = computed(() => filtered.value.length > 0 && filtered.value.every(doc => selected.value.has(doc.id)));
function toggleSelection(id: string) {
  if (busy.value) return;
  if (selected.value.has(id)) selected.value.delete(id);
  else selected.value.add(id);
}
function toggleVisible() {
  if (busy.value) return;
  if (allVisibleSelected.value) filtered.value.forEach(doc => selected.value.delete(doc.id));
  else filtered.value.forEach(doc => selected.value.add(doc.id));
}
function clearSelection() { selected.value = new Set(); batchFailures.value = []; }
async function runBatch(action: BatchAction, items: DocumentSummary[], refresh = false) {
  if (!canEdit.value || busy.value || !items.length) return;
  const targets = items.map(doc => ({ ...doc }));
  const verb = action === 'trash' ? '移入回收站' : action === 'archive' ? '归档' : '恢复归档';
  const detail = action === 'trash' ? '内容、历史版本和评论会保留，可在回收站恢复。'
    : action === 'archive' ? '内容与历史版本会保留，可随时恢复。' : '材料将返回当前材料列表。';
  if (!window.confirm(`将选中的 ${targets.length} 份材料${verb}？${detail}`)) return;
  const projectId = props.projectId;
  busy.value = batchRunning.value = true;
  batchAction.value = action;
  batchProgress.value = { done: 0, total: targets.length };
  batchFailures.value = [];
  error.value = notice.value = '';
  let succeeded = 0;
  try {
    for (const original of targets) {
      if (disposed || props.projectId !== projectId || !canEdit.value) break;
      try {
        // A retry reads the current version before requesting a new mutation.
        const doc = refresh ? await api<Document>(`/documents/${original.id}`) : original;
        if (disposed || props.projectId !== projectId || !canEdit.value) break;
        if (action === 'trash') {
          await api(`/documents/${doc.id}?version=${doc.version}`, { method: 'DELETE' });
          if (disposed || props.projectId !== projectId) return;
          documents.value = documents.value.filter(item => item.id !== doc.id);
        } else {
          const saved = await patch<Document>(`/documents/${doc.id}/archive`, { archived: action === 'archive', version: doc.version });
          if (disposed || props.projectId !== projectId) return;
          documents.value = documents.value.map(item => item.id === saved.id ? saved : item);
        }
        if (history.value?.id === doc.id) history.value = undefined;
        if (conversion.value?.id === doc.id) conversion.value = undefined;
        if (renaming.value?.id === doc.id) renaming.value = undefined;
        selected.value.delete(doc.id);
        succeeded++;
      } catch (cause) {
        if (disposed || props.projectId !== projectId) return;
        selected.value.add(original.id);
        batchFailures.value.push({ id: original.id, title: original.title,
          message: cause instanceof ApiError && cause.status === 409 ? '材料已有更新，重试将读取最新版本。'
            : cause instanceof Error ? cause.message : '操作失败，请重试。' });
      }
      batchProgress.value.done++;
    }
    if (!disposed && props.projectId === projectId)
      notice.value = `已${verb} ${succeeded} 份材料${batchFailures.value.length ? `，${batchFailures.value.length} 份处理失败。` : '。'}`;
  } finally {
    if (!disposed && props.projectId === projectId) busy.value = batchRunning.value = false;
  }
}
function retryBatch() {
  const ids = new Set(batchFailures.value.map(item => item.id));
  return runBatch(batchAction.value, documents.value.filter(doc => ids.has(doc.id)), true);
}
function archive(doc: DocumentSummary) { return runBatch(doc.archived_at ? 'restore' : 'archive', [doc]); }
function remove(doc: DocumentSummary) { return runBatch('trash', [doc]); }
async function restore(version: number) {
  const doc = history.value;
  if (!doc || !canEdit.value || doc.archived_at || busy.value) return;
  if (
    !confirm(
      `将「${doc.title}」恢复到 v${version}？会生成新版本并保留所有历史。`,
    )
  )
    return;
  busy.value = true;
  restoreError.value = '';
  try {
    const saved = await post<Document>(`/documents/${doc.id}/restore`, {
      source_version: version,
      version: doc.version,
    });
    documents.value = documents.value.map((d) =>
      d.id === saved.id ? saved : d,
    );
    history.value = undefined;
    notice.value = `已恢复为新版本 v${saved.version}。`;
  } catch (e: any) {
    restoreError.value =
      e instanceof ApiError && e.status === 409
        ? '材料已有更新，关闭历史并刷新后重试。'
        : e.message;
  } finally {
    busy.value = false;
  }
}
function openHistory(doc: DocumentSummary) {
  restoreError.value = '';
  history.value = doc;
}
function openRename(doc: DocumentSummary) {
  if (!canEdit.value || doc.archived_at || busy.value) return;
  renaming.value = doc;
  renameTitle.value = doc.title;
  renameError.value = '';
  renameConflict.value = false;
}
function closeRename() {
  if (busy.value) return;
  renaming.value = undefined;
  renameError.value = '';
  renameConflict.value = false;
}
function focusRenameInput() {
  void nextTick(() => {
    renameInput.value?.focus();
    renameInput.value?.select();
  });
}
function removeMissingRenameTarget(id: string) {
  documents.value = documents.value.filter((d) => d.id !== id);
  selected.value.delete(id);
  if (history.value?.id === id) history.value = undefined;
  if (conversion.value?.id === id) conversion.value = undefined;
  renaming.value = undefined;
  renameError.value = '';
  renameConflict.value = false;
  notice.value = '材料已删除，已从列表移除。';
}
async function refreshRenameTarget() {
  const target = renaming.value;
  if (!target || busy.value) return;
  const projectId = props.projectId;
  busy.value = true;
  try {
    const latest = await api<Document>(`/documents/${target.id}`);
    if (disposed || props.projectId !== projectId) return;
    documents.value = documents.value.map((d) => (d.id === latest.id ? latest : d));
    if (latest.archived_at) {
      renaming.value = undefined;
      renameError.value = '';
      renameConflict.value = false;
      notice.value = '材料已归档，请恢复归档后再重命名。';
      return;
    }
    renaming.value = latest;
    renameConflict.value = false;
    renameError.value = '';
  } catch (e: any) {
    if (disposed || props.projectId !== projectId) return;
    if (e instanceof ApiError && e.status === 404) {
      removeMissingRenameTarget(target.id);
      return;
    }
    renameError.value = e.message || '读取最新版本失败，请重试。';
  } finally {
    if (!disposed && props.projectId === projectId) busy.value = false;
  }
}
async function submitRename() {
  const target = renaming.value;
  const trimmed = renameTitle.value.trim();
  if (!target || !canEdit.value || target.archived_at || busy.value) return;
  if (!trimmed) {
    renameError.value = '请输入材料标题。';
    return;
  }
  if (trimmed === target.title) {
    closeRename();
    return;
  }
  const projectId = props.projectId;
  busy.value = true;
  renameError.value = '';
  renameConflict.value = false;
  try {
    const saved = await patch<Document>(`/documents/${target.id}`, {
      title: trimmed,
      version: target.version,
    });
    if (disposed || props.projectId !== projectId) return;
    documents.value = documents.value.map((d) => (d.id === saved.id ? saved : d));
    if (history.value?.id === saved.id) history.value = saved;
    if (conversion.value?.id === saved.id) conversion.value = saved;
    renaming.value = undefined;
    notice.value = `已重命名为「${saved.title}」。`;
  } catch (e: any) {
    if (disposed || props.projectId !== projectId) return;
    if (e instanceof ApiError && e.status === 404) {
      removeMissingRenameTarget(target.id);
      return;
    }
    renameConflict.value = e instanceof ApiError && e.status === 409;
    renameError.value = renameConflict.value
      ? '材料已有更新，请刷新最新版本后重试。'
      : e instanceof Error
        ? e.message
        : '重命名失败，请重试。';
  } finally {
    if (!disposed && props.projectId === projectId) busy.value = false;
  }
}
function generated(doc: Document) {
  conversion.value = undefined;
  return open(doc);
}
</script>
<template>
  <main class="page materials-page">
    <PageHeading title="研究材料">
      <button class="icon-button" :disabled="loading || editing" aria-label="刷新研究材料" title="刷新研究材料" @click="refresh"><RefreshCw :size="17" /></button>
      <DropdownMenuRoot v-if="canEdit"
        ><DropdownMenuTrigger class="primary" :disabled="busy"
          ><Plus :size="16" />新建材料</DropdownMenuTrigger
        ><DropdownMenuPortal
          ><DropdownMenuContent
            as-child
            align="end"
            :side-offset="6"
            :collision-padding="10"
            ><div class="material-create-menu">
              <DropdownMenuItem
                class="material-create-item"
                @select="create('doc')"
                ><FileText :size="17" />
                <strong>文档</strong></DropdownMenuItem
              ><DropdownMenuItem
                class="material-create-item"
                @select="create('deck')"
                ><Presentation :size="17" />
                <strong>演示稿</strong></DropdownMenuItem
              >
            </div></DropdownMenuContent
          ></DropdownMenuPortal
        ></DropdownMenuRoot
      >
    </PageHeading>
    <PinFeedback />
    <p v-if="error" class="error" role="alert">
      {{ error }} <button :disabled="loading || editing" @click="refresh">刷新</button>
    </p>
    <p v-if="notice" class="help" role="status">{{ notice }}</p>
    <ListToolbar v-model="search" label="搜索研究材料" placeholder="搜索标题"
      :active="kind !== 'all' || sort !== 'updated'" @update:model-value="setFilters({ q: $event })"
      @clear="setFilters({ q: '', kind: 'all', sort: 'updated' })">
      <AppSelect :model-value="kind" aria-label="材料类型" :class="{ 'is-filtered': kind !== 'all' }"
        :options="[{ value: 'all', label: '全部类型' }, { value: 'doc', label: '文档' }, { value: 'deck', label: '演示稿' }]"
        @update:model-value="setFilters({ kind: $event })" />
      <AppSelect :model-value="sort" aria-label="材料排序" :class="{ 'is-filtered': sort !== 'updated' }"
        :options="[{ value: 'updated', label: '最近更新' }, { value: 'title', label: '标题排序' }]"
        @update:model-value="setFilters({ sort: $event })" />
      <template #actions>
        <button class="filter-toggle" :aria-pressed="archived" :aria-label="archived ? '返回当前材料' : '已归档'"
          @click="setFilters({ archived: archived ? '0' : '1' })">
          <Archive :size="16" />
          <span v-if="archived"><span class="compact-label">返回</span>当前材料</span>
          <span v-else>已归档<span v-if="counts.archived" class="compact-label">（{{ counts.archived }}）</span></span>
        </button>
      </template>
    </ListToolbar>
    <PageLoading v-if="loading && !loaded" label="正在读取研究材料…" />
    <template v-else-if="loaded">
      <div v-if="filtered.length || selected.size" class="material-selection-bar">
        <label v-if="canEdit && filtered.length">
          <input type="checkbox" :checked="allVisibleSelected"
            :indeterminate="!allVisibleSelected && filtered.some(doc => selected.has(doc.id))"
            :disabled="busy" @change="toggleVisible" />选择当前结果
        </label>
        <span v-if="filtered.length" class="materials-count">
          {{ archived ? '已归档' : '当前材料' }} {{ filtered.length }}<template v-if="kind !== 'all' || search.trim()"> / {{ archived ? counts.archived : counts.active }}</template> 份
        </span>
      </div>
      <div v-if="canEdit && selected.size" class="selection-actions" role="group" aria-label="材料批量操作">
        <span>已选择 {{ selected.size }} 份</span>
        <div class="selection-tools">
          <button v-if="selectedDocuments.some(doc => !doc.archived_at)" :disabled="busy" @click="runBatch('archive', selectedDocuments.filter(doc => !doc.archived_at))"><Archive :size="15" />归档所选</button>
          <button v-if="selectedDocuments.some(doc => doc.archived_at)" :disabled="busy" @click="runBatch('restore', selectedDocuments.filter(doc => doc.archived_at))"><ArchiveRestore :size="15" />恢复归档所选</button>
          <button class="trash-action" aria-label="将所选移入回收站" :disabled="busy" @click="runBatch('trash', selectedDocuments)"><Trash2 :size="16" />移入回收站</button>
        </div>
        <button class="icon-button" aria-label="取消选择" title="取消选择" :disabled="busy" @click="clearSelection"><X :size="16" /></button>
      </div>
      <p v-if="batchRunning" class="help" role="status">正在处理 {{ batchProgress.done }} / {{ batchProgress.total }} 份材料…</p>
      <div v-if="batchFailures.length" class="material-batch-failures" role="alert">
        <div><strong>{{ batchFailures.length }} 份材料处理失败</strong><button :disabled="busy" @click="retryBatch()">重试失败项</button></div>
        <ul><li v-for="failure in batchFailures" :key="failure.id"><span>{{ failure.title }}：{{ failure.message }}</span></li></ul>
      </div>
      <div class="materials-list">
        <article v-for="doc in filtered" :key="doc.id" class="material-row">
          <input v-if="canEdit" class="material-checkbox" type="checkbox" :checked="selected.has(doc.id)" :disabled="busy" :aria-label="`选择：${doc.title}`" @change="toggleSelection(doc.id)" />
          <PinControl kind="document" :resource-id="doc.id" :title="doc.title" />
          <span class="material-symbol" :class="doc.kind">
            <component :is="doc.kind === 'doc' ? FileText : Presentation" :size="17" />
          </span>
          <div class="material-info">
            <RouterLink
              :to="materialPath(projectId, doc.id, doc.kind)"
              class="material-title list-title"
              >{{ doc.title }}</RouterLink
            ><small
              >{{ materialKindLabel(doc.kind) }} <span>v{{ doc.version }}</span
              ><time>{{ date(doc.updated_at) }}</time></small
            >
          </div>
          <div class="material-actions">
            <button
              v-if="doc.kind === 'doc' && !doc.archived_at && canEdit"
              :disabled="busy"
              :aria-label="`从文档整理演示稿：${doc.title}`"
              title="从文档整理演示稿"
              @click="conversion = doc"
            >
              <Presentation :size="16" /><span>整理为演示稿</span></button
            ><button
              :aria-label="`历史版本：${doc.title}`"
              title="历史版本"
              @click="openHistory(doc)"
            >
              <History :size="16" /></button
            ><DropdownMenuRoot v-if="canEdit"><DropdownMenuTrigger :disabled="busy" :aria-label="`更多操作：${doc.title}`" title="更多操作"><Ellipsis :size="16" /></DropdownMenuTrigger><DropdownMenuPortal><DropdownMenuContent as-child align="end" :side-offset="5" :collision-padding="10"><div class="material-row-menu"><DropdownMenuItem v-if="!doc.archived_at" class="material-row-menu-item" @select="openRename(doc)"><Pencil :size="15" />重命名</DropdownMenuItem><DropdownMenuItem class="material-row-menu-item" @select="archive(doc)"><ArchiveRestore v-if="doc.archived_at" :size="15" /><Archive v-else :size="15" />{{ doc.archived_at ? '恢复归档' : '归档' }}</DropdownMenuItem><DropdownMenuItem class="material-row-menu-item" @select="remove(doc)"><Trash2 :size="15" />移入回收站</DropdownMenuItem></div></DropdownMenuContent></DropdownMenuPortal></DropdownMenuRoot
            ><RouterLink
              class="button"
              :to="materialPath(projectId, doc.id, doc.kind)"
              :aria-label="`打开：${doc.title}`"
              ><ArrowUpRight :size="16"
            /></RouterLink>
          </div>
        </article>
      </div>
      <p v-if="!filtered.length" class="material-empty">
        {{
          search || kind !== 'all'
            ? '没有符合条件的材料。'
            : archived
              ? '暂无归档材料。'
              : '暂无研究材料。'
        }}
      </p>
    </template>
    <HistoryPanel
      v-if="history"
      :open="true"
      :document-id="history.id"
      :current-version="history.version"
      :can-edit="canEdit && !history.archived_at"
      :busy="busy"
      :restore-error="restoreError"
      @update:open="!$event && !busy && (history = undefined)"
      @restore="restore"
    />
    <DocumentToSlides
      v-if="conversion"
      :open="true"
      :document-id="conversion.id"
      :project-id="projectId"
      @update:open="!$event && (conversion = undefined)"
      @created="generated"
    />
    <DialogRoot :open="Boolean(renaming) && canEdit" @update:open="!$event && closeRename()">
      <DialogPortal>
        <DialogOverlay class="rename-overlay" />
        <DialogContent
          class="rename-dialog"
          @open-auto-focus.prevent="focusRenameInput"
          @escape-key-down="busy && $event.preventDefault()"
          @interact-outside="busy && $event.preventDefault()"
        >
          <header class="rename-heading">
            <div>
              <DialogTitle class="dialog-title rename-title">重命名材料</DialogTitle>
              <DialogDescription class="rename-description">修改标题会保留内容并记录到版本历史。</DialogDescription>
            </div>
            <DialogClose class="icon-button" aria-label="关闭重命名窗口" :disabled="busy"><X :size="18" /></DialogClose>
          </header>
          <form class="rename-form" @submit.prevent="submitRename">
            <label class="rename-field">
              标题
              <input
                ref="renameInput"
                v-model="renameTitle"
                type="text"
                aria-label="材料标题"
                maxlength="300"
                required
                :disabled="busy"
                @keydown.enter="($event as KeyboardEvent).isComposing && $event.preventDefault()"
              />
            </label>
            <p v-if="renameError" class="error rename-error" role="alert">
              {{ renameError }}
              <button v-if="renameConflict" type="button" :disabled="busy" @click="refreshRenameTarget">读取最新版本</button>
            </p>
            <footer class="rename-actions">
              <button type="button" :disabled="busy" @click="closeRename">取消</button>
              <button type="submit" class="primary" :disabled="busy || !renameTitle.trim()">{{ busy ? '正在保存…' : '保存' }}</button>
            </footer>
          </form>
        </DialogContent>
      </DialogPortal>
    </DialogRoot>
  </main>
</template>
<style scoped>
.materials-page { container: selections / inline-size; }
.materials-count {
  font-size: 12px;
  color: var(--muted);
  margin-left: auto;
}
.material-selection-bar {
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border);
}
.material-row + .material-row { border-top: 1px solid var(--divider); }
.material-row {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  padding: var(--space-3) 0;
  transition: background-color 120ms ease;
}
.material-row:hover, .material-row:focus-within { background: var(--control-hover); }
.material-selection-bar { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; font-size: 13px; }
.material-selection-bar label { display: flex; flex-direction: row; align-items: center; gap: var(--space-2); }
.material-checkbox, .material-selection-bar input { width: 16px; height: 16px; min-height: 16px; flex-shrink: 0; padding: 0; accent-color: var(--accent); }
.material-batch-failures { padding: var(--space-3); margin-bottom: var(--space-3); background: #fff4ee; font-size: 13px; }
.material-batch-failures > div { display: flex; align-items: center; gap: var(--space-3); }
.material-batch-failures ul { margin: var(--space-2) 0 0; padding-left: var(--space-5); }
.material-batch-failures li { margin-bottom: var(--space-1); }

.material-info {
  min-width: 0;
  flex: 1;
}
.material-info small {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: var(--space-1);
  color: var(--muted);
  font-size: 12px;
}
.material-actions {
  display: flex;
  gap: 2px;
  align-items: center;
}
.material-actions button,
.material-actions .button {
  min-height: 32px;
  padding: var(--space-2);
  border-color: transparent;
  background: transparent;
}
.material-actions button:hover:not(:disabled),
.material-actions .button:hover {
  background: #e1e9ee;
  border-color: transparent;
}
.material-empty {
  padding: var(--section-gap) 0;
  color: var(--muted);
}
.material-row-menu { z-index: 200; min-width: 176px; padding: var(--popup-padding); background: var(--surface); border: 1px solid var(--border); border-radius: var(--popup-radius); box-shadow: var(--popup-shadow); }
.material-row-menu-item { display: flex; align-items: center; gap: var(--space-2); padding: var(--menu-item-padding); min-height: var(--menu-item-height); border-radius: var(--menu-item-radius); outline: 0; cursor: pointer; font-size: 13px; }
.material-row-menu-item[data-highlighted] { background: var(--control-hover); }
.rename-overlay { position: fixed; inset: 0; z-index: 120; background: rgb(20 28 36 / 32%); }
.rename-dialog { position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%); z-index: 121; width: min(440px, calc(100vw - 32px)); background: var(--surface); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }
.rename-heading { display: flex; justify-content: space-between; align-items: flex-start; gap: var(--space-4); padding: var(--panel-padding); border-bottom: 1px solid var(--border); }
.rename-title { margin: 0; }
.rename-description { margin: 4px 0 0; font-size: 13px; color: var(--muted); }
.rename-form { display: flex; flex-direction: column; gap: var(--space-4); padding: var(--panel-padding); }
.rename-field { display: flex; flex-direction: column; gap: var(--space-2); font-size: 13px; font-weight: 500; }
.rename-field input { font-weight: 400; }
.rename-error { margin: 0; display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
.rename-actions { display: flex; justify-content: flex-end; gap: var(--control-gap); }
.material-create-menu {
  z-index: 200;
  width: 180px;
  border: 1px solid var(--border);
  border-radius: var(--popup-radius);
  background: var(--surface);
  padding: var(--popup-padding);
  box-shadow: var(--popup-shadow);
}
.material-create-item {
  display: flex;
  gap: var(--menu-item-gap);
  padding: var(--menu-item-padding);
  min-height: var(--menu-item-height);
  align-items: center;
  border-radius: var(--menu-item-radius);
  cursor: pointer;
  outline: 0;
}
.material-create-item[data-highlighted] {
  background: var(--control-hover);
}
.material-create-item strong {
  display: block;
  font-size: 13px;
  font-weight: 500;
}
@media (max-width: 700px) {
  .material-selection-bar { gap: 8px; }
  .material-row {
    flex-wrap: wrap;
    gap: var(--space-2);
    padding-block: var(--space-3);
  }
  .material-info {
    flex-basis: 10rem;
  }
  .material-actions {
    flex-shrink: 0;
    margin-left: auto;
  }
  .material-actions button,
  .material-actions .button {
    min-width: 40px;
    min-height: 40px;
  }
  .material-actions button span {
    display: none;
  }

}
</style>
