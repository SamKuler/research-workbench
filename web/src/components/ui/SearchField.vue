<script setup lang="ts">
import { ref } from 'vue';
import { Search } from 'lucide-vue-next';

defineOptions({ inheritAttrs: false });
defineProps<{ label: string; placeholder?: string; submitLabel?: string; submitDisabled?: boolean; disabled?: boolean }>();
defineEmits<{ submit: [] }>();
const query = defineModel<string>({ required: true });
const input = ref<HTMLInputElement>();
defineExpose({ focus: () => input.value?.focus() });
</script>

<template>
  <component :is="submitLabel ? 'form' : 'div'" class="search-field" @submit.prevent="$emit('submit')">
    <button v-if="submitLabel" type="submit" class="icon-button" :aria-label="submitLabel" :title="submitLabel"
      :disabled="disabled || submitDisabled"><Search :size="16" /></button>
    <Search v-else :size="16" aria-hidden="true" />
    <input ref="input" v-model="query" v-bind="$attrs" type="search" :aria-label="label"
      :placeholder="placeholder || label" :disabled="disabled" />
  </component>
</template>
