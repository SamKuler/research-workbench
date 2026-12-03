<script setup lang="ts">
import { NodeViewWrapper, nodeViewProps } from '@tiptap/vue-3';
import ResultCard from './ResultCard.vue';
defineProps(nodeViewProps);
</script>
<template>
  <NodeViewWrapper class="document-result" contenteditable="false"
    ><ResultCard
      :result-id="node.attrs.resultId"
      :revision="node.attrs.revision"
      :allow-version-selection="false"
      embedded
  /></NodeViewWrapper>
</template>
