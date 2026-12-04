<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import { BookOpen } from 'lucide-vue-next';
import { ApiError, api, date, post } from '../lib/api';
import AppDisclosure from './ui/AppDisclosure.vue';
import { roleLabels, type Account, type MemberRole } from '../lib/access';

const props = defineProps<{ expired?: boolean; currentAccount?: Account | null }>();
const emit = defineEmits<{ authenticated: [account: Account] }>();
const route = useRoute();
const joining = computed(() => route.name === 'join');
const inviteToken = computed(() => new URLSearchParams(route.hash.slice(1)).get('invite'));
const username = ref('');
const password = ref('');
const confirmPassword = ref('');
const displayName = ref('');
const bootstrapToken = ref('');
const mode = ref<'login' | 'register'>('login');
const otherAccount = ref(false);
const useCurrentAccount = computed(() => joining.value && !!props.currentAccount && !otherAccount.value);
const busy = ref(false);
const error = ref('');
const forgotPassword = ref(false);
const preview = ref<{ project_name: string; role: MemberRole; expires_at: string } | null>(null);
const previewBusy = ref(false);
const previewError = ref('');
let generation = 0;

function clearSecrets() {
  password.value = '';
  confirmPassword.value = '';
  bootstrapToken.value = '';
}
function advancedOpen(open: boolean) { if (!open) bootstrapToken.value = ''; }
function switchMode(next: 'login' | 'register') {
  clearSecrets();
  error.value = '';
  mode.value = next;
}
function switchAccount(other: boolean) {
  otherAccount.value = other;
  clearSecrets();
  error.value = '';
}
async function loadInvite() {
  const request = ++generation;
  preview.value = null;
  previewError.value = '';
  previewBusy.value = false;
  if (!joining.value || !inviteToken.value) return;
  previewBusy.value = true;
  try {
    const result = await post<typeof preview.value>('/auth/invite-preview', { invite_token: inviteToken.value });
    if (request === generation) preview.value = result;
  } catch (cause) {
    if (request !== generation) return;
    previewError.value = cause instanceof ApiError && [404, 410].includes(cause.status)
      ? '邀请链接已失效，请向项目管理员索取新链接。'
      : cause instanceof ApiError && cause.status === 429
        ? '尝试次数较多，请稍后重新查看邀请。'
        : '暂时无法读取邀请，请检查网络后重试。';
  } finally {
    if (request === generation) previewBusy.value = false;
  }
}
watch(() => route.fullPath, () => {
  clearSecrets();
  error.value = '';
  busy.value = false;
  otherAccount.value = false;
  mode.value = 'login';
  forgotPassword.value = false;
  void loadInvite();
}, { immediate: true });
onBeforeUnmount(() => { generation++; clearSecrets(); });

async function submit(bootstrap = false) {
  if (busy.value || (joining.value && !preview.value)) return;
  error.value = '';
  if (joining.value && !useCurrentAccount.value && mode.value === 'register') {
    const length = Array.from(password.value).length;
    if (length < 8 || length > 1024) {
      error.value = '密码需要 8–1024 个字符。';
      return;
    }
    if (password.value !== confirmPassword.value) {
      error.value = '两次输入的密码不同，请重新确认。';
      return;
    }
  }
  const request = generation;
  const wasJoining = joining.value;
  const wasCurrentAccount = useCurrentAccount.value;
  busy.value = true;
  try {
    let account: Account;
    if (wasJoining) {
      account = await post<Account>('/auth/accept-invite', {
        invite_token: inviteToken.value,
        ...(wasCurrentAccount ? {} : {
          mode: mode.value,
          username: username.value.trim(),
          password: password.value,
          ...(mode.value === 'register' ? { display_name: displayName.value.trim() } : {}),
        }),
      });
    } else {
      await post('/auth/login', bootstrap
        ? { token: bootstrapToken.value }
        : { username: username.value.trim(), password: password.value });
      if (request !== generation) return;
      account = await api<Account>('/auth/me');
    }
    if (request === generation) emit('authenticated', account);
  } catch (cause) {
    if (request !== generation) return;
    if (cause instanceof ApiError && cause.status === 401) {
      error.value = bootstrap ? '管理员引导令牌无效。'
        : wasCurrentAccount ? '登录状态已过期，请输入账号和密码后加入。' : '用户名或密码有误，请重新输入。';
    } else if (cause instanceof ApiError && cause.status === 403) {
      error.value = '此账号暂时无法使用，请联系站点管理员。';
    } else if (wasJoining && cause instanceof ApiError && [404, 410].includes(cause.status)) {
      preview.value = null;
      previewError.value = '邀请链接已失效，请向项目管理员索取新链接。';
    } else if (wasJoining && cause instanceof ApiError && cause.status === 409) {
      error.value = '此用户名已被使用，请选择“已有账号”登录，或使用其他用户名。';
    } else if (cause instanceof ApiError && cause.status === 429) {
      error.value = '尝试次数较多，请稍后重试。';
    } else {
      error.value = cause instanceof ApiError ? cause.message : '连接失败，请检查网络后重试。';
    }
  } finally {
    if (request === generation) { clearSecrets(); busy.value = false; }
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
      <p v-if="expired" class="muted" role="status">登录状态已过期，请重新登录。</p>
      <template v-if="joining">
        <p v-if="!inviteToken" class="error" role="alert">邀请链接缺少凭证，请向项目管理员索取完整链接。</p>
        <p v-else-if="previewBusy" class="muted" role="status">正在读取邀请…</p>
        <div v-else-if="previewError" class="auth-fields">
          <p class="error" role="alert">{{ previewError }}</p>
          <button type="button" @click="loadInvite">重新查看邀请</button>
        </div>
        <div v-else-if="preview" class="invite-summary">
          <strong>{{ preview.project_name }}</strong>
          <span>加入后权限：{{ roleLabels[preview.role] }}</span>
          <span class="muted">有效期至 {{ date(preview.expires_at) }}</span>
        </div>
      </template>
      <template v-if="!joining || preview">
        <div v-if="useCurrentAccount" class="auth-fields">
          <p>以 <strong>{{ currentAccount?.display_name }}</strong>（{{ currentAccount?.username }}）加入此项目。</p>
          <button class="primary" :disabled="busy" @click="submit()">{{ busy ? '正在加入…' : '确认加入项目' }}</button>
          <button type="button" :disabled="busy" @click="switchAccount(true)">使用其他账号</button>
        </div>
        <template v-else>
          <div v-if="joining" class="auth-modes" role="group" aria-label="选择账号方式">
            <button type="button" :aria-pressed="mode === 'login'" :disabled="busy" @click="switchMode('login')">已有账号</button>
            <button type="button" :aria-pressed="mode === 'register'" :disabled="busy" @click="switchMode('register')">创建账号</button>
          </div>
          <form @submit.prevent="submit()">
            <fieldset class="form-fields" :disabled="busy">
              <legend class="sr-only">{{ joining && mode === 'register' ? '创建账号并加入项目' : '账号登录' }}</legend>
              <label>用户名<input v-model="username" autocomplete="username" maxlength="40" required /></label>
              <label v-if="joining && mode === 'register'">姓名<input v-model="displayName" autocomplete="name" maxlength="120" required /></label>
              <label>密码<input v-model="password" type="password" :autocomplete="joining && mode === 'register' ? 'new-password' : 'current-password'" :aria-describedby="joining && mode === 'register' ? 'password-rule' : undefined" required /></label>
              <template v-if="joining && mode === 'register'">
                <p id="password-rule" class="muted password-rule">使用 8–1024 个字符。</p>
                <label>确认密码<input v-model="confirmPassword" type="password" autocomplete="new-password" required /></label>
              </template>
              <button class="primary" type="submit">{{ busy ? '正在处理…' : joining ? mode === 'register' ? '创建账号并加入' : '登录并加入' : '登录' }}</button>
            </fieldset>
          </form>
          <button v-if="!joining || mode === 'login'" type="button" class="text-button auth-help" :aria-expanded="forgotPassword" aria-controls="password-help" @click="forgotPassword = !forgotPassword">忘记密码</button>
          <div v-if="forgotPassword" id="password-help" class="recovery-help">
            <p>请联系站点管理员，提供你的用户名并申请一次性密码重置链接。</p>
            <p class="muted">站点管理员在“站点管理 → 账号管理”中签发链接。收到后打开链接，即可设置新密码。</p>
          </div>
          <button v-if="joining && currentAccount" type="button" :disabled="busy" @click="switchAccount(false)">返回当前账号</button>
        </template>
        <AppDisclosure v-if="!joining" title="高级：管理员引导令牌" @update:open="advancedOpen">
          <form @submit.prevent="submit(true)">
            <fieldset class="form-fields" :disabled="busy">
              <legend class="sr-only">管理员引导令牌登录</legend>
              <label>管理员引导令牌<input v-model="bootstrapToken" type="password" autocomplete="off" required /></label>
              <button type="submit">{{ busy ? '正在登录…' : '使用令牌登录' }}</button>
            </fieldset>
          </form>
        </AppDisclosure>
      </template>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <a v-if="joining" href="/">返回工作台</a>
    </section>
  </main>
</template>

<style scoped>
.login-form { padding-block: 32px; overflow-wrap: anywhere; }
.auth-fields { display: grid; gap: 1rem; }
.invite-summary { display: grid; gap: 6px; padding-block: 12px; border-block: 1px solid var(--border); }
.auth-modes { display: flex; gap: 8px; }
.auth-modes button { flex: 1; border: 1px solid var(--border); }
.auth-modes button[aria-pressed='true'] { color: var(--accent); border-color: var(--accent); background: #f0f7f9; }
.auth-help { justify-self: start; }
.password-rule { font-size: 13px; margin-top: -10px; }
.recovery-help { display: grid; gap: 8px; font-size: 13px; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
@media (max-width: 580px) {
  .login-context { min-height: auto; padding: 24px; }
  .login-context h1 { font-size: 26px; margin-block: 12px 0; }
  .login-form { width: calc(100% - 40px); }
  input { font-size: 16px; }
}
</style>
