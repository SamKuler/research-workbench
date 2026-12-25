<script lang="ts">
let activeCopy: { dismiss: () => void } | undefined;
</script>

<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import { Check, Copy } from 'lucide-vue-next';

const props = defineProps<{ text: string; label: string; iconOnly?: boolean }>();
const feedback = ref('');
let timer: ReturnType<typeof setTimeout> | undefined;
function reset() {
  clearTimeout(timer);
  feedback.value = '';
  if (activeCopy?.dismiss === reset) activeCopy = undefined;
}
watch(() => props.text, reset);
onBeforeUnmount(reset);
async function copy() {
  activeCopy?.dismiss();
  const attempt = { dismiss: reset };
  activeCopy = attempt;
  let message: string;
  try {
    await navigator.clipboard.writeText(props.text);
    message = '已复制';
  } catch {
    message = '复制失败，请手动复制';
  }
  if (activeCopy !== attempt) return;
  feedback.value = message;
  timer = setTimeout(reset, 2400);
}
</script>

<template>
  <button type="button" class="copy-action" :class="{ 'icon-button': iconOnly }"
    :aria-label="label" :title="label" @click="copy">
    <Check v-if="feedback === '已复制'" :size="16" />
    <Copy v-else :size="16" />
    <template v-if="!iconOnly">{{ label }}</template>
    <Teleport to="body" v-if="feedback">
      <span class="copy-feedback" role="status">{{ feedback }}</span>
    </Teleport>
  </button>
</template>

<style scoped>
.copy-feedback {
  position: fixed;
  left: 50%;
  transform: translateX(-50%);
  bottom: calc(var(--space-6) + env(safe-area-inset-bottom));
  z-index: 300;
  max-width: calc(100vw - 32px);
  background: var(--ink);
  color: white;
  border-radius: 5px;
  padding: 5px 9px;
  font: var(--font-data);
  pointer-events: none;
}
</style>
