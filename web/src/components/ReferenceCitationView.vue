<script setup lang="ts">
import { computed, ref, onBeforeUnmount } from 'vue';
import { useRoute } from 'vue-router';
import { NodeViewWrapper, nodeViewProps } from '@tiptap/vue-3';
import { api } from '../lib/api';
import type { Reference } from '../lib/references';
import { parseCitation, citationLabel, citationSnapshot } from '../lib/citations';
const props = defineProps(nodeViewProps);
const route = useRoute();
const editable = ref(props.editor.isEditable);
const syncEditable = () => { editable.value = props.editor.isEditable; };
props.editor.on('update', syncEditable);
onBeforeUnmount(() => props.editor.off('update', syncEditable));
const citation = computed(() => parseCitation(props.node.attrs));
const expanded = ref(false), busy = ref(false), error = ref('');
async function refresh() {
  const original = citation.value;
  if (!original || busy.value || !props.editor.isEditable) return;
  busy.value = true; error.value = '';
  try {
    const reference = await api<Reference>(`/references/${encodeURIComponent(original.referenceId)}`);
    if (reference.id !== original.referenceId) throw new Error('文献标识不匹配');
    if (!props.editor.isDestroyed && props.editor.isEditable && citation.value === original) props.updateAttributes(citationSnapshot(reference));
  } catch (reason) { error.value = reason instanceof Error ? reason.message : '文献读取失败'; }
  finally { busy.value = false; }
}
</script>
<template>
  <NodeViewWrapper as="span" class="reference-citation" contenteditable="false">
    <button type="button" class="citation-label" :aria-expanded="expanded" @click="expanded = !expanded">{{ citation ? citationLabel(citation) : '文献引用信息不完整' }}</button>
    <span v-if="expanded && citation" class="citation-details">
      <a :href="`/projects/${encodeURIComponent(String(route.params.projectId || ''))}/references/${encodeURIComponent(citation.referenceId)}`" target="_blank" rel="noopener noreferrer">打开文献</a>
      <span>快照 v{{ citation.snapshot.version }}</span>
      <button v-if="editable" type="button" :disabled="busy" @click="refresh">{{ busy ? '正在更新…' : '更新为最新元数据' }}</button>
      <span v-if="error" role="alert">{{ error }}</span>
    </span>
  </NodeViewWrapper>
</template>
<style scoped>
.reference-citation { display:inline; position:relative; }
.citation-label { display:inline; border:0; padding:0 2px; background:var(--surface-alt, #f0f4f7); color:var(--accent, #245580); font:inherit; text-align:left; }
.citation-details { display:inline-flex; align-items:center; flex-wrap:wrap; gap:8px; padding:6px; border:1px solid var(--border, #ccd3da); border-radius:4px; font-size:12px; }
</style>
