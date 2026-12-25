<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui';
import SearchField from './ui/SearchField.vue';
import { X, ChevronLeft, ChevronRight, Link } from 'lucide-vue-next';
import { api, put, statusNames } from '../lib/api';
import type { Run, Experiment } from '../lib/types';
import PageLoading from './PageLoading.vue';
const props = defineProps<{ open: boolean; experiment: Experiment }>();
const emit = defineEmits<{ 'update:open': [value: boolean]; changed: [] }>();
const rows = ref<Run[]>([]), search = ref(''), appliedSearch = ref(''), page = ref(0), more = ref(false), loading = ref(false), loaded = ref(false), busy = ref(''), error = ref(''), notice = ref('');
let generation = 0;
async function load() {
  const seq = ++generation; loading.value = true; loaded.value = false; error.value = '';
  try { const data = await api<Run[]>(`/runs?${new URLSearchParams({ project_id: props.experiment.project_id, unassigned: 'true', limit: '21', offset: String(page.value * 20), search: appliedSearch.value })}`); if (seq === generation) { rows.value = data.slice(0,20); loaded.value = true; more.value = data.length > 20; } }
  catch (cause) { if (seq === generation) error.value = cause instanceof Error ? cause.message : '运行读取失败'; }
  finally { if (seq === generation) loading.value = false; }
}
watch([() => props.open, () => props.experiment.id], () => { generation++; if (props.open) { rows.value = []; search.value = appliedSearch.value = ''; page.value = 0; busy.value = notice.value = ''; void load(); } }, { immediate: true });
function submit() { appliedSearch.value = search.value.trim(); page.value = 0; void load(); }
async function assign(row: Run) {
  if (busy.value) return; const seq = generation; busy.value = row.id; error.value = '';
  try {
    await put(`/runs/${row.id}/experiment`, { experiment_id: props.experiment.id });
    if (seq !== generation) return;
    notice.value = `已关联「${row.name}」`;
    if (page.value && rows.value.length === 1) page.value--;
    emit('changed');
    await load();
  }
  catch (cause) { if (seq === generation) error.value = cause instanceof Error ? cause.message : '关联失败'; }
  finally { busy.value = ''; }
}
function close(value: boolean) { if (!busy.value) emit('update:open', value); }
onBeforeUnmount(() => { generation++; });
</script>
<template>
  <DialogRoot :open="open" @update:open="close">
    <DialogPortal>
      <DialogOverlay class="assign-overlay" />
      <DialogContent class="assign-dialog">
        <header>
          <div>
            <DialogTitle class="dialog-title">关联已有运行</DialogTitle>
            <DialogDescription>将未归属运行添加至「{{ experiment.title }}」</DialogDescription>
          </div>
          <DialogClose class="icon-button" aria-label="关闭运行关联" :disabled="!!busy"><X :size="18" /></DialogClose>
        </header>
        <div class="assign-body">
          <SearchField v-model="search" label="搜索运行" placeholder="搜索未归属运行"
            submit-label="查询待关联运行" :disabled="!!busy" :submit-disabled="loading" @submit="submit" />
          <p v-if="error" class="error" role="alert">{{ error }} <button :disabled="!!busy" @click="load">重试</button></p>
          <p v-if="notice" class="notice" role="status">{{ notice }}</p>
          <PageLoading v-if="loading" compact label="读取运行…" />
          <p v-else-if="loaded && !error && !rows.length" class="help">没有匹配的未归属运行。</p>
          <ul v-else class="assign-runs">
            <li v-for="row in rows" :key="row.id">
              <div>
                <strong class="list-title">{{ row.name }}</strong>
                <span>{{ row.is_stale ? '等待心跳' : statusNames[row.status] || row.status }}</span>
              </div>
              <button :disabled="!!busy" @click="assign(row)"><Link :size="15" />{{ busy === row.id ? '关联中…' : '关联' }}</button>
            </li>
          </ul>
          <nav v-if="page || more" class="lab-pages" aria-label="待关联运行分页">
            <span>第 {{ page + 1 }} 页</span>
            <button class="icon-button" title="上一页" aria-label="上一页" :disabled="!page || loading || !!busy" @click="page--; load()"><ChevronLeft :size="16" /></button>
            <button class="icon-button" title="下一页" aria-label="下一页" :disabled="!more || loading || !!busy" @click="page++; load()"><ChevronRight :size="16" /></button>
          </nav>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
<style scoped>
.assign-overlay { position: fixed; inset: 0; z-index: 120; background: rgb(20 28 36 / 32%); }
.assign-dialog { position: fixed; top: 50%; left: 50%; transform: translate(-50%,-50%); z-index: 121; width: min(660px,calc(100vw - 32px)); max-height: calc(100dvh - 32px); display: flex; flex-direction: column; background: var(--surface); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }
.assign-dialog header { display: flex; align-items: start; justify-content: space-between; gap: var(--space-4); padding: var(--panel-padding); border-bottom: 1px solid var(--border); }
.assign-dialog header h2 { margin: 0 0 var(--space-2); }
.assign-dialog header p { overflow-wrap: anywhere; margin: 0; color: var(--muted); font-size: 13px; }
.assign-body { padding: var(--panel-padding); overflow: auto; }
.assign-body > .search-field { margin-bottom: var(--space-3); }
.assign-runs { list-style: none; padding: 0; margin: 0; }
.assign-runs li { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); padding-block: var(--space-3); border-bottom: 1px solid var(--border); }
.assign-runs li > div { min-width: 0; }
.assign-runs strong { display: block; }
.assign-runs span { color: var(--muted); font-size: 12px; }
.assign-runs button { flex-shrink: 0; }
</style>
