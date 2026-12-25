<script setup lang="ts">
import type { Run } from '../lib/types';

defineProps<{ run: Pick<Run, 'name' | 'completed' | 'total'> }>();
</script>

<template>
  <div class="run-progress list-meta">
    <progress v-if="run.total && run.total >= run.completed" :value="run.completed"
      :max="run.total" :aria-label="`${run.name} 进度`" />
    <span v-if="run.total == null">已完成 {{ run.completed }}</span>
    <span v-else>{{ run.completed }} / {{ run.total }}</span>
  </div>
</template>

<style scoped>
.run-progress {
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow-wrap: anywhere;
}
.run-progress progress { min-width: 0; }
</style>
