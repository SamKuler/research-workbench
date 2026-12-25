<script setup lang="ts">
import { computed } from 'vue';
import { Download } from 'lucide-vue-next';
import type { Result } from '../lib/types';

const props = defineProps<{ result: Result; iconOnly?: boolean }>();
const format = computed(() => props.result.kind === 'table' ? 'csv' : props.result.kind === 'chart' ? 'svg' : 'json');
const link = computed(() => {
  const { id, revision } = props.result;
  const endpoint = format.value === 'svg' ? 'chart.svg?' : `export?format=${format.value}&`;
  return `/api/results/${id}/${endpoint}revision=${revision}`;
});
const label = computed(() => `导出 ${format.value.toUpperCase()}`);
</script>

<template>
  <a class="button" :class="{ 'icon-button': iconOnly }" :href="link"
    :download="`${result.title}-v${result.revision}.${format}`"
    :title="`${label} · v${result.revision}`"
    :aria-label="iconOnly ? `${label}：${result.title} v${result.revision}` : label">
    <Download :size="16" /><span v-if="!iconOnly">{{ label }}</span>
  </a>
</template>
