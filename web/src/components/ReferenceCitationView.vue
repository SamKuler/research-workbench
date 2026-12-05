<script setup lang="ts">
import { computed, ref, onBeforeUnmount } from 'vue';
import { useRoute } from 'vue-router';
import { NodeViewWrapper, nodeViewProps } from '@tiptap/vue-3';
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent, PopoverClose } from 'reka-ui';
import { X, ExternalLink, RefreshCw } from 'lucide-vue-next';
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
    <PopoverRoot v-model:open="expanded">
      <PopoverTrigger as-child>
        <button type="button" class="citation-label">{{ citation ? citationLabel(citation) : '文献引用信息不完整' }}</button>
      </PopoverTrigger>
      <PopoverPortal>
        <PopoverContent v-if="citation" as-child side="bottom" align="start" :side-offset="8" :collision-padding="12" aria-label="文献引用详情">
          <div class="citation-details">
            <header>
              <strong>文献引用</strong>
              <PopoverClose as-child><button type="button" class="icon-button" aria-label="关闭文献引用详情"><X :size="16" /></button></PopoverClose>
            </header>
            <p class="citation-title">{{ citation.snapshot.title }}</p>
            <p class="citation-version">快照 v{{ citation.snapshot.version }}<span v-if="editable"> · 元数据更新后可手动刷新</span></p>
            <div class="citation-actions">
              <a :href="`/projects/${encodeURIComponent(String(route.params.projectId || ''))}/references/${encodeURIComponent(citation.referenceId)}`" target="_blank" rel="noopener noreferrer"><ExternalLink :size="14" />打开文献</a>
              <button v-if="editable" type="button" :disabled="busy" @click="refresh"><RefreshCw :size="14" />{{ busy ? '正在更新…' : '更新为最新元数据' }}</button>
            </div>
            <p v-if="error" class="error" role="alert">{{ error }}</p>
          </div>
        </PopoverContent>
      </PopoverPortal>
    </PopoverRoot>
  </NodeViewWrapper>
</template>
<style scoped>
.reference-citation { display: inline; }
.citation-label {
  display: inline; min-height: 0; border: 0; padding: 0 2px;
  border-radius: 3px; background: var(--canvas); color: var(--accent);
  font: inherit; text-align: left; white-space: normal; overflow-wrap: anywhere;
  box-decoration-break: clone; -webkit-box-decoration-break: clone;
}
.citation-details {
  width: min(360px, calc(100vw - 24px)); max-height: var(--reka-popover-content-available-height);
  overflow: auto; z-index: 1200; padding: var(--space-4);
  border: 1px solid var(--border); border-radius: var(--popup-radius);
  background: var(--surface); box-shadow: var(--popup-shadow); color: var(--ink); font-size: 13px;
}
.citation-details header { display: flex; align-items: center; justify-content: space-between; gap: var(--control-gap); }
.citation-details header strong { font-size: 14px; }
.citation-title { margin: var(--space-3) 0 var(--space-2); line-height: 1.6; overflow-wrap: anywhere; }
.citation-version { margin: 0 0 var(--space-3); color: var(--muted); font-size: 12px; line-height: 1.6; }
.citation-actions { display: flex; align-items: center; gap: var(--control-gap); flex-wrap: wrap; }
.citation-actions a { display: inline-flex; align-items: center; gap: 6px; min-height: 36px; }
.citation-actions button { font-size: 12px; }
.citation-details .error { margin: var(--space-3) 0 0; overflow-wrap: anywhere; }
</style>
