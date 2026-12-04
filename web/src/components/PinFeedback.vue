<script setup lang="ts">
import { inject } from 'vue';
import { projectPinsKey } from '../lib/projectPins';
const pins = inject(projectPinsKey)!;
</script>
<template>
  <p v-if="pins.error.value" class="error" role="alert">{{ pins.error.value }} <button class="text-button" :disabled="pins.loading.value" @click="pins.refresh">刷新置顶状态</button></p>
  <span class="visually-hidden" role="status">{{ pins.announcement.value }}</span>
</template>
