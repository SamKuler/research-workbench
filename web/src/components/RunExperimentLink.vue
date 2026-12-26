<script setup lang="ts">
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue';
import { FolderTree, Pencil } from 'lucide-vue-next';
import { api, ApiError, put } from '../lib/api';
import { projectRoleKey, canRun } from '../lib/access';
import type { Experiment, Run } from '../lib/types';
import AppSelect from './ui/AppSelect.vue';
const props = defineProps<{ run: Run; refreshKey: number }>();
const emit = defineEmits<{ changed: [] }>();
const role = inject(projectRoleKey), canEdit = computed(() => canRun(role?.value));
const rows = ref<Experiment[]>([]), loading = ref(false), readError = ref('');
const editing = ref(false), selected = ref(''), busy = ref(false), saveError = ref('');
let readRequest = 0;
const child = computed(() => rows.value.find(row => row.id === props.run.experiment_id));
const parent = computed(() => rows.value.find(row => row.id === child.value?.parent_id));
const missingLabel = computed(() => loading.value ? '所属子实验读取中…' : readError.value ? '所属子实验读取失败' : '子实验已移至回收站');
const missingSelection = computed(() => !!selected.value && !rows.value.some(row => row.id === selected.value));
const options = computed(() => [
  { value: '', label: '未归属' },
  ...rows.value.filter(row => row.parent_id).map(row => ({
    value: row.id, label: `${rows.value.find(root => root.id === row.parent_id)?.title || '实验'} / ${row.title}`,
  })),
  ...(missingSelection.value ? [{ value: selected.value, label: missingLabel.value, disabled: true }] : []),
]);
async function load() {
  const seq = ++readRequest;
  loading.value = true;
  readError.value = '';
  try {
    const data = await api<Experiment[]>(`/experiments?project_id=${props.run.project_id}`);
    if (seq === readRequest) rows.value = data;
  } catch (cause) {
    if (seq !== readRequest) return;
    if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) rows.value = [];
    readError.value = cause instanceof Error ? cause.message : '实验读取失败';
  } finally { if (seq === readRequest) loading.value = false; }
}
watch([() => props.run.experiment_id, () => props.refreshKey], load, { immediate: true });
function edit() {
  selected.value = props.run.experiment_id || '';
  saveError.value = '';
  editing.value = true;
}
async function save() {
  if (busy.value) return;
  busy.value = true;
  saveError.value = '';
  try {
    await put(`/runs/${props.run.id}/experiment`, { experiment_id: selected.value || null });
    editing.value = false;
    emit('changed');
  } catch (cause) { saveError.value = cause instanceof Error ? cause.message : '归属保存失败'; }
  finally { busy.value = false; }
}
onBeforeUnmount(() => { readRequest++; });
</script>
<template>
  <div class="run-experiment-link">
    <div class="assignment-current">
      <FolderTree :size="15" aria-hidden="true" /><span>所属实验</span>
      <template v-if="child">
        <RouterLink v-if="parent" :to="`/projects/${run.project_id}/experiments/${parent.id}`">{{ parent.title }}</RouterLink>
        <span v-if="parent">/</span>
        <RouterLink :to="`/projects/${run.project_id}/experiments/${child.id}`">{{ child.title }}</RouterLink>
      </template>
      <span v-else>{{ run.experiment_id ? missingLabel : '未归属' }}</span>
      <button v-if="canEdit && !editing" class="text-button" :disabled="loading || !!readError" @click="edit"><Pencil :size="14" />设置归属</button>
    </div>
    <form v-if="editing" class="assignment-form" @submit.prevent="save">
      <label>子实验<AppSelect v-model="selected" :options="options" :disabled="busy || loading" aria-label="运行所属子实验" /></label>
      <div>
        <button class="primary" :disabled="busy || loading || !!readError || missingSelection" type="submit">{{ busy ? '保存中…' : '保存归属' }}</button>
        <button type="button" :disabled="busy" @click="editing = false">取消</button>
      </div>
    </form>
    <p v-if="readError" class="error" role="alert">{{ readError }} <button @click="load">重试</button></p>
    <p v-if="editing && saveError" class="error" role="alert">{{ saveError }}</p>
  </div>
</template>
<style scoped>
.run-experiment-link { margin-block: var(--space-3); font-size: 13px; }.assignment-current { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); }.assignment-current > span { color: var(--muted); }.assignment-current a { overflow-wrap: anywhere; }.assignment-form { display: flex; flex-wrap: wrap; align-items: end; gap: var(--space-3); margin-top: var(--space-3); }.assignment-form label { flex: 1; min-width: min(100%,240px); max-width: 560px; }.assignment-form > div { display: flex; gap: var(--control-gap); }
</style>
