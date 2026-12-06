<script setup lang="ts">
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue';
import { FolderTree, Pencil } from 'lucide-vue-next';
import { api, put } from '../lib/api';
import { projectRoleKey, canRun } from '../lib/access';
import type { Experiment, Run } from '../lib/types';
import AppSelect from './ui/AppSelect.vue';
const props = defineProps<{ run: Run }>();
const emit = defineEmits<{ changed: [] }>();
const role = inject(projectRoleKey), canEdit = computed(() => canRun(role?.value));
const rows = ref<Experiment[]>([]), editing = ref(false), selected = ref(''), error = ref(''), loading = ref(false), loaded = ref(false), busy = ref(false);
let generation = 0;
const child = computed(() => rows.value.find(row => row.id === props.run.experiment_id));
const parent = computed(() => rows.value.find(row => row.id === child.value?.parent_id));
const missingLabel = computed(() => loading.value ? '所属子实验读取中…' : loaded.value ? '子实验已移至回收站' : '所属子实验读取失败');
const options = computed(() => [{ value: '', label: '未归属' }, ...rows.value.filter(row => row.parent_id).map(row => ({ value: row.id, label: `${rows.value.find(root => root.id === row.parent_id)?.title || '实验'} / ${row.title}` })), ...(props.run.experiment_id && !child.value ? [{ value: props.run.experiment_id, label: missingLabel.value, disabled: true }] : [])]);
async function load() {
  const seq = ++generation; loading.value = true; loaded.value = false; error.value = '';
  try { const data = await api<Experiment[]>(`/experiments?project_id=${props.run.project_id}`); if (seq === generation) { rows.value = data; loaded.value = true; } }
  catch (cause) { if (seq === generation) error.value = cause instanceof Error ? cause.message : '实验读取失败'; }
  finally { if (seq === generation) loading.value = false; }
}
watch([() => props.run.id, () => props.run.project_id], () => { rows.value = []; editing.value = false; busy.value = false; selected.value = props.run.experiment_id || ''; void load(); }, { immediate: true });
watch(() => props.run.experiment_id, value => { if (!editing.value) selected.value = value || ''; });
async function save() {
  if (busy.value) return;
  const seq = generation; busy.value = true; error.value = '';
  try { await put(`/runs/${props.run.id}/experiment`, { experiment_id: selected.value || null }); if (seq === generation) { editing.value = false; emit('changed'); } }
  catch (cause) { if (seq === generation) error.value = cause instanceof Error ? cause.message : '归属保存失败'; }
  finally { if (seq === generation) busy.value = false; }
}
onBeforeUnmount(() => { generation++; });
</script>
<template>
  <div class="run-experiment-link"><div class="assignment-current"><FolderTree :size="15" aria-hidden="true" /><span>所属实验</span><template v-if="child"><RouterLink v-if="parent" :to="`/projects/${run.project_id}/experiments/${parent.id}`">{{ parent.title }}</RouterLink><span v-if="parent">/</span><RouterLink :to="`/projects/${run.project_id}/experiments/${child.id}`">{{ child.title }}</RouterLink></template><span v-else>{{ run.experiment_id ? missingLabel : '未归属' }}</span><button v-if="canEdit && !editing" class="text-button" :disabled="loading" @click="selected = run.experiment_id || ''; editing = true"><Pencil :size="14" />设置归属</button></div>
    <form v-if="editing" class="assignment-form" @submit.prevent="save"><label>子实验<AppSelect v-model="selected" :options="options" :disabled="busy || loading" aria-label="运行所属子实验" /></label><div><button class="primary" :disabled="busy || loading" type="submit">{{ busy ? '保存中…' : '保存归属' }}</button><button type="button" :disabled="busy" @click="editing = false">取消</button></div></form>
    <p v-if="error" class="error" role="alert">{{ error }} <button v-if="!editing" @click="load">重试</button></p>
  </div>
</template>
<style scoped>
.run-experiment-link { margin-block: var(--space-3); font-size: 13px; }.assignment-current { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); }.assignment-current > span { color: var(--muted); }.assignment-current a { overflow-wrap: anywhere; }.assignment-form { display: flex; flex-wrap: wrap; align-items: end; gap: var(--space-3); margin-top: var(--space-3); }.assignment-form label { flex: 1; min-width: min(100%,240px); max-width: 560px; }.assignment-form > div { display: flex; gap: var(--control-gap); }
</style>
