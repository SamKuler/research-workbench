<script setup lang="ts">
import { useProjectPins } from '../lib/projectPins';
import PinControl from '../components/PinControl.vue';
import PinFeedback from '../components/PinFeedback.vue';
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  FileText,
  Presentation,
  Search,
  History,
  Archive,
  ArchiveRestore,
  ArrowUpRight,
  Plus,
  Ellipsis,
  Trash2,
} from 'lucide-vue-next';
import {
  DropdownMenuRoot,
  DropdownMenuTrigger,
  DropdownMenuPortal,
  DropdownMenuContent,
  DropdownMenuItem,
} from 'reka-ui';
import { api, ApiError, date, patch, post } from '../lib/api';
import { projectRoleKey, canEditProject } from '../lib/access';
import { materialPath, materialKindLabel } from '../lib/materials';
import type { Document } from '../lib/types';
import AppSelect from '../components/ui/AppSelect.vue';
import PageLoading from '../components/PageLoading.vue';
import HistoryPanel from '../components/HistoryPanel.vue';
import DocumentToSlides from '../components/DocumentToSlides.vue';
const props = defineProps<{ projectId: string }>(),
  route = useRoute(),
  router = useRouter();
const pins = useProjectPins(() => props.projectId);
const role = inject(projectRoleKey),
  canEdit = computed(() => canEditProject(role?.value));
const documents = ref<Document[]>([]),
  loaded = ref(false),
  loading = ref(false),
  error = ref(''),
  notice = ref(''),
  busy = ref(false);
const search = ref(''),
  sort = ref('updated'),
  history = ref<Document>(),
  restoreError = ref(''),
  conversion = ref<Document>();
const kind = computed(() =>
  route.query.kind === 'doc' || route.query.kind === 'deck'
    ? String(route.query.kind)
    : 'all',
);
const archived = computed(() => route.query.archived === '1');
let request = 0;
let disposed = false;
async function load() {
  const seq = ++request;
  loading.value = true;
  try {
    const list = await api<Document[]>(
      `/documents?project_id=${props.projectId}&include_archived=true`,
    );
    if (seq !== request) return;
    documents.value = list;
    loaded.value = true;
    error.value = '';
  } catch (e: any) {
    if (seq === request) error.value = e.message;
  } finally {
    if (seq === request) loading.value = false;
  }
}
watch(
  () => props.projectId,
  () => {
    loaded.value = false;
    documents.value = [];
    history.value = undefined;
    conversion.value = undefined;
    search.value = '';
    busy.value = false;
    notice.value = error.value = '';
    void load();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  disposed = true;
  request++;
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
function setFilter(key: string, value: string) {
  const query = { ...route.query };
  if (value === 'all' || value === '0') delete query[key];
  else query[key] = value;
  return router.replace({ query });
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
function open(doc: Document) {
  return router.push(materialPath(props.projectId, doc.id, doc.kind));
}
async function archive(doc: Document) {
  if (!canEdit.value || busy.value) return;
  const next = !doc.archived_at;
  if (next && !confirm(`归档「${doc.title}」？内容与历史会保留，可随时恢复。`))
    return;
  busy.value = true;
  error.value = '';
  notice.value = '';
  try {
    const saved = await patch<Document>(`/documents/${doc.id}/archive`, {
      archived: next,
      version: doc.version,
    });
    documents.value = documents.value.map((d) =>
      d.id === saved.id ? saved : d,
    );
    notice.value = next ? '材料已归档。' : '材料已恢复到研究材料。';
  } catch (e: any) {
    error.value =
      e instanceof ApiError && e.status === 409
        ? '材料已有更新，请刷新后重新操作。'
        : e.message;
  } finally {
    busy.value = false;
  }
}
async function remove(doc: Document) {
  if (!canEdit.value || busy.value) return;
  if (!window.confirm(`将「${doc.title}」移入回收站？内容、历史版本和评论会保留，可在回收站恢复。`)) return;
  const projectId = props.projectId;
  request++;
  busy.value = true;
  error.value = notice.value = '';
  try {
    await api(`/documents/${doc.id}?version=${doc.version}`, { method: 'DELETE' });
    if (disposed || props.projectId !== projectId) return;
    documents.value = documents.value.filter(item => item.id !== doc.id);
    if (history.value?.id === doc.id) history.value = undefined;
    if (conversion.value?.id === doc.id) conversion.value = undefined;
    notice.value = '材料已移入回收站。';
  } catch (cause) {
    if (disposed || props.projectId !== projectId) return;
    error.value = cause instanceof ApiError && cause.status === 409
      ? '材料已有更新，请刷新后重新操作。'
      : cause instanceof Error ? cause.message : '移入回收站失败，请重试。';
  } finally {
    if (!disposed && props.projectId === projectId) busy.value = false;
  }
}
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
function openHistory(doc: Document) {
  restoreError.value = '';
  history.value = doc;
}
function generated(doc: Document) {
  conversion.value = undefined;
  return open(doc);
}
</script>
<template>
  <section class="page materials-page">
    <PinFeedback />
    <header class="page-heading">
      <div>
        <h1>研究材料</h1>
      </div>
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
    </header>
    <p v-if="error" class="error" role="alert">
      {{ error }} <button @click="load">刷新</button>
    </p>
    <p v-if="notice" class="help" role="status">{{ notice }}</p>
    <div class="materials-tools">
      <label class="material-search"
        ><Search :size="16" /><input
          v-model="search"
          type="search"
          aria-label="搜索研究材料"
          placeholder="搜索标题" /></label
      ><AppSelect
        :model-value="kind"
        :options="[
          { value: 'all', label: '全部类型' },
          { value: 'doc', label: '文档' },
          { value: 'deck', label: '演示稿' },
        ]"
        aria-label="材料类型"
        @update:model-value="setFilter('kind', $event)"
      /><AppSelect
        v-model="sort"
        :options="[
          { value: 'updated', label: '最近更新' },
          { value: 'title', label: '标题排序' },
        ]"
        aria-label="材料排序"
      /><button
        class="archive-toggle"
        :aria-pressed="archived"
        @click="setFilter('archived', archived ? '0' : '1')"
      >
        <Archive :size="15" />{{
          archived
            ? '返回当前材料'
            : `已归档${counts.archived ? `（${counts.archived}）` : ''}`
        }}
      </button>
    </div>
    <PageLoading v-if="loading && !loaded" label="正在读取研究材料…" />
    <template v-else-if="loaded"
      ><p class="materials-count">
        {{ archived ? '已归档' : '当前材料' }} {{ filtered.length }} /
        {{ archived ? counts.archived : counts.active }} 份
      </p>
      <div class="materials-list">
        <article v-for="doc in filtered" :key="doc.id" class="material-row">
          <component
            :is="doc.kind === 'doc' ? FileText : Presentation"
            :size="21"
            class="material-icon"
          />
          <div class="material-info">
            <RouterLink
              :to="materialPath(projectId, doc.id, doc.kind)"
              class="material-title"
              >{{ doc.title }}</RouterLink
            ><small
              >{{ materialKindLabel(doc.kind) }} <span>v{{ doc.version }}</span
              ><time>{{ date(doc.updated_at) }}</time></small
            >
          </div>
          <div class="material-actions">
            <PinControl kind="document" :resource-id="doc.id" :title="doc.title" />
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
            ><DropdownMenuRoot v-if="canEdit"><DropdownMenuTrigger :disabled="busy" :aria-label="`更多操作：${doc.title}`" title="更多操作"><Ellipsis :size="16" /></DropdownMenuTrigger><DropdownMenuPortal><DropdownMenuContent as-child align="end" :side-offset="5" :collision-padding="10"><div class="material-row-menu"><DropdownMenuItem class="material-row-menu-item" @select="archive(doc)"><ArchiveRestore v-if="doc.archived_at" :size="15" /><Archive v-else :size="15" />{{ doc.archived_at ? '恢复归档' : '归档' }}</DropdownMenuItem><DropdownMenuItem class="material-row-menu-item" @select="remove(doc)"><Trash2 :size="15" />移入回收站</DropdownMenuItem></div></DropdownMenuContent></DropdownMenuPortal></DropdownMenuRoot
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
  </section>
</template>
<style scoped>
.materials-tools {
  display: flex;
  gap: var(--control-gap);
  align-items: center;
  margin-bottom: var(--space-6);
}
.material-search {
  display: flex;
  flex: 1;
  max-width: 420px;
  flex-direction: row;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--border);
  border-radius: 5px;
  padding: 0 var(--space-3);
  color: var(--muted);
}
.material-search input {
  border: 0;
  background: transparent;
  min-width: 0;
  padding-inline: 0;
}
.material-search:focus-within {
  border-color: var(--accent);
}
.materials-tools :deep(.app-select-trigger) {
  width: 130px;
}
.archive-toggle {
  margin-left: auto;
  font-size: 13px;
  color: var(--muted);
}
.archive-toggle[aria-pressed='true'] {
  background: #eef1f4;
  color: var(--ink);
}
.materials-count {
  font-size: 12px;
  color: var(--muted);
  margin: 0 0 var(--space-3);
}
.materials-list {
  border-top: 1px solid var(--border);
}
.material-row {
  display: flex;
  gap: var(--space-4);
  align-items: center;
  padding: var(--space-4) var(--space-2);
  border-bottom: 1px solid var(--border);
}
.material-icon {
  flex-shrink: 0;
  color: var(--muted);
}
.material-info {
  min-width: 0;
  flex: 1;
}
.material-title {
  color: var(--ink);
  font-weight: 500;
  text-decoration: none;
  overflow-wrap: anywhere;
}
.material-title:hover {
  text-decoration: underline;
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
  font-size: 12px;
  min-height: 32px;
  padding: var(--space-2);
}
.material-empty {
  padding: var(--section-gap) 0;
  color: var(--muted);
}
.material-row-menu { z-index: 200; min-width: 176px; padding: var(--popup-padding); background: var(--surface); border: 1px solid var(--border); border-radius: var(--popup-radius); box-shadow: var(--popup-shadow); }
.material-row-menu-item { display: flex; align-items: center; gap: var(--space-2); padding: var(--menu-item-padding); min-height: var(--menu-item-height); border-radius: var(--menu-item-radius); outline: 0; cursor: pointer; font-size: 13px; }
.material-row-menu-item[data-highlighted] { background: var(--control-hover); }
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
  .materials-tools {
    flex-wrap: wrap;
    gap: 8px;
  }
  .material-search {
    flex-basis: 100%;
    max-width: none;
  }
  .materials-tools :deep(.app-select-trigger) {
    width: 120px;
  }
  .archive-toggle {
    margin-left: 0;
  }
  .material-row {
    gap: var(--space-2);
    padding: var(--space-3) 0;
  }
  .material-actions {
    flex-shrink: 0;
  }
  .material-actions button span {
    display: none;
  }

}
</style>
