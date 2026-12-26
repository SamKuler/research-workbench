<script setup lang="ts">
import PageHeading from './components/PageHeading.vue';
import { computed, onMounted, onUnmounted, provide, ref, watch } from 'vue';
import { useRouter, useRoute, isNavigationFailure } from 'vue-router';
import { Menu, PanelLeftClose, PanelLeftOpen } from 'lucide-vue-next';
import {
  DialogRoot,
  DialogTrigger,
  DialogPortal,
  DialogOverlay,
  DialogContent,
  DialogTitle,
} from 'reka-ui';
import AppSelect from './components/ui/AppSelect.vue';
import WorkspaceSidebar from './components/WorkspaceSidebar.vue';
import NotificationsButton from './components/NotificationsButton.vue';
import ProjectSearch from './components/ProjectSearch.vue';
import AuthView from './components/AuthView.vue';
import StartupScreen from './components/StartupScreen.vue';
import { ApiError, api, post } from './lib/api';
import { accountKey, projectRoleKey, roleLabels } from './lib/access';
import type { AccessibleProject, Account } from './lib/access';

const router = useRouter();
const route = useRoute();
const ready = ref(false);
const account = ref<Account | null>(null);
const sessionExpired = ref(false);
const siteManagement = computed(() => route.name === 'admin-users');
const accountRoute = computed(() => route.name === 'account' || siteManagement.value);
const error = ref('');
const busy = ref(false);
const projects = ref<AccessibleProject[]>([]);
const adding = ref(false);
const name = ref('');
const description = ref('');
const menu = ref(false);
const lastProjectId = ref<string>();
const active = computed(() =>
  projects.value.find((project) => project.id === route.params.projectId),
);
const navigationProject = computed(() => active.value || projects.value.find(project => project.id === lastProjectId.value) || projects.value[0]);
provide(
  projectRoleKey,
  computed(() => active.value?.role),
);

provide(accountKey, computed(() => account.value?.id));

const navigationMedia = window.matchMedia('(max-width: 850px)');
const mobile = ref(navigationMedia.matches);
function storedNavigation() {
  try {
    return localStorage.getItem('workbench.navigation.compact') === '1';
  } catch {
    return false;
  }
}
const compact = ref(storedNavigation());
watch(
  compact,
  (value) => {
    document.documentElement.dataset.navigation = value
      ? 'compact'
      : 'expanded';
    try {
      localStorage.setItem('workbench.navigation.compact', value ? '1' : '0');
    } catch {
      /* The layout still works when storage is unavailable. */
    }
  },
  { immediate: true },
);
function resizeNavigation(event: MediaQueryListEvent) {
  mobile.value = event.matches;
  menu.value = false;
}
function navigate() {
  menu.value = false;
  adding.value = false;
}
async function newProject() {
  if (accountRoute.value) {
    const destination = navigationProject.value ? `/projects/${navigationProject.value.id}/overview` : '/';
    if (isNavigationFailure(await router.push(destination))) return;
  }
  adding.value = true;
  menu.value = false;
}

function showError(cause: unknown) {
  error.value = cause instanceof Error ? cause.message : '请求失败，请重试。';
}

function expired() {
  sessionExpired.value = Boolean(account.value);
  account.value = null;
  projects.value = [];
  lastProjectId.value = undefined;
  menu.value = false;
  adding.value = false;
  name.value = '';
  description.value = '';
  error.value = '';
}

function sessionEnded() { expired(); sessionExpired.value = false; }

async function refreshProjects(preferredId?: string) {
  const current = account.value;
  try {
    const available = await api<AccessibleProject[]>('/projects');
    if (current !== account.value) return false;
    projects.value = available;
    if (preferredId || route.path === '/') {
      const target =
        available.find((project) => project.id === preferredId) ?? available[0];
      if (target)
        await router.replace({
          name: 'overview',
          params: { projectId: target.id },
        });
      else if (preferredId) await router.replace('/');
    }
    return true;
  } catch (cause) {
    if (current === account.value) showError(cause);
    return false;
  }
}

function syncProject(project: AccessibleProject) {
  if (active.value?.id === project.id) Object.assign(active.value, project);
}

async function signedIn(signedInAccount: Account) {
  error.value = '';
  account.value = signedInAccount;
  sessionExpired.value = false;
  ready.value = false;
  if (route.name === 'join') {
    // The invitation has been consumed. Drop its fragment before loading project data.
    await router.replace('/');
  }
  const loaded = await refreshProjects(signedInAccount.project_id);
  ready.value = loaded || !account.value;
}

async function logout() {
  try {
    if (route.path !== '/' && isNavigationFailure(await router.push('/')))
      return;
    await post('/auth/logout', {});
    expired();
    sessionExpired.value = false;
  } catch (cause) {
    if (cause instanceof ApiError && cause.status === 401) { expired(); sessionExpired.value = false; }
    else if (account.value) showError(cause);
  }
}

async function switchProject(projectId: string) {
  const failure = await router.push(`/projects/${projectId}/overview`);
  if (!isNavigationFailure(failure)) navigate();
}

async function createProject() {
  if (!name.value.trim()) return;
  busy.value = true;
  error.value = '';
  try {
    const project = await post<AccessibleProject>('/projects', {
      name: name.value.trim(),
      description: description.value,
    });
    projects.value.push(project);
    name.value = '';
    description.value = '';
    adding.value = false;
    await router.push({ name: 'overview', params: { projectId: project.id } });
  } catch (cause) {
    if (account.value) showError(cause);
  } finally {
    busy.value = false;
  }
}

watch(
  () => route.params.projectId,
  (projectId, previousId) => {
    if (typeof projectId === 'string') lastProjectId.value = projectId;
    else if (typeof previousId === 'string') lastProjectId.value = previousId;
    if (projectId && account.value && ready.value) void refreshProjects();
  },
);

function accountUpdated(updated: Account) {
  if (updated.id === account.value?.id) account.value = updated;
}
async function resetCompleted() {
  try { account.value = await api<Account>('/auth/me'); }
  catch (cause) { if (!(cause instanceof ApiError && cause.status === 401)) showError(cause); }
}

function reloadStartup() {
  window.location.reload();
}

async function initialize() {
  ready.value = false;
  error.value = '';
  try {
    await router.isReady();
  } catch (cause) {
    showError(cause);
    return;
  }
  if (route.name !== 'password-reset') {
    try {
      account.value = await api<Account>('/auth/me');
      if (route.name !== 'join' && !(await refreshProjects())) {
        if (!account.value) ready.value = true;
        return;
      }
    } catch (cause) {
      if (!(cause instanceof ApiError && cause.status === 401)) {
        showError(cause);
        return;
      }
    }
  }
  ready.value = true;
}
onMounted(() => {
  window.addEventListener('session-expired', expired);
  window.addEventListener('session-ended', sessionEnded);
  navigationMedia.addEventListener('change', resizeNavigation);
  void initialize();
});
onUnmounted(() => {
  window.removeEventListener('session-expired', expired);
  window.removeEventListener('session-ended', sessionEnded);
  navigationMedia.removeEventListener('change', resizeNavigation);
});
</script>

<template>
  <StartupScreen v-if="!ready" :error="error" @retry="reloadStartup" />
  <RouterView v-else-if="route.name === 'join' || route.name === 'password-reset'" v-slot="{ Component }">
    <component :is="Component" :current-account="account" @authenticated="signedIn" @reset-complete="resetCompleted" />
  </RouterView>
  <AuthView v-else-if="!account" :expired="sessionExpired" @authenticated="signedIn" />
  <div v-else class="app-shell" :class="{ 'is-compact': compact && !mobile }">
    <DialogRoot v-if="mobile" :open="menu" @update:open="menu = $event">
      <DialogTrigger as-child
        ><button class="mobile-menu icon-button" aria-label="打开导航">
          <Menu /></button
      ></DialogTrigger>
      <DialogPortal
        ><DialogOverlay class="mobile-nav-backdrop" /><DialogContent
          class="sidebar mobile-sidebar open"
          :aria-describedby="undefined"
          ><DialogTitle class="visually-hidden">{{ siteManagement ? '站点管理导航' : '项目导航' }}</DialogTitle>
          <WorkspaceSidebar
            :active-id="navigationProject?.id"
            :route-name="String(route.name || '')"
            :display-name="account.display_name"
            :username="account.username" :is-admin="account.is_admin"
            mobile
            @close="menu = false"
            @navigate="navigate"
            @new-project="newProject"
            @logout="logout"
          /> </DialogContent
      ></DialogPortal>
    </DialogRoot>
    <aside v-else id="workspace-sidebar" class="sidebar">
      <WorkspaceSidebar
        :active-id="navigationProject?.id"
        :route-name="String(route.name || '')"
        :display-name="account.display_name"
        :username="account.username" :is-admin="account.is_admin"
        :compact="compact"
        @navigate="navigate"
        @new-project="newProject"
        @logout="logout"
      />
    </aside>
    <div class="workspace">
      <header class="workspace-header">
        <button
          v-if="!mobile"
          class="icon-button desktop-nav-toggle"
          :aria-expanded="!compact" aria-controls="workspace-sidebar"
          :aria-label="compact ? '展开导航' : '收起导航'"
          :title="compact ? '展开导航' : '收起导航'"
          @click="compact = !compact"
        >
          <PanelLeftOpen v-if="compact" :size="17" /><PanelLeftClose
            v-else
            :size="17"
          />
        </button>
        <AppSelect
          v-if="!siteManagement && projects.length"
          class="project-switcher"
          :model-value="active?.id"
          :options="projects.map(project => ({ value: project.id, label: project.name }))"
          placeholder="选择项目"
          aria-label="切换项目"
          :title="active?.name"
          @update:model-value="switchProject"
        />
        <span v-else>{{ siteManagement ? '站点管理' : '项目空间' }}</span>
        <span v-if="siteManagement && account.is_admin" class="quiet-tag">站点管理员</span>
        <span v-else-if="active" class="quiet-tag">{{ roleLabels[active.role] }}</span>
        <div class="workspace-utilities">
          <ProjectSearch v-if="active && !adding" :project-id="active.id" />
          <NotificationsButton :key="account.id" />
        </div>
      </header>
      <section
        v-if="!accountRoute && (adding || !projects.length)"
        class="page project-onboarding"
      >
        <PageHeading title="开始一个研究项目" />
        <form class="form-panel" @submit.prevent="createProject">
          <label
            >项目名称<input
              v-model="name"
              required
              maxlength="120"
              placeholder="例如：图像检索研究" /></label
          ><label
            >研究目标<textarea
              v-model="description"
              rows="4"
              placeholder="这个项目要回答什么问题？"
            />
          </label>
          <p v-if="error" class="error" role="alert">{{ error }}</p>
          <div class="actions">
            <button class="primary" :disabled="busy">创建项目</button
            ><button
              v-if="projects.length"
              type="button"
              @click="adding = false"
            >
              取消
            </button>
          </div>
        </form>
      </section>
      <div v-show="accountRoute || (!adding && projects.length)">
        <p v-if="error" class="page error" role="alert">{{ error }}</p>
        <RouterView v-if="active || accountRoute" :key="active?.id || 'account'" v-slot="{ Component }">
          <component
            v-if="route.name === 'team' || route.name === 'results'"
            :is="Component"
            @access-changed="refreshProjects"
          />
          <component
            v-else
            :is="Component"
            @overview-loaded="syncProject"
            @project-updated="syncProject"
            @account-updated="accountUpdated"
          />
        </RouterView>
        <section v-else class="page">
          <PageHeading title="项目不可访问" />
          <p>请从导航选择有权访问的项目。</p>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.workspace-header :deep(.project-switcher) {
  width: auto;
  max-width: min(42vw, 420px);
  min-height: 36px;
  padding: 5px 8px;
  background: transparent;
  border-color: transparent;
  font-size: 14px;
  font-weight: 500;
}
.workspace-header :deep(.project-switcher):is(:hover, [data-state="open"]) {
  background: var(--control-hover);
  border-color: transparent;
}
.workspace-utilities {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-left: auto;
}
@media (max-width: 850px) {
  .workspace-header :deep(.project-switcher) { min-height: 44px; padding-inline: 4px; }
  .workspace-utilities { gap: var(--space-1); }
}
</style>
