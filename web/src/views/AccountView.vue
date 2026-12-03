<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import PageLoading from '../components/PageLoading.vue';
import { api, ApiError } from '../lib/api';
import { accountKey, type Account } from '../lib/access';
import { accountDate, type AccountProfile, type AccountSession } from '../lib/account-types';

const emit = defineEmits<{ 'account-updated': [account: Account] }>();
const identity = inject(accountKey);
const route = useRoute();
const profile = ref<AccountProfile>();
const name = ref('');
const loading = ref(true);
const loadError = ref('');
const profileError = ref('');
const profileSaved = ref(false);
const profileBusy = ref(false);
const profileConflict = ref(false);
const currentPassword = ref('');
const newPassword = ref('');
const confirmPassword = ref('');
const passwordError = ref('');
const passwordSaved = ref(false);
const passwordBusy = ref(false);
const sessions = ref<AccountSession[]>([]);
const sessionsLoading = ref(true);
const sessionError = ref('');
const sessionNotice = ref('');
const sessionBusy = ref('');
const otherSessions = computed(() => sessions.value.filter(session => !session.current));
let controller = new AbortController();
function message(error: unknown) { return error instanceof Error ? error.message : '请求失败，请重试。'; }
function clearPasswords() { currentPassword.value = newPassword.value = confirmPassword.value = ''; }
async function scrollToSection() {
  await nextTick();
  if (['#profile', '#security', '#sessions'].includes(route.hash))
    document.getElementById(route.hash.slice(1))?.scrollIntoView({ block: 'start' });
}
async function loadSessions(signal = controller.signal) {
  sessionsLoading.value = true;
  sessionError.value = '';
  try {
    const result = await api<AccountSession[]>('/account/sessions', { signal });
    if (!signal.aborted) sessions.value = result;
  } catch (error) {
    if (!signal.aborted) sessionError.value = message(error);
  } finally {
    if (!signal.aborted) sessionsLoading.value = false;
  }
}
async function load() {
  controller.abort();
  controller = new AbortController();
  const signal = controller.signal;
  profile.value = undefined;
  sessions.value = [];
  clearPasswords();
  loading.value = true;
  profileBusy.value = passwordBusy.value = false;
  sessionBusy.value = '';
  loadError.value = profileError.value = passwordError.value = sessionNotice.value = '';
  profileSaved.value = passwordSaved.value = profileConflict.value = false;
  const sessionRequest = loadSessions(signal);
  try {
    const result = await api<AccountProfile>('/account', { signal });
    if (signal.aborted) return;
    profile.value = result;
    name.value = result.display_name;
  } catch (error) {
    if (!signal.aborted) loadError.value = message(error);
  } finally {
    if (!signal.aborted) { loading.value = false; void scrollToSection(); }
  }
  await sessionRequest;
}
async function saveProfile() {
  if (!profile.value || profileBusy.value) return;
  const signal = controller.signal;
  profileBusy.value = true;
  profileSaved.value = false;
  profileError.value = '';
  profileConflict.value = false;
  try {
    const result = await api<AccountProfile>('/account', { method: 'PATCH', signal,
      body: JSON.stringify({ display_name: name.value.trim(), version: profile.value.version }) });
    if (signal.aborted) return;
    profile.value = result;
    name.value = result.display_name;
    profileSaved.value = true;
    emit('account-updated', { ...result, ok: true });
  } catch (error) {
    if (!signal.aborted) {
      profileError.value = message(error);
      profileConflict.value = error instanceof ApiError && error.status === 409;
    }
  } finally { if (!signal.aborted) profileBusy.value = false; }
}
async function changePassword() {
  if (passwordBusy.value || sessionBusy.value) return;
  passwordError.value = '';
  passwordSaved.value = false;
  const length = Array.from(newPassword.value).length;
  if (length < 8 || length > 1024) { passwordError.value = '密码需要 8–1024 个字符。'; return; }
  if (newPassword.value !== confirmPassword.value) { passwordError.value = '两次输入的新密码需要一致。'; return; }
  const signal = controller.signal;
  passwordBusy.value = true;
  try {
    await api('/account/password', { method: 'POST', signal,
      body: JSON.stringify({ current_password: currentPassword.value, new_password: newPassword.value }) });
    if (signal.aborted) return;
    clearPasswords();
    passwordSaved.value = true;
    await loadSessions(signal);
  } catch (error) { if (!signal.aborted) passwordError.value = message(error); }
  finally { if (!signal.aborted) { passwordBusy.value = false; clearPasswords(); } }
}
async function revoke(session?: AccountSession) {
  if (sessionBusy.value || passwordBusy.value) return;
  if (session?.current && !window.confirm('退出当前设备？退出后需要重新登录。')) return;
  const signal = controller.signal;
  sessionBusy.value = session?.id ?? 'others';
  sessionError.value = sessionNotice.value = '';
  try {
    await api(session ? `/account/sessions/${session.id}` : '/account/sessions/revoke-others',
      { method: session ? 'DELETE' : 'POST', signal });
    if (signal.aborted) return;
    if (session?.current) { window.dispatchEvent(new CustomEvent('session-ended')); return; }
    sessions.value = session ? sessions.value.filter(item => item.id !== session.id) : sessions.value.filter(item => item.current);
    sessionNotice.value = session ? '已退出该设备。' : '其他设备已全部退出。';
  } catch (error) { if (!signal.aborted) sessionError.value = message(error); }
  finally { if (!signal.aborted) sessionBusy.value = ''; }
}
watch(() => identity?.value, () => void load(), { immediate: true });
watch(() => route.hash, () => void scrollToSection());
onBeforeUnmount(() => { controller.abort(); clearPasswords(); sessions.value = []; });
</script>

<template>
  <main class="page account-page">
    <header class="page-heading"><h1>个人设置</h1></header>
    <nav class="account-nav" aria-label="个人设置分区">
      <RouterLink to="/account#profile">基本资料</RouterLink>
      <RouterLink to="/account#security">密码</RouterLink>
      <RouterLink to="/account#sessions">登录设备</RouterLink>
    </nav>
    <PageLoading v-if="loading" label="正在读取账号信息…" />
    <div v-else-if="loadError"><p class="error" role="alert">{{ loadError }}</p><button @click="load">重新读取</button></div>
    <template v-else-if="profile">
      <section id="profile" class="account-section" aria-labelledby="profile-heading">
        <h2 id="profile-heading">基本资料</h2>
        <form class="account-form" @submit.prevent="saveProfile">
          <label>用户名<input :value="profile.username" autocomplete="username" readonly /></label>
          <label>显示名称<input v-model="name" required maxlength="300" :disabled="profileBusy" autocomplete="nickname" @input="profileSaved = false" /></label>
          <p v-if="profileError" class="error" role="alert">{{ profileError }}</p>
          <div class="actions">
            <button class="primary" :disabled="profileBusy || profileConflict || !name.trim() || name.trim() === profile.display_name">{{ profileBusy ? '正在保存…' : '保存资料' }}</button>
            <button v-if="profileConflict" type="button" @click="load">读取最新资料</button>
            <span v-if="profileSaved" class="muted" role="status">已保存</span>
          </div>
        </form>
      </section>
      <section id="security" class="account-section" aria-labelledby="password-heading">
        <h2 id="password-heading">密码</h2>
        <p class="help">修改密码后，其他设备将退出登录，已签发的密码重置链接会失效。</p>
        <form class="account-form" @submit.prevent="changePassword">
          <fieldset class="password-fields" :disabled="passwordBusy || !!sessionBusy">
            <label>当前密码<input v-model="currentPassword" type="password" autocomplete="current-password" required /></label>
            <label>新密码<input v-model="newPassword" type="password" autocomplete="new-password" required aria-describedby="password-help" @input="passwordSaved = false" /></label>
            <p id="password-help" class="help">使用 8–1024 个字符。</p>
            <label>确认新密码<input v-model="confirmPassword" type="password" autocomplete="new-password" required /></label>
          </fieldset>
          <p v-if="passwordError" class="error" role="alert">{{ passwordError }}</p>
          <p v-if="passwordSaved" class="notice" role="status">密码已更新，当前设备保持登录。</p>
          <div class="actions"><button class="primary" :disabled="passwordBusy || !!sessionBusy">{{ passwordBusy ? '正在更新…' : '更新密码' }}</button></div>
        </form>
      </section>
      <section id="sessions" class="account-section" aria-labelledby="sessions-heading">
        <div class="section-heading"><h2 id="sessions-heading">登录设备</h2><button :disabled="!otherSessions.length || !!sessionBusy || passwordBusy || sessionsLoading" @click="revoke()">{{ sessionBusy === 'others' ? '正在退出…' : '退出其他设备' }}</button></div>
        <p v-if="sessionError" class="error" role="alert">{{ sessionError }} <button :disabled="!!sessionBusy || passwordBusy || sessionsLoading" @click="loadSessions()">重新读取</button></p>
        <p v-if="sessionNotice" class="notice" role="status">{{ sessionNotice }}</p>
        <PageLoading v-if="sessionsLoading" compact label="正在读取登录设备…" />
        <ul v-else-if="sessions.length" class="session-list">
          <li v-for="session in sessions" :key="session.id" class="session-row">
            <div class="session-info"><strong>{{ session.current ? '当前设备' : '其他设备' }}</strong><p class="session-agent">{{ session.user_agent || '设备信息暂缺' }}</p><p class="help">IP：{{ session.ip_address || '暂无记录' }}<br />登录：{{ accountDate(session.created_at) }}<br />最近活动：{{ accountDate(session.last_seen_at) }}<br />到期：{{ accountDate(session.expires_at) }}</p></div>
            <button :disabled="!!sessionBusy || passwordBusy" @click="revoke(session)">{{ sessionBusy === session.id ? '正在退出…' : session.current ? '退出当前设备' : '退出设备' }}</button>
          </li>
        </ul>
        <p v-else-if="!sessionError" class="muted">暂无有效登录设备。</p>
      </section>
    </template>
  </main>
</template>

<style scoped>
.account-page { max-width: 1000px; margin-left: 0; }
.account-nav { display: flex; flex-wrap: wrap; gap: var(--space-6); margin-bottom: var(--section-gap); }
.account-nav a { display: inline-flex; align-items: center; min-height: 44px; }
.account-section { max-width: 760px; scroll-margin-top: var(--space-6); }
.account-section + .account-section { margin-top: var(--section-gap); padding-top: var(--space-6); border-top: 1px solid var(--border); }
.account-form { display: grid; gap: var(--form-gap); max-width: 560px; }
.password-fields { display: grid; gap: var(--form-gap); border: 0; padding: 0; margin: 0; min-width: 0; }
.account-form p { margin: 0; }
.password-fields .help { margin-top: -12px; }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: var(--control-gap); flex-wrap: wrap; margin-bottom: var(--space-4); }
.section-heading h2 { margin: 0; }
.session-list { list-style: none; margin: 0; padding: 0; }
.session-row { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-4); padding-block: var(--space-4); border-bottom: 1px solid var(--border); }
.session-info { min-width: 0; }
.session-agent { overflow-wrap: anywhere; margin: 4px 0; font-size: 13px; }
.session-row .help { margin-bottom: 0; }
@media (max-width: 600px) {
  .account-page button, .account-page input { min-height: 44px; }
  .account-page input { font-size: 16px; }
  .session-row { flex-direction: column; gap: var(--space-2); }
  .session-row > button { align-self: flex-end; }
}
</style>
