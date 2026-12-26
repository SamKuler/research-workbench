<script setup lang="ts">
import { computed, ref } from 'vue';
import { Plus, Trash2 } from 'lucide-vue-next';
import AppSelect from './ui/AppSelect.vue';
import type { TableCell as Cell, TableColumn as Column } from '../lib/resultTypes';
const props = defineProps<{ modelValue: { columns: Column[]; rows: Record<string, Cell>[] } }>();
const emit = defineEmits<{ 'update:modelValue': [value: typeof props.modelValue]; pending: [value: boolean] }>();
const page = ref(0), pageSize = 20;
const pages = computed(() => Math.max(1, Math.ceil(props.modelValue.rows.length / pageSize)));
const activePage = computed(() => Math.min(page.value, pages.value - 1));
const visibleRows = computed(() => props.modelValue.rows.slice(activePage.value * pageSize, (activePage.value + 1) * pageSize));
const types = [{ value: 'number', label: '数值' }, { value: 'string', label: '文本' }, { value: 'boolean', label: '布尔值' }] as const;
const columnError = ref('');
function addColumn() {
  let name = `column_${props.modelValue.columns.length + 1}`;
  while (props.modelValue.columns.some(column => column.key === name)) name += '_';
  emit('update:modelValue', { columns: [...props.modelValue.columns, { key: name, type: 'number' }], rows: props.modelValue.rows.map(row => ({ ...row, [name]: null })) });
}
function column(index: number, field: 'key' | 'label' | 'type', value: string, input?: HTMLInputElement) {
  const old = props.modelValue.columns[index]!;
  if (field === 'key' && (!value.trim() || props.modelValue.columns.some((item, i) => i !== index && item.key === value.trim()))) {
    columnError.value = '列标识需填写，且每列各不相同。';
    if (input) input.value = old.key;
    return;
  }
  columnError.value = '';
  const columns = props.modelValue.columns.map((item, i) => i === index ? { ...item, [field]: field === 'key' ? value.trim() : value } as Column : item);
  const rows = field === 'key' ? props.modelValue.rows.map(row => Object.fromEntries(Object.entries(row).map(([key, cell]) => [key === old.key ? value.trim() : key, cell]))) : props.modelValue.rows;
  emit('update:modelValue', { columns, rows });
}
function removeColumn(index: number) {
  const key = props.modelValue.columns[index]!.key;
  emit('update:modelValue', { columns: props.modelValue.columns.filter((_, i) => i !== index), rows: props.modelValue.rows.map(row => Object.fromEntries(Object.entries(row).filter(([name]) => name !== key))) });
}
function cell(index: number, key: string, value: Cell) {
  emit('update:modelValue', { ...props.modelValue, rows: props.modelValue.rows.map((row, i) => i === activePage.value * pageSize + index ? { ...row, [key]: value } : row) });
}
function addRow() {
  const rows = [...props.modelValue.rows, Object.fromEntries(props.modelValue.columns.map(column => [column.key, null]))];
  emit('update:modelValue', { ...props.modelValue, rows });
  page.value = Math.floor((rows.length - 1) / pageSize);
}
function removeRow(index: number) {
  emit('update:modelValue', { ...props.modelValue, rows: props.modelValue.rows.filter((_, i) => i !== activePage.value * pageSize + index) });
}
</script>
<template>
  <div class="table-editor">
    <p class="help">最多 10,000 行、100 列、250,000 个单元格。空数值与“缺失”记为 null；文本空字符串会保留。</p>
    <p v-if="columnError" class="error" role="alert">{{ columnError }}</p>
    <div class="table-scroll" tabindex="0" aria-label="数据表编辑区，可横向滚动">
      <table>
        <thead><tr><th scope="col">行</th><th v-for="(item, index) in modelValue.columns" :key="index" scope="col">
          <div class="column-heading">
            <label>列标识<input :value="item.key" required :aria-label="`第 ${index + 1} 列标识`"
              @input="emit('pending', ($event.target as HTMLInputElement).value !== item.key)" @blur="emit('pending', false)"
              @change="column(index, 'key', ($event.target as HTMLInputElement).value, $event.target as HTMLInputElement)" /></label>
            <button type="button" :aria-label="`删除列 ${item.key}`" @click="removeColumn(index)"><Trash2 :size="14" /></button>
          </div>
          <label>显示名称<input :value="item.label" :aria-label="`${item.key} 显示名称`" @input="column(index, 'label', ($event.target as HTMLInputElement).value)" /></label>
          <AppSelect :model-value="item.type" :options="types" :aria-label="`${item.key} 数据类型`" @update:model-value="column(index, 'type', $event)" />
        </th><th scope="col">操作</th></tr></thead>
        <tbody><tr v-for="(row, index) in visibleRows" :key="activePage * pageSize + index"><th scope="row">{{ activePage * pageSize + index + 1 }}</th><td v-for="item in modelValue.columns" :key="item.key">
          <AppSelect v-if="item.type === 'boolean'" :model-value="row[item.key] == null ? '' : String(row[item.key])" :options="[{ value: '', label: '缺失' }, { value: 'true', label: 'true' }, { value: 'false', label: 'false' }]" :aria-label="`第 ${activePage * pageSize + index + 1} 行 ${item.label || item.key}`" @update:model-value="cell(index, item.key, $event === '' ? null : $event === 'true')" />
          <template v-else><input :value="row[item.key] ?? ''" :type="item.type === 'number' ? 'number' : 'text'" step="any" :placeholder="row[item.key] == null ? '缺失' : ''" :aria-label="`第 ${activePage * pageSize + index + 1} 行 ${item.label || item.key}`" @input="cell(index, item.key, ($event.target as HTMLInputElement).value)" /><button v-if="row[item.key] != null" type="button" class="cell-clear" :aria-label="`将第 ${activePage * pageSize + index + 1} 行 ${item.key} 设为缺失`" @click="cell(index, item.key, null)">设为缺失</button></template>
        </td><td><button type="button" :aria-label="`删除第 ${activePage * pageSize + index + 1} 行`" @click="removeRow(index)"><Trash2 :size="14" /></button></td></tr></tbody>
      </table>
    </div>
    <div class="table-tools"><button type="button" :disabled="modelValue.columns.length >= 100 || modelValue.rows.length * (modelValue.columns.length + 1) > 250000" @click="addColumn"><Plus :size="15" />添加列</button><button type="button" :disabled="!modelValue.columns.length || modelValue.rows.length >= 10000 || (modelValue.rows.length + 1) * modelValue.columns.length > 250000" @click="addRow"><Plus :size="15" />添加行</button><span>{{ modelValue.rows.length }} 行 · {{ modelValue.columns.length }} 列</span></div>
    <nav v-if="pages > 1" class="table-tools" aria-label="编辑数据表分页"><button type="button" :disabled="activePage === 0" @click="page = activePage - 1">上一页</button><span>{{ activePage + 1 }} / {{ pages }}</span><button type="button" :disabled="activePage + 1 >= pages" @click="page = activePage + 1">下一页</button></nav>
  </div>
</template>
<style scoped>
.table-editor { display: grid; gap: var(--space-3); min-width: 0; }
.table-scroll { overflow: auto; max-height: 520px; border: 1px solid var(--border); }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { padding: var(--space-2); border-bottom: 1px solid var(--border); vertical-align: top; text-align: left; }
thead th { min-width: 190px; background: var(--canvas); }
thead th:first-child, thead th:last-child { min-width: 44px; }
input { width: 100%; min-width: 100px; }
label { font-size: 12px; gap: var(--space-1); margin-bottom: var(--space-2); }
.column-heading { display: flex; gap: var(--space-2); align-items: end; }.column-heading label { flex: 1; min-width: 0; }
.column-heading button { margin-bottom: var(--space-2); }.cell-clear { font-size: 11px; padding: 2px 0; border: 0; background: transparent; color: var(--muted); }
.table-tools { display: flex; flex-wrap: wrap; align-items: center; gap: var(--control-gap); }.table-tools span { color: var(--muted); font-size: 12px; }.help { margin: 0; }
</style>
