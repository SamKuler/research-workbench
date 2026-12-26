<script setup lang="ts">
import { computed, inject } from 'vue';
import { Pin, PinOff } from 'lucide-vue-next';
import { projectPinsKey, type PinKind } from '../lib/projectPins';
const props = defineProps<{ kind: PinKind; resourceId: string; title: string }>();
const pins = inject(projectPinsKey)!;
const pinned = computed(() => pins.isPinned(props.kind, props.resourceId));
const action = computed(() => `${pinned.value ? '取消置顶' : '置顶'}：${props.title}`);
</script>
<template>
  <button v-if="pins.canEdit.value" type="button" class="pin-control" :class="{ 'is-pinned': pinned }"
    :aria-label="action" :title="pinned ? '取消项目置顶' : '在项目中置顶'" :aria-pressed="pinned"
    :disabled="!pins.ready.value" :aria-disabled="pins.isPending(kind, resourceId)"
    @click.stop="pins.toggle(kind, resourceId, title)" @pointerdown.stop @dragstart.prevent>
    <PinOff v-if="pinned" :size="15" class="pin-off" aria-hidden="true" />
    <Pin :size="15" class="pin-icon" aria-hidden="true" />
  </button>
  <span v-else-if="pinned" class="pin-indicator" role="img" :aria-label="`已置顶：${title}`" title="项目置顶"><Pin :size="15" aria-hidden="true" /></span>
</template>
<style scoped>
.pin-control, .pin-indicator { display: inline-flex; align-items: center; justify-content: center; flex: 0 0 auto; width: 32px; min-height: 32px; padding: 6px; color: var(--muted); }
.pin-control { border: 0; background: transparent; border-radius: 5px; }
.pin-control:hover { background: var(--control-hover); color: var(--ink); }
.pin-control.is-pinned, .pin-indicator { color: var(--accent); }
.pin-off { display: none; }
.pin-control.is-pinned:hover .pin-off { display: block; }
.pin-control.is-pinned:hover .pin-icon { display: none; }
.pin-control:disabled, .pin-control[aria-disabled="true"] { cursor: wait; opacity: .5; }
@media (max-width: 850px) {
  .pin-control, .pin-indicator { width: 40px; min-height: 40px; }
}
</style>
