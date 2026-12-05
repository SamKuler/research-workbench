<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { ArrowLeftRight } from 'lucide-vue-next';
import AppSelect from './ui/AppSelect.vue';
import { api, ApiError } from '../lib/api';
import { compareVersions, type VersionDetail, type VersionDiff, type VersionSummary } from '../lib/documentDiff';

const props = defineProps<{ documentId: string; versions: VersionSummary[]; initialVersion?: number }>();
const beforeVersion = ref<number>();
const afterVersion = ref<number>();
const before = shallowRef<VersionDetail>();
const after = shallowRef<VersionDetail>();
const difference = shallowRef<VersionDiff>();
const loading = ref(false);
const error = ref('');
const changesOnly = ref(true);
const visibleCount = ref(150);
let request = 0;
let controller: AbortController | undefined;
const rows = computed(() => difference.value?.rows.filter(row => !changesOnly.value || row.kind !== 'unchanged') ?? []);
const visibleRows = computed(() => rows.value.slice(0, visibleCount.value));
const noChanges = computed(() => difference.value && !difference.value.added && !difference.value.removed);
const timestamp = (value: string) => new Date(value).toLocaleString('zh-CN', { hour12: false });
const versionOptions = computed(() => props.versions.map(version => ({
  value: String(version.version), label: `v${version.version} · ${version.title}`,
})));

watch(() => [props.documentId, props.versions], () => {
  afterVersion.value = props.initialVersion ?? props.versions[0]?.version;
  const ordered = [...props.versions].sort((a, b) => b.version - a.version);
  beforeVersion.value = ordered.find(version => version.version < (afterVersion.value ?? 0))?.version
    ?? ordered.find(version => version.version !== afterVersion.value)?.version;
}, { immediate: true });

async function load() {
  const current = ++request;
  controller?.abort();
  controller = new AbortController();
  difference.value = undefined;
  before.value = undefined;
  after.value = undefined;
  error.value = '';
  visibleCount.value = 150;
  loading.value = false;
  if (beforeVersion.value == null || afterVersion.value == null || beforeVersion.value === afterVersion.value) return;
  loading.value = true;
  try {
    const [base, target] = await Promise.all([beforeVersion.value, afterVersion.value].map(version =>
      api<VersionDetail>(`/documents/${props.documentId}/versions/${version}`, { signal: controller!.signal })));
    if (current !== request) return;
    before.value = base;
    after.value = target;
    const result = await compareVersions(base, target);
    if (current === request) difference.value = result;
  } catch (reason) {
    if (current !== request) return;
    error.value = reason instanceof ApiError && reason.status === 404
      ? '版本记录暂不可用，文件可能已移入回收站或删除。请关闭历史面板并刷新文件列表。'
      : reason instanceof Error ? reason.message : '比较版本失败，请重试。';
  } finally {
    if (current === request) loading.value = false;
  }
}
watch([beforeVersion, afterVersion, () => props.documentId], load, { immediate: true });
watch(changesOnly, () => { visibleCount.value = 150; });
onBeforeUnmount(() => { request++; controller?.abort(); });
</script>

<template>
  <section class="version-diff" aria-label="版本比较" :aria-busy="loading">
    <div class="diff-controls">
      <label>基准版本
        <AppSelect :model-value="beforeVersion == null ? undefined : String(beforeVersion)"
          :options="versionOptions" :disabled="versions.length < 2" aria-label="基准版本"
          @update:model-value="beforeVersion = Number($event)" />
      </label>
      <button type="button" aria-label="交换基准版本与比较版本" :disabled="beforeVersion == null || afterVersion == null"
        @click="[beforeVersion, afterVersion] = [afterVersion, beforeVersion]"><ArrowLeftRight :size="16" /></button>
      <label>比较版本
        <AppSelect :model-value="afterVersion == null ? undefined : String(afterVersion)"
          :options="versionOptions" :disabled="versions.length < 2" aria-label="比较版本"
          @update:model-value="afterVersion = Number($event)" />
      </label>
    </div>
    <p v-if="versions.length < 2" class="diff-note">保存第二个版本后即可比较内容。</p>
    <p v-else-if="beforeVersion === afterVersion" class="diff-note" role="status">请选择两个不同的版本。</p>
    <p v-if="loading" class="diff-note" role="status">正在比较版本…</p>
    <p v-if="error" class="error diff-note" role="alert">{{ error }} <button type="button" @click="load">重试</button></p>
    <template v-if="difference && before && after">
      <dl class="diff-metadata">
        <div v-for="(version, index) in [before, after]" :key="index">
          <dt>{{ index ? '比较版本' : '基准版本' }} · v{{ version.version }}</dt>
          <dd>{{ version.title }}</dd>
          <dd>{{ version.actor_name || '历史记录' }} · <time :datetime="version.created_at">{{ timestamp(version.created_at) }}</time></dd>
          <dd v-if="version.restored_from != null">恢复自 v{{ version.restored_from }}</dd>
        </div>
      </dl>
      <p class="diff-note">{{ after.kind === 'deck' ? '比较页码、文字、公式、表格与引用摘要。图形、位置及动画请在版本预览中查看。' : '比较标题、正文、表格、公式与引用。排版及样式请在版本预览中查看。' }}</p>
      <p v-if="difference.coarse" class="diff-note" role="status">内容变化较多，已按两个版本的完整文本展示删除和新增。</p>
      <p v-if="difference.beforeEmpty || difference.afterEmpty" class="diff-note">{{ difference.beforeEmpty && difference.afterEmpty ? '两个版本的正文均为空。' : difference.afterEmpty ? '比较版本的正文为空，以下显示已删除内容。' : '基准版本的正文为空，以下显示新增内容。' }}</p>
      <p v-if="noChanges" class="diff-note" role="status">文字与引用内容相同。{{ difference.snapshotChanged ? '快照包含其他变化，可通过版本预览查看。' : '两个版本保存的内容相同。' }}</p>
      <div class="diff-summary">
        <span><strong class="added-count">新增 {{ difference.added }} 行</strong> · <strong class="removed-count">删除 {{ difference.removed }} 行</strong></span>
        <label><input v-model="changesOnly" type="checkbox" />仅显示变化</label>
      </div>
      <div v-if="visibleRows.length" class="diff-lines" aria-label="文本差异">
        <div v-for="(row, index) in visibleRows" :key="index" :class="['diff-line', row.kind]">
          <span class="diff-line-number" aria-hidden="true">{{ row.beforeLine ?? '—' }}</span>
          <span class="diff-line-number" aria-hidden="true">{{ row.afterLine ?? '—' }}</span>
          <span class="diff-marker" :aria-label="row.kind === 'added' ? '新增' : row.kind === 'removed' ? '删除' : '保留'">{{ row.kind === 'added' ? '+' : row.kind === 'removed' ? '−' : ' ' }}</span>
          <ins v-if="row.kind === 'added'">{{ row.text || ' ' }}</ins>
          <del v-else-if="row.kind === 'removed'">{{ row.text || ' ' }}</del>
          <span v-else class="diff-text">{{ row.text || ' ' }}</span>
        </div>
      </div>
      <div v-if="rows.length > visibleCount" class="diff-more">
        <p>已显示 {{ visibleRows.length }} / {{ rows.length }} 行</p>
        <button type="button" @click="visibleCount += 150">继续显示 150 行</button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.version-diff { min-width: 0; overflow: auto; padding: var(--panel-padding); background: var(--canvas); }
.diff-controls { display: flex; align-items: flex-end; gap: var(--control-gap); }
.diff-controls > label { display: grid; gap: 6px; flex: 1; min-width: 0; font-size: 13px; }
.diff-controls button { flex-shrink: 0; }
.diff-note { color: var(--muted); font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
.diff-note.error { color: var(--danger, #a52828); }
.diff-metadata { display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-4); padding-block: var(--space-4); margin-bottom: 0; border-bottom: 1px solid var(--border); }
.diff-metadata > div { min-width: 0; }
.diff-metadata dt { font-weight: 600; margin-bottom: 6px; }
.diff-metadata dd { margin: 4px 0; overflow-wrap: anywhere; font-size: 12px; color: var(--muted); }
.diff-summary { display: flex; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; padding-block: var(--space-4); font-size: 13px; }
.diff-summary label { display: flex; flex-direction: row; align-items: center; gap: 6px; }
.diff-summary input { margin: 0; width: auto; }
.added-count { color: #21633c; }
.removed-count { color: #983535; }
.diff-lines { border: 1px solid var(--border); background: var(--surface); }
.diff-line { display: grid; grid-template-columns: 3em 3em 1.5em minmax(0, 1fr); font-size: 13px; line-height: 1.7; }
.diff-line.added { background: #edf7ef; color: #194e2d; }
.diff-line.removed { background: #fbeeee; color: #842d2d; }
.diff-line-number { color: var(--muted); text-align: right; padding-right: 6px; user-select: none; font-variant-numeric: tabular-nums; font-size: 11px; }
.diff-marker { text-align: center; user-select: none; }
.diff-line ins, .diff-line del, .diff-text { white-space: pre-wrap; overflow-wrap: anywhere; min-width: 0; padding-right: 8px; }
.diff-line ins { text-decoration: none; }
.diff-more { text-align: center; padding-block: var(--space-4); font-size: 12px; color: var(--muted); }
@media (max-width: 700px) {
  .diff-controls { flex-wrap: wrap; }
  .diff-controls > label { flex-basis: calc(50% - 28px); }
  .diff-metadata { grid-template-columns: minmax(0, 1fr); }
  .diff-line { grid-template-columns: 2.5em 2.5em 1.3em minmax(0, 1fr); }
}
</style>
