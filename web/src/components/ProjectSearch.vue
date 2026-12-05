<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { Search, X } from 'lucide-vue-next';
import { DialogRoot, DialogTrigger, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose, ListboxRoot, ListboxFilter, ListboxContent, ListboxItem } from 'reka-ui';
import { api } from '../lib/api';
import AppSelect from './ui/AppSelect.vue';

type Kind = 'document' | 'reference' | 'result' | 'task' | 'milestone' | 'run';
interface SearchItem { kind: Kind; id: string; title: string; excerpt: string; path: string; document_kind?: string; archived_at?: string | null }
interface SearchPage { items: SearchItem[]; has_more: boolean }
const props = defineProps<{ projectId: string }>();
const router = useRouter();
const labels: Record<Kind, string> = { document: '材料', reference: '文献', result: '结果', task: '任务', milestone: '里程碑', run: '运行' };
const filters = [{ value: '', label: '全部类型' }, ...Object.entries(labels).map(([value, label]) => ({ value, label }))];
const open = ref(false), query = ref(''), kind = ref('');
const items = ref<SearchItem[]>([]), loading = ref(false), hasMore = ref(false), error = ref('');
let timer: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
let generation = 0;
function invalidate() {
  generation++;
  clearTimeout(timer);
  controller?.abort();
  controller = undefined;
  loading.value = false;
}
async function load(more = false) {
  invalidate();
  const term = query.value.trim();
  if (!open.value || !term) return;
  const current = generation;
  const request = new AbortController();
  controller = request;
  loading.value = true; error.value = '';
  const params = new URLSearchParams({ project_id: props.projectId, q: term, limit: '20', offset: more ? String(items.value.length) : '0' });
  if (kind.value) params.set('kind', kind.value);
  try {
    const result = await api<SearchPage>(`/search?${params}`, { signal: request.signal });
    if (current !== generation) return;
    items.value = more ? [...items.value, ...result.items] : result.items;
    hasMore.value = result.has_more;
  } catch (cause) {
    if (current !== generation) return;
    items.value = []; hasMore.value = false;
    error.value = cause instanceof Error ? cause.message : '搜索失败，请重试。';
  } finally {
    if (current === generation) loading.value = false;
  }
}
watch([query, kind, open], () => {
  invalidate(); items.value = []; hasMore.value = false; error.value = '';
  if (open.value && query.value.trim()) { loading.value = true; timer = setTimeout(() => void load(), 250); }
}, { flush: 'sync' });
watch(() => props.projectId, () => {
  invalidate(); open.value = false; query.value = ''; kind.value = ''; items.value = []; hasMore.value = false; error.value = '';
}, { flush: 'sync' });
function shortcut(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k' && !event.altKey && !event.isComposing) {
    event.preventDefault(); open.value = !open.value;
  }
}
async function navigate(item: SearchItem) {
  const failure = await router.push(item.path);
  if (!failure) open.value = false;
}
onMounted(() => window.addEventListener('keydown', shortcut));
onBeforeUnmount(() => { invalidate(); window.removeEventListener('keydown', shortcut); });
</script>
<template>
  <DialogRoot v-model:open="open">
    <DialogTrigger class="project-search-trigger" aria-label="搜索当前项目" aria-keyshortcuts="Meta+K Control+K"><Search :size="16" /><span>搜索项目</span><kbd>⌘ / Ctrl K</kbd></DialogTrigger>
    <DialogPortal>
      <DialogOverlay class="project-search-overlay" />
      <DialogContent class="project-search-dialog">
        <header class="project-search-heading"><DialogTitle>搜索当前项目</DialogTitle><DialogClose class="icon-button" aria-label="关闭搜索"><X :size="18" /></DialogClose></header>
        <DialogDescription class="project-search-description">查找材料、文献、结果、任务、里程碑和运行。支持文档正文、文献笔记与任务描述。</DialogDescription>
        <ListboxRoot :model-value="null">
          <div class="project-search-controls">
            <label class="project-search-input"><Search :size="18" /><ListboxFilter v-model="query" :auto-focus="true" aria-label="项目搜索关键词" placeholder="输入关键词…" :maxlength="200" /></label>
            <div class="project-search-kind-filter"><AppSelect v-model="kind" aria-label="搜索类型" :options="filters" /></div>
          </div>
          <p v-if="!query.trim()" class="project-search-status">输入名称或正文中的关键词开始搜索。</p>
          <div v-else-if="error" class="project-search-status" role="alert"><p>{{ error }}</p><button @click="load()">重新搜索</button></div>
          <ListboxContent v-else class="project-search-results" aria-label="项目搜索结果" :aria-busy="loading">
            <ListboxItem v-for="item in items" :key="`${item.kind}:${item.id}`" :value="`${item.kind}:${item.id}`" class="project-search-result" @select="navigate(item)">
              <div class="project-search-result-heading"><span class="project-search-kind">{{ item.kind === 'document' ? (item.document_kind === 'deck' ? '演示稿' : '文档') : labels[item.kind] }}</span><strong>{{ item.title }}</strong><span v-if="item.archived_at" class="project-search-archived">已归档</span></div>
              <p v-if="item.excerpt">{{ item.excerpt }}</p>
            </ListboxItem>
            <p v-if="loading" class="project-search-status" role="status">正在搜索…</p>
            <p v-else-if="!items.length" class="project-search-status" role="status">当前项目暂无匹配内容。试试更短的关键词或其他类型。</p>
          </ListboxContent>
        </ListboxRoot>
        <footer class="project-search-footer"><span>↑ ↓ 选择 · Enter 打开 · Esc 关闭</span><button v-if="hasMore" :disabled="loading" @click="load(true)">加载更多</button></footer>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
<style scoped>
.project-search-trigger { display: inline-flex; align-items: center; gap: 8px; padding: 6px 10px; min-height: 34px; color: var(--muted); background: var(--canvas); border: 1px solid var(--border); border-radius: 6px; white-space: nowrap; font-size: 13px; font-weight: 400; }
.project-search-trigger:hover { background: var(--control-hover); border-color: #cbd2d9; color: var(--ink); }
.project-search-trigger kbd { font: inherit; font-size: 10px; padding: 1px 5px; border: 1px solid var(--border); border-radius: 4px; background: var(--surface); color: var(--muted); }
.project-search-overlay { position: fixed; inset: 0; z-index: 120; background: rgb(20 27 34 / 35%); }
.project-search-dialog { position: fixed; z-index: 121; top: min(15vh, 120px); left: 50%; transform: translateX(-50%); width: min(680px, calc(100vw - 24px)); max-height: calc(100dvh - 32px); overflow: auto; overscroll-behavior: contain; padding: var(--panel-padding); border: 1px solid var(--border); border-radius: 10px; background: var(--paper, #fff); box-shadow: 0 18px 60px rgb(0 0 0 / 20%); }
.project-search-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.project-search-heading h2 { font-size: 18px; margin: 0; }
.project-search-description { font-size: 12px; line-height: 1.7; color: var(--muted); margin: 8px 0 16px; }
.project-search-controls { display: flex; gap: var(--control-gap); }
.project-search-kind-filter { flex: 0 0 120px; }
.project-search-input { display: flex; flex-direction: row; align-items: center; flex: 1; min-width: 0; gap: var(--space-2); border: 1px solid #d6dbe1; border-radius: 6px; padding: 0 var(--space-3); }
.project-search-input:focus-within { border-color: var(--accent); }
.project-search-input input { width: 100%; min-width: 0; border: 0; background: transparent; padding: var(--space-2) 0; min-height: 40px; outline: none; }
.project-search-results { margin-top: var(--space-3); max-height: min(460px, 50dvh); overflow: auto; overscroll-behavior: contain; }
.project-search-result { padding: var(--space-3); border-radius: var(--menu-item-radius); cursor: pointer; overflow-wrap: anywhere; }
.project-search-result[data-highlighted] { background: var(--control-hover); outline: none; }
.project-search-result[data-highlighted] strong { color: var(--accent); }
.project-search-result-heading { display: flex; align-items: baseline; gap: 9px; }
.project-search-result strong { font-size: 14px; font-weight: 500; }
.project-search-kind, .project-search-archived { flex-shrink: 0; font-size: 11px; color: var(--muted); }
.project-search-result p { margin: 5px 0 0; font-size: 12px; color: var(--muted); line-height: 1.6; }
.project-search-status { padding: 20px 4px; font-size: 13px; color: var(--muted); }
.project-search-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; border-top: 1px solid var(--border); margin-top: 12px; padding-top: 12px; font-size: 11px; color: var(--muted); }
@media (max-width: 640px) { .project-search-trigger kbd, .project-search-trigger > span { display: none; } .project-search-trigger { padding: 8px; min-width: 44px; min-height: 44px; background: transparent; border-color: transparent; } .project-search-trigger:hover { border-color: transparent; } .project-search-dialog { top: 16px; padding: 16px; } .project-search-controls { flex-wrap: wrap; } .project-search-input { flex-basis: 100%; } .project-search-result-heading { flex-wrap: wrap; gap: 5px 8px; } }
</style>
