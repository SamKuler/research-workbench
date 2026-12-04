<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { api } from '../lib/api';
import type { Milestone } from '../lib/types';
import AppSelect from './ui/AppSelect.vue';
const props = defineProps<{ projectId: string; modelValue: string | null; disabled?: boolean }>();
const emit = defineEmits<{ 'update:modelValue': [value: string | null] }>();
const milestones = ref<Milestone[]>([]), loading = ref(false), error = ref('');
let request = 0;
let controller: AbortController | undefined;
const options = computed(() => {
  const rows = [{ value: '', label: '未归属里程碑' }, ...milestones.value.map(item => ({ value: item.id, label: item.title }))];
  if (props.modelValue && !milestones.value.some(item => item.id === props.modelValue)) {
    rows.push({ value: props.modelValue, label: loading.value ? '正在读取当前关联…' : '当前关联（不可用）' });
  }
  return rows;
});
async function load() {
  const seq = ++request;
  controller?.abort(); controller = new AbortController();
  loading.value = true; error.value = '';
  try {
    const rows = await api<Milestone[]>(`/milestones?project_id=${props.projectId}`, { signal: controller.signal });
    if (seq === request) milestones.value = rows;
  } catch (cause) {
    if (seq === request) error.value = cause instanceof Error ? cause.message : '里程碑读取失败';
  } finally { if (seq === request) loading.value = false; }
}
watch(() => props.projectId, () => { milestones.value = []; void load(); }, { immediate: true });
onBeforeUnmount(() => { request++; controller?.abort(); });
</script>
<template>
  <div class="milestone-picker">
    <AppSelect :model-value="modelValue || ''" :options="options" :disabled="disabled || loading || Boolean(error)" aria-label="所属里程碑" @update:model-value="emit('update:modelValue', $event || null)" />
    <p v-if="error" class="error" role="alert">{{ error }} <button type="button" :disabled="disabled" @click="load">重试</button></p>
  </div>
</template>
<style scoped>
.milestone-picker { min-width: 0; }
.milestone-picker p { margin: 6px 0 0; font-size: 12px; }
.milestone-picker p button { padding: 0 4px; border: 0; background: transparent; color: var(--accent); }
</style>
