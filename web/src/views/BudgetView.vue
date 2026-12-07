<script setup lang="ts">
import { computed, inject, onUnmounted, ref, watch } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router';
import {
  DialogRoot, DialogPortal, DialogOverlay, DialogContent,
  DialogTitle, DialogDescription, DialogClose,
} from 'reka-ui';
import { Plus, X } from 'lucide-vue-next';
import AppSelect from '../components/ui/AppSelect.vue';
import PageLoading from '../components/PageLoading.vue';
import BudgetBreakdownSection from '../components/BudgetBreakdownSection.vue';
import { api, ApiError, money, post, put } from '../lib/api';
import { canEditProject, projectRoleKey } from '../lib/access';
import type { BudgetSummary } from '../lib/types';

type Category = 'compute' | 'api' | 'storage' | 'other';
type Currency = 'USD' | 'CNY';
type NativeCosts = Record<Currency, number>;
interface Expense {
  id: string;
  project_id: string;
  title: string;
  category: Category;
  amount: number;
  currency: Currency;
  usd_rate: number | null;
  amount_usd: number | null;
  date: string;
  note: string;
  created_at: string;
  updated_at: string;
  version: number;
}
interface TaskBudget {
  task_id: string;
  title: string;
  budget_usd: number | null;
  spent_usd: number;
  run_count: number;
  unreported_runs: number;
  native_costs: NativeCosts;
  unconverted_items: number;
}
interface Budget extends BudgetSummary {
  project_id: string;
  tasks: TaskBudget[];
  expenses: Expense[];
}
const props = defineProps<{ projectId: string }>();
const role = inject(projectRoleKey);
const canEdit = computed(() => canEditProject(role?.value));
const categories: { value: Category; label: string }[] = [
  { value: 'compute', label: '算力' },
  { value: 'api', label: 'API' },
  { value: 'storage', label: '存储' },
  { value: 'other', label: '其他' },
];
const budget = ref<Budget>();
const loading = ref(false);
const error = ref('');
const notice = ref('');
const formOpen = ref(false);
const editing = ref<Expense | null>(null);
const busy = ref(false);
const formError = ref('');
const conflict = ref(false);
function empty() {
  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  return { title: '', category: 'compute' as Category, amount: '', currency: 'USD' as Currency, usd_rate: '', date: today, note: '' };
}
function nativeMoney(value: number, currency: Currency) {
  return new Intl.NumberFormat('zh-CN', { style: 'currency', currency, currencyDisplay: 'code', maximumFractionDigits: value > 0 && value < 1 ? 4 : 2 }).format(value);
}
function setCurrency(currency: Currency) {
  if (currency === form.value.currency) return;
  form.value.currency = currency;
  form.value.usd_rate = '';
}
const form = ref(empty());
const baseline = ref(JSON.stringify(form.value));
const dirty = computed(() => formOpen.value && JSON.stringify(form.value) !== baseline.value);
const overTasks = computed(() => budget.value?.tasks.filter(task => task.budget_usd !== null && task.spent_usd > task.budget_usd) ?? []);
let session = 0;
let request = 0;
let disposed = false;

async function load() {
  const seq = ++request;
  const currentSession = session;
  loading.value = true;
  try {
    const next = await api<Budget>(`/budget?project_id=${encodeURIComponent(props.projectId)}`);
    if (disposed || currentSession !== session || seq !== request) return;
    budget.value = next;
    error.value = '';
  } catch (cause) {
    if (!disposed && currentSession === session && seq === request)
      error.value = cause instanceof Error ? cause.message : '预算读取失败，请重试。';
  } finally {
    if (!disposed && currentSession === session && seq === request) loading.value = false;
  }
}
watch(() => props.projectId, () => {
  session++;
  budget.value = undefined;
  error.value = '';
  notice.value = '';
  formOpen.value = false;
  editing.value = null;
  busy.value = false;
  void load();
}, { immediate: true });
const timer = setInterval(() => {
  if (!document.hidden && !formOpen.value && !loading.value) void load();
}, 10000);

function open(expense?: Expense) {
  if (!canEdit.value) return;
  editing.value = expense ? { ...expense } : null;
  form.value = expense
    ? { title: expense.title, category: expense.category, amount: String(expense.amount), currency: expense.currency, usd_rate: expense.usd_rate === null ? '' : String(expense.usd_rate), date: expense.date, note: expense.note }
    : empty();
  baseline.value = JSON.stringify(form.value);
  formError.value = '';
  conflict.value = false;
  formOpen.value = true;
}
function canLeave() {
  return !busy.value && (!dirty.value || window.confirm('支出修改尚未保存，是否离开并丢弃修改？'));
}
function setOpen(value: boolean) {
  if (!value && canLeave()) formOpen.value = false;
}
onBeforeRouteLeave(canLeave);
onBeforeRouteUpdate((to, from) => to.params.projectId === from.params.projectId || canLeave());
function beforeUnload(event: BeforeUnloadEvent) {
  if (dirty.value || busy.value) {
    event.preventDefault();
    event.returnValue = '';
  }
}
window.addEventListener('beforeunload', beforeUnload);
onUnmounted(() => {
  disposed = true;
  session++;
  request++;
  clearInterval(timer);
  window.removeEventListener('beforeunload', beforeUnload);
});

async function save() {
  if (!canEdit.value || busy.value || conflict.value || (editing.value && !dirty.value)) return;
  const currentSession = session;
  const projectId = props.projectId;
  const original = editing.value;
  busy.value = true;
  formError.value = '';
  notice.value = '';
  try {
    const body = { ...form.value, title: form.value.title.trim(), amount: Number(form.value.amount), usd_rate: form.value.currency === 'USD' ? 1 : form.value.usd_rate !== '' ? Number(form.value.usd_rate) : null };
    if (original) await put(`/expenses/${original.id}`, { ...body, version: original.version });
    else await post('/expenses', { ...body, project_id: projectId });
    if (disposed || currentSession !== session) return;
    formOpen.value = false;
    notice.value = original ? '支出已更新。' : '支出已添加。';
    await load();
  } catch (cause) {
    if (disposed || currentSession !== session) return;
    conflict.value = cause instanceof ApiError && cause.status === 409;
    formError.value = conflict.value
      ? '此支出已被其他成员修改。当前草稿已保留，请读取最新记录后重新编辑。'
      : cause instanceof Error ? cause.message : '保存失败，请重试。';
  } finally {
    if (!disposed && currentSession === session) busy.value = false;
  }
}
async function reloadExpense() {
  if (!editing.value || busy.value || (dirty.value && !window.confirm('读取最新记录将替换当前草稿，是否继续？'))) return;
  const id = editing.value.id;
  const currentSession = session;
  busy.value = true;
  await load();
  if (disposed || currentSession !== session) return;
  busy.value = false;
  if (error.value) {
    formError.value = error.value;
    return;
  }
  const latest = budget.value?.expenses.find(expense => expense.id === id);
  if (latest) open(latest);
  else formError.value = '此支出已移入回收站。可关闭表单返回支出列表。';
}
async function remove() {
  if (!canEdit.value || busy.value || !editing.value) return;
  const original = editing.value;
  if (!window.confirm(`将支出「${original.title}」移入回收站？恢复后会重新计入预算。${dirty.value ? '当前草稿也将丢弃。' : ''}`)) return;
  const currentSession = session;
  busy.value = true;
  formError.value = '';
  notice.value = '';
  try {
    await api(`/expenses/${original.id}?version=${original.version}`, { method: 'DELETE' });
    if (disposed || currentSession !== session) return;
    formOpen.value = false;
    notice.value = '支出已移入回收站。';
    await load();
  } catch (cause) {
    if (!disposed && currentSession === session) {
      conflict.value = cause instanceof ApiError && cause.status === 409;
      formError.value = conflict.value
        ? '此支出已被其他成员修改。请读取最新记录，核对后再移入回收站。'
        : cause instanceof Error ? cause.message : '移入回收站失败，请重试。';
    }
  } finally {
    if (!disposed && currentSession === session) busy.value = false;
  }
}
</script>

<template>
  <main class="page budget-page">
    <header class="page-heading">
      <div><h1>预算与费用</h1></div>
      <div class="budget-header-actions">
        <RouterLink v-if="canEdit" :to="`/projects/${projectId}/settings#pricing`" class="button">资源费率表</RouterLink>
        <RouterLink v-if="role === 'owner'" :to="`/projects/${projectId}/settings`" class="button">设置总预算</RouterLink>
      </div>
    </header>
    <div v-if="error" class="budget-error" role="alert">
      <p class="error">{{ error }}{{ budget ? ' 当前显示上次读取的数据。' : '' }}</p>
      <button :disabled="loading" @click="load">重新读取</button>
    </div>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <PageLoading v-if="!budget && loading" label="正在读取预算与支出…" />
    <template v-if="budget">
      <dl class="budget-summary">
        <div><dt>总预算（USD）</dt><dd>{{ money(budget.budget_usd) }}</dd><p v-if="budget.budget_usd === null">项目管理员可在设置中填写</p></div>
        <div><dt>已分配任务预算</dt><dd>{{ money(budget.allocated_usd) }}</dd><p>{{ budget.task_budgets_set }} / {{ budget.task_count }} 个任务已设预算</p></div>
        <div>
          <dt>已折算支出（USD）</dt>
          <dd>{{ money(budget.spent_usd) }}</dd>
          <p v-if="budget.estimated_cost_usd">
            实报 {{ money(budget.reported_cost_usd ?? 0) }} · 估算 {{ money(budget.estimated_cost_usd) }}
          </p>
          <p v-else>运行 {{ money(budget.run_cost_usd) }} · 手工 {{ money(budget.expense_cost_usd) }}</p>
        </div>
        <div><dt>剩余额度<span v-if="budget.unreported_runs || budget.unpriced_usage_items">（暂计）</span></dt><dd :class="{ exceeded: budget.remaining_usd !== null && budget.remaining_usd < 0 }">{{ budget.budget_usd !== null && budget.unconverted_items ? '待折算' : money(budget.remaining_usd) }}</dd><p v-if="budget.unallocated_usd !== null">任务待分配 {{ money(budget.unallocated_usd) }}</p></div>
      </dl>
      <p class="native-totals">原币支出 <span>{{ nativeMoney(budget.native_costs.USD, 'USD') }}</span><span>{{ nativeMoney(budget.native_costs.CNY, 'CNY') }}</span></p>
      <div class="budget-alerts" aria-live="polite">
        <p v-if="budget.budget_usd !== null && budget.spent_usd > budget.budget_usd" class="exceeded">已折算支出超过总预算 {{ money(budget.spent_usd - budget.budget_usd) }}。</p>
        <p v-if="budget.unallocated_usd !== null && budget.unallocated_usd < 0" class="exceeded">任务预算分配超过总预算 {{ money(-budget.unallocated_usd) }}。</p>
        <p v-if="overTasks.length" class="exceeded">{{ overTasks.length }} 个任务的已折算费用超过任务预算，详见下表。</p>
        <p v-if="budget.estimated_cost_usd" class="help">包含 {{ money(budget.estimated_cost_usd) }} 按项目资源费率表动态估算的费用（不覆盖原始 null 上报记录）。</p>
        <p v-if="budget.unpriced_usage_items" class="help">
          {{ budget.unpriced_usage_items }} 项分项用量无匹配费率待补充，暂未计入金额。<RouterLink v-if="canEdit" :to="`/projects/${projectId}/settings#pricing`">前往配置费率表</RouterLink>
        </p>
        <p v-if="budget.unconverted_items" class="help">{{ budget.unconverted_items }} 项费用待补充汇率，USD 汇总仅包含已折算部分，剩余额度待折算后计算。</p>
        <p v-if="budget.unreported_runs" class="help">{{ budget.unreported_runs }} 次运行尚未上报费用，实际总支出待补全。</p>
      </div>
      <section v-if="budget.component_breakdown?.length || budget.resource_breakdown?.length" class="budget-section" aria-label="分维度预算消耗">
        <BudgetBreakdownSection
          :project-id="projectId"
          :components="budget.component_breakdown"
          :resources="budget.resource_breakdown"
          :can-edit-pricing="canEdit"
        />
      </section>
      <section class="budget-section" aria-labelledby="task-budgets-heading">
        <header class="section-heading"><div><h2 id="task-budgets-heading">任务预算</h2><p class="help">支出包含关联任务的全部运行及重跑。</p></div></header>
        <div v-if="budget.tasks.length" class="table-scroll" tabindex="0" role="region" aria-label="任务预算明细">
          <table class="budget-table"><thead><tr><th scope="col">任务</th><th scope="col" class="amount">预算（USD）</th><th scope="col" class="amount">原币支出</th><th scope="col" class="amount">已折算（USD）</th><th scope="col" class="amount">差额（USD）</th><th scope="col">费用上报</th></tr></thead>
            <tbody><tr v-for="task in budget.tasks" :key="task.task_id">
              <td><RouterLink :to="`/projects/${projectId}/tasks/${task.task_id}`">{{ task.title }}</RouterLink><span class="cell-detail">{{ task.run_count }} 次运行</span></td>
              <td class="amount">{{ money(task.budget_usd) }}</td><td class="amount">{{ nativeMoney(task.native_costs.USD, 'USD') }}<span class="cell-detail">{{ nativeMoney(task.native_costs.CNY, 'CNY') }}</span></td><td class="amount">{{ money(task.spent_usd) }}</td>
              <td class="amount" :class="{ exceeded: !task.unconverted_items && task.budget_usd !== null && task.spent_usd > task.budget_usd }">{{ task.budget_usd === null ? '—' : task.unconverted_items ? '待折算' : money(task.budget_usd - task.spent_usd) }}</td>
              <td><span v-if="task.unreported_runs">{{ task.unreported_runs }} 次待补费用</span><span v-else class="muted">{{ task.run_count ? '已上报' : '尚无运行' }}</span><span v-if="task.unconverted_items" class="cell-detail">{{ task.unconverted_items }} 项待折算</span></td>
            </tr></tbody>
          </table>
        </div>
        <p v-else class="empty-copy">尚无任务。<RouterLink :to="`/projects/${projectId}/tasks`">前往任务页面</RouterLink>安排实验和预算。</p>
      </section>
      <section class="budget-section" aria-labelledby="expenses-heading">
        <header class="section-heading"><div><h2 id="expenses-heading">手工支出</h2><p class="help">登记运行上报之外的费用，避免重复计费。</p></div><button v-if="canEdit" class="primary" @click="open()"><Plus :size="16" />添加支出</button></header>
        <div v-if="budget.expenses.length" class="table-scroll" tabindex="0" role="region" aria-label="手工支出明细">
          <table class="budget-table expense-table"><thead><tr><th scope="col">支出项目</th><th scope="col">类别</th><th scope="col">日期</th><th scope="col" class="amount">原币金额</th><th scope="col" class="amount">折算（USD）</th><th v-if="canEdit" scope="col" class="row-action">操作</th></tr></thead>
            <tbody><tr v-for="expense in budget.expenses" :key="expense.id">
              <td>{{ expense.title }}<span v-if="expense.note" class="cell-detail expense-note">{{ expense.note }}</span></td><td>{{ categories.find(category => category.value === expense.category)?.label }}</td><td class="expense-date">{{ expense.date }}</td><td class="amount">{{ nativeMoney(expense.amount, expense.currency) }}</td><td class="amount">{{ expense.amount_usd === null ? '待折算' : money(expense.amount_usd) }}<span v-if="expense.currency === 'CNY' && expense.usd_rate !== null" class="cell-detail">1 CNY = {{ expense.usd_rate }} USD</span></td><td v-if="canEdit" class="row-action"><button :aria-label="`编辑支出：${expense.title}`" @click="open(expense)">编辑</button></td>
            </tr></tbody>
          </table>
        </div>
        <p v-else class="empty-copy">暂无手工支出。</p>
      </section>
    </template>

    <DialogRoot :open="formOpen" @update:open="setOpen">
      <DialogPortal><DialogOverlay class="expense-backdrop" /><DialogContent class="expense-dialog">
        <header class="dialog-heading"><DialogTitle as="h2">{{ editing ? '编辑支出' : '添加支出' }}</DialogTitle><DialogClose class="icon-button" aria-label="关闭支出表单" :disabled="busy"><X :size="19" /></DialogClose></header>
        <DialogDescription class="help">登记运行上报费用之外的项目支出，保留原币金额与折算汇率。</DialogDescription>
        <form @submit.prevent="save">
          <fieldset class="form-fields expense-fields" :disabled="busy || !canEdit">
            <label>支出名称<input v-model="form.title" required maxlength="300" placeholder="例如：十二月存储费用" /></label>
            <div class="form-grid"><label>类别<AppSelect v-model="form.category" aria-label="支出类别" :options="categories" :disabled="busy || !canEdit" /></label><label>币种<AppSelect :model-value="form.currency" aria-label="支出币种" :options="[{value: 'USD', label: 'USD · 美元'}, {value: 'CNY', label: 'CNY · 人民币'}]" :disabled="busy || !canEdit" @update:model-value="setCurrency" /></label></div>
            <div class="form-grid"><label>金额（{{ form.currency }}）<input v-model="form.amount" type="number" min="0" step="any" required inputmode="decimal" /></label><label v-if="form.currency === 'CNY'">汇率（1 CNY = USD）<input v-model="form.usd_rate" type="number" min="0" step="any" inputmode="decimal" placeholder="可稍后补充" /></label></div>
            <p v-if="form.currency === 'CNY' && !form.usd_rate" class="help">{{ form.amount !== '' && Number(form.amount) === 0 ? '零金额费用折算为 0 USD。' : '填写汇率后可计入 USD 汇总；留空时按 CNY 记录，标记为待折算。' }}</p>
            <label>支出日期<input v-model="form.date" type="date" required /></label>
            <label>备注<textarea v-model="form.note" rows="3" maxlength="100000" placeholder="账单来源、用途或费用范围（可选）" /></label>
          </fieldset>
          <div v-if="formError" role="alert"><p class="error">{{ formError }}</p><button v-if="conflict" type="button" :disabled="busy" @click="reloadExpense">读取最新记录</button></div>
          <p v-if="!canEdit" class="help">当前账号可查看支出，修改权限由项目管理员管理。</p>
          <footer class="expense-footer"><button v-if="editing && canEdit" type="button" class="delete-expense" :disabled="busy || conflict" @click="remove">移入回收站</button><span v-if="dirty" class="help draft-status">有未保存的修改</span><button type="button" :disabled="busy" @click="setOpen(false)">取消</button><button v-if="canEdit" class="primary" :disabled="busy || conflict || !form.title.trim() || Boolean(editing && !dirty)">{{ busy ? '正在处理…' : '保存支出' }}</button></footer>
        </form>
      </DialogContent></DialogPortal>
    </DialogRoot>
  </main>
</template>

<style scoped>
.budget-header-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.budget-error { display: flex; align-items: center; gap: var(--space-4); flex-wrap: wrap; }
.budget-summary { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--space-6); margin: 0; padding: var(--space-6) 0; border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); }
.budget-summary dt { color: var(--muted); font-size: 13px; }
.budget-summary dd { margin: 6px 0; font-size: 23px; font-weight: 500; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.budget-summary p { margin: 0; color: var(--muted); font-size: 12px; }
.native-totals { display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-5); margin: 16px 0; color: var(--muted); font-size: 13px; font-variant-numeric: tabular-nums; }
.native-totals span { color: var(--ink); }
.budget-alerts p { margin: 10px 0 0; }
.exceeded { color: var(--danger); }
.budget-section { margin-top: var(--section-gap); }
.section-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-4); margin-bottom: 16px; }
.section-heading h2 { margin: 0 0 5px; font-size: 16px; }
.section-heading p { margin: 0; }
.budget-table { width: 100%; min-width: 650px; }
.budget-table th, .budget-table td { text-align: left; vertical-align: top; }
.budget-table td:first-child { min-width: 220px; overflow-wrap: anywhere; }
.budget-table .amount { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.cell-detail { display: block; margin-top: 4px; color: var(--muted); font-size: 12px; }
.expense-note { max-width: 52ch; white-space: pre-wrap; }
.expense-date { white-space: nowrap; font-variant-numeric: tabular-nums; }
.budget-table .row-action { width: 64px; padding-top: 7px; text-align: right; }
.empty-copy { margin: 0; padding: 24px 0; border-top: 1px solid var(--border); color: var(--muted); }
.expense-backdrop { position: fixed; inset: 0; z-index: 100; background: rgb(20 25 30 / 30%); }
.expense-dialog { position: fixed; z-index: 101; top: 50%; left: 50%; transform: translate(-50%, -50%); width: min(560px, calc(100vw - 32px)); max-height: calc(100dvh - 32px); overflow-y: auto; overscroll-behavior: contain; padding: var(--panel-padding); border-radius: 10px; background: var(--surface, #fff); }
.dialog-heading { display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); }
.dialog-heading h2 { margin: 0; font-size: 19px; }
.expense-fields { display: grid; gap: var(--form-gap); margin-top: var(--space-6); }
.expense-footer { display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: var(--space-6); }
.delete-expense { margin-right: auto; color: var(--danger); border-color: transparent; background: transparent; }
.delete-expense:hover:not(:disabled) { background: #fdf1f2; border-color: transparent; }
.draft-status { flex-basis: 100%; text-align: right; order: -1; margin: 0; }
@media (max-width: 760px) {
  .budget-summary { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px 16px; }
  .budget-summary dd { font-size: 21px; }
  .section-heading { flex-wrap: wrap; }
  .budget-table { min-width: 560px; }
  .budget-table td:first-child { min-width: 150px; }
}
</style>
