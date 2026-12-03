<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { BookOpen } from 'lucide-vue-next';
import { ApiError, date, post } from '../lib/api';

const emit = defineEmits<{ 'reset-complete': [] }>();
const route = useRoute();
const router = useRouter();
const token = computed(() => new URLSearchParams(route.hash.slice(1)).get('reset'));
const preview = ref<{ username: string; display_name: string; expires_at: string } | null>(null);
const password = ref('');
const confirmation = ref('');
const loading = ref(false);
const busy = ref(false);
const completed = ref(false);
const error = ref('');
let generation = 0;
function clearPasswords() { password.value = ''; confirmation.value = ''; }
async function loadPreview() {
  const request = ++generation;
  clearPasswords();
  preview.value = null;
  error.value = '';
  loading.value = false;
  if (!token.value) { error.value = '重置链接缺少凭证，请向站点管理员索取完整链接。'; return; }
  loading.value = true;
  try {
    const result = await post<typeof preview.value>('/auth/password-reset/preview', { reset_token: token.value });
    if (request === generation) preview.value = result;
  } catch (cause) {
    if (request === generation) error.value = resetError(cause);
  } finally {
    if (request === generation) loading.value = false;
  }
}
function resetError(cause: unknown) {
  if (cause instanceof ApiError) {
    if ([400, 401, 403, 404, 410].includes(cause.status)) return '重置链接已过期或失效，请联系站点管理员签发新链接。';
    if (cause.status === 429) return '尝试次数较多，请稍后重试。';
    return cause.message;
  }
  return '连接失败，请检查网络后重试。';
}
watch(() => route.fullPath, () => {
  if (completed.value && !token.value) return;
  completed.value = false;
  busy.value = false;
  void loadPreview();
}, { immediate: true });
onBeforeUnmount(() => { generation++; clearPasswords(); });
async function submit() {
  if (busy.value || !preview.value) return;
  error.value = '';
  const length = Array.from(password.value).length;
  if (length < 8 || length > 1024) { error.value = '密码需要 8–1024 个字符。'; return; }
  if (password.value !== confirmation.value) { error.value = '两次输入的密码不同，请重新确认。'; return; }
  const request = generation;
  busy.value = true;
  try {
    await post('/auth/password-reset', { reset_token: token.value, new_password: password.value });
    if (request !== generation) return;
    completed.value = true;
    preview.value = null;
    clearPasswords();
    await router.replace({ path: route.path, query: route.query, hash: '' });
    emit('reset-complete');
  } catch (cause) {
    if (request !== generation) return;
    error.value = resetError(cause);
    if (cause instanceof ApiError && [400, 401, 403, 404, 410].includes(cause.status)) preview.value = null;
  } finally {
    if (request === generation) { clearPasswords(); busy.value = false; }
  }
}
</script>

<template>
  <main class="login-screen">
    <section class="login-context">
      <BookOpen :size="40" aria-hidden="true" />
      <h1>研究工作台</h1>
    </section>
    <section class="login-form" aria-labelledby="reset-heading">
      <h2 id="reset-heading">{{ completed ? '密码已重置' : '设置新密码' }}</h2>
      <template v-if="completed">
        <p role="status">请使用新密码重新登录。此前登录的设备已退出。</p>
        <a class="button primary" href="/">返回登录</a>
      </template>
      <template v-else>
        <p v-if="loading" class="muted" role="status">正在验证重置链接…</p>
        <template v-else-if="preview">
          <p>为 <strong>{{ preview.display_name }}</strong>（{{ preview.username }}）设置新密码。</p>
          <p class="muted">链接有效期至 {{ date(preview.expires_at) }}</p>
          <form @submit.prevent="submit">
            <fieldset class="form-fields" :disabled="busy">
              <label>新密码<input v-model="password" type="password" autocomplete="new-password" aria-describedby="reset-password-rule" required /></label>
              <p id="reset-password-rule" class="muted password-rule">使用 8–1024 个字符。</p>
              <label>确认新密码<input v-model="confirmation" type="password" autocomplete="new-password" required /></label>
              <button class="primary" type="submit">{{ busy ? '正在重置…' : '重置密码' }}</button>
            </fieldset>
          </form>
        </template>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <button v-if="!loading && !preview && token" type="button" @click="loadPreview">重新验证链接</button>
        <RouterLink to="/" replace>返回登录</RouterLink>
      </template>
    </section>
  </main>
</template>

<style scoped>
.login-form { padding-block: 32px; overflow-wrap: anywhere; }
.password-rule { font-size: 13px; margin-top: -10px; }
@media (max-width: 580px) {
  .login-context { min-height: auto; padding: 24px; }
  .login-context h1 { font-size: 26px; margin-block: 12px 0; }
  .login-form { width: calc(100% - 40px); }
  input { font-size: 16px; }
}
</style>
