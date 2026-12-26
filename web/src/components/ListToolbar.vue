<script setup lang="ts">
import { ref } from 'vue';
import { FilterX } from 'lucide-vue-next';
import SearchField from './ui/SearchField.vue';

defineProps<{ label: string; placeholder?: string; submitLabel?: string; active?: boolean }>();
const emit = defineEmits<{ clear: []; submit: [] }>();
const query = defineModel<string>({ required: true });
const field = ref<InstanceType<typeof SearchField>>();
function clear() {
  emit('clear');
  field.value?.focus();
}
</script>

<template>
  <div class="list-toolbar" role="search" :aria-label="label">
    <div class="toolbar-row">
      <SearchField ref="field" v-model="query" :label="label" :placeholder="placeholder" :submit-label="submitLabel"
        @submit="$emit('submit')" />
      <div class="toolbar-filters"><slot /></div>
      <button v-if="query || active" class="toolbar-reset icon-button" type="button" title="清除筛选"
        aria-label="清除筛选" @click="clear"><FilterX :size="17" /></button>
      <div v-if="$slots.actions" class="toolbar-actions"><slot name="actions" /></div>
    </div>
  </div>
</template>

<style scoped>
.list-toolbar {
  container: toolbar / inline-size;
  min-width: 0;
  flex: none;
  margin-bottom: var(--space-4);
  font-size: 13px;
}
.toolbar-filters, .toolbar-actions { display: flex; }
.toolbar-row, .toolbar-filters, .toolbar-actions {
  align-items: center;
  gap: var(--control-gap);
}
.toolbar-row {
  display: grid;
  grid-template-columns: min(35cqi, 400px) minmax(0, max-content) var(--control-height) minmax(max-content, 1fr);
}
.toolbar-filters { min-width: 0; }
.toolbar-filters :deep(.app-select-trigger) {
  width: clamp(112px, 15cqi, 152px);
  gap: var(--space-2);
}
.toolbar-filters :deep(.wide-filter) { width: clamp(136px, 19cqi, 224px); }
.toolbar-reset {
  flex: none;
  width: var(--control-height);
  min-height: var(--control-height);
  color: var(--accent);
}
.toolbar-actions { grid-column: 4; margin-left: auto; gap: var(--toolbar-gap); }
.toolbar-actions:empty { display: none; }
.toolbar-actions > :deep(:is(button, .button)) {
  min-height: var(--control-height);
}
.toolbar-filters :deep(.is-filtered), .toolbar-actions :deep(.filter-toggle[aria-pressed="true"]) {
  color: var(--accent);
  border-color: #b6d5df;
  background: #edf7fa;
}
@container toolbar (max-width: 960px) {
  .toolbar-filters :deep(.app-select-trigger) { padding-inline: 8px; gap: 4px; }
}
@container toolbar (max-width: 760px) {
  .toolbar-row {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: var(--toolbar-gap) 0;
    reading-flow: grid-rows;
  }
  .search-field, .toolbar-reset { grid-area: 1 / 1; }
  .toolbar-actions { grid-area: 1 / 2; margin-left: var(--toolbar-gap); }
  .toolbar-filters { grid-area: 2 / 1 / 3 / -1; gap: var(--toolbar-gap); }
  .toolbar-reset { justify-self: end; position: relative; }
  .toolbar-reset:hover { background: transparent; }
  .toolbar-row:has(.toolbar-reset) .search-field :deep(input) { padding-right: var(--control-height); }
  .toolbar-row:has(.toolbar-reset) .search-field :deep(input::-webkit-search-cancel-button) { display: none; }
  .toolbar-filters :deep(.app-select-trigger) { flex: 1 1 0; width: auto; padding-inline: 10px; gap: 4px; }
  .toolbar-filters :deep(.wide-filter) { flex-grow: 1.2; }
  .toolbar-actions :deep(.button), .toolbar-actions :deep(.filter-toggle) { padding-inline: 10px; }
}
@container toolbar (max-width: 360px) {
  .toolbar-filters :deep(.app-select-trigger) { padding-inline: 5px; gap: 2px; }
  .toolbar-actions > :deep(:is(button, .button)) { width: 96px; gap: 6px; padding-inline: 8px; }
  .toolbar-actions :deep(.compact-label) { display: none; }
}
</style>
