<script setup lang="ts" generic="T extends string = string">
import { computed, nextTick, ref, type ComponentPublicInstance } from 'vue';
import { Check, ChevronDown, ChevronUp } from 'lucide-vue-next';
import {
  SelectContent, SelectIcon, SelectItem, SelectItemIndicator, SelectItemText,
  SelectPortal, SelectRoot, SelectScrollDownButton, SelectScrollUpButton,
  SelectTrigger, SelectValue, SelectViewport,
} from 'reka-ui';

defineOptions({ inheritAttrs: false });
const props = defineProps<{
  modelValue?: T;
  options: readonly { value: T; label: string; disabled?: boolean }[];
  placeholder?: string;
  disabled?: boolean;
  required?: boolean;
  name?: string;
}>();
const emit = defineEmits<{ 'update:modelValue': [value: T]; closeAutoFocus: [event: Event] }>();
const trigger = ref<ComponentPublicInstance>();
const nativeSelect = ref<HTMLSelectElement>();
// Prefix every value so an empty filter value stays a selectable Reka item.
const internalValue = computed(() => props.modelValue === undefined ? '' : `value:${props.modelValue}`);
const selectedLabel = computed(() => props.options.find(option => option.value === props.modelValue)?.label);
async function update(value: unknown) {
  emit('update:modelValue', String(value).slice('value:'.length) as T);
  await nextTick();
  if (nativeSelect.value) {
    nativeSelect.value.value = props.modelValue ?? '';
    nativeSelect.value.dispatchEvent(new Event('change', { bubbles: true }));
  }
}
function guardDisabled(event: PointerEvent) {
  // Disabled fieldsets suppress clicks, while pointer events still reach the button.
  if ((event.currentTarget as HTMLButtonElement).matches(':disabled')) event.preventDefault();
}
function focusTrigger() {
  (trigger.value?.$el as HTMLElement | undefined)?.focus();
}
</script>

<template>
  <SelectRoot :model-value="internalValue" :disabled="disabled" :required="required" @update:model-value="update">
    <SelectTrigger ref="trigger" v-bind="$attrs" class="app-select-trigger" @pointerdown="guardDisabled" @pointerup="guardDisabled">
      <SelectValue class="app-select-value" :placeholder="placeholder || '请选择'">{{ selectedLabel ?? placeholder ?? '请选择' }}</SelectValue>
      <SelectIcon as-child><ChevronDown class="app-select-chevron" :size="16" aria-hidden="true" /></SelectIcon>
    </SelectTrigger>
    <SelectPortal>
      <SelectContent class="app-select-content" position="popper" align="start" :side-offset="4" :collision-padding="8" @close-auto-focus="emit('closeAutoFocus', $event)">
        <SelectScrollUpButton class="app-select-scroll"><ChevronUp :size="15" aria-hidden="true" /></SelectScrollUpButton>
        <SelectViewport class="app-select-viewport">
          <SelectItem v-for="option in options" :key="option.value" class="app-select-item" :value="`value:${option.value}`" :disabled="option.disabled">
            <SelectItemText>{{ option.label }}</SelectItemText>
            <SelectItemIndicator class="app-select-indicator"><Check :size="15" aria-hidden="true" /></SelectItemIndicator>
          </SelectItem>
        </SelectViewport>
        <SelectScrollDownButton class="app-select-scroll"><ChevronDown :size="15" aria-hidden="true" /></SelectScrollDownButton>
      </SelectContent>
    </SelectPortal>
  </SelectRoot>
  <!-- Preserve native validation and submitted values independently of menu encoding. -->
  <select ref="nativeSelect" class="app-select-native" :value="modelValue ?? ''" :name="name" :required="required" :disabled="disabled" tabindex="-1" aria-hidden="true" @input="emit('update:modelValue', ($event.target as HTMLSelectElement).value as T)" @invalid.prevent="focusTrigger">
    <option v-if="modelValue === undefined && !options.some(option => option.value === '')" value="" />
    <option v-for="option in options" :key="option.value" :value="option.value" :disabled="option.disabled">{{ option.label }}</option>
  </select>
</template>

<style scoped>
.app-select-trigger { display: inline-flex; align-items: center; justify-content: space-between; gap: 10px; width: 100%; min-width: 0; min-height: var(--control-height, 40px); padding: var(--space-2) var(--space-3); border: 1px solid #d6dbe1; border-radius: 6px; background: var(--surface, #fff); color: var(--ink); font: var(--font-data); text-align: left; }
.app-select-trigger:hover:not(:disabled), .app-select-trigger[data-state='open'] { border-color: #aeb7c1; background: var(--surface, #fff); }
.app-select-trigger:disabled { background: var(--canvas, #f7f8fa); color: var(--muted); cursor: not-allowed; }
.app-select-trigger[data-placeholder] { color: var(--muted); }
.app-select-value { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.app-select-chevron { flex-shrink: 0; color: var(--muted); }
:deep(.app-select-content) { z-index: 200; width: max-content; min-width: var(--reka-select-trigger-width); max-width: min(max(320px, var(--reka-select-trigger-width)), var(--reka-select-content-available-width)); max-height: min(320px, var(--reka-select-content-available-height)); overflow: hidden; border: 1px solid var(--border); border-radius: var(--popup-radius); background: var(--surface, #fff); color: var(--ink); font-size: 13px; box-shadow: var(--popup-shadow); }
:deep(.app-select-viewport) { padding: var(--popup-padding); }
.app-select-item { position: relative; display: flex; align-items: center; min-height: var(--menu-item-height); padding: var(--space-2) 32px var(--space-2) var(--space-3); border-radius: var(--menu-item-radius); line-height: 1.5; overflow-wrap: anywhere; cursor: default; user-select: none; outline: none; }
.app-select-item[data-highlighted] { background: var(--control-hover); }
.app-select-item[data-disabled] { color: var(--muted); opacity: 0.6; pointer-events: none; }
.app-select-indicator { position: absolute; right: 8px; display: flex; align-items: center; }
.app-select-scroll { display: flex; justify-content: center; padding: 4px; background: var(--surface, #fff); }
.app-select-native { position: absolute; top: 0; left: 0; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; border: 0; }
</style>
