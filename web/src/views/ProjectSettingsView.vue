<script setup lang="ts">
import PageHeading from '../components/PageHeading.vue';
import { ref, computed, inject, watch, onBeforeUnmount, nextTick } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute } from 'vue-router';
import PageLoading from '../components/PageLoading.vue';
import { api, ApiError, patch, put } from '../lib/api';
import { Plus, Trash2, ExternalLink } from 'lucide-vue-next';
import { canEditProject, projectRoleKey, type AccessibleProject } from '../lib/access';
import type { PricingItem, ProjectLink } from '../lib/types';

interface PricingRateDraft {
  metric: string;
  unit_size: string | number;
  usd_per_unit: string | number;
}

interface PricingDraftRow {
  resource: string;
  rates: PricingRateDraft[];
}

const props = defineProps<{ projectId: string }>();
const emit = defineEmits<{ 'project-updated': [project: AccessibleProject] }>();
const route = useRoute();
const role = inject(projectRoleKey),
  canManage = computed(() => role?.value === 'owner'),
  canManagePricing = computed(() => canEditProject(role?.value));
const links = ref<ProjectLink[]>([]);
const original = ref<AccessibleProject>(),
  name = ref(''),
  description = ref(''),
  budget = ref<string | number>(''),
  busy = ref(false),
  error = ref(''),
  saved = ref(false);
const pricingRows = ref<PricingDraftRow[]>([]),
  pricingBaseline = ref<PricingItem[]>(),
  pricingBusy = ref(false),
  pricingError = ref(''),
  pricingConflict = ref(false),
  pricingSaved = ref(false);

function normalizeField(value: string | number | null | undefined): string {
  return value == null ? '' : String(value).trim();
}

function normalizePricingRows(rows: PricingDraftRow[]) {
  return rows.map((row) => ({
    resource: normalizeField(row.resource),
    rates: row.rates.map((rate) => ({
      metric: normalizeField(rate.metric),
      unit_size: normalizeField(rate.unit_size),
      usd_per_unit: normalizeField(rate.usd_per_unit),
    })),
  }));
}

function toPricingDraft(item: PricingItem): PricingDraftRow {
  return {
    resource: item.resource,
    rates: (item.rates ?? []).map((rate) => ({
      metric: rate.metric,
      unit_size: String(rate.unit_size),
      usd_per_unit: String(rate.usd_per_unit),
    })),
  };
}

function parsePositiveNumber(raw: string | number, label: string): number {
  const trimmed = normalizeField(raw);
  const parsed = Number(trimmed);
  if (!trimmed || !Number.isFinite(parsed) || parsed <= 0) {
    throw new Error(`${label}必须是大于 0 的有限数字。`);
  }
  return parsed;
}

function parseNonNegativeNumber(raw: string | number, label: string): number {
  const trimmed = normalizeField(raw);
  const parsed = Number(trimmed);
  if (!trimmed || !Number.isFinite(parsed) || parsed < 0) {
    throw new Error(`${label}必须是非负有限数字。`);
  }
  return parsed;
}

const dirty = computed(
  () =>
    Boolean(original.value) &&
    (name.value !== original.value?.name ||
      description.value !== original.value?.description ||
      (normalizeField(budget.value) === '' ? null : Number(budget.value)) !==
        (original.value?.budget_usd ?? null) ||
      JSON.stringify(links.value) !==
        JSON.stringify(original.value?.external_links ?? [])),
);
const pricingSnapshot = computed(() => JSON.stringify(pricingBaseline.value?.map(toPricingDraft)));
const pricingDirty = computed(
  () =>
    Boolean(pricingBaseline.value) &&
    JSON.stringify(normalizePricingRows(pricingRows.value)) !== pricingSnapshot.value,
);
const anyDirty = computed(() => dirty.value || pricingDirty.value);

let projectRequest = 0, pricingRequest = 0;

async function scrollToPricingIfRequested() {
  if (route.hash === '#pricing') {
    await nextTick();
    document.getElementById('pricing')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}

function applyProject(project: AccessibleProject) {
  original.value = project;
  name.value = project.name;
  description.value = project.description;
  budget.value = project.budget_usd ?? '';
  links.value = (project.external_links ?? []).map((link) => ({ ...link }));
  saved.value = false;
  error.value = '';
  emit('project-updated', project);
}

function applyPricing(pricing: PricingItem[]) {
  pricingBaseline.value = pricing;
  pricingRows.value = pricing.map(toPricingDraft);
  pricingSaved.value = false;
  pricingConflict.value = false;
  pricingError.value = '';
}

async function loadProject() {
  if (busy.value || dirty.value) return;
  const seq = ++projectRequest;
  error.value = '';
  try {
    const project = await api<AccessibleProject>(`/projects/${encodeURIComponent(props.projectId)}`);
    if (seq === projectRequest && !dirty.value) applyProject(project);
  } catch (e: any) {
    if (seq === projectRequest) error.value = e.message;
  }
}

async function loadPricing(discardDraft = false) {
  if (pricingBusy.value || (pricingDirty.value && !discardDraft)) return;
  if (pricingDirty.value && !confirm('读取最新费率表将丢弃当前费率草稿，是否继续？')) return;
  const seq = ++pricingRequest;
  pricingBusy.value = discardDraft;
  if (!pricingBaseline.value) pricingError.value = '';
  try {
    const pricing = await api<PricingItem[]>(`/projects/${encodeURIComponent(props.projectId)}/pricing`);
    if (seq === pricingRequest && (discardDraft || !pricingDirty.value)) applyPricing(pricing);
  } catch (e: any) {
    if (seq === pricingRequest) pricingError.value = e.message;
  } finally {
    if (seq === pricingRequest) pricingBusy.value = false;
  }
}

watch(() => props.projectId, () => {
  original.value = undefined;
  pricingBaseline.value = undefined;
  void Promise.all([loadProject(), loadPricing()]).then(scrollToPricingIfRequested);
}, { immediate: true });

function refreshVisible() {
  if (document.hidden) return;
  void loadProject();
  void loadPricing();
}

document.addEventListener('visibilitychange', refreshVisible);

watch(() => route.hash, scrollToPricingIfRequested);

async function save() {
  if (!canManage.value || busy.value || !original.value) return;
  projectRequest++;
  busy.value = true;
  error.value = '';
  saved.value = false;
  try {
    const changes: Record<string, unknown> = {};
    const budgetText = normalizeField(budget.value);
    const budgetValue = budgetText === '' ? null : Number(budgetText);
    if (budgetValue !== null && (!Number.isFinite(budgetValue) || budgetValue < 0)) {
      throw new Error('项目总预算必须是非负有限数字。');
    }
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
    const project = await patch<AccessibleProject>(
      `/projects/${encodeURIComponent(props.projectId)}`,
      changes,
    );
    applyProject(project);
    saved.value = true;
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
function addPricingRow() {
  pricingRows.value.push({
    resource: '',
    rates: [{ metric: '', unit_size: '1', usd_per_unit: '' }],
  });
  pricingSaved.value = false;
}
function removePricingRow(index: number) {
  pricingRows.value.splice(index, 1);
  pricingSaved.value = false;
}
function addPricingRate(rowIndex: number) {
  pricingRows.value[rowIndex]?.rates.push({ metric: '', unit_size: '1', usd_per_unit: '' });
  pricingSaved.value = false;
}
function removePricingRate(rowIndex: number, rateIndex: number) {
  pricingRows.value[rowIndex]?.rates.splice(rateIndex, 1);
  pricingSaved.value = false;
}
async function savePricing() {
  if (!canManagePricing.value || pricingBusy.value || !pricingBaseline.value) return;
  pricingRequest++;
  pricingBusy.value = true;
  pricingError.value = '';
  pricingSaved.value = false;
  try {
    const items: PricingItem[] = pricingRows.value.map((row, idx) => {
      const resource = normalizeField(row.resource);
      if (!resource) throw new Error(`第 ${idx + 1} 项缺少资源标识。`);
      if (!row.rates.length) throw new Error(`资源「${resource}」至少需要配置 1 条计价指标。`);
      const seen = new Set<string>();
      const rates = row.rates.map((rate, rIdx) => {
        const metric = normalizeField(rate.metric);
        if (!metric) throw new Error(`资源「${resource}」第 ${rIdx + 1} 行缺少指标名。`);
        if (seen.has(metric)) throw new Error(`资源「${resource}」包含重复计价指标「${metric}」。`);
        seen.add(metric);
        return {
          metric,
          unit_size: parsePositiveNumber(rate.unit_size, `资源「${resource}」指标「${metric}」计价基数`),
          usd_per_unit: parseNonNegativeNumber(rate.usd_per_unit, `资源「${resource}」指标「${metric}」单价`),
        };
      });
      return { resource, rates };
    });
    const updated = await put<PricingItem[]>(
      `/projects/${encodeURIComponent(props.projectId)}/pricing`,
      { items, expected_items: pricingBaseline.value },
    );
    applyPricing(updated);
    pricingSaved.value = true;
  } catch (e: any) {
    pricingConflict.value = e instanceof ApiError && e.status === 409;
    pricingError.value = e.message || '费率表保存失败，请检查输入。';
  } finally {
    pricingBusy.value = false;
  }
}
function canLeave() {
  return (
    !busy.value &&
    !pricingBusy.value &&
    (!anyDirty.value || confirm('项目设置或费率表尚未保存，是否离开？'))
  );
}
onBeforeRouteLeave(canLeave);
onBeforeRouteUpdate((to, from) => to.params.projectId === from.params.projectId || canLeave());
function beforeUnload(e: BeforeUnloadEvent) {
  if (anyDirty.value || busy.value || pricingBusy.value) {
    e.preventDefault();
    e.returnValue = '';
  }
}
window.addEventListener('beforeunload', beforeUnload);
onBeforeUnmount(() => {
  projectRequest++;
  pricingRequest++;
  document.removeEventListener('visibilitychange', refreshVisible);
  window.removeEventListener('beforeunload', beforeUnload);
});
</script>
<template>
  <section class="page settings-page">
    <PageHeading title="项目设置" />
    <p v-if="error" class="error" role="alert">
      {{ error }} <button v-if="!original" @click="loadProject">重试</button>
    </p>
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
    <section id="pricing" class="settings-pricing" aria-labelledby="pricing-heading">
      <div class="pricing-header">
        <div>
          <h2 id="pricing-heading">资源费率表</h2>
          <p class="help">
            用量缺少实报费用时，按资源标识匹配费率，估算金额单独列出。
          </p>
        </div>
      </div>
      <p v-if="!pricingBaseline && pricingError" class="error" role="alert">
        {{ pricingError }} <button @click="loadPricing()">重试</button>
      </p>
      <PageLoading v-else-if="!pricingBaseline" label="正在读取费率表…" />
      <form v-else novalidate @submit.prevent="savePricing">
        <div v-if="pricingRows.length" class="pricing-cards">
          <article v-for="(row, index) in pricingRows" :key="index" class="pricing-card">
            <div class="pricing-card-head">
              <label v-if="canManagePricing" class="pricing-resource-field">
                资源标识
                <input
                  v-model="row.resource"
                  :aria-label="`资源标识 ${index + 1}`"
                  required
                  maxlength="120"
                  placeholder="如 a100-gpu / gpt-6-luna / search-api"
                  :disabled="pricingBusy"
                  @input="pricingSaved = false"
                />
              </label>
              <div v-else class="pricing-resource-field pricing-readonly-field">
                <span class="field-caption">资源标识</span>
                <strong>{{ row.resource }}</strong>
              </div>
              <button
                v-if="canManagePricing"
                type="button"
                class="icon-button pricing-row-remove"
                :aria-label="`移除费率项 ${index + 1}`"
                :disabled="pricingBusy"
                @click="removePricingRow(index)"
              >
                <Trash2 :size="17" />
              </button>
            </div>
            <div class="pricing-rates-grid">
              <div class="pricing-rate-head" aria-hidden="true">
                <span>指标名</span>
                <span>计价基数（每 N 个）</span>
                <span>单价（USD）</span>
                <span v-if="canManagePricing" />
              </div>
              <div v-for="(rate, rIndex) in row.rates" :key="rIndex" class="pricing-rate-row">
                <template v-if="canManagePricing">
                  <div class="pricing-input-cell pricing-metric-cell">
                    <span class="field-caption pricing-mobile-caption" aria-hidden="true">指标名</span>
                    <input
                      v-model="rate.metric"
                      :aria-label="`资源 ${index + 1} 指标名 ${rIndex + 1}`"
                      maxlength="120"
                      placeholder="如 gpu_hour / calls"
                      :disabled="pricingBusy"
                      @input="pricingSaved = false"
                    />
                  </div>
                  <div class="pricing-input-cell">
                    <span class="field-caption pricing-mobile-caption" aria-hidden="true">计价基数</span>
                    <input
                      v-model="rate.unit_size"
                      :aria-label="`资源 ${index + 1} 计价基数 ${rIndex + 1}`"
                      type="text"
                      inputmode="decimal"
                      placeholder="1 或 1000000"
                      :disabled="pricingBusy"
                      @input="pricingSaved = false"
                    />
                  </div>
                  <div class="pricing-input-cell">
                    <span class="field-caption pricing-mobile-caption" aria-hidden="true">单价（USD）</span>
                    <input
                      v-model="rate.usd_per_unit"
                      :aria-label="`资源 ${index + 1} 单价 ${rIndex + 1}`"
                      type="text"
                      inputmode="decimal"
                      placeholder="如 2.4 或 0.10"
                      :disabled="pricingBusy"
                      @input="pricingSaved = false"
                    />
                  </div>
                  <button
                    type="button"
                    class="icon-button pricing-rate-remove"
                    :aria-label="`移除资源 ${index + 1} 指标 ${rIndex + 1}`"
                    :disabled="pricingBusy || row.rates.length <= 1"
                    @click="removePricingRate(index, rIndex)"
                  >
                    <Trash2 :size="16" />
                  </button>
                </template>
                <template v-else>
                  <div class="pricing-readonly-field">
                    <span class="field-caption pricing-mobile-caption">指标名</span>
                    <span><code>{{ rate.metric }}</code></span>
                  </div>
                  <div class="pricing-readonly-field">
                    <span class="field-caption pricing-mobile-caption">计价基数</span>
                    <span>{{ rate.unit_size }}</span>
                  </div>
                  <div class="pricing-readonly-field">
                    <span class="field-caption pricing-mobile-caption">单价（USD）</span>
                    <span>${{ rate.usd_per_unit }}</span>
                  </div>
                </template>
              </div>
              <div v-if="canManagePricing" class="pricing-rate-add">
                <button
                  type="button"
                  class="text-button"
                  :disabled="pricingBusy || row.rates.length >= 30"
                  @click="addPricingRate(index)"
                >
                  <Plus :size="13" />添加计价指标
                </button>
              </div>
            </div>
          </article>
        </div>
        <p v-else-if="!canManagePricing" class="muted pricing-empty">暂无费率。</p>
        <div v-if="canManagePricing" class="settings-link-add pricing-add-row">
          <button
            type="button"
            :disabled="pricingBusy || pricingRows.length >= 200"
            @click="addPricingRow"
          >
            <Plus :size="14" />添加费率项
          </button>
        </div>
        <p v-if="pricingError" class="error" role="alert">
          {{ pricingError }}
          <button v-if="pricingConflict" type="button" :disabled="pricingBusy" @click="loadPricing(true)">读取最新费率表</button>
        </p>
        <div v-if="canManagePricing" class="actions pricing-actions">
          <button class="primary" type="submit" :disabled="pricingBusy || !pricingDirty">
            {{ pricingBusy ? '正在保存…' : '保存费率表' }}
          </button>
          <span v-if="pricingSaved && !pricingDirty" class="settings-saved" role="status">费率表已保存</span>
        </div>
        <p v-else class="help">项目管理员或研究协作者可维护资源费率表。</p>
      </form>
    </section>
    <div v-if="original" class="settings-identifiers">
      <h2>项目标识</h2>
      <code>{{ projectId }}</code>
    </div>
  </section>
</template>
<style scoped>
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
  max-width: 680px;
  margin-top: var(--section-gap);
  padding-top: var(--space-6);
  border-top: 1px solid var(--border);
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
.settings-pricing {
  margin-top: var(--section-gap);
  padding-top: var(--space-6);
  border-top: 1px solid var(--border);
  max-width: 680px;
}
.pricing-header {
  margin-bottom: var(--space-4);
}
.pricing-header h2 {
  margin: 0 0 4px;
}
.pricing-header p {
  margin: 0;
}
.pricing-cards {
  display: grid;
  border-top: 1px solid var(--border);
}
.pricing-card {
  padding: var(--space-5) 0;
  border-bottom: 1px solid var(--border);
  display: grid;
  gap: var(--space-3);
}
.pricing-card-head {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 32px;
  gap: var(--control-gap);
  align-items: end;
}
.pricing-resource-field {
  min-width: 0;
}
.pricing-row-remove {
  margin-bottom: 4px;
  color: var(--muted);
}
.pricing-rates-grid {
  display: grid;
  gap: var(--space-2);
}
.pricing-rate-head,
.pricing-rate-row {
  display: grid;
  grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr) minmax(0, 0.9fr) 32px;
  gap: var(--control-gap);
  align-items: center;
}
.pricing-rate-head {
  font-size: 12px;
  font-weight: 500;
  color: var(--muted);
}
.pricing-rate-row .icon-button {
  color: var(--muted);
}
.pricing-rate-add {
  margin-top: 2px;
}
.pricing-rate-add button {
  font-size: 12px;
  gap: 4px;
}
.pricing-input-cell {
  display: grid;
  gap: 4px;
  min-width: 0;
}
.pricing-readonly-field {
  display: grid;
  gap: 2px;
  font-size: 13px;
}
.field-caption {
  font-size: 12px;
  color: var(--muted);
}
.pricing-mobile-caption {
  display: none;
}
.pricing-add-row {
  margin: var(--space-4) 0;
}
@media (max-width: 640px) {
  .pricing-rate-head {
    display: none;
  }
  .pricing-rate-row {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 32px;
    align-items: end;
    padding: var(--space-3) 0 var(--space-2);
    border-top: 1px solid #eceef1;
  }
  .pricing-metric-cell {
    grid-column: 1 / -1;
  }
  .pricing-rate-remove {
    margin-bottom: 4px;
  }
  .pricing-mobile-caption {
    display: block;
  }
}
.pricing-empty {
  margin: 0 0 var(--space-4);
}
.pricing-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: var(--space-5);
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
