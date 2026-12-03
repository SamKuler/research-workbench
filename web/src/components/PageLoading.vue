<script setup lang="ts">
withDefaults(defineProps<{ label?: string; compact?: boolean }>(), {
  label: '正在读取…',
  compact: false,
});
</script>
<template>
  <div class="page-loading" :class="{ compact }" role="status" aria-busy="true">
    <span class="loading-label">{{ label }}</span>
    <div
      v-for="n in compact ? 3 : 6"
      :key="n"
      class="loading-row"
      aria-hidden="true"
    >
      <span /><span />
    </div>
  </div>
</template>
<style scoped>
.page-loading {
  min-height: 340px;
  width: 100%;
  position: relative;
  padding-top: 27px;
}
.page-loading.compact {
  min-height: 190px;
}
.loading-label {
  font-size: 13px;
  color: var(--muted);
  position: absolute;
  top: 0;
  left: 0;
}
.loading-row {
  height: 48px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  border-bottom: 1px solid var(--border);
}
.loading-row span {
  height: 9px;
  background: #eceff2;
  border-radius: 3px;
  width: 55%;
}
.loading-row span:last-child {
  width: 16%;
}
</style>
