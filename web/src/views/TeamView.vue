<script setup lang="ts">
import PageHeading from '../components/PageHeading.vue';
import { computed, inject, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { RefreshCw } from 'lucide-vue-next';
import { api, ApiError, taskStatusNames } from '../lib/api';
import { accountKey, memberRoles, projectRoleKey, roleLabels } from '../lib/access';
import type { MemberRole } from '../lib/access';
import AppSelect from '../components/ui/AppSelect.vue';
import AppDisclosure from '../components/ui/AppDisclosure.vue';

type InviteRole = Exclude<MemberRole, 'owner'>;

const permissions = [
  { value: 'read', label: '读取项目' },
  { value: 'runs:write', label: '提交和更新此 Token 创建的实验运行' },
  { value: 'tasks:write', label: '更新和认领任务' },
  { value: 'documents:write', label: '写入文档和幻灯片' },
  { value: 'artifacts:write', label: '为此 Token 创建的运行上传产物' },
] as const;
type Permission = (typeof permissions)[number]['value'];

interface Member {
  user_id: string;
  username: string;
  display_name: string;
  role: MemberRole;
}

interface Invite {
  id: string;
  role: InviteRole;
  expires_at: string;
  consumed_at: string | null;
  revoked_at: string | null;
}

interface TokenMetadata {
  id: string;
  name: string;
  prefix: string;
  member_user_id: string | null;
  member_display_name: string | null;
  permissions: Permission[];
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
}

const props = defineProps<{ projectId: string }>();
const emit = defineEmits<{ accessChanged: [] }>();
const role = inject(projectRoleKey);
const identity = inject(accountKey);
const accessDenied = ref(false);
const owner = computed(() => !accessDenied.value && role?.value === 'owner');
const canManageTokens = computed(() => !accessDenied.value && (owner.value || role?.value === 'editor'));
const members = ref<Member[]>([]);
const invites = ref<Invite[]>([]);
const tokens = ref<TokenMetadata[]>([]);
const inviteRole = ref<InviteRole>('viewer');
const inviteHours = ref(72);
const tokenName = ref('');
const tokenExpiry = ref('');
const personalToken = ref(false);
const tokenPermissions = ref<Permission[]>(['read']);
const inviteOptions = computed(() => JSON.stringify([inviteRole.value, inviteHours.value]));
const tokenOptions = computed(() => JSON.stringify([tokenExpiry.value, tokenPermissions.value, personalToken.value]));
const lastInviteOptions = ref(inviteOptions.value);
const lastTokenOptions = ref(tokenOptions.value);
const editing = computed(() =>
  (owner.value && inviteOptions.value !== lastInviteOptions.value)
  || (canManageTokens.value && (Boolean(tokenName.value) || tokenOptions.value !== lastTokenOptions.value)),
);
const inviteLink = ref('');
const newToken = ref('');
const bundleNotice = ref('');
const tokenForm = ref<HTMLFormElement>();
const loading = ref(true);
const busy = ref(false);
const error = ref('');
const errorPanel = ref<HTMLElement | null>(null);
const copyNotice = ref<{ label: string; message: string }>();

interface AccessRequest {
  path: string;
  projectId: string;
  signal: AbortSignal;
}
let controller = new AbortController();

function requestContext(): AccessRequest {
  return {
    path: `/projects/${props.projectId}`,
    projectId: props.projectId,
    signal: controller.signal,
  };
}

function clearCredentials() {
  invites.value = [];
  tokens.value = [];
  inviteLink.value = '';
  newToken.value = '';
  bundleNotice.value = '';
  copyNotice.value = undefined;
}

function report(cause: unknown, readingProject = false) {
  const message = cause instanceof Error ? cause.message : '请求失败，请重试。';
  if (cause instanceof ApiError && (cause.status === 403 || (readingProject && cause.status === 404))) {
    controller.abort();
    clearCredentials();
    accessDenied.value = true;
    members.value = [];
    busy.value = loading.value = false;
    error.value = cause.status === 404 ? '当前账号已无法访问此项目。' : `当前账号没有执行此操作的权限。${message}`;
    emit('accessChanged');
  } else {
    error.value = message;
  }
}

async function loadMembers(context: AccessRequest) {
  const result = await api<Member[]>(`${context.path}/members`, { signal: context.signal });
  if (!context.signal.aborted) members.value = result;
}

async function loadInvites(context: AccessRequest) {
  const result = await api<Invite[]>(`${context.path}/invites`, { signal: context.signal });
  if (!context.signal.aborted) invites.value = result;
}

async function loadTokens(context: AccessRequest) {
  const result = await api<TokenMetadata[]>(`${context.path}/tokens`, { signal: context.signal });
  if (!context.signal.aborted) tokens.value = result;
}

async function load() {
  controller.abort();
  controller = new AbortController();
  const context = requestContext();
  error.value = '';
  loading.value = true;
  try {
    if (!identity?.value || !role?.value) return;
    await loadMembers(context);
    if (context.signal.aborted) return;
    const membership = members.value.find(member => member.user_id === identity.value);
    if (membership && membership.role !== role.value) {
      accessDenied.value = true;
      clearCredentials();
      emit('accessChanged');
      return;
    }
    accessDenied.value = false;
    const requests = [];
    if (owner.value) requests.push(loadInvites(context));
    if (canManageTokens.value) requests.push(loadTokens(context));
    const results = await Promise.allSettled(requests);
    const failure = results.find(result => result.status === 'rejected');
    if (failure?.status === 'rejected') throw failure.reason;
  } catch (cause) {
    if (!context.signal.aborted) report(cause, true);
  } finally {
    if (!context.signal.aborted) loading.value = false;
  }
}

watch(
  [() => props.projectId, () => identity?.value, () => role?.value],
  ([project, user], [oldProject, oldUser]) => {
    members.value = [];
    clearCredentials();
    if (project !== oldProject || user !== oldUser) {
      tokenName.value = tokenExpiry.value = '';
      personalToken.value = false;
      tokenPermissions.value = ['read'];
      inviteRole.value = 'viewer';
      inviteHours.value = 72;
      lastInviteOptions.value = inviteOptions.value;
      lastTokenOptions.value = tokenOptions.value;
    }
    busy.value = false;
    void load();
  },
  { immediate: true, flush: 'sync' },
);
function refreshOnReturn() {
  if (!document.hidden && !loading.value && !busy.value && !editing.value) void load();
}
document.addEventListener('visibilitychange', refreshOnReturn);
window.addEventListener('focus', refreshOnReturn);
onBeforeUnmount(() => {
  controller.abort();
  document.removeEventListener('visibilitychange', refreshOnReturn);
  window.removeEventListener('focus', refreshOnReturn);
});

async function update(action: (context: AccessRequest) => Promise<void>) {
  if (busy.value || loading.value || controller.signal.aborted) return;
  const context = requestContext();
  error.value = '';
  copyNotice.value = undefined;
  busy.value = true;
  try {
    await action(context);
  } catch (cause) {
    if (context.signal.aborted) return;
    report(cause);
    await nextTick();
    if (context.signal === controller.signal) errorPanel.value?.focus();
  } finally {
    if (!context.signal.aborted) busy.value = false;
  }
}

async function changeRole(member: Member, nextRole: MemberRole) {
  if (!owner.value || nextRole === member.role) return;
  await update(async (context) => {
    await api(`${context.path}/members/${member.user_id}`, {
      method: 'PATCH', signal: context.signal, body: JSON.stringify({ role: nextRole }),
    });
    if (context.signal.aborted) return;
    emit('accessChanged');
    if (!context.signal.aborted) await loadMembers(context);
  });
}

async function removeMember(member: Member) {
  if (!owner.value || !window.confirm(`移除成员「${member.display_name}」？此账号将失去项目访问权限。`)) return;
  await update(async (context) => {
    await api(`${context.path}/members/${member.user_id}`, { method: 'DELETE', signal: context.signal });
    if (context.signal.aborted) return;
    emit('accessChanged');
    if (!context.signal.aborted) await loadMembers(context);
  });
}

async function createInvite() {
  if (!owner.value) return;
  await update(async (context) => {
    inviteLink.value = '';
    const result = await api<{ invite_token: string }>(`${context.path}/invites`, {
      method: 'POST', signal: context.signal,
      body: JSON.stringify({ role: inviteRole.value, expires_hours: inviteHours.value }),
    });
    if (context.signal.aborted) return;
    const link = new URL('/join', window.location.origin);
    link.hash = new URLSearchParams({ invite: result.invite_token }).toString();
    inviteLink.value = link.href;
    lastInviteOptions.value = inviteOptions.value;
    await loadInvites(context);
  });
}

async function revokeInvite(invite: Invite) {
  if (!owner.value || !window.confirm('撤销此邀请？对应链接将立即失效。')) return;
  await update(async (context) => {
    await api(`${context.path}/invites/${invite.id}`, { method: 'DELETE', signal: context.signal });
    if (context.signal.aborted) return;
    inviteLink.value = '';
    await loadInvites(context);
  });
}

function tokenPayload() {
  return {
    name: tokenName.value.trim(),
    permissions: tokenPermissions.value,
    personal: !owner.value || personalToken.value,
    expires_at: tokenExpiry.value ? new Date(tokenExpiry.value).toISOString() : null,
  };
}

async function downloadProjectSkill() {
  if (!canManageTokens.value || !tokenForm.value?.reportValidity() || !tokenPermissions.value.length) return;
  await update(async (context) => {
    bundleNotice.value = '';
    newToken.value = '';
    try {
      const response = await fetch(`/api${context.path}/skill-bundle`, {
        method: 'POST', credentials: 'same-origin', signal: context.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(tokenPayload()),
      });
      if (context.signal.aborted) return;
      if (!response.ok) {
        if (response.status === 401) window.dispatchEvent(new CustomEvent('session-expired'));
        const body = await response.json().catch(() => ({ detail: '接入包生成失败' }));
        throw new ApiError(response.status, typeof body.detail === 'string' ? body.detail : '请检查名称、权限与有效期。');
      }
      const blob = await response.blob();
      if (context.signal.aborted) return;
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `research-workbench-${context.projectId}-skill.zip`;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      bundleNotice.value = '接入包已生成，内含当前项目的连接配置。对应 Token 已列在下方，可随时撤销。';
      tokenName.value = '';
      lastTokenOptions.value = tokenOptions.value;
      await loadTokens(context);
    } catch (cause) {
      if (context.signal.aborted) return;
      if (!(cause instanceof ApiError && [401, 403].includes(cause.status))) {
        await loadTokens(context).catch(() => {});
        if (context.signal.aborted) return;
        const message = cause instanceof Error ? cause.message : '接入包下载失败。';
        throw new Error(`${message} 请先核对下方 Token 列表，撤销未收到的接入包凭证后再重新生成。`);
      }
      throw cause;
    }
  });
}

async function createToken() {
  if (!canManageTokens.value || !tokenForm.value?.reportValidity() || !tokenPermissions.value.length) return;
  await update(async (context) => {
    newToken.value = '';
    bundleNotice.value = '';
    const result = await api<{ token: string }>(`${context.path}/tokens`, {
      method: 'POST', signal: context.signal, body: JSON.stringify(tokenPayload()),
    });
    if (context.signal.aborted) return;
    newToken.value = result.token;
    tokenName.value = '';
    lastTokenOptions.value = tokenOptions.value;
    await loadTokens(context);
  });
}

async function revokeToken(token: TokenMetadata) {
  if (!canManageTokens.value || !window.confirm(`撤销「${token.name}」？使用此 Token 的 API 请求将失去访问权限。`)) return;
  await update(async (context) => {
    await api(`${context.path}/tokens/${token.id}`, { method: 'DELETE', signal: context.signal });
    if (context.signal.aborted) return;
    newToken.value = '';
    await loadTokens(context);
  });
}

async function copy(value: string, label: string) {
  const { signal } = requestContext();
  try {
    await navigator.clipboard.writeText(value);
    if (!signal.aborted) copyNotice.value = { label, message: `已复制${label}。` };
  } catch {
    if (!signal.aborted) copyNotice.value = { label, message: '请从输入框选中内容并手动复制。' };
  }
}

function permissionLabel(value: Permission): string {
  return permissions.find(permission => permission.value === value)?.label ?? value;
}

function formatDate(value: string | null, empty: string): string {
  return value
    ? new Date(value).toLocaleString('zh-CN', {
        dateStyle: 'medium',
        timeStyle: 'short',
      })
    : empty;
}

function inviteStatus(invite: Invite): string {
  if (invite.revoked_at) return '已撤销';
  if (invite.consumed_at) return '已使用';
  return Date.parse(invite.expires_at) <= Date.now() ? '已到期' : '待接受';
}

function tokenStatus(token: TokenMetadata): string {
  if (token.revoked_at) return '已撤销';
  return token.expires_at && Date.parse(token.expires_at) <= Date.now()
    ? '已到期'
    : '有效';
}
</script>

<template>
  <main class="page team-page">
    <PageHeading title="成员与访问">
      <button class="icon-button" :disabled="loading || busy" aria-label="刷新成员与访问" title="刷新成员与访问" @click="load"><RefreshCw :size="17" /></button>
    </PageHeading>
    <p v-if="error" ref="errorPanel" class="error" role="alert" tabindex="-1">
      {{ error }}
    </p>

    <section class="team-section" aria-labelledby="members-heading">
      <h2 id="members-heading">项目成员</h2>
      <p v-if="loading && !members.length" class="muted" role="status">正在查询项目成员…</p>
      <div v-else-if="members.length" class="table-scroll list-table">
        <table :class="{ 'managed-members': owner }">
          <thead>
            <tr>
              <th scope="col">姓名</th>
              <th scope="col">用户名</th>
              <th scope="col">角色</th>
              <th v-if="owner" scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="member in members" :key="member.user_id">
              <td><span class="list-title">{{ member.display_name }}</span></td>
              <td>{{ member.username }}</td>
              <td class="member-role">
                <AppSelect
                  v-if="owner"
                  :aria-label="`${member.display_name} 的角色`"
                  :model-value="member.role"
                  :disabled="busy || loading"
                  :options="
                    memberRoles.map((value) => ({
                      value,
                      label: roleLabels[value],
                    }))
                  "
                  @update:model-value="changeRole(member, $event)"
                />
                <span v-else>{{ roleLabels[member.role] }}</span>
              </td>
              <td v-if="owner">
                <button :disabled="busy || loading" @click="removeMember(member)">
                  移除
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="!error" class="muted">暂无可见成员。</p>
      <p v-if="!owner" class="help">
        项目管理员负责成员角色与邀请。
      </p>
      <AppDisclosure title="角色权限">
        <dl class="role-guide">
          <dt>项目管理员</dt>
          <dd>拥有完整研究协作权限，并管理项目设置、成员邀请与授权、全项目凭证。</dd>
          <dt>研究协作者</dt>
          <dd>维护研究材料、文献、文档、幻灯片与任务，管理所有实验运行、结果、产物和手工费用，并签发和管理自己的实验凭证。</dd>
          <dt>实验执行者</dt>
          <dd>可接手「{{ taskStatusNames.queued }}」的任务，提交实验，并更新自己创建的运行及产物。</dd>
          <dt>查看者</dt>
          <dd>查看项目内容和实验结果。</dd>
        </dl>
        <p class="help">项目角色决定此项目的访问权限。站点管理员通过成员身份参与项目。</p>
      </AppDisclosure>
    </section>

    <section v-if="owner"
      class="team-section"
      aria-labelledby="invites-heading"
    >
      <h2 id="invites-heading">邀请成员</h2>
      <form class="team-form" @submit.prevent="createInvite">
        <div class="form-grid">
          <label
            >邀请角色
            <AppSelect
              v-model="inviteRole"
              :options="
                (['viewer', 'runner', 'editor'] as const).map((value) => ({
                  value,
                  label: roleLabels[value],
                }))
              "
            />
          </label>
          <label
            >有效期（小时）<input
              v-model.number="inviteHours"
              type="number"
              min="1"
              max="8760"
              required
          /></label>
        </div>
        <div class="actions">
          <button class="primary" :disabled="busy || loading">生成邀请链接</button>
        </div>
      </form>
      <div v-if="inviteLink" class="team-disclosure">
        <label
          >邀请链接<input
            :value="inviteLink"
            readonly
            @focus="($event.target as HTMLInputElement).select()"
        /></label>
        <div class="actions">
          <button @click="copy(inviteLink, '邀请链接')">复制链接</button>
          <button @click="inviteLink = ''">收起</button>
        </div>
        <p
          v-if="copyNotice?.label === '邀请链接'"
          class="notice"
          role="status"
        >
          {{ copyNotice.message }}
        </p>
        <p class="help">链接仅展示一次，可供一位成员使用。</p>
      </div>
      <div v-if="invites.length" class="table-scroll list-table">
        <table>
          <thead>
            <tr>
              <th scope="col">邀请角色</th>
              <th scope="col">到期时间</th>
              <th scope="col">状态</th>
              <th scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="invite in invites" :key="invite.id">
              <td>{{ roleLabels[invite.role] }}</td>
              <td>{{ formatDate(invite.expires_at, '未设定') }}</td>
              <td>{{ inviteStatus(invite) }}</td>
              <td>
                <button
                  v-if="inviteStatus(invite) === '待接受'"
                  :disabled="busy || loading"
                  @click="revokeInvite(invite)"
                >
                  撤销邀请
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="!loading && !error" class="muted">暂无邀请记录。</p>
    </section>

    <section v-if="canManageTokens" class="team-section" aria-labelledby="tokens-heading">
      <h2 id="tokens-heading">{{ owner ? '项目实验凭证' : '我的实验凭证' }}</h2>
      <p class="help">Token 仅适用于当前项目，只能更新自己创建的运行及产物。</p>
      <AppDisclosure title="凭证权限与撤销">
        <p v-if="owner">项目凭证独立于成员角色。项目管理员可撤销所有项目和个人凭证。</p>
        <p v-else>项目管理员可撤销个人凭证。</p>
        <p>个人凭证的权限随成员角色调整。成员退出项目或账号停用时，凭证自动撤销。</p>
      </AppDisclosure>
      <form ref="tokenForm" class="team-form" @submit.prevent="createToken">
        <div class="form-grid">
          <label
            >名称<input
              v-model.trim="tokenName"
              required
              maxlength="120"
              placeholder="例如：评估流水线"
          /></label>
          <label
            >到期时间（可选）<input
              v-model="tokenExpiry"
              type="datetime-local"
          /></label>
        </div>
        <div>
          <label v-if="owner" class="checkbox">
            <input v-model="personalToken" type="checkbox" />
            <span>绑定我的账号（个人凭证）</span>
          </label>
          <p class="help" v-if="!owner || personalToken">Agent 可用个人凭证执行你在网页认领的任务。认领未分配任务时，你会成为负责人。</p>
          <p class="help" v-else>当前生成项目凭证，适用于共享脚本。交给自己的 Agent 执行时，请勾选「绑定我的账号」。</p>
        </div>
        <fieldset class="token-permissions">
          <legend>权限</legend>
          <label
            v-for="permission in permissions"
            :key="permission.value"
            class="checkbox"
          >
            <input
              v-model="tokenPermissions"
              type="checkbox"
              :value="permission.value"
            />
            <span>{{ permission.label }}</span>
          </label>
        </fieldset>
        <div class="actions">
          <button
            class="primary"
            :disabled="busy || loading || !tokenPermissions.length"
          >
            生成 Token
          </button>
          <button
            type="button"
            :disabled="busy || loading || !tokenPermissions.length"
            @click="downloadProjectSkill"
          >
            下载已配置的 Skill
          </button>
        </div>
        <p class="help">
          每次下载的 Skill 都包含按上述权限和有效期生成的新 Token，请仅交给指定脚本或 Agent。
        </p>
        <p v-if="bundleNotice" class="notice" role="status">
          {{ bundleNotice }}
        </p>
      </form>
      <div v-if="newToken" class="team-disclosure">
        <label
          >新 Token<input
            :value="newToken"
            readonly
            @focus="($event.target as HTMLInputElement).select()"
        /></label>
        <div class="actions">
          <button @click="copy(newToken, ' API Token')">复制 Token</button>
          <button @click="newToken = ''">收起</button>
        </div>
        <p
          v-if="copyNotice?.label === ' API Token'"
          class="notice"
          role="status"
        >
          {{ copyNotice.message }}
        </p>
        <p class="help">此凭证仅展示一次。请立即复制并存放在安全的位置。</p>
      </div>
      <div v-if="tokens.length" class="table-scroll list-table">
        <table class="token-table">
          <thead>
            <tr>
              <th scope="col">名称与前缀</th>
              <th v-if="owner" scope="col">归属</th>
              <th scope="col">签发权限</th>
              <th scope="col">最近使用</th>
              <th scope="col">到期时间</th>
              <th scope="col">状态</th>
              <th scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="token in tokens" :key="token.id">
              <td>
                <span class="list-title">{{ token.name }}</span><br /><code>{{ token.prefix }}…</code>
              </td>
              <td v-if="owner" class="token-owner">{{ token.member_user_id ? (token.member_display_name || '项目成员') : '项目凭证' }}</td>
              <td class="permission-cell">
                <ul class="permission-list">
                  <li v-for="permission in token.permissions" :key="permission">{{ permissionLabel(permission) }}</li>
                </ul>
              </td>
              <td>{{ formatDate(token.last_used_at, '尚未使用') }}</td>
              <td>{{ formatDate(token.expires_at, '无到期时间') }}</td>
              <td>{{ tokenStatus(token) }}</td>
              <td>
                <button
                  v-if="!token.revoked_at"
                  :disabled="busy || loading"
                  @click="revokeToken(token)"
                >
                  撤销 Token
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="!loading && !error" class="muted">暂无 API Token。</p>
    </section>
  </main>
</template>

<style scoped>
.team-section,
.team-form,
.team-disclosure {
  display: grid;
  gap: var(--space-4);
}
.team-form {
  gap: var(--form-gap);
  width: 100%;
  max-width: 1040px;
}
.team-section {
  min-width: 0;
}
.team-section + .team-section { margin-top: var(--section-gap); border-top: 1px solid var(--border); padding-top: var(--space-6); }
.team-section h2,
.team-section p {
  margin: 0;
}
.team-section th,
.team-section td {
  text-align: left;
}
.role-guide {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: var(--space-2) var(--space-4);
}
.role-guide dd {
  margin: 0;
}
.token-permissions {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.token-permissions legend {
  padding: 0 0 var(--space-2);
}
.team-disclosure {
  padding-block: var(--space-3);
}

.team-section .table-scroll {
  position: relative;
}
.team-section th {
  white-space: nowrap;
}
.team-section td {
  overflow-wrap: anywhere;
}
.team-section .member-role {
  white-space: nowrap;
}
.managed-members {
  min-width: 32rem;
}
.token-table {
  min-width: 56rem;
}
.token-table td:first-child {
  min-width: 9rem;
  max-width: 16rem;
}
.team-section .permission-cell {
  min-width: 15rem;
  max-width: 22rem;
  white-space: normal;
}
.permission-list {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
}
.token-owner {
  min-width: 6rem;
}
@media (max-width: 700px) {
  .team-page button,
  .team-page :deep(.app-select-trigger),
  .team-page input:not([type="checkbox"]),
  .token-permissions .checkbox {
    min-height: 44px;
  }
  .role-guide {
    grid-template-columns: 1fr;
  }
  .role-guide dt:not(:first-child) {
    margin-top: var(--space-3);
  }
}
</style>
