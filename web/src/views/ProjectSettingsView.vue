<script setup lang="ts">
import { ref, computed, inject, onMounted, onBeforeUnmount } from 'vue';
import { onBeforeRouteLeave } from 'vue-router';
import PageLoading from '../components/PageLoading.vue';
import { api, patch } from '../lib/api';
import { Plus, Trash2, ExternalLink } from 'lucide-vue-next';
import { projectRoleKey } from '../lib/access';
import type { Project, ProjectLink } from '../lib/types';
const props = defineProps<{ projectId: string }>();
const emit = defineEmits<{ 'project-updated': [] }>();
const role = inject(projectRoleKey),
  canManage = computed(() => role?.value === 'owner');
const links = ref<ProjectLink[]>([]);
const original = ref<Project>(),
  name = ref(''),
  description = ref(''),
  budget = ref<string | number>(''),
  busy = ref(false),
  error = ref(''),
  saved = ref(false);
const dirty = computed(
  () =>
    Boolean(original.value) &&
    (name.value !== original.value?.name ||
      description.value !== original.value?.description ||
      (budget.value === '' ? null : Number(budget.value)) !==
        (original.value?.budget_usd ?? null) ||
      JSON.stringify(links.value) !==
        JSON.stringify(original.value?.external_links ?? [])),
);
onMounted(async () => {
  try {
    const project = await api<Project>(`/projects/${props.projectId}`);
    original.value = project;
    name.value = project.name;
    description.value = project.description;
    budget.value = project.budget_usd ?? '';
    links.value = (project.external_links ?? []).map((link) => ({ ...link }));
  } catch (e: any) {
    error.value = e.message;
  }
});
async function save() {
  if (!canManage.value || busy.value || !original.value) return;
  busy.value = true;
  error.value = '';
  saved.value = false;
  try {
    const changes: Record<string, unknown> = {};
    const budgetValue = budget.value === '' ? null : Number(budget.value);
    if (budgetValue !== (original.value.budget_usd ?? null))
      changes.budget_usd = budgetValue;
    if (name.value !== original.value.name) changes.name = name.value.trim();
    if (description.value !== original.value.description)
      changes.description = description.value;
    if (
      JSON.stringify(links.value) !==
      JSON.stringify(original.value.external_links ?? [])
    )
      changes.external_links = links.value.map((link) => ({
        label: link.label.trim(),
        url: link.url.trim(),
      }));
    const project = await patch<Project>(
      `/projects/${props.projectId}`,
      changes,
    );
    original.value = project;
    name.value = project.name;
    description.value = project.description;
    budget.value = project.budget_usd ?? '';
    links.value = (project.external_links ?? []).map((link) => ({ ...link }));
    saved.value = true;
    emit('project-updated');
  } catch (e: any) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
function addLink(label = '') {
  links.value.push({ label, url: '' });
  saved.value = false;
}
onBeforeRouteLeave(
  () =>
    !busy.value && (!dirty.value || confirm('项目设置尚未保存，是否离开？')),
);
function beforeUnload(e: BeforeUnloadEvent) {
  if (dirty.value) {
    e.preventDefault();
    e.returnValue = '';
  }
}
window.addEventListener('beforeunload', beforeUnload);
onBeforeUnmount(() => window.removeEventListener('beforeunload', beforeUnload));
</script>
<template>
  <section class="page settings-page">
    <header class="page-heading">
      <div>
        <h1>项目设置</h1>
      </div>
    </header>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <form v-if="original" class="settings-form" @submit.prevent="save">
      <fieldset :disabled="!canManage || busy" class="form-fields">
        <label
          >项目名称<input
            v-model="name"
            maxlength="180"
            required
            @input="saved = false"
        /></label>
        <label
          >研究说明<textarea
            v-model="description"
            rows="6"
            maxlength="100000"
            @input="saved = false"
          />
        </label>
        <label
          >项目总预算（USD）<input
            v-model="budget"
            type="number"
            min="0"
            step="0.01"
            placeholder="未设定"
            @input="saved = false"
        /></label>
        <p class="help">
          <RouterLink
            :to="`/projects/${projectId}/budget`"
            >查看预算与费用</RouterLink
          >
        </p>
      </fieldset>
      <section class="settings-links">
        <h2>外部链接</h2>
        <template v-if="canManage">
          <div
            v-for="(link, index) in links"
            :key="index"
            class="settings-link-row"
          >
            <label
              >链接名称<input
                v-model="link.label"
                :aria-label="`链接名称 ${index + 1}`"
                maxlength="80"
                placeholder="例如：GitHub 仓库"
                required
                :disabled="busy"
                @input="saved = false"
            /></label>
            <label
              >链接地址<input
                v-model="link.url"
                :aria-label="`链接地址 ${index + 1}`"
                type="url"
                pattern="https?://.+"
                placeholder="https://"
                required
                :disabled="busy"
                @input="saved = false"
            /></label>
            <button
              type="button"
              class="icon-button"
              :aria-label="`移除链接 ${index + 1}`"
              :disabled="busy"
              @click="
                links.splice(index, 1);
                saved = false;
              "
            >
              <Trash2 :size="17" />
            </button>
          </div>
          <div class="settings-link-add">
            <button
              type="button"
              :disabled="busy || links.length >= 20"
              @click="addLink('GitHub 仓库')"
            >
              <Plus :size="14" />GitHub</button
            ><button
              type="button"
              :disabled="busy || links.length >= 20"
              @click="addLink('Overleaf 论文')"
            >
              <Plus :size="14" />Overleaf</button
            ><button
              type="button"
              :disabled="busy || links.length >= 20"
              @click="addLink()"
            >
              <Plus :size="14" />其他链接
            </button>
          </div>
        </template>
        <template v-else
          ><a
            v-for="(link, index) in links"
            :key="index"
            :href="link.url"
            target="_blank"
            rel="noopener noreferrer"
            class="settings-external-link"
            >{{ link.label }}<ExternalLink :size="14"
          /></a>
          <p v-if="!links.length" class="muted">尚未添加外部链接。</p></template
        >
      </section>
      <div v-if="canManage" class="actions">
        <button class="primary" :disabled="busy || !dirty || !name.trim()">
          {{ busy ? '正在保存…' : '保存设置' }}</button
        ><span v-if="saved && !dirty" class="settings-saved" role="status"
          >已保存</span
        >
      </div>
      <p v-else class="help">项目设置由项目管理员修改。</p>
    </form>
    <PageLoading v-else-if="!error" label="正在读取项目设置…" />
    <div v-if="original" class="settings-identifiers">
      <h2>项目标识</h2>
      <code>{{ projectId }}</code>
      <p class="help">实验脚本使用此 ID 关联任务与运行。</p>
    </div>
  </section>
</template>
<style scoped>
.settings-page {
  max-width: 1000px;
  margin-left: 0;
}
.settings-form {
  max-width: 680px;
  display: grid;
  gap: var(--space-6);
}
.form-fields {
  display: grid;
  gap: var(--form-gap);
}
.settings-identifiers {
  margin-top: var(--section-gap);
  padding-top: var(--space-6);
  border-top: 1px solid var(--border);
}
.settings-identifiers h2 {
  font-size: 14px;
}
.settings-identifiers code {
  overflow-wrap: anywhere;
}
.settings-saved {
  font-size: 13px;
  color: var(--muted);
}

.settings-links {
  border-top: 1px solid var(--border);
  padding-top: var(--space-6);
}
.settings-link-row {
  display: grid;
  grid-template-columns: 160px minmax(0, 1fr) 32px;
  gap: var(--control-gap);
  align-items: end;
  margin: var(--space-4) 0;
}
.settings-link-row .icon-button {
  margin-bottom: 5px;
  color: var(--muted);
}
.settings-link-add {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: var(--space-4);
}
.settings-link-add button {
  font-size: 12px;
  min-height: 32px;
  padding: 6px 10px;
}
.settings-external-link {
  display: flex;
  gap: 8px;
  align-items: center;
  margin: 10px 0;
  overflow-wrap: anywhere;
}
@media (max-width: 600px) {
  .settings-link-row {
    grid-template-columns: minmax(0, 1fr) 32px;
    gap: 8px;
  }
  .settings-link-row label:first-child {
    grid-column: 1/-1;
  }
  .settings-link-row .icon-button {
    grid-column: 2;
    grid-row: 2;
  }
  .settings-link-row label:nth-child(2) {
    grid-column: 1;
    grid-row: 2;
  }
}
</style>
