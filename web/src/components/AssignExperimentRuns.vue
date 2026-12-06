<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui';
import { X, Search } from 'lucide-vue-next';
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
  try { await put(`/runs/${row.id}/experiment`, { experiment_id: props.experiment.id }); if (seq === generation) { notice.value = `已关联「${row.name}」`; emit('changed'); await load(); } }
  catch (cause) { if (seq === generation) error.value = cause instanceof Error ? cause.message : '关联失败'; }
  finally { busy.value = ''; }
}
function close(value: boolean) { if (!busy.value) emit('update:open', value); }
onBeforeUnmount(() => { generation++; });
</script>
<template><DialogRoot :open="open" @update:open="close"><DialogPortal><DialogOverlay class="assign-overlay" /><DialogContent class="assign-dialog"><header><div><DialogTitle>关联已有运行</DialogTitle><DialogDescription>{{ experiment.title }} · 选择未归属的运行</DialogDescription></div><DialogClose class="icon-button" aria-label="关闭运行关联" :disabled="!!busy"><X :size="18" /></DialogClose></header><div class="assign-body"><form class="assign-search" @submit.prevent="submit"><label>搜索运行<input v-model="search" type="search" placeholder="运行名称" :disabled="!!busy" /></label><button :disabled="loading || !!busy" aria-label="查询待关联运行"><Search :size="16" /></button></form><p v-if="error" class="error" role="alert">{{ error }} <button :disabled="!!busy" @click="load">重试</button></p><p v-if="notice" role="status">{{ notice }}</p><PageLoading v-if="loading" label="读取运行…" /><template v-else><p v-if="loaded && !error && !rows.length" class="help">没有匹配的未归属运行。</p><ul class="assign-runs"><li v-for="row in rows" :key="row.id"><div><strong>{{ row.name }}</strong><span>{{ statusNames[row.status] || row.status }}</span></div><button :disabled="!!busy" @click="assign(row)">{{ busy === row.id ? '关联中…' : '关联' }}</button></li></ul></template><footer><button :disabled="!page || loading || !!busy" @click="page--; load()">上一页</button><span>第 {{ page + 1 }} 页</span><button :disabled="!more || loading || !!busy" @click="page++; load()">下一页</button></footer></div></DialogContent></DialogPortal></DialogRoot></template>
<style scoped>
.assign-overlay { position: fixed; inset: 0; z-index: 120; background: rgb(20 28 36 / 32%); }.assign-dialog { position: fixed; top: 50%; left: 50%; transform: translate(-50%,-50%); z-index: 121; width: min(660px,calc(100vw - 32px)); max-height: calc(100dvh - 32px); display: flex; flex-direction: column; background: var(--surface); border-radius: 10px; box-shadow: 0 16px 48px rgb(0 0 0 / 16%); }.assign-dialog header { display: flex; align-items: start; justify-content: space-between; gap: var(--space-4); padding: var(--panel-padding); border-bottom: 1px solid var(--border); }.assign-dialog header h2 { margin: 0 0 var(--space-2); font-size: 19px; }.assign-dialog header p { margin: 0; color: var(--muted); font-size: 13px; }.assign-body { padding: var(--panel-padding); overflow: auto; }.assign-search { display: flex; align-items: end; gap: var(--control-gap); }.assign-search label { flex: 1; min-width: 0; }.assign-search input { width: 100%; }.assign-runs { list-style: none; padding: 0; margin-block: var(--space-4); }.assign-runs li { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); padding-block: var(--space-3); border-bottom: 1px solid var(--border); }.assign-runs li > div { min-width: 0; }.assign-runs strong { display: block; font-weight: 500; overflow-wrap: anywhere; }.assign-runs span { color: var(--muted); font-size: 12px; }.assign-runs button { flex-shrink: 0; }footer { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); font-size: 12px; }
</style>
