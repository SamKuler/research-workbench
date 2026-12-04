<script setup lang="ts">
import {
  PopoverRoot,
  PopoverAnchor,
  PopoverPortal,
  PopoverContent,
} from "reka-ui";
import { X } from "lucide-vue-next";
import { watch } from "vue";
export interface EditorAnchor {
  getBoundingClientRect: () => DOMRect;
  contextElement?: Element;
}
const props = defineProps<{
  open: boolean;
  anchor: EditorAnchor;
  title: string;
}>();
const emit = defineEmits<{ close: []; restoreFocus: [] }>();
let interactedOutside = false;
watch(
  () => props.open,
  (open) => {
    if (open) interactedOutside = false;
  },
  { flush: "sync" },
);
function onInteractOutside(event: Event) {
  if (!event.defaultPrevented) interactedOutside = true;
}
function onCloseAutoFocus(event: Event) {
  if (interactedOutside) return;
  event.preventDefault();
  emit("restoreFocus");
}
function focusSearch(event: Event) {
  event.preventDefault();
  (event.target as HTMLElement)
    .querySelector<HTMLInputElement>("[data-picker-search]")
    ?.focus({ preventScroll: true });
}
</script>
<template>
  <PopoverRoot :open="open" @update:open="!$event && emit('close')">
    <PopoverAnchor :reference="anchor" as-child
      ><span class="popover-anchor" aria-hidden="true"
    /></PopoverAnchor>
    <PopoverPortal
      ><PopoverContent
        as-child
        side="bottom"
        align="start"
        :side-offset="8"
        :collision-padding="12"
        :aria-label="title"
        @open-auto-focus="focusSearch"
        @escape-key-down.prevent="emit('close')"
        @interact-outside="onInteractOutside"
        @close-auto-focus="onCloseAutoFocus"
      >
        <div class="editor-insert-popover">
          <header>
            <strong>{{ title }}</strong
            ><button
              type="button"
              class="icon-button"
              aria-label="关闭插入面板"
              @click="emit('close')"
            >
              <X :size="17" />
            </button>
          </header>
          <slot />
        </div> </PopoverContent
    ></PopoverPortal>
  </PopoverRoot>
</template>
<style scoped>
.popover-anchor {
  position: absolute;
  width: 0;
  height: 0;
  pointer-events: none;
}
.editor-insert-popover {
  width: min(390px, calc(100vw - 24px));
  max-height: var(--reka-popover-content-available-height);
  overflow: auto;
  z-index: 1200;
  padding: var(--space-4);
  border: 1px solid var(--border);
  border-radius: var(--popup-radius);
  background: var(--surface, #fff);
  box-shadow: var(--popup-shadow);
  color: var(--ink);
}
.editor-insert-popover > header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--control-gap);
  margin-bottom: var(--space-3);
  font-size: 14px;
}
</style>
