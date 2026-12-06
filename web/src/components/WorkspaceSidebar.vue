<script setup lang="ts">
import { computed } from 'vue';
import {
  BookOpen,
  ArrowLeft,
  LayoutDashboard,
  Route,
  KanbanSquare,
  Activity,
  FlaskConical,
  FileText,
  ChartNoAxesCombined,
  Users,
  Library,
  Settings,
  Trash2,
  Wallet,
  Plus,
  LogOut,
  UserRound,
  ShieldCheck,
  KeyRound,
  ChevronUp,
  Code,
  Download,
  FileBadge,
  X,
} from 'lucide-vue-next';
import AppSelect from './ui/AppSelect.vue';
import { DropdownMenuRoot, DropdownMenuTrigger, DropdownMenuPortal, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator } from 'reka-ui';
import type { AccessibleProject } from '../lib/access';
const props = defineProps<{
  projects: AccessibleProject[];
  activeId?: string;
  routeName: string;
  displayName: string;
  username: string;
  isAdmin: boolean;
  compact?: boolean;
  mobile?: boolean;
}>();
const siteManagement = computed(() => props.routeName === 'admin-users');
const workspaceUrl = computed(() => props.activeId ? `/projects/${props.activeId}/overview` : '/');
const emit = defineEmits<{
  navigate: [];
  'switch-project': [id: string];
  'new-project': [];
  logout: [];
  close: [];
}>();
const navGroups = [
  {
    label: '研究与资料',
    items: [
      { key: 'overview', label: '项目概览', icon: LayoutDashboard },
      { key: 'roadmap', label: '路线图', icon: Route },
      { key: 'materials', label: '研究材料', icon: FileText },
      { key: 'references', label: '文献库', icon: Library },
    ],
  },
  {
    label: '执行与实验',
    items: [
      { key: 'tasks', label: '任务看板', icon: KanbanSquare },
      { key: 'experiments', label: '实验', icon: FlaskConical },
      { key: 'runs', label: '实验运行', icon: Activity },
      { key: 'results', label: '结果与图表', icon: ChartNoAxesCombined },
      { key: 'budget', label: '预算与费用', icon: Wallet },
    ],
  },
  {
    label: '项目管理',
    items: [
      { key: 'team', label: '成员与访问', icon: Users },
      { key: 'settings', label: '项目设置', icon: Settings },
      { key: 'trash', label: '回收站', icon: Trash2 },
    ],
  },
];
</script>
<template>
  <div class="sidebar-content">
    <div class="brand">
      <ShieldCheck v-if="siteManagement" :size="23" /><BookOpen v-else :size="23" /><strong v-if="!compact">{{ siteManagement ? '站点管理' : '研究工作台' }}</strong
      ><button
        v-if="mobile"
        class="icon-button"
        aria-label="关闭导航"
        @click="emit('close')"
      >
        <X :size="18" />
      </button>
    </div>
    <template v-if="siteManagement">
      <RouterLink class="workspace-return" :class="{ compact }" :to="workspaceUrl" aria-label="返回项目工作区" :title="compact ? '返回项目工作区' : undefined" @click="emit('navigate')"><ArrowLeft :size="18" /><span v-if="!compact">返回项目工作区</span></RouterLink>
      <nav v-if="isAdmin" aria-label="站点管理导航">
        <RouterLink to="/admin/users" class="selected" aria-label="账号管理" :title="compact ? '账号管理' : undefined" @click="emit('navigate')"><Users :size="19" /><span v-if="!compact">账号管理</span></RouterLink>
      </nav>
    </template>
    <template v-else>
      <label v-if="!compact" class="project-select"
        >当前项目<AppSelect
          :model-value="activeId || ''"
          :options="projects.map((p) => ({ value: p.id, label: p.name }))"
          :placeholder="projects.length ? '选择项目' : '还没有项目'"
          aria-label="切换项目"
          @update:model-value="emit('switch-project', $event)"
      /></label>
      <nav aria-label="项目导航">
        <div
          v-for="(group, index) in navGroups"
          :key="group.label"
          class="nav-group"
        >
          <div v-if="!compact" class="nav-group-label">{{ group.label }}</div>
          <div v-else-if="index > 0" class="nav-group-divider" aria-hidden="true" />
          <RouterLink
            v-for="item in group.items"
            :key="item.key"
            :to="activeId ? `/projects/${activeId}/${item.key}` : '/'"
            :class="{
              selected:
                routeName === item.key ||
                (item.key === 'materials' && routeName.startsWith('materials-')),
            }"
            :aria-label="item.label"
            :title="compact ? item.label : undefined"
            @click="emit('navigate')"
            ><component :is="item.icon" :size="17" /><span v-if="!compact">{{
              item.label
            }}</span></RouterLink
          >
        </div>
      </nav>
      <button
        class="new-project"
        aria-label="新建项目"
        :title="compact ? '新建项目' : undefined"
        @click="emit('new-project')"
      >
        <Plus :size="17" /><span v-if="!compact">新建项目</span>
      </button>
    </template>
    <div class="sidebar-foot account-footer">
      <DropdownMenuRoot>
        <DropdownMenuTrigger class="account-trigger" :class="{ compact }" :aria-label="`账号菜单：${displayName}`">
          <UserRound :size="19" />
          <span v-if="!compact" class="account-identity"><strong>{{ displayName }}</strong><small>@{{ username }}</small></span>
          <ChevronUp v-if="!compact" :size="15" />
        </DropdownMenuTrigger>
        <DropdownMenuPortal>
          <DropdownMenuContent class="account-menu" side="top" align="start" :side-offset="8" :collision-padding="8" :aria-label="`账号：${displayName}`">
            <div class="account-menu-heading"><strong>{{ displayName }}</strong><span>@{{ username }}</span></div>
            <DropdownMenuItem as-child><RouterLink to="/account" @click="emit('navigate')"><UserRound :size="16" />账号设置</RouterLink></DropdownMenuItem>
            <DropdownMenuItem as-child><RouterLink to="/account#security" @click="emit('navigate')"><KeyRound :size="16" />密码与登录设备</RouterLink></DropdownMenuItem>
            <DropdownMenuItem v-if="isAdmin" as-child><RouterLink to="/admin/users" @click="emit('navigate')"><ShieldCheck :size="16" />站点管理</RouterLink></DropdownMenuItem>
            <DropdownMenuSeparator class="account-menu-separator" />
            <div class="account-menu-section">开发与开源</div>
            <DropdownMenuItem as-child><a href="/downloads/research-workbench-skill.zip" download><Download :size="16" />Agent Skill</a></DropdownMenuItem>
            <DropdownMenuItem as-child><a href="https://github.com/SamKuler/research-workbench" target="_blank" rel="noopener noreferrer"><Code :size="16" />源码</a></DropdownMenuItem>
            <DropdownMenuItem as-child><a href="https://github.com/SamKuler/research-workbench/blob/main/LICENSE" target="_blank" rel="noopener noreferrer"><FileBadge :size="16" />许可</a></DropdownMenuItem>
            <DropdownMenuItem as-child><a href="/source/workbench-source.tar.gz" download><Download :size="16" />部署版本源码</a></DropdownMenuItem>
            <DropdownMenuSeparator class="account-menu-separator" />
            <DropdownMenuItem class="account-logout" @select="emit('logout')"><LogOut :size="16" />退出登录</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenuPortal>
      </DropdownMenuRoot>
    </div>
  </div>
</template>
<style scoped>
.sidebar-content {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 100%;
}
.nav-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.nav-group + .nav-group {
  margin-top: 10px;
}
.nav-group-label {
  padding: 2px 10px 4px;
  font-size: 11px;
  font-weight: 500;
  color: var(--muted);
  letter-spacing: 0.02em;
}
.nav-group-divider {
  height: 1px;
  background: var(--border);
  margin: 4px 8px 6px;
}
.workspace-return { display: flex; align-items: center; gap: 10px; padding: 10px 8px; margin-bottom: 20px; color: var(--muted); font-size: 13px; text-decoration: none; border-radius: 6px; }
.workspace-return:hover { color: var(--ink); background: #eceff3; }
.workspace-return.compact { justify-content: center; }
.workspace-return svg { flex-shrink: 0; }
.brand button {
  margin-left: auto;
}
.account-footer { padding: 10px 0 0; border-top: 1px solid var(--border); }
.account-trigger { display: flex; width: 100%; min-width: 0; align-items: center; gap: 10px; border: 1px solid transparent; border-radius: 6px; padding: 8px; text-align: left; background: transparent; font-weight: 400; }
.account-trigger:hover, .account-trigger[data-state='open'] { background: #eceff3; border-color: transparent; }
.account-trigger > svg { flex-shrink: 0; }
.account-trigger.compact { justify-content: center; }
.account-identity { display: grid; flex: 1; min-width: 0; gap: 2px; }
.account-identity strong { font-size: 13px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.account-identity small { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; }
@media (max-width: 850px) {
  .account-trigger { min-height: 44px; }
}
</style>

<style>
.account-menu { z-index: 220; min-width: 230px; max-width: calc(100vw - 16px); padding: var(--popup-padding); background: var(--surface); border: 1px solid var(--border); border-radius: var(--popup-radius); box-shadow: var(--popup-shadow); }
.account-menu-heading { display: grid; gap: 3px; padding: 8px 10px 12px; border-bottom: 1px solid var(--border); margin-bottom: 4px; overflow-wrap: anywhere; }
.account-menu-heading strong { font-size: 14px; font-weight: 600; }
.account-menu-heading span { font-size: 12px; color: var(--muted); }
.account-menu [role='menuitem'] { display: flex; align-items: center; gap: var(--menu-item-gap); padding: var(--menu-item-padding); min-height: var(--menu-item-height); border-radius: var(--menu-item-radius); font-size: 13px; text-decoration: none; color: var(--ink); cursor: pointer; outline: none; }
.account-menu [role='menuitem'][data-highlighted] { background: var(--control-hover); }
.account-menu-separator { height: 1px; background: var(--border); margin: 4px 5px; }
.account-menu-section { padding: 4px 12px 2px; font-size: 11px; font-weight: 500; color: var(--muted); }
@media (max-width: 850px) { .account-menu [role='menuitem'] { min-height: 44px; } }
</style>
