<script setup lang="ts">
defineProps<{ error?: string }>();
defineEmits<{ retry: [] }>();
</script>
<template>
  <main class="startup" :aria-busy="!error">
    <aside class="startup-sidebar" aria-hidden="true">
      <div class="startup-mark" />
      <div v-for="n in 7" :key="n" class="startup-nav" />
    </aside>
    <div class="startup-main">
      <div class="startup-header" aria-hidden="true" />
      <div class="startup-body">
        <template v-if="error"
          ><p class="startup-error" role="alert">{{ error }}</p>
          <button class="startup-retry" @click="$emit('retry')">
            重新连接
          </button></template
        >
        <template v-else
          ><div class="startup-title" aria-hidden="true" />
          <div v-for="n in 5" :key="n" class="startup-row" aria-hidden="true" />
          <p class="startup-status" role="status">
            正在打开研究工作台…
          </p></template
        >
      </div>
    </div>
  </main>
</template>
