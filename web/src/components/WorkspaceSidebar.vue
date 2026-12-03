<script setup lang="ts">
import {
  BookOpen,
  LayoutDashboard,
  KanbanSquare,
  Activity,
  FileText,
  ChartNoAxesCombined,
  Users,
  Library,
  Settings,
  Wallet,
  Plus,
  LogOut,
  X,
} from 'lucide-vue-next';
import AppSelect from './ui/AppSelect.vue';
import type { AccessibleProject } from '../lib/access';
defineProps<{
  projects: AccessibleProject[];
  activeId?: string;
  routeName: string;
  displayName: string;
  compact?: boolean;
  mobile?: boolean;
}>();
const emit = defineEmits<{
  navigate: [];
  'switch-project': [id: string];
  'new-project': [];
  logout: [];
  close: [];
}>();
const nav = [
  { key: 'overview', label: '项目概览', icon: LayoutDashboard },
  { key: 'materials', label: '研究材料', icon: FileText },
  { key: 'references', label: '文献库', icon: Library },
  { key: 'tasks', label: '任务看板', icon: KanbanSquare },
  { key: 'runs', label: '实验运行', icon: Activity },
  { key: 'budget', label: '预算与费用', icon: Wallet },
  { key: 'results', label: '结果与图表', icon: ChartNoAxesCombined },
  { key: 'team', label: '成员与访问', icon: Users },
  { key: 'settings', label: '项目设置', icon: Settings },
];
</script>
<template>
  <div class="sidebar-content">
    <div class="brand">
      <BookOpen :size="23" /><strong v-if="!compact">研究工作台</strong
      ><button
        v-if="mobile"
        class="icon-button"
        aria-label="关闭导航"
        @click="emit('close')"
      >
        <X :size="18" />
      </button>
    </div>
    <label v-if="!compact" class="project-select"
      >当前项目<AppSelect
        :model-value="activeId || ''"
        :options="projects.map((p) => ({ value: p.id, label: p.name }))"
        :placeholder="projects.length ? '选择项目' : '还没有项目'"
        aria-label="切换项目"
        @update:model-value="emit('switch-project', $event)"
    /></label>
    <nav aria-label="项目导航">
      <RouterLink
        v-for="item in nav"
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
        ><component :is="item.icon" :size="19" /><span v-if="!compact">{{
          item.label
        }}</span></RouterLink
      >
    </nav>
    <button
      class="new-project"
      aria-label="新建项目"
      :title="compact ? '新建项目' : undefined"
      @click="emit('new-project')"
    >
      <Plus :size="17" /><span v-if="!compact">新建项目</span>
    </button>
    <div class="sidebar-foot">
      <div v-if="!compact" class="account-links">
        <span>{{ displayName }}</span
        ><a href="/downloads/research-workbench-skill.zip" download
          >Agent Skill</a
        ><a href="https://github.com/SamKuler/research-workbench" target="_blank" rel="noopener noreferrer">源码</a
        ><a href="https://github.com/SamKuler/research-workbench/blob/main/LICENSE" target="_blank" rel="noopener noreferrer">许可</a
        ><a href="/source/workbench-source.tar.gz" download>部署版本源码</a>
      </div>
      <button class="icon-button" aria-label="退出登录" @click="emit('logout')">
        <LogOut :size="17" />
      </button>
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
.brand button {
  margin-left: auto;
}
.account-links {
  display: grid;
  gap: 0.25rem;
  min-width: 0;
  overflow-wrap: anywhere;
}
</style>
