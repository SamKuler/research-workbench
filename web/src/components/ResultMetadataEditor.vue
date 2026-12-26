<script setup lang="ts">
import { computed } from 'vue';
import { Plus, Trash2 } from 'lucide-vue-next';

const metadata = defineModel<Record<string, unknown>>({ required: true });
const emit = defineEmits<{ pending: [value: boolean] }>();
const notes = [
  { key: 'limitations', label: '局限与边界' },
  { key: 'case_notes', label: '补充说明' },
];
const sources = computed<unknown[]>(() => {
  const value = metadata.value.sources;
  return Array.isArray(value) ? value : value == null ? [] : [value];
});
function textSource(title: string) {
  return /^https?:\/\//i.test(title) ? { title, url: title } : { title };
}
const sourceRows = computed(() => sources.value.flatMap((item, index) => {
  if (typeof item === 'string') return [{ index, ...textSource(item), date: '', slides: '' }];
  if (!item || typeof item !== 'object' || !('title' in item) || typeof item.title !== 'string') return [];
  const row = item as Record<string, unknown>;
  return [{ index, title: item.title, url: typeof row.url === 'string' ? row.url : '',
    date: typeof row.date === 'string' ? row.date : '', slides: Array.isArray(row.slides) ? row.slides.join('、') : '' }];
}));
function update(key: string, value: unknown) {
  metadata.value = { ...metadata.value, [key]: value };
}
function lines(key: string) {
  const value = metadata.value[key];
  return Array.isArray(value) ? value.filter(line => typeof line === 'string').join('\n') : '';
}
function updateLines(key: string, value: string) {
  const old = metadata.value[key];
  const other = Array.isArray(old) ? old.filter(line => typeof line !== 'string') : [];
  update(key, [...value.split('\n'), ...other]);
}
function updateSource(index: number, key: string, value: string) {
  const list = [...sources.value];
  const old = list[index];
  const row: Record<string, unknown> = typeof old === 'string' ? textSource(old) : { ...old as Record<string, unknown> };
  if (key === 'slides') {
    const pages = value.split(/[,，、\s]+/).filter(Boolean);
    if (pages.length) row.slides = pages.map(page => /^\d+$/.test(page) ? Number(page) : page);
    else delete row.slides;
  }
  else row[key] = value;
  list[index] = typeof old === 'string' && key === 'title' && !row.url ? value : row;
  update('sources', Array.isArray(metadata.value.sources) ? list : list[0]);
}
</script>

<template>
  <details class="result-metadata">
    <summary>结果说明与来源</summary>
    <div class="metadata-fields">
      <label>结果描述<textarea rows="3" :value="typeof metadata.description === 'string' ? metadata.description : ''"
        @input="update('description', ($event.target as HTMLTextAreaElement).value)" /></label>
      <div class="note-fields">
        <label v-for="note in notes" :key="note.key">{{ note.label }}
          <textarea rows="3" placeholder="每行一条" :value="lines(note.key)"
            @input="updateLines(note.key, ($event.target as HTMLTextAreaElement).value)" />
        </label>
      </div>
      <div class="source-heading">
        <span>来源</span>
        <button type="button" @click="update('sources', [...sources, { title: '' }])"><Plus :size="15" />添加来源</button>
      </div>
      <div v-for="(row, n) in sourceRows" :key="row.index" class="source-fields">
        <label>来源名称<input required :value="row.title" @input="updateSource(row.index, 'title', ($event.target as HTMLInputElement).value)" /></label>
        <label>链接<input placeholder="https://" :value="row.url" @input="updateSource(row.index, 'url', ($event.target as HTMLInputElement).value)" /></label>
        <label>日期<input placeholder="年-月-日" :value="row.date" @input="updateSource(row.index, 'date', ($event.target as HTMLInputElement).value)" /></label>
        <label>页码<input placeholder="如 5、6" :value="row.slides"
          @input="emit('pending', ($event.target as HTMLInputElement).value !== row.slides)" @blur="emit('pending', false)"
          @change="updateSource(row.index, 'slides', ($event.target as HTMLInputElement).value)" /></label>
        <button type="button" class="icon-button" :aria-label="`删除来源 ${n + 1}`" title="删除来源"
          @click="update('sources', sources.filter((_, i) => i !== row.index))"><Trash2 :size="15" /></button>
      </div>
    </div>
  </details>
</template>

<style scoped>
.result-metadata { border-block: 1px solid var(--border); padding-block: var(--space-3); }
summary { cursor: pointer; font-weight: 500; }
.metadata-fields, .note-fields, .source-fields { display: grid; gap: var(--space-3); }
.metadata-fields { padding-top: var(--space-3); }
.note-fields { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.source-heading { display: flex; align-items: center; justify-content: space-between; font-size: 13px; font-weight: 500; }
.source-fields { grid-template-columns: 1.5fr 1.5fr 1fr 1fr auto; align-items: end; }
label { min-width: 0; }
input, textarea { width: 100%; }
@media (max-width: 700px) {
  .source-fields { grid-template-columns: repeat(2, minmax(0, 1fr)) auto; }
  .source-fields button { grid-column: 3; grid-row: 1; }
  .note-fields { grid-template-columns: minmax(0, 1fr); }
}
</style>
