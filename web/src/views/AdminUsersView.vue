<script setup lang="ts">
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue';
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui';
import { X } from 'lucide-vue-next';
import PageLoading from '../components/PageLoading.vue';
import AppSelect from '../components/ui/AppSelect.vue';
import { api, ApiError } from '../lib/api';
import { accountKey, type Account } from '../lib/access';
import { accountDate, type AccountProfile, type AdminUser } from '../lib/account-types';

const emit = defineEmits<{ 'account-updated': [account: Account] }>();
const identity = inject(accountKey);
const viewer = ref<AccountProfile>();
const users = ref<AdminUser[]>([]);
const query = ref('');
const status = ref('all');
const filters = [{ value: 'all', label: '全部状态' }, { value: 'active', label: '使用中' }, { value: 'disabled', label: '已停用' }];
const loading = ref(true);
const error = ref('');
const notice = ref('');
const dialog = ref<{ user: AdminUser; action: 'status' | 'reset' }>();
const busy = ref(false);
const dialogError = ref('');
const resetLink = ref('');
const resetExpires = ref('');
const copyNotice = ref('');
let controller = new AbortController();
const filtered = computed(() => {
  const search = query.value.trim().toLocaleLowerCase();
  return users.value.filter(user =>
    (!search || `${user.display_name} ${user.username}`.toLocaleLowerCase().includes(search)) &&
    (status.value === 'all' || (status.value === 'disabled' ? !!user.disabled_at : !user.disabled_at)));
});
const activeAdmins = computed(() => users.value.filter(user => user.is_admin && !user.disabled_at).length);
function disabledReason(user: AdminUser) {
  if (user.id === viewer.value?.id) return '当前账号保持启用';
  if (user.is_admin && !user.disabled_at && activeAdmins.value <= 1) return '至少保留一位可用站点管理员';
  return '';
}
function message(cause: unknown) { return cause instanceof Error ? cause.message : '请求失败，请重试。'; }
function clearDialog() {
  dialog.value = undefined;
  resetLink.value = resetExpires.value = copyNotice.value = dialogError.value = '';
}
function setOpen(open: boolean) { if (!open && !busy.value) clearDialog(); }
async function refreshUsers(signal: AbortSignal) {
  const result = await api<AdminUser[]>('/admin/users', { signal });
  if (!signal.aborted) users.value = result;
}
async function load() {
  controller.abort();
  controller = new AbortController();
  const signal = controller.signal;
  clearDialog();
  viewer.value = undefined;
  users.value = [];
  busy.value = false;
  loading.value = true;
  error.value = notice.value = '';
  try {
    const account = await api<AccountProfile>('/account', { signal });
    if (signal.aborted) return;
    viewer.value = account;
    emit('account-updated', { ...account, ok: true });
    if (account.is_admin) await refreshUsers(signal);
  } catch (cause) { if (!signal.aborted) error.value = message(cause); }
  finally { if (!signal.aborted) loading.value = false; }
}
function open(user: AdminUser, action: 'status' | 'reset') {
  clearDialog();
  dialog.value = { user, action };
  notice.value = '';
}
async function submit() {
  const current = dialog.value;
  if (!current || busy.value || resetLink.value) return;
  const signal = controller.signal;
  busy.value = true;
  dialogError.value = '';
  try {
    if (current.action === 'reset') {
      const result = await api<{ reset_token: string; expires_at: string }>(`/admin/users/${current.user.id}/password-reset`, { method: 'POST', signal });
      if (signal.aborted || dialog.value !== current) return;
      const link = new URL('/reset-password', window.location.origin);
      link.hash = new URLSearchParams({ reset: result.reset_token }).toString();
      resetLink.value = link.href;
      resetExpires.value = result.expires_at;
    } else {
      await api(`/admin/users/${current.user.id}`, { method: 'PATCH', signal,
        body: JSON.stringify({ disabled: !current.user.disabled_at, version: current.user.version }) });
      if (signal.aborted || dialog.value !== current) return;
      notice.value = current.user.disabled_at ? `已恢复「${current.user.display_name}」。` : `已停用「${current.user.display_name}」。`;
      clearDialog();
      try { await refreshUsers(signal); }
      catch (cause) { if (!signal.aborted) error.value = `操作已完成，列表刷新失败：${message(cause)}`; }
    }
  } catch (cause) {
    if (!signal.aborted && dialog.value === current) {
      dialogError.value = message(cause);
      if (cause instanceof ApiError && cause.status === 409) {
        try {
          await refreshUsers(signal);
          if (signal.aborted || dialog.value !== current) return;
          const latest = users.value.find(user => user.id === current.user.id);
          if (latest) current.user = latest;
        } catch (refreshError) { if (!signal.aborted) dialogError.value += `；列表刷新失败：${message(refreshError)}`; }
      }
    }
  } finally { if (!signal.aborted) busy.value = false; }
}
async function copyLink() {
  const current = dialog.value;
  const signal = controller.signal;
  try {
    await navigator.clipboard.writeText(resetLink.value);
    if (!signal.aborted && dialog.value === current) copyNotice.value = '已复制链接。';
  } catch {
    if (!signal.aborted && dialog.value === current) copyNotice.value = '请选中链接并手动复制。';
  }
}
watch(() => identity?.value, () => void load(), { immediate: true });
onBeforeUnmount(() => { controller.abort(); clearDialog(); users.value = []; });
</script>

<template>
  <main class="page admin-users-page">
    <header class="page-heading"><h1>账号管理</h1></header>
    <PageLoading v-if="loading" label="正在读取账号…" />
    <template v-else>
      <p v-if="error" class="error" role="alert">{{ error }} <button @click="load">重新读取</button></p>
      <template v-if="viewer?.is_admin">
        <p class="help">站点管理员可停用、恢复账号并签发密码重置链接。项目访问权限在各项目的「成员与访问」中管理。</p>
        <div class="users-toolbar">
          <label class="users-search">搜索账号<input v-model="query" type="search" placeholder="显示名称或用户名" /></label>
          <label class="users-filter">账号状态<AppSelect v-model="status" :options="filters" aria-label="账号状态" /></label>
          <span class="muted users-count" role="status">{{ filtered.length }} 个账号</span>
        </div>
        <p v-if="notice" class="notice" role="status">{{ notice }}</p>
        <div v-if="filtered.length" class="users-list">
          <article v-for="user in filtered" :key="user.id" class="user-row" :aria-label="user.username">
            <div class="user-identity"><h2>{{ user.display_name }} <span v-if="user.id === viewer.id" class="muted small">（自己）</span></h2><p class="muted">{{ user.username }}</p></div>
            <dl class="user-metadata"><div><dt>站点角色</dt><dd>{{ user.is_admin ? '站点管理员' : '普通账号' }}</dd></div><div><dt>状态</dt><dd :class="{ 'disabled-status': user.disabled_at }">{{ user.disabled_at ? '已停用' : '使用中' }}</dd></div><div><dt>参与项目</dt><dd>{{ user.project_count }}</dd></div><div class="last-login"><dt>最近登录</dt><dd>{{ accountDate(user.last_login_at) }}</dd></div></dl>
            <div class="user-controls"><div class="actions">
              <button :disabled="!!user.disabled_at" :title="user.disabled_at ? '恢复账号后可签发链接' : undefined" @click="open(user, 'reset')">重置密码</button>
              <button :disabled="!!disabledReason(user)" :title="disabledReason(user) || undefined" @click="open(user, 'status')">{{ user.disabled_at ? '恢复账号' : '停用账号' }}</button>
            </div><p v-if="disabledReason(user) || user.disabled_at" class="help">{{ disabledReason(user) || '恢复账号后可签发密码重置链接。' }}</p></div>
          </article>
        </div>
        <p v-else-if="!error" class="muted">{{ query || status !== 'all' ? '没有符合条件的账号。' : '暂无账号。' }}</p>
      </template>
      <p v-else-if="viewer" class="muted">账号管理由站点管理员操作。</p>
    </template>
    <DialogRoot :open="!!dialog" @update:open="setOpen">
      <DialogPortal><DialogOverlay class="account-dialog-overlay" /><DialogContent class="account-dialog" @escape-key-down="busy && $event.preventDefault()" @interact-outside="busy && $event.preventDefault()">
        <template v-if="dialog">
          <header class="account-dialog-heading"><DialogTitle as="h2">{{ dialog.action === 'reset' ? '重置密码' : dialog.user.disabled_at ? '恢复账号' : '停用账号' }}</DialogTitle><DialogClose class="icon-button" aria-label="关闭账号操作" :disabled="busy"><X :size="19" /></DialogClose></header>
          <DialogDescription class="help">{{ dialog.user.display_name }}（{{ dialog.user.username }}）</DialogDescription>
          <template v-if="dialog.action === 'reset'">
            <template v-if="resetLink">
              <label>密码重置链接<textarea :value="resetLink" readonly rows="4" spellcheck="false" @focus="($event.target as HTMLTextAreaElement).select()" /></label>
              <p class="help">有效期至 {{ accountDate(resetExpires) }}。链接仅显示一次，请复制后交给该账号使用者。</p>
              <p v-if="copyNotice" role="status" class="help">{{ copyNotice }}</p>
              <div class="actions"><button class="primary" @click="copyLink">复制链接</button><DialogClose>完成</DialogClose></div>
            </template>
            <p v-else>生成后，此账号之前签发的重置链接将失效。新链接有效期为 24 小时，使用一次后失效。</p>
          </template>
          <p v-else>{{ dialog.user.disabled_at ? '恢复后，此账号可重新登录并访问原有项目。' : '停用后，此账号的所有设备将退出登录，待使用的密码重置链接也会失效。项目内容与成员关系保留。个人实验凭证会一并撤销；项目凭证可在“成员与访问”中单独撤销。' }}</p>
          <p v-if="dialogError" class="error" role="alert">{{ dialogError }}</p>
          <div v-if="!resetLink" class="actions"><button class="primary" :disabled="busy || (dialog.action === 'status' ? !!disabledReason(dialog.user) : !!dialog.user.disabled_at)" @click="submit">{{ busy ? '正在处理…' : dialog.action === 'reset' ? '生成重置链接' : dialog.user.disabled_at ? '恢复账号' : '停用账号' }}</button><DialogClose :disabled="busy">取消</DialogClose></div>
        </template>
      </DialogContent></DialogPortal>
    </DialogRoot>
  </main>
</template>

<style scoped>
.admin-users-page { max-width: 1280px; margin-left: 0; }
.users-toolbar { display: flex; flex-wrap: wrap; align-items: flex-end; gap: var(--space-4); margin-block: var(--space-6); }
.users-search { flex: 1 1 220px; max-width: 420px; }
.users-filter { width: 150px; }
.users-count { padding-bottom: var(--space-2); font-size: 13px; }
.user-row { display: grid; grid-template-columns: minmax(140px, 1fr) minmax(230px, 1.6fr) minmax(220px, 1fr); gap: var(--space-6); padding-block: var(--space-5); border-bottom: 1px solid var(--border); }
.user-identity { min-width: 0; overflow-wrap: anywhere; }
.user-identity h2 { margin-bottom: 4px; }
.user-identity p { margin-bottom: 0; font-size: 13px; }
.user-metadata { display: flex; flex-wrap: wrap; align-content: flex-start; gap: var(--space-2) var(--space-5); margin: 0; font-size: 13px; }
.user-metadata div { display: flex; gap: var(--space-2); }
.user-metadata dt { color: var(--muted); }
.user-metadata dd { margin: 0; font-variant-numeric: tabular-nums; }
.last-login { flex-basis: 100%; }
.disabled-status { color: var(--danger); }
.user-controls .actions { justify-content: flex-end; gap: var(--space-1); }
.user-controls .help { margin: 4px 0 0; text-align: right; }
.account-dialog-overlay { position: fixed; inset: 0; z-index: 110; background: rgb(20 28 36 / 30%); }
.account-dialog { position: fixed; z-index: 111; top: 50%; left: 50%; transform: translate(-50%, -50%); width: min(520px, calc(100vw - 32px)); max-height: calc(100dvh - 32px); overflow-y: auto; padding: var(--panel-padding); border-radius: 8px; background: var(--surface); box-shadow: 0 16px 48px rgb(20 28 36 / 18%); }
.account-dialog-heading { display: flex; justify-content: space-between; align-items: center; gap: var(--space-4); }
.account-dialog-heading h2 { margin: 0; }
.account-dialog textarea { overflow-wrap: anywhere; }
@media (max-width: 1000px) {
  .user-row { grid-template-columns: minmax(140px, 1fr) minmax(230px, 1.6fr); gap: var(--space-3); }
  .user-controls { grid-column: 1 / -1; }
}
@media (max-width: 600px) {
  .users-toolbar { align-items: center; }
  .users-search { max-width: none; flex-basis: 100%; }
  .user-row { grid-template-columns: minmax(0, 1fr); }
  .user-controls { grid-column: auto; }
  .admin-users-page button, .admin-users-page input, .account-dialog button { min-height: 44px; }
  .admin-users-page :deep(.app-select-trigger) { min-height: 44px; }
  .admin-users-page input, .account-dialog textarea { font-size: 16px; }
  .account-dialog { padding: var(--space-5); }
}
</style>
