<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRoute } from 'vue-router';
import { BookOpen } from 'lucide-vue-next';
import { ApiError, api, post } from '../lib/api';
import AppDisclosure from './ui/AppDisclosure.vue';
import type { Account } from '../lib/access';

const emit = defineEmits<{ authenticated: [account: Account] }>();
const route = useRoute();
const joining = computed(() => route.name === 'join');
const inviteToken = computed(() =>
  new URLSearchParams(route.hash.slice(1)).get('invite'),
);
const username = ref('');
const password = ref('');
const displayName = ref('');
const bootstrapToken = ref('');
const busy = ref(false);
const error = ref('');

async function submit(bootstrap = false) {
  busy.value = true;
  error.value = '';
  try {
    let account: Account;
    if (joining.value) {
      account = await post<Account>('/auth/accept-invite', {
        invite_token: inviteToken.value,
        username: username.value.trim(),
        display_name: displayName.value.trim(),
        password: password.value,
      });
    } else {
      await post(
        '/auth/login',
        bootstrap
          ? { token: bootstrapToken.value }
          : { username: username.value.trim(), password: password.value },
      );
      account = await api<Account>('/auth/me');
    }
    emit('authenticated', account);
  } catch (cause) {
    if (cause instanceof ApiError && cause.status === 401) {
      error.value = bootstrap ? '管理员引导令牌无效。' : '用户名或密码有误。';
    } else if (
      joining.value &&
      cause instanceof ApiError &&
      cause.status === 404
    ) {
      error.value = '邀请链接已失效，请向项目所有者索取新链接。';
    } else if (
      joining.value &&
      cause instanceof ApiError &&
      cause.status === 409
    ) {
      error.value = '此账号已加入该项目。请返回工作台登录。';
    } else {
      error.value =
        cause instanceof Error ? cause.message : '请求失败，请重试。';
    }
  } finally {
    password.value = '';
    bootstrapToken.value = '';
    busy.value = false;
  }
}
</script>

<template>
  <main class="login-screen">
    <section class="login-context">
      <BookOpen :size="40" aria-hidden="true" />
      <h1>研究工作台</h1>
    </section>

    <section class="login-form" aria-labelledby="auth-heading">
      <h2 id="auth-heading">{{ joining ? '接受项目邀请' : '登录工作台' }}</h2>
      <template v-if="!joining || inviteToken">
        <p v-if="joining" class="muted">
          已有账号请使用原用户名和密码。首次加入时，这些信息将用于创建账号。
        </p>
        <form class="auth-fields" @submit.prevent="submit()">
          <label
            >用户名<input
              v-model="username"
              autocomplete="username"
              maxlength="40"
              required
              autofocus
          /></label>
          <label v-if="joining"
            >姓名<input
              v-model="displayName"
              autocomplete="name"
              maxlength="120"
              required
          /></label>
          <label
            >密码<input
              v-model="password"
              type="password"
              autocomplete="current-password"
              required
          /></label>
          <button class="primary" :disabled="busy">
            {{ joining ? '加入项目' : '登录' }}
          </button>
        </form>
        <AppDisclosure v-if="!joining" title="使用管理员引导令牌">
          <form
            class="auth-fields"
            @submit.prevent="submit(true)"
          >
            <label
              >管理员引导令牌<input
                v-model="bootstrapToken"
                type="password"
                autocomplete="off"
                required
            /></label>
            <button :disabled="busy">使用令牌登录</button>
          </form>
        </AppDisclosure>
      </template>
      <p v-else class="error" role="alert">
        邀请链接缺少凭证，请向项目所有者索取完整链接。
      </p>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <RouterLink v-if="joining" to="/">返回工作台</RouterLink>
    </section>
  </main>
</template>

<style scoped>
.auth-fields {
  display: grid;
  gap: 1rem;
}
</style>
