<script setup lang="ts">
import { ChevronRight } from 'lucide-vue-next';
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui';
defineProps<{ title: string }>();
</script>

<template>
  <CollapsibleRoot class="app-disclosure" :unmount-on-hide="false">
    <CollapsibleTrigger class="app-disclosure-trigger">
      <ChevronRight class="app-disclosure-chevron" :size="16" aria-hidden="true" />
      <span>{{ title }}</span>
    </CollapsibleTrigger>
    <CollapsibleContent class="app-disclosure-content"><div class="app-disclosure-body"><slot /></div></CollapsibleContent>
  </CollapsibleRoot>
</template>

<style scoped>
.app-disclosure { border-top: 1px solid var(--border); }
.app-disclosure-trigger { width: 100%; justify-content: flex-start; gap: 8px; padding: 12px 0; border: 0; border-radius: 0; background: transparent; color: var(--muted); font-size: 13px; text-align: left; white-space: normal; }
.app-disclosure-trigger:hover { background: transparent; color: var(--ink); }
.app-disclosure-chevron { flex-shrink: 0; }
.app-disclosure-trigger[data-state='open'] .app-disclosure-chevron { transform: rotate(90deg); }
.app-disclosure-body { padding: 0 0 14px 24px; }
</style>
