<script setup lang="ts">
import { ToastClose, ToastProvider, ToastRoot, ToastViewport } from 'reka-ui';
import { CheckCircle2, X } from 'lucide-vue-next';

const message = defineModel<string>({ required: true });
</script>

<template>
  <Teleport v-if="message" to="body">
    <ToastProvider label="操作提示">
      <ToastRoot :key="message" class="action-notice" type="background" @update:open="!$event && (message = '')">
        <CheckCircle2 :size="16" aria-hidden="true" />
        <span>{{ message }}</span>
        <ToastClose class="icon-button" aria-label="关闭提示"><X :size="15" /></ToastClose>
      </ToastRoot>
      <ToastViewport class="action-notice-viewport" label="操作提示" />
    </ToastProvider>
  </Teleport>
</template>

<style>
.action-notice-viewport {
  position: fixed;
  z-index: 20;
  bottom: calc(var(--space-6) + env(safe-area-inset-bottom));
  right: var(--page-padding-x);
  max-width: min(420px, 100% - 2 * var(--page-padding-x));
  padding: 0;
  margin: 0;
  list-style: none;
}
.action-notice {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  border: 1px solid var(--border);
  border-radius: var(--popup-radius);
  padding: var(--space-1) var(--space-1) var(--space-1) var(--space-4);
  background: var(--surface);
  box-shadow: var(--popup-shadow);
  font: var(--font-data);
  overflow-wrap: anywhere;
}
.action-notice > svg { flex: none; color: var(--accent); }
.action-notice .icon-button { flex: none; color: var(--muted); }
</style>
