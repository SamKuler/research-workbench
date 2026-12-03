<script setup lang="ts">
import { computed, inject, nextTick, onMounted, ref, watch } from 'vue';
import { api, ApiError, patch, post } from '../lib/api';
import { memberRoles, projectRoleKey, roleLabels } from '../lib/access';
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
  permissions: Permission[];
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
}

const props = defineProps<{ projectId: string }>();
const emit = defineEmits<{ accessChanged: [] }>();
const role = inject(projectRoleKey);
const owner = computed(() => role?.value === 'owner');
const path = computed(() => `/projects/${props.projectId}`);
const members = ref<Member[]>([]);
const invites = ref<Invite[]>([]);
const tokens = ref<TokenMetadata[]>([]);
const inviteRole = ref<InviteRole>('viewer');
const inviteHours = ref(72);
const tokenName = ref('');
const tokenExpiry = ref('');
const tokenPermissions = ref<Permission[]>(['read']);
const inviteLink = ref('');
const newToken = ref('');
const bundleNotice = ref('');
const tokenForm = ref<HTMLFormElement>();
const loading = ref(true);
const busy = ref(false);
const error = ref('');
const errorPanel = ref<HTMLElement | null>(null);
const copyNotice = ref<{ label: string; message: string }>();

function report(cause: unknown) {
  const message = cause instanceof Error ? cause.message : '请求失败，请重试。';
  if (cause instanceof ApiError && cause.status === 403) {
    error.value = `当前账号没有执行此操作的权限。${message}`;
    emit('accessChanged');
  } else {
    error.value = message;
  }
}

async function loadMembers() {
  members.value = await api<Member[]>(`${path.value}/members`);
}

async function loadInvites() {
  invites.value = await api<Invite[]>(`${path.value}/invites`);
}

async function loadTokens() {
  tokens.value = await api<TokenMetadata[]>(`${path.value}/tokens`);
}

async function loadManagement() {
  try {
    await Promise.all([loadInvites(), loadTokens()]);
  } catch (cause) {
    report(cause);
  }
}

watch(owner, (canManage) => {
  if (canManage) void loadManagement();
  else {
    invites.value = [];
    tokens.value = [];
    inviteLink.value = '';
    newToken.value = '';
  }
});

onMounted(async () => {
  try {
    await Promise.all([
      loadMembers(),
      owner.value ? loadManagement() : undefined,
    ]);
  } catch (cause) {
    report(cause);
  } finally {
    loading.value = false;
  }
});

async function update(action: () => Promise<void>) {
  error.value = '';
  copyNotice.value = undefined;
  busy.value = true;
  try {
    await action();
  } catch (cause) {
    report(cause);
    await nextTick();
    errorPanel.value?.focus();
  } finally {
    busy.value = false;
  }
}

async function changeRole(member: Member, nextRole: MemberRole) {
  if (nextRole === member.role) return;
  await update(async () => {
    await patch(`${path.value}/members/${member.user_id}`, { role: nextRole });
    emit('accessChanged');
    await loadMembers();
  });
}

async function removeMember(member: Member) {
  if (
    !window.confirm(
      `移除成员「${member.display_name}」？此账号将失去项目访问权限。`,
    )
  )
    return;
  await update(async () => {
    await api(`${path.value}/members/${member.user_id}`, { method: 'DELETE' });
    emit('accessChanged');
    await loadMembers();
  });
}

async function createInvite() {
  await update(async () => {
    inviteLink.value = '';
    const result = await post<{ invite_token: string }>(
      `${path.value}/invites`,
      {
        role: inviteRole.value,
        expires_hours: inviteHours.value,
      },
    );
    const link = new URL('/join', window.location.origin);
    link.hash = new URLSearchParams({ invite: result.invite_token }).toString();
    if (owner.value) inviteLink.value = link.href;
    await loadInvites();
  });
}

async function revokeInvite(invite: Invite) {
  if (!window.confirm('撤销此邀请？对应链接将立即失效。')) return;
  await update(async () => {
    await api(`${path.value}/invites/${invite.id}`, { method: 'DELETE' });
    inviteLink.value = '';
    await loadInvites();
  });
}

async function downloadProjectSkill() {
  if (!tokenForm.value?.reportValidity() || !owner.value || busy.value) return;
  bundleNotice.value = '';
  await update(async () => {
    const response = await fetch(`/api${path.value}/skill-bundle`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: tokenName.value.trim(),
        permissions: tokenPermissions.value,
        expires_at: tokenExpiry.value
          ? new Date(tokenExpiry.value).toISOString()
          : null,
      }),
    });
    if (!response.ok) {
      if (response.status === 401)
        window.dispatchEvent(new CustomEvent('session-expired'));
      const body = await response
        .json()
        .catch(() => ({ detail: '接入包生成失败' }));
      throw new ApiError(
        response.status,
        typeof body.detail === 'string'
          ? body.detail
          : '请检查名称、权限与有效期。',
      );
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `research-workbench-${props.projectId}-skill.zip`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    bundleNotice.value =
      '专属接入包已生成，包含当前项目的连接配置。对应 Token 已列在下方，可随时撤销。';
    tokenName.value = '';
    await loadTokens();
  });
  if (error.value) {
    error.value +=
      ' 若下载中断，请先在下方 Token 列表核对；撤销未收到的接入包凭证后再重新生成。';
    await loadTokens().catch(() => {});
  }
}

async function createToken() {
  await update(async () => {
    newToken.value = '';
    const result = await post<{ token: string }>(`${path.value}/tokens`, {
      name: tokenName.value.trim(),
      permissions: tokenPermissions.value,
      expires_at: tokenExpiry.value
        ? new Date(tokenExpiry.value).toISOString()
        : null,
    });
    if (owner.value) newToken.value = result.token;
    tokenName.value = '';
    await loadTokens();
  });
}

async function revokeToken(token: TokenMetadata) {
  if (
    !window.confirm(
      `撤销「${token.name}」？使用此 Token 的 API 请求将失去访问权限。`,
    )
  )
    return;
  await update(async () => {
    await api(`${path.value}/tokens/${token.id}`, { method: 'DELETE' });
    newToken.value = '';
    await loadTokens();
  });
}

async function copy(value: string, label: string) {
  try {
    await navigator.clipboard.writeText(value);
    copyNotice.value = { label, message: `已复制${label}。` };
  } catch {
    copyNotice.value = { label, message: '请从输入框选中内容并手动复制。' };
  }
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
    <header class="page-heading">
      <div>
        <h1>成员与访问</h1>
      </div>
    </header>
    <p v-if="error" ref="errorPanel" class="error" role="alert" tabindex="-1">
      {{ error }}
    </p>

    <section class="form-panel team-section" aria-labelledby="members-heading">
      <h2 id="members-heading">项目成员</h2>
      <p v-if="loading" class="muted" role="status">正在查询项目成员…</p>
      <div v-else-if="members.length" class="table-scroll">
        <table>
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
              <td>{{ member.display_name }}</td>
              <td>{{ member.username }}</td>
              <td>
                <AppSelect
                  v-if="owner"
                  :aria-label="`${member.display_name} 的角色`"
                  :model-value="member.role"
                  :disabled="busy"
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
                <button :disabled="busy" @click="removeMember(member)">
                  移除
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="!error" class="muted">此项目暂无可查看的成员。</p>
      <p v-if="!owner" class="help">
        项目所有者可以管理成员、邀请和 API Token。
      </p>
      <AppDisclosure title="角色权限">
        <dl class="role-guide">
          <dt>所有者</dt>
          <dd>管理整个项目，包括成员、邀请和 API Token。</dd>
          <dt>编辑者</dt>
          <dd>维护研究文档、幻灯片、任务和实验运行。</dd>
          <dt>实验执行者</dt>
          <dd>认领排队任务，提交实验，并更新自己创建的运行及产物。</dd>
          <dt>查看者</dt>
          <dd>查看项目内容和实验结果。</dd>
        </dl>
      </AppDisclosure>
    </section>

    <template v-if="owner">
      <section
        class="form-panel team-section"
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
            <button class="primary" :disabled="busy">生成邀请链接</button>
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
        <div v-if="invites.length" class="table-scroll">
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
                    :disabled="busy"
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

      <section class="form-panel team-section" aria-labelledby="tokens-heading">
        <h2 id="tokens-heading">API Token 与项目 Skill</h2>
        <p class="muted">
          Token 仅限当前项目使用。
        </p>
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
              <span
                ><code>{{ permission.value }}</code>
                {{ permission.label }}</span
              >
            </label>
          </fieldset>
          <div class="actions">
            <button
              class="primary"
              :disabled="busy || !tokenPermissions.length"
            >
              生成 Token
            </button>
            <button
              type="button"
              :disabled="busy || !tokenPermissions.length"
              @click="downloadProjectSkill"
            >
              下载项目 Skill（含凭证）
            </button>
          </div>
          <p class="help">
            每次下载会生成独立 Token，沿用上方权限与有效期。
            下载包内含凭证，请仅交给指定协作者或 Agent。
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
        <div v-if="tokens.length" class="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">名称与前缀</th>
                <th scope="col">权限</th>
                <th scope="col">最近使用</th>
                <th scope="col">到期时间</th>
                <th scope="col">状态</th>
                <th scope="col">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="token in tokens" :key="token.id">
                <td>
                  {{ token.name }}<br /><code>{{ token.prefix }}…</code>
                </td>
                <td>{{ token.permissions.join('、') }}</td>
                <td>{{ formatDate(token.last_used_at, '尚未使用') }}</td>
                <td>{{ formatDate(token.expires_at, '无到期时间') }}</td>
                <td>{{ tokenStatus(token) }}</td>
                <td>
                  <button
                    v-if="!token.revoked_at"
                    :disabled="busy"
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
    </template>
  </main>
</template>

<style scoped>
.team-page {
  display: grid;
  gap: var(--section-gap);
  grid-template-columns: minmax(0, 1fr);
}
.team-page > .page-heading {
  margin-bottom: 0;
}
.team-section,
.team-form,
.team-disclosure {
  display: grid;
  gap: var(--space-4);
}
.team-form {
  gap: var(--form-gap);
}
.team-section {
  max-width: min(100%, 1040px);
  min-width: 0;
}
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
</style>
