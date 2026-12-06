<script setup lang="ts">
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue';
import { RefreshCw, RotateCcw, Search, Trash2 } from 'lucide-vue-next';
import { api, ApiError } from '../lib/api';
import { canEditProject, projectRoleKey } from '../lib/access';
import { materialPath } from '../lib/materials';
import AppSelect from '../components/ui/AppSelect.vue';
import PageLoading from '../components/PageLoading.vue';

type TrashKind = 'task' | 'reference' | 'expense' | 'document' | 'milestone' | 'experiment';
interface TrashItem {
  id: string;
  kind: TrashKind;
  title: string;
  deleted_at: string;
  document_kind?: 'doc' | 'deck';
}
const props = defineProps<{ projectId: string }>();
const role = inject(projectRoleKey);
const canRestore = computed(() => canEditProject(role?.value));
const canPurge = computed(() => role?.value === 'owner');
const items = ref<TrashItem[]>([]), loaded = ref(false), loading = ref(false);
const error = ref(''), notice = ref(''), restoredPath = ref('');
const search = ref(''), kind = ref('all'), pending = ref('');
const kinds = [
  { value: 'all', label: '全部类型' },
  { value: 'task', label: '任务' },
  { value: 'milestone', label: '里程碑' },
  { value: 'experiment', label: '实验与子实验' },
  { value: 'reference', label: '文献' },
  { value: 'expense', label: '手工支出' },
  { value: 'document', label: '研究材料' },
];
const labels: Record<TrashKind, string> = { experiment: '实验与子实验', task: '任务', milestone: '里程碑', reference: '文献', expense: '手工支出', document: '研究材料' };
const label = (item: TrashItem) => item.kind === 'document' ? item.document_kind === 'deck' ? '演示稿' : '文档' : labels[item.kind];
const key = (item: TrashItem) => `${item.kind}:${item.id}`;
const deletedTime = (value: string) => new Date(value).toLocaleString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
const visible = computed(() => items.value.filter(item => (kind.value === 'all' || item.kind === kind.value) && item.title.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase())));
let session = 0, request = 0;
let listController: AbortController | undefined, actionController: AbortController | undefined;
async function load() {
  const current = session, seq = ++request;
  listController?.abort();
  const controller = listController = new AbortController();
  loading.value = true;
  try {
    const rows = await api<TrashItem[]>(`/trash?project_id=${props.projectId}`, { signal: controller.signal });
    if (current !== session || seq !== request) return;
    items.value = rows;
    loaded.value = true;
    error.value = '';
  } catch (cause) {
    if (current !== session || seq !== request || controller.signal.aborted) return;
    if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) items.value = [];
    error.value = cause instanceof Error ? cause.message : '回收站读取失败，请重试。';
  } finally {
    if (current === session && seq === request) loading.value = false;
  }
}
function destination(item: TrashItem, projectId: string) {
  const base = `/projects/${projectId}`;
  if (item.kind === 'experiment') return `${base}/experiments/${item.id}`;
  if (item.kind === 'milestone') return `${base}/roadmap/${item.id}`;
  if (item.kind === 'document') return item.document_kind ? materialPath(projectId, item.id, item.document_kind) : `${base}/materials`;
  return item.kind === 'expense' ? `${base}/budget` : `${base}/${item.kind === 'task' ? 'tasks' : 'references'}/${item.id}`;
}
async function act(item: TrashItem, purge = false) {
  if (pending.value || (purge ? !canPurge.value : !canRestore.value)) return;
  if (purge) {
    const consequence = item.kind === 'experiment' ? '实验记录将永久移除，运行、结果和材料引用继续保留。' : item.kind === 'milestone' ? '里程碑记录将永久移除，关联任务和实验继续保留。'
      : item.kind === 'document' ? '正文、历史版本和评论将永久移除。'
      : item.kind === 'task' ? '任务记录将永久移除，实验运行、结果和费用继续保留。'
        : item.kind === 'reference' ? '文献条目及阅读笔记将永久移除。' : '支出记录将永久移除。';
    if (!window.confirm(`彻底删除「${item.title}」？${consequence}`)) return;
  }
  const current = session, projectId = props.projectId;
  pending.value = key(item);
  error.value = notice.value = restoredPath.value = '';
  listController?.abort(); request++; loading.value = false;
  const controller = actionController = new AbortController();
  try {
    const path = `/trash/${item.kind}/${item.id}`;
    await api(purge ? `${path}?deleted_at=${encodeURIComponent(item.deleted_at)}` : `${path}/restore`, {
      method: purge ? 'DELETE' : 'POST', signal: controller.signal,
      ...(purge ? {} : { body: JSON.stringify({ deleted_at: item.deleted_at }) }),
    });
    if (current !== session) return;
    items.value = items.value.filter(row => key(row) !== key(item));
    notice.value = `「${item.title}」已${purge ? '彻底删除' : '恢复'}。`;
    if (!purge) restoredPath.value = destination(item, projectId);
  } catch (cause) {
    if (current !== session || controller.signal.aborted) return;
    error.value = cause instanceof ApiError && [404, 409].includes(cause.status)
      ? '回收站内容已发生变化，请刷新后重新操作。'
      : cause instanceof ApiError && cause.status === 403
        ? '当前账号没有执行此操作的权限。'
        : cause instanceof Error ? cause.message : '操作失败，请重试。';
  } finally {
    if (current === session) pending.value = '';
  }
}
watch(() => props.projectId, () => {
  session++; listController?.abort(); actionController?.abort();
  items.value = []; loaded.value = false; pending.value = ''; search.value = ''; kind.value = 'all';
  error.value = notice.value = restoredPath.value = '';
  void load();
}, { immediate: true });
onBeforeUnmount(() => { session++; listController?.abort(); actionController?.abort(); });
</script>

<template>
  <section class="page trash-page">
    <header class="page-heading"><div><h1>回收站</h1><p>内容保留至手动彻底删除。</p></div><button type="button" class="icon-button" aria-label="刷新回收站" :disabled="loading || Boolean(pending)" @click="load"><RefreshCw :size="18" /></button></header>
    <p v-if="error" class="error" role="alert">{{ error }} <button type="button" class="text-button" :disabled="loading || Boolean(pending)" @click="load">刷新</button></p>
    <p v-if="notice" class="trash-notice" role="status">{{ notice }} <RouterLink v-if="restoredPath" :to="restoredPath">查看恢复内容</RouterLink></p>
    <div class="trash-filters"><label class="trash-search"><Search :size="16" /><input v-model="search" type="search" aria-label="搜索回收站" placeholder="搜索标题" /></label><AppSelect v-model="kind" :options="kinds" aria-label="回收站类型" /><span v-if="loaded" class="trash-count">{{ visible.length }} / {{ items.length }} 项</span></div>
    <PageLoading v-if="loading && !loaded" label="正在读取回收站…" />
    <template v-else-if="loaded">
      <div v-if="visible.length" class="trash-list" :aria-busy="loading">
        <div class="trash-columns" aria-hidden="true"><span>名称</span><span>类型</span><span>移入时间</span><span></span></div>
        <article v-for="item in visible" :key="key(item)" class="trash-row">
          <strong class="trash-title">{{ item.title }}</strong>
          <span class="trash-kind">{{ label(item) }}</span><time :datetime="item.deleted_at">{{ deletedTime(item.deleted_at) }}</time>
          <div v-if="canRestore || canPurge" class="trash-actions"><button v-if="canRestore" type="button" :disabled="Boolean(pending)" :aria-label="`恢复：${item.title}`" @click="act(item)"><RotateCcw :size="15" />恢复</button><button v-if="canPurge" type="button" class="purge-button" :disabled="Boolean(pending)" :aria-label="`彻底删除：${item.title}`" @click="act(item, true)"><Trash2 :size="15" />彻底删除</button><span v-if="pending === key(item)" class="pending-label" role="status">正在处理…</span></div>
        </article>
      </div>
      <div v-else class="trash-empty"><Trash2 :size="28" /><h2>{{ items.length ? '没有符合条件的内容' : '回收站为空' }}</h2><p>{{ items.length ? '调整搜索词或类型筛选。' : '移入回收站的内容会显示在这里。' }}</p><button v-if="items.length" type="button" class="text-button" @click="search = ''; kind = 'all'">清除筛选</button></div>
    </template>
  </section>
</template>

<style scoped>
.trash-page > .page-heading { flex-direction: row; align-items: flex-start; }
.trash-filters { display: flex; align-items: center; gap: var(--space-3); margin-bottom: var(--space-5); }
.trash-search { display: flex; flex-direction: row; align-items: center; flex: 1; max-width: 420px; gap: var(--space-2); padding-inline: var(--space-3); background: var(--surface); border: 1px solid #d6dbe1; border-radius: 6px; color: var(--muted); }
.trash-search svg { flex-shrink: 0; }
.trash-search input { min-width: 0; min-height: 38px; padding-inline: 0; border: 0; background: transparent; }
.trash-search:focus-within { border-color: var(--accent); }
.trash-filters :deep(.app-select-trigger) { width: 150px; }
.trash-count { margin-left: auto; color: var(--muted); font-size: 12px; white-space: nowrap; }
.trash-notice { font-size: 13px; }
.trash-notice a { margin-left: var(--space-2); }
.trash-list { border-top: 1px solid var(--border); }
.trash-columns, .trash-row { display: grid; grid-template-columns: minmax(160px, 1fr) 88px 160px 204px; gap: var(--space-4); align-items: center; }
.trash-columns { padding: var(--space-3) 0; color: var(--muted); font-size: 12px; }
.trash-row { min-height: 68px; padding-block: var(--space-3); border-top: 1px solid var(--border); }
.trash-title { min-width: 0; overflow-wrap: anywhere; font-size: 14px; font-weight: 500; }
.trash-kind, .trash-row time { color: var(--muted); font-size: 12px; }
.trash-row time { font-variant-numeric: tabular-nums; }
.trash-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
.trash-actions button { display: inline-flex; gap: var(--space-1); align-items: center; border: 0; padding: var(--space-2); min-height: 32px; background: transparent; font-size: 12px; white-space: nowrap; }
.trash-actions button:hover { background: var(--canvas); }
.trash-actions .purge-button { color: var(--danger, #b83a3a); }
.pending-label { flex-basis: 100%; text-align: right; color: var(--muted); font-size: 12px; }
.trash-empty { padding: var(--space-8) 0; color: var(--muted); }
.trash-empty h2 { margin: var(--space-3) 0 var(--space-2); color: var(--ink); font-size: 16px; }
.trash-empty p { font-size: 13px; }
@media (max-width: 850px) {
  .trash-search input { min-height: 42px; }
  .trash-columns { display: none; }
  .trash-row { grid-template-columns: minmax(0, 1fr) auto; gap: var(--space-2) var(--space-3); padding-block: var(--space-4); }
  .trash-title { grid-column: 1 / -1; }
  .trash-row time { grid-column: 1; }
  .trash-kind { grid-column: 1; grid-row: auto; }
  .trash-actions { grid-column: 2; grid-row: 2 / span 2; }
}
@media (max-width: 500px) {
  .trash-filters { flex-wrap: wrap; }
  .trash-search { max-width: none; flex-basis: 100%; }
  .trash-actions { gap: 0; }
  .trash-actions button { padding-inline: 5px; }
}
</style>
