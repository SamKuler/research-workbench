<script setup lang="ts">
import { ref, useId, watch } from 'vue';
import { Eye, EyeOff } from 'lucide-vue-next';

defineProps<{ label: string; autocomplete: 'current-password' | 'new-password'; describedBy?: string }>();
const value = defineModel<string>({ required: true });
const id = useId();
const visible = ref(false);
watch(value, password => { if (!password) visible.value = false; });
</script>

<template>
  <div class="password-field">
    <div class="password-label">
      <label :for="id">{{ label }}</label>
      <slot />
    </div>
    <div class="password-input">
      <input :id="id" v-model="value" :type="visible ? 'text' : 'password'"
        :autocomplete="autocomplete" :aria-describedby="describedBy" required />
      <button type="button" class="icon-button"
        :aria-label="visible ? '隐藏密码' : '显示密码'" :aria-controls="id"
        :title="visible ? '隐藏密码' : '显示密码'" @click="visible = !visible">
        <EyeOff v-if="visible" :size="18" /><Eye v-else :size="18" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.password-label { display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px; }
.password-input { position: relative; }
.password-input input { padding-right: 46px; }
.password-input button { position: absolute; top: 1px; right: 1px; width: 44px; height: 44px; color: var(--muted); }
</style>
