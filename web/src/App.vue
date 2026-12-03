<script setup lang="ts">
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
import WorkspaceSidebar from './components/WorkspaceSidebar.vue';
import AuthView from './components/AuthView.vue';
import StartupScreen from './components/StartupScreen.vue';
import { ApiError, api, post } from './lib/api';
import { accountKey, projectRoleKey, roleLabels } from './lib/access';
import type { AccessibleProject, Account } from './lib/access';

const router = useRouter();
const route = useRoute();
const ready = ref(false);
const account = ref<Account | null>(null);
const error = ref('');
const busy = ref(false);
const projects = ref<AccessibleProject[]>([]);
const adding = ref(false);
const name = ref('');
const description = ref('');
const menu = ref(false);
const active = computed(() =>
  projects.value.find((project) => project.id === route.params.projectId),
);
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
function newProject() {
  adding.value = true;
  menu.value = false;
}

function showError(cause: unknown) {
  error.value = cause instanceof Error ? cause.message : '请求失败，请重试。';
}

function expired() {
  account.value = null;
  projects.value = [];
  menu.value = false;
  adding.value = false;
  name.value = '';
  description.value = '';
  error.value = '';
}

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

async function signedIn(signedInAccount: Account) {
  error.value = '';
  account.value = signedInAccount;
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
  } catch (cause) {
    if (account.value) showError(cause);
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
    if (projectId && previousId && account.value) void refreshProjects();
  },
);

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
  if (route.name !== 'join') {
    try {
      account.value = await api<Account>('/auth/me');
      if (!(await refreshProjects())) {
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
  navigationMedia.addEventListener('change', resizeNavigation);
  void initialize();
});
onUnmounted(() => {
  window.removeEventListener('session-expired', expired);
  navigationMedia.removeEventListener('change', resizeNavigation);
});
</script>

<template>
  <StartupScreen v-if="!ready" :error="error" @retry="reloadStartup" />
  <RouterView v-else-if="route.name === 'join'" v-slot="{ Component }">
    <component :is="Component" @authenticated="signedIn" />
  </RouterView>
  <AuthView v-else-if="!account" @authenticated="signedIn" />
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
          ><DialogTitle class="visually-hidden">项目导航</DialogTitle>
          <WorkspaceSidebar
            :projects="projects"
            :active-id="active?.id"
            :route-name="String(route.name || '')"
            :display-name="account.display_name"
            mobile
            @close="menu = false"
            @navigate="navigate"
            @switch-project="switchProject"
            @new-project="newProject"
            @logout="logout"
          /> </DialogContent
      ></DialogPortal>
    </DialogRoot>
    <aside v-else id="workspace-sidebar" class="sidebar">
      <WorkspaceSidebar
        :projects="projects"
        :active-id="active?.id"
        :route-name="String(route.name || '')"
        :display-name="account.display_name"
        :compact="compact"
        @navigate="navigate"
        @switch-project="switchProject"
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
        <RouterLink
          v-if="active"
          class="project-title-link"
          :to="`/projects/${active.id}/settings`"
          title="项目设置"
          >{{ active.name }}</RouterLink
        ><span v-else>项目空间</span>
        <span v-if="active" class="quiet-tag">{{
          roleLabels[active.role]
        }}</span>
      </header>
      <section
        v-if="adding || !projects.length"
        class="page project-onboarding"
      >
        <header class="page-heading">
          <div>
            <h1>开始一个研究项目</h1>
            <p>把研究材料、待办和实验记录组织在一起。</p>
          </div>
        </header>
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
      <div v-show="!adding && projects.length">
        <p v-if="error" class="page error" role="alert">{{ error }}</p>
        <RouterView v-if="active" :key="active.id" v-slot="{ Component }">
          <component
            v-if="route.name === 'team'"
            :is="Component"
            @access-changed="refreshProjects"
          />
          <component
            v-else
            :is="Component"
            @project-updated="refreshProjects"
          />
        </RouterView>
        <section v-else class="page">
          <h1>项目不可访问</h1>
          <p>请从导航选择有权访问的项目。</p>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.account-links {
  display: grid;
  gap: 0.25rem;
  min-width: 0;
  overflow-wrap: anywhere;
}
</style>
