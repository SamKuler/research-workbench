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
.app-disclosure { min-width: 0; }
.app-disclosure-trigger { width: fit-content; max-width: 100%; min-height: 36px; justify-content: flex-start; gap: 8px; padding: var(--space-2) 0; border: 0; border-radius: 0; background: transparent; color: var(--muted); font-size: 13px; text-align: left; white-space: normal; }
.app-disclosure-trigger:hover { background: transparent; color: var(--ink); }
.app-disclosure-chevron { flex-shrink: 0; }
.app-disclosure-trigger[data-state='open'] .app-disclosure-chevron { transform: rotate(90deg); }
.app-disclosure-body { padding: var(--space-2) 0 var(--space-3) var(--space-6); }
</style>
