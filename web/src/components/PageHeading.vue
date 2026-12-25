<script setup lang="ts">
defineProps<{ title: string; truncate?: boolean }>();
</script>

<template>
  <header class="page-heading">
    <div class="heading-title" :class="{ truncate }">
      <slot name="back" />
      <h1 :title="truncate ? title : undefined">{{ title }}</h1>
      <span v-if="$slots.meta" class="heading-meta"><slot name="meta" /></span>
    </div>
    <div v-if="$slots.default" class="heading-actions"><slot /></div>
  </header>
</template>

<style scoped>
.page-heading {
  display: flex;
  flex: none;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  margin-bottom: var(--space-5);
}
.heading-title, .heading-actions {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--toolbar-gap);
}
.heading-title { align-items: flex-start; min-height: var(--control-height); }
h1 {
  margin: calc((var(--control-height) - 1lh) / 2) 0 0;
  overflow-wrap: anywhere;
  text-wrap: balance;
}
.heading-title.truncate { flex: 1; }
.truncate h1 { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.heading-meta {
  color: var(--muted);
  font-size: 13px;
  line-height: var(--control-height);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.heading-meta:empty, .heading-actions:empty { display: none; }
.heading-actions { min-height: var(--control-height); margin-left: auto; flex-wrap: wrap; justify-content: flex-end; }
.page-heading :deep(.icon-button), .heading-actions :deep(.pin-control) {
  flex: none;
  width: var(--control-height);
  min-height: var(--control-height);
}
.page-heading :deep(.icon-button) { color: var(--muted); }
.page-heading :deep(.icon-button:hover) { color: var(--accent); }
.heading-actions :deep(:is(button, .button):not(.icon-button, .pin-control)) {
  min-height: var(--control-height);
}
.heading-actions :deep(button[aria-expanded="true"]) {
  color: var(--accent);
  border-color: #b6d5df;
  background: #eaf4f7;
}
@media (max-width: 700px) {
  .page-heading { margin-bottom: var(--space-4); gap: var(--space-2); }
  .heading-actions { gap: var(--space-1); }
  .heading-actions :deep(:is(button, .button):not(.icon-button, .pin-control)) { padding-inline: 9px; }
  .heading-meta { font-size: 12px; }
}
@media (max-width: 380px) {
  .heading-actions :deep(.compact-action) { min-width: 44px; }
  .heading-actions :deep(.compact-action > span) { display: none; }
}
</style>
